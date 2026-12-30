"""Умные функции: фразы вместо /set, дефекты в тексте, оценки 👍/👎, сообщение продавцу."""
import re
from phones import parse_phone_title, normalize, BRANDS

# ---------- обычные фразы ----------
_NUM = r"(\d{1,3}(?:[ .]\d{3})+|\d+)\s*(к|k|тыс\w*)?"
_CURS = {"манат": "TMT", "ман": "TMT", "тмт": "TMT", "tmt": "TMT", "manat": "TMT", "$": "USD", "usd": "USD",
         "долл": "USD", "бакс": "USD", "евро": "EUR", "eur": "EUR", "€": "EUR", "byn": "BYN", "бел": "BYN", "руб": "BYN"}
_CURRX = r"\s*(манат\w*|ман\b|тмт|tmt|manat|\$|usd|долл\w*|бакс\w*|евро|eur|€|byn|бел\w*(?:\s*руб\w*)?|руб\w*)?"
_PRICE = [("price_max", re.compile(r"(?:\bдо\b|дешевле|не\s+дороже|максимум)\s*" + _NUM + _CURRX, re.I)),
          ("price_min", re.compile(r"(?:\bот\b|дороже|минимум)\s*" + _NUM + _CURRX, re.I))]
_FILLER = re.compile(r"\b(найди|найти|покажи|ищи|ищу|хочу|нужен|нужна|нужно|мне|телефон\w*|смартфон\w*|пожалуйста|за|гб|gb)\b", re.I)

def parse_phrase(text):
    """'айфон 13 до 5000 манат' -> {'brand':'apple','model':'iphone 13','price_max':'5000',...} или None."""
    if "\n" in text or text.startswith("/") or len(text) > 80:
        return None
    t, out = text.lower().replace("ё", "е"), {}
    for key, rx in _PRICE:
        m = rx.search(t)
        if m:
            n = int(re.sub(r"[ .]", "", m.group(1))) * (1000 if m.group(2) else 1)
            out[key] = str(n)
            if m.group(3):
                out["currency"] = next(v for k, v in _CURS.items() if m.group(3).startswith(k))
            t = t[:m.start()] + " " + t[m.end():]
    mem = re.search(r"(?<!\d)(32|64|128|256|512|1024)\s*(?:гб|gb)?(?!\d)", t)
    t = " ".join(_FILLER.sub(" ", t).split())
    p = parse_phone_title(t)
    if not p["brand"]:
        return None
    out["brand"] = p["brand"]
    if p["condition"]:
        out["condition"] = p["condition"]
    if mem:
        out["storage"] = mem.group(1)
    rest = normalize(t)
    rest = re.sub(r"(?<!\d)(32|64|128|256|512|1024)\s*(гб|gb)?(?!\d)", " ", rest)
    rest = re.sub(r"\b(айфон|самсунг|сяоми|хуавей|хонор|galaxy|б\s*/\s*у|бу|новый|новая|new|used)\b|\b(%s)\b" % "|".join(BRANDS), " ", rest)
    if p["model"] and (rest.strip() or "iphone" in p["model"] and re.search(r"iphone\s*\w|айфон\s*\w", t)):
        model = p["model"]
        if model not in ("iphone", "galaxy"):
            out["model"] = model
    out.setdefault("currency", "TMT") if ("price_max" in out or "price_min" in out) else None
    return out

# ---------- аксессуары ----------
_ACC = re.compile(r"[çc]ehol\w*|[сc]hehol\w*|чехол\w*|чехл\w*|\bcase\b|\bcover\b|бампер\w*|bamper|стекл\w+|\bstekl\w*|плёнк\w+|пленк\w+|"
                  r"науш\w+|na[uv]ushni[kg]\w*|gulaklyk\w*|gulak[çc]yn\w*|air\s?pods?|кабел\w+|\bkabel\w*|заряд(к|ное|ник)\w*|zar[yý]ad\w*|adapter|adaptor|адаптер\w*|"
                  r"power\s?bank|повербанк\w*|держател\w+|аксессуар\w*|aksessuar\w*|корпус\w*|korpus\w*|запчаст\w+|z[ai]p[cç]ast\w*", re.I)
_WITH = re.compile(r"(\bс|\bсо|\bплюс|\+|\bи|\bwe)\s*$", re.I)                       # «с чехлом», «+ наушники»
_AS_GIFT = re.compile(r"^\s*(bilen|в\s+подар\w+|подарок|sowgat\w*|в\s+комплекте|бесплатно|mugt)", re.I)

def is_accessory(title):
    """Это аксессуар или запчасть, а не сам телефон? «iPhone 13 с чехлом» — телефон."""
    t = (title or "").replace("İ", "I").lower().replace("\u0307", "")
    return any(not _WITH.search(t[:m.start()]) and not _AS_GIFT.search(t[m.end():]) for m in _ACC.finditer(t))

# ---------- дефекты ----------
_NEG = re.compile(r"без\s+(ремонт\w*|трещин\w*|царапин\w*|дефект\w*|замен\w*|сколов|вскрыт\w*)|не\s+(вскрывал\w*|ремонтировал\w*|был\s+в\s+ремонте|менял\w*)|"
                  r"(ремонт|ремонта|замен\w*|трещин\w*)\s+(не\s+было|нет)|açylmadyk|acylmadyk|döwük\w*\s+ýok", re.I)
_DEFECTS = [
    ("не работает Face ID / Touch ID", .20, r"(face|touch|фейс|тач)\s*[- ]?\s*(id|айди|ид)\b[^.,;\n]{0,15}?(не\s*(работ|раб)\w*|нет\b|отсутств\w*|işlänok|islanok|işlemeýär|islemeyar|ýok|yok)|(не\s*работает|без)\s+(face|touch|фейс|тач)\s*[- ]?\s*(id|айди)"),
    ("менялся экран", .12, r"(замен\w*|менян\w*|менял\w*|не\s*родн\w*|неоригинал\w*)\s+(экран\w*|диспле\w*)|(экран\w*|диспле\w*)\s+(замен\w*|менян\w*|менял\w*|не\s*родн\w*|неоригинал\w*|копия)|e[kк]ran\s+(çalşyl\w*|calsyl\w*|çalyş\w*)"),
    ("трещины или разбит", .15, r"трещин\w*|треснут\w*|разбит\w*|расколот\w*|döwük|döwülen|jaýryk"),
    ("заблокирован / iCloud", .60, r"icloud\s*(lock|заблок|блок)\w*|заблокирован\w*|на\s+запчасти"),
    ("был в ремонте", .08, r"после\s+ремонта|был\s+в\s+ремонте|ремонтировал\w*|abatlanan"),
    ("что-то не работает", .15, r"не\s*(работает|включается|заряжает\w*|ловит)|işlänok|islanok|işlemeýär"),
]
_BATT = [r"(?:акб|аккум\w*|батаре\w*|battery|batareýa|batareya|emkost\w*|ёмкость|емкость)\D{0,8}(\d{2,3})\s*%?", r"(?<!\d)(\d{2,3})\s*%"]

def battery(text):
    for rx in _BATT:
        for m in re.finditer(rx, (text or "").lower()):
            if 40 <= int(m.group(1)) <= 100:
                return int(m.group(1))
    return None

def defects(text):
    """-> (штраф к скидке 0..0.9, [что найдено], ёмкость батареи или None)"""
    t = _NEG.sub(" ", (text or "").lower())
    found, pen = [], 0.0
    for label, p, rx in _DEFECTS:
        if re.search(rx, t):
            if label == "что-то не работает" and any("Face" in x for x in found):
                continue
            found.append(label); pen += p
    b = battery(t)
    if b is not None and b < 85:
        found.append(f"батарея {b}%"); pen += .10 if b < 75 else .05
    return min(pen, .9), found, b

def ad_defects(ad):
    return defects(f"{ad.get('title','')}. {ad.get('text','')}")

# ---------- оценки 👍/👎 ----------
def taste(store, ad):
    """+1: такое нравится, -1: такое не слать, 0: пока неясно. Считается по модели (или бренду без модели)."""
    if not ad.get("brand"):
        return 0
    r = store.db.execute("SELECT COALESCE(SUM(vote=1),0), COALESCE(SUM(vote=-1),0) FROM ads WHERE brand=? AND COALESCE(model,'')=?",
                         (ad["brand"], ad.get("model") or "")).fetchone()
    likes, dislikes = r
    if dislikes >= 3 and dislikes - likes >= 3:
        return -1
    return 1 if likes > dislikes else 0

# ---------- сообщение продавцу ----------
def seller_message(title, price, offer, cur="TMT"):
    if price > 0:
        return (f"Salam! «{title}» satylýarmy? {offer:g} {cur} berip bilerin, şu gün alyp bilerin. Bolýarmy?\n\n"
                f"Здравствуйте! «{title}» ещё продаётся? Могу отдать {offer:g} {cur} и забрать сегодня. Договоримся?")
    return (f"Salam! «{title}» satylýarmy? Bahasy näçe?\n\nЗдравствуйте! «{title}» ещё продаётся? Какая цена?")
