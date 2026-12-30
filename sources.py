"""Источники объявлений. demo — тестовые данные; tmcars — разбор страниц сайта."""
import os, re, random, time
import requests
from bs4 import BeautifulSoup
from phones import parse_phone_title

SITE = requests.Session()
SITE.trust_env = False        # запросы к сайту всегда идут напрямую, мимо системного прокси/VPN-прокси
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh) personal-ad-watcher", "Accept-Language": "ru"}
PRICE_RX = re.compile(r"(\d[\d\s\u00a0]*)\s*(TMT|USD|\$|man|ман|манат)", re.I)
JUNK = re.compile(r"скупк|куплю|выкуп|кредит|рассрочк|первый\s+взнос|чехол|стекло|зарядк|наушник|аксессуар|ремонт|запчаст|обмен\s+на\s+авто", re.I)
CUR = {"tmt": "TMT", "man": "TMT", "ман": "TMT", "манат": "TMT", "usd": "USD", "$": "USD"}

def make_ad(ad_id, title, price, currency, url, text=""):
    ad = {"id": str(ad_id), "title": title.strip(), "price": float(price), "currency": currency,
          "url": url, "text": text or title}
    ad.update(parse_phone_title(title))
    return ad

# ---------- demo ----------
def demo_listings(page=1):
    rnd = random.Random(int(time.time() // 300))
    models = [("iPhone 13", 128, 3800), ("iPhone 14", 128, 5200), ("Samsung Galaxy S23", 256, 4600),
              ("Xiaomi Redmi Note 12", 128, 1500)]
    out = []
    for i in range(20):
        name, st, base = rnd.choice(models)
        price = round(base * rnd.uniform(0.75, 1.15), -1)
        txt = rnd.choice(["", "торг", "срочно, торг при осмотре", "без торга", "состояние идеал"])
        out.append(make_ad(f"demo-{rnd.randrange(10**6)}", f"{name} {st}GB {rnd.choice(['новый', 'б/у'])}",
                           price, "TMT", "https://example.com/ad", f"{name} {txt}"))
    return out

# ---------- tmcars ----------
DEFAULT_URL = "https://tmcars.info/others/all/telefony"
PRICE_ONLY = re.compile(r"^\s*([\d.,\s]+?)\s*(TMT|USD|\$)\s*$", re.I)
# Отсеиваем ТОЛЬКО два вида объявлений: кредитные (в цене первый взнос) и «куплю / скупка телефонов».
CREDIT_RX = re.compile(r"kredit|кредит|onunden|önünden|önun|tolegsiz|tölegsiz|garaşar|garasar|rassrochk|рассроч", re.I)
BUY_RX = re.compile(r"alyas|alýas|alyan|alyarys|alýarys|alyaryn|alýaryn|skupka|скупк|куплю|выкуп", re.I)
JUNK_RX = re.compile(CREDIT_RX.pattern + "|" + BUY_RX.pattern, re.I)
NOT_JUNK = re.compile(r"kredit\s+(yok|ýok|bolmaýar|bolmayar)|без\s+кредит", re.I)   # «кредита нет» — это обычная продажа
MIN_PRICE = float(os.getenv("MIN_PRICE", "50"))          # цена ниже — это заглушка вроде «1 TMT», а не реальная цена

def parse_price(text):
    m = PRICE_ONLY.match(text or "")
    if not m:
        return None
    num, cur = m.group(1).replace(" ", ""), m.group(2).upper()
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", num):         # «11.200» = 11200 (точка как разделитель тысяч)
        num = re.sub(r"[.,]", "", num)
    else:
        num = num.replace(",", ".")
    try:
        val = float(num)
    except ValueError:
        return None
    return val, ("USD" if cur in ("USD", "$") else "TMT")

def parse_posted(text, now=None):
    """'şu wagt', '4 sag öň', 'düýn', '2 gün öň', '08.12.2026' -> unix time (или None)."""
    now = now or time.time()
    t = (text or "").strip().lower()
    if t in ("şu wagt", "su wagt", "сейчас", "только что"):
        return now
    if t in ("düýn", "duyn", "вчера"):
        return now - 86400
    m = re.match(r"(\d+)\s*(sag|час|ч)", t)
    if m:
        return now - int(m.group(1)) * 3600
    m = re.match(r"(\d+)\s*(gün|gun|дн|день|дня)", t)
    if m:
        return now - int(m.group(1)) * 86400
    m = re.match(r"(\d+)\s*(min|мин)", t)
    if m:
        return now - int(m.group(1)) * 60
    m = re.match(r"(\d{2})\.(\d{2})\.(\d{4})", t)
    if m:
        try:
            return time.mktime((int(m.group(3)), int(m.group(2)), int(m.group(1)), 12, 0, 0, 0, 0, -1))
        except (ValueError, OverflowError):
            return None
    return None

def card_photo(card, base="https://tmcars.info"):
    """Адрес первого настоящего фото в карточке или None (нет фото — это нормально, объявление не отбрасывается).
    Пропускает значок VIP и прочие картинки интерфейса (/_next/static/...)."""
    for im in card.find_all("img"):
        src = im.get("src") or ""
        if not src or src.startswith("data:"):             # ленивая загрузка: настоящий адрес в data-src / srcset
            src = im.get("data-src") or (im.get("srcset") or "").split(",")[0].strip().split(" ")[0]
        if not src or src.startswith("data:"):
            continue
        cls = " ".join(im.get("class") or [])
        if "/_next/static/" in src or "size-6" in cls or (im.get("alt") or "").strip().upper() == "VIP":
            continue
        return requests.compat.urljoin(base, src)
    return None

def card_is_vip(card):
    """У платного VIP-объявления в карточке есть значок VIP (img alt="VIP" / vip-badge)."""
    return any((im.get("alt") or "").strip().upper() == "VIP" or "vip-badge" in (im.get("src") or "")
               for im in card.find_all("img"))

def parse_page(html, base="https://tmcars.info", now=None):
    """Карточки TMCARS: div.group/card -> цена (div.font-bold), название (<a><p>), описание, город, дата, фото."""
    soup = BeautifulSoup(html, "html.parser")
    seen, out = set(), []
    for card in soup.select('div[class*="group/card"]'):
        links = card.find_all("a", href=re.compile(r"^/others/\d+/"))
        titled = [a for a in links if a.get_text(strip=True)]
        if not titled:
            continue
        a = titled[0]
        ad_id = re.search(r"/others/(\d+)", a["href"]).group(1)
        if ad_id in seen:
            continue
        seen.add(ad_id)
        price_el = card.select_one("div.font-bold")
        parsed = parse_price(price_el.get_text(" ", strip=True)) if price_el else None
        if parsed and parsed[0] >= MIN_PRICE:
            price, cur = parsed
        else:                                        # цена не указана (или заглушка «1 TMT»): объявление не теряем
            price, cur = 0.0, "TMT"
        title = " ".join(a.get_text(" ", strip=True).split())
        desc_el = card.select_one("p.line-clamp-2:not(.font-bold)")
        desc = " ".join(desc_el.get_text(" ", strip=True).split()) if desc_el else ""
        blob = NOT_JUNK.sub("", f"{title} {desc}")
        if JUNK_RX.search(blob):                     # кредитные и «куплю/скупка»; всё остальное пропускаем
            continue
        spans = [x.get_text(strip=True) for x in card.select("span.truncate")]
        ad = make_ad(ad_id, title, price, cur, requests.compat.urljoin(base, a["href"]), f"{title}. {desc}")
        ad["photo"] = card_photo(card, base)                 # None, если у объявления нет фото
        ad["vip"] = card_is_vip(card)
        ad["city"] = spans[-2] if len(spans) >= 2 else ""
        ad["posted"] = parse_posted(spans[-1] if spans else "", now)
        out.append(ad)
    return out

def tmcars_listings(page=1):
    url = os.getenv("LIST_URL", DEFAULT_URL)
    if page > 1:
        url += ("&" if "?" in url else "?") + f"page={page}"
    r = SITE.get(url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    return parse_page(r.text, url)

def fetch_detail_text(url):
    """Полный текст объявления (для оценки торга). Только для тех, что прошли в уведомление."""
    try:
        r = SITE.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(r.text, "html.parser")
        for t in soup(["script", "style", "nav", "footer"]):
            t.decompose()
        return " ".join(soup.get_text(" ", strip=True).split())[:3000]
    except Exception:
        return ""

# ---------- браузерный режим: список подгружается при прокрутке ----------
CARD_SEL = 'div[class*="group/card"]'

class BrowserSource:
    """Открывает раздел в headless-Chromium и прокручивает вниз. Каждый вызов (page=1, 2, ...) отдаёт
    очередную порцию ещё не отданных объявлений, поэтому core.scan работает с ним как с обычными страницами.
    Страница 1 перезагружает раздел. Браузер создаётся лениво, в том потоке, который его использует."""
    PER_CALL = int(os.getenv("BROWSER_BATCH", "40"))          # карточек на «страницу»
    MAX_CARDS = int(os.getenv("BROWSER_MAX_CARDS", "2400"))   # потолок: сколько карточек грузить за проход
    SCROLL_WAIT_MS = int(os.getenv("SCROLL_WAIT_MS", "1500"))

    def __init__(self, url=None):
        self.url = url or os.getenv("LIST_URL", DEFAULT_URL)
        self._pw = self._browser = self._page = None
        self.seen = set()

    # --- тонкий слой над Playwright (в тестах подменяется) ---
    def _open(self):
        from playwright.sync_api import sync_playwright
        if self._page is None:
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=True, args=["--no-proxy-server"])
            ctx = self._browser.new_context(locale="ru-RU", user_agent=HEADERS["User-Agent"])
            self._page = ctx.new_page()
        self._page.goto(self.url, wait_until="domcontentloaded", timeout=45000)
        self._page.wait_for_selector(CARD_SEL, timeout=25000)

    def _count(self):
        return self._page.locator(CARD_SEL).count()

    def _scroll(self):
        self._page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        self._page.mouse.wheel(0, 5000)
        self._page.wait_for_timeout(self.SCROLL_WAIT_MS)

    def _html(self):
        return self._page.content()

    def close(self):
        try:
            if self._browser: self._browser.close()
            if self._pw: self._pw.stop()
        finally:
            self._pw = self._browser = self._page = None

    # --- логика ---
    def _grow_to(self, target):
        """Прокручивает, пока карточек не станет >= target. False, если список кончился/упёрлись в потолок."""
        stable = 0
        while self._count() < target:
            if self._count() >= self.MAX_CARDS:
                return False
            before = self._count()
            self._scroll()
            stable = stable + 1 if self._count() == before else 0
            if stable >= 3:
                return False
        return True

    def __call__(self, page=1):
        try:
            if page == 1:
                self.seen = set()
                self._open()
            target = page * self.PER_CALL
            while True:
                more = self._grow_to(target)
                new = [a for a in parse_page(self._html(), self.url) if a["id"] not in self.seen]
                self.seen.update(a["id"] for a in new)
                if new or not more:
                    return new
                target += self.PER_CALL          # порция оказалась сплошным мусором (кредиты и т.п.) — грузим дальше
        except Exception:
            self.close()                         # браузер мог упасть: пересоздадим при следующей попытке
            raise

def get_source():
    src = os.getenv("SOURCE", "tmcars")
    if src == "demo":
        return demo_listings
    if src == "browser":
        return BrowserSource()
    return tmcars_listings
