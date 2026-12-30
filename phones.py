"""Разбор названия объявления: бренд, модель, память, состояние."""
import re

BRANDS = ["apple", "samsung", "xiaomi", "redmi", "poco", "huawei", "honor", "oppo", "vivo", "realme",
          "infinix", "tecno", "itel", "oneplus", "google", "pixel", "nokia", "motorola", "sony",
          "zte", "nothing", "asus", "lenovo", "meizu", "tcl", "blackview", "ulefone", "doogee"]
BRAND_ALIAS = {"айфон": "apple iphone", "iphone": "apple iphone", "самсунг": "samsung", "самсунг": "samsung",
               "сяоми": "xiaomi", "редми": "redmi", "хуавей": "huawei", "хонор": "honor",
               "pixel": "google pixel", "galaxy": "samsung galaxy"}
STOP = {"gb", "гб", "tb", "тб", "новый", "новая", "новое", "new", "б/у", "бу", "used", "срочно", "торг",
        "обмен", "в", "на", "с", "и", "цена", "sealed", "запечатан", "идеал", "идеальное", "состояние"}
NEW_RX = re.compile(r"\b(нов(ый|ая|ое|ые)|new|sealed|запечатан\w*|в\s+плёнке|в\s+пленке)\b", re.I)
USED_RX = re.compile(r"(б\s*[/\\]\s*у|\bбу\b|\bused\b|б\.у\.|second\s*hand)", re.I)
STORAGE_RX = re.compile(r"\b(\d{1,4})\s*(gb|гб|g|tb|тб)\b", re.I)
STORAGE_BARE = re.compile(r"(?<![\d.])(32|64|128|256|512|1024)(?![\d.])")

def parse_storage(t):
    m = STORAGE_RX.search(t)
    if m:
        n = int(m.group(1))
        if m.group(2).lower() in ("tb", "тб"):
            n *= 1024
        if n in (16, 32, 64, 128, 256, 512, 1024):
            return n
    for m in STORAGE_BARE.finditer(t):          # «iphone 13 128 new»
        return int(m.group(1))
    return None

def parse_condition(t):
    if USED_RX.search(t):
        return "used"
    if NEW_RX.search(t):
        return "new"
    return None

BRAND_HINTS = [(r"\b(iphone|ipad|ayfon)\b", "apple"), (r"\b(redmi|poco|mi\s?\d+)\b", "xiaomi"),
               (r"\b(galaxy|z\s?(flip|fold)|[asmf]\d{2}[se]?)\b", "samsung")]
BATTERY_RX = re.compile(r"\b\d{2,3}\s*%")

def normalize(title):
    t = title.replace("İ", "I").replace("ı", "i").lower().replace("\u0307", "")
    t = t.replace("\u00a0", " ")
    t = BATTERY_RX.sub(" ", t)                                   # 86% (батарея) не часть модели
    t = re.sub(r"\b(\d{1,2})\s*/\s*(\d{2,4})\s*(gb|гб)?\b", r" \2gb ", t)  # 12/256 -> 256gb (RAM/ROM)
    t = re.sub(r"(\d)(pro|plus|max|ultra|mini)\b", r"\1 \2", t)  # 15pro -> 15 pro
    t = re.sub(r"\bz\s?(flip|fold)\s?(\d)", r"z \1 \2", t)
    t = re.sub(r"\biphone(\d)", r"iphone \1", t)
    return " ".join(t.split())

def parse_phone_title(title):
    t = normalize(title)
    for k, v in BRAND_ALIAS.items():
        t = re.sub(rf"\b{re.escape(k)}\b", v, t, count=1)
    storage, cond = parse_storage(t), parse_condition(t)
    brand = next((b for b in BRANDS if re.search(rf"\b{b}\b", t)), None)
    if brand == "pixel":
        brand = "google"
    if not brand:
        brand = next((b for rx, b in BRAND_HINTS if re.search(rx, t)), None)
    model = family_model(t) or generic_model(t, brand)
    if brand in ("redmi", "poco"):
        brand = "xiaomi"
    return {"brand": brand, "model": model, "storage": storage, "condition": cond}

IPHONE_RX = re.compile(r"\biphone\s*(\d{1,2}|se|xs|xr|x)(?:\s+(pro\s+max|pro|plus|mini|max|e))?\b")
SAMSUNG_RX = re.compile(r"\b(?:galaxy\s+)?([asmf]\d{2}[se]?)(?:\s+(ultra|plus|fe|\+))?\b")
FLIP_RX = re.compile(r"\bz\s*(flip|fold)\s*(\d)?\b")
REDMI_RX = re.compile(r"\b(redmi|poco)\s+(note\s*\d+[a-z]?(?:\s+(?:pro\s+plus|pro\+|pro|plus|5g))?|\d+[a-z]?(?:\s+pro)?|[a-z]\d+[a-z]?)\b")

def family_model(t):
    m = IPHONE_RX.search(t)
    if m:
        return " ".join(x for x in ("iphone", m.group(1), m.group(2)) if x)
    m = FLIP_RX.search(t)
    if m:
        return " ".join(x for x in ("galaxy z", m.group(1), m.group(2)) if x)
    m = REDMI_RX.search(t)
    if m:
        return re.sub(r"\s+", " ", m.group(0)).replace("note ", "note ").strip()
    m = SAMSUNG_RX.search(t)
    if m and ("samsung" in t or "galaxy" in t or re.match(r"^[asmf]\d{2}", t) or True):
        return " ".join(x for x in ("galaxy", m.group(1), m.group(2)) if x)
    return None

def generic_model(t, brand):
    rest = t.split(brand, 1)[1] if brand and brand in t else t
    rest = STORAGE_RX.sub(" ", rest)
    toks = []
    for w in re.findall(r"[a-zа-я0-9+]+", rest):
        if w in STOP or w in ("5g", "4g", "dual", "sim", "б", "у") or re.fullmatch(r"(32|64|128|256|512|1024)", w):
            if toks:
                break
            continue
        toks.append(w)
        if len(toks) == 3:
            break
    return " ".join(toks) or None
