"""Курсы валют и конвертер в стиле калькулятора iPhone."""
import re, time, requests

API = "https://open.er-api.com/v6/latest/USD"
OFFICIAL_TMT = 3.5            # официальный курс; реальный рыночный в Туркменистане обычно другой -> /rate TMT 19.5
SHOW = ["USD", "TMT", "BYN", "EUR", "RUB"]
SYMBOL = {"USD": "$", "EUR": "€", "RUB": "₽", "TRY": "₺", "TMT": "TMT"}
ALIASES = {
    "$": "USD", "usd": "USD", "dollar": "USD", "dollars": "USD", "доллар": "USD", "долларов": "USD",
    "долл": "USD", "бакс": "USD", "баксов": "USD", "долларах": "USD",
    "tmt": "TMT", "m": "TMT", "man": "TMT", "manat": "TMT", "манат": "TMT", "манатов": "TMT", "ман": "TMT", "тмт": "TMT",
    "eur": "EUR", "€": "EUR", "евро": "EUR", "euro": "EUR",
    "rub": "RUB", "₽": "RUB", "руб": "RUB", "рублей": "RUB", "рубль": "RUB", "р": "RUB",
    "try": "TRY", "₺": "TRY", "лира": "TRY", "лир": "TRY", "tl": "TRY",
    "byn": "BYN", "br": "BYN", "бр": "BYN", "белруб": "BYN", "бун": "BYN", "бел": "BYN",
    "kzt": "KZT", "тенге": "KZT", "aed": "AED", "дирхам": "AED", "cny": "CNY", "юань": "CNY",
}

class Rates:
    def __init__(self, store):
        self.store = store          # объект с get(key, default)/set(key, value)
        self.table = {"USD": 1.0}
        self.updated = 0.0

    def refresh(self, force=False):
        if not force and time.time() - self.updated < 3600:
            return
        try:
            r = requests.get(API, timeout=10)
            r.raise_for_status()
            data = r.json()["rates"]
            self.table = {k: float(v) for k, v in data.items()}
            self.updated = time.time()
        except Exception:
            pass                    # оставляем прежние значения

    def per_usd(self, cur):
        """Сколько единиц валюты в 1 USD (с учётом ручного курса)."""
        cur = cur.upper()
        manual = self.store.get(f"rate_{cur}")
        if manual:
            return float(manual)
        if cur in self.table:
            return self.table[cur]
        if cur == "TMT":
            return OFFICIAL_TMT
        return None

    def to_usd(self, amount, cur):
        p = self.per_usd(cur)
        return None if not p else amount / p

    def convert(self, amount, cur, targets):
        usd = self.to_usd(amount, cur)
        if usd is None:
            return {}
        out = {}
        for t in targets:
            p = self.per_usd(t)
            if p:
                out[t] = usd * p
        return out

def fmt(x, cur=None):
    s = f"{x:,.0f}" if abs(x) >= 100 else f"{x:,.2f}"
    s = s.replace(",", " ")
    if cur in ("USD", "EUR", "RUB", "TRY"):
        return f"{SYMBOL[cur]}{s}"
    return f"{s} {cur}" if cur else s

def parse_number(s):
    s = s.strip().replace("\u00a0", " ").replace(" ", "")
    mult = 1
    if s.lower().endswith("k") or s.lower().endswith("к"):
        mult, s = 1000, s[:-1]
    if s.count(",") and s.count("."):
        s = s.replace(",", "")
    elif s.count(",") == 1 and len(s.split(",")[1]) <= 2:
        s = s.replace(",", ".")
    else:
        s = s.replace(",", "")
    if s.count(".") > 1:
        s = s.replace(".", "")
    return float(s) * mult

_NUM = r"(\d[\d\s.,]*[kкKК]?)"
_CUR = r"([a-zа-яё$€₽₺]+)"
RE_A = re.compile(rf"^\s*{_NUM}\s*{_CUR}\s*$", re.I)
RE_B = re.compile(rf"^\s*{_CUR}\s*{_NUM}\s*$", re.I)

def parse_query(text):
    text = re.sub(r"бел\w*\.?\s*руб\w*", "byn", text, flags=re.I)
    """'500 usd', '11200 тмт', '$500', 'eur 100' -> (500.0, 'USD') или None."""
    for rx, ni, ci in ((RE_A, 1, 2), (RE_B, 2, 1)):
        m = rx.match(text)
        if m:
            cur = ALIASES.get(m.group(ci).lower())
            if cur:
                try:
                    return parse_number(m.group(ni)), cur
                except ValueError:
                    return None
    return None

def calculator_text(rates, amount, cur, targets=None):
    rates.refresh()
    targets = targets or rates.store.get("currencies", ",".join(SHOW)).split(",")
    res = rates.convert(amount, cur, [t for t in targets if t != cur])
    if not res:
        return "Курс этой валюты недоступен. Для TMT задайте его вручную: /rate TMT 19.5"
    lines = [f"💱 {fmt(amount, cur)}"]
    lines += [fmt(v, t) for t, v in res.items()]
    tmt = rates.per_usd("TMT")
    note = "ручной" if rates.store.get("rate_TMT") else "официальный"
    lines.append(f"\nКурс TMT: {tmt:g} за $1 ({note})")
    return "\n".join(lines)
