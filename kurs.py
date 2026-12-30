"""Курсы в Беларуси: лучшие по банкам Минска (myfin.by) и официальный Нацбанка."""
import re, time, requests
from bs4 import BeautifulSoup

HDR = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"}
MYFIN = "https://myfin.by/bank/best_currency/{}/buy/minsk"
NBRB = "https://api.nbrb.by/exrates/rates?periodicity=0"
_cache = {}

def parse_bank_table(html):
    """Строки «банк | покупает | продаёт» -> [(банк, покупает, продаёт)]."""
    out = []
    for tr in BeautifulSoup(html, "html.parser").find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all("td")]
        if len(cells) < 3 or not re.search(r"[A-Za-zА-Яа-я]{3}", cells[0]):
            continue
        nums = []
        for c in cells[1:3]:
            m = re.fullmatch(r"\s*(\d{1,2}[.,]\d{1,4})\s*", c)
            nums.append(float(m.group(1).replace(",", ".")) if m else None)
        if None not in nums and 1 < nums[0] < 10 and 1 < nums[1] < 10:
            out.append((cells[0][:40], nums[0], nums[1]))
    return out

def best(rows):
    """(где выгоднее СДАТЬ валюту: банк платит больше всего, где выгоднее КУПИТЬ: банк просит меньше всего)"""
    if not rows:
        return None
    sell_to = max(rows, key=lambda r: r[1]); buy_at = min(rows, key=lambda r: r[2])
    return (sell_to[0], sell_to[1]), (buy_at[0], buy_at[2])

def _get(url):
    r = requests.get(url, headers=HDR, timeout=15); r.raise_for_status(); return r

def fetch():
    if _cache and time.time() - _cache["at"] < 900:
        return _cache["data"]
    data = {"best": {}, "nb": {}}
    for cur in ("usd", "eur"):
        try:
            data["best"][cur.upper()] = best(parse_bank_table(_get(MYFIN.format(cur)).text))
        except Exception:
            data["best"][cur.upper()] = None
    try:
        for x in _get(NBRB).json():
            if x["Cur_Abbreviation"] in ("USD", "EUR"):
                data["nb"][x["Cur_Abbreviation"]] = x["Cur_OfficialRate"] / x["Cur_Scale"]
    except Exception:
        pass
    if data["nb"] or any(data["best"].values()):
        _cache.update(at=time.time(), data=data)
    return data

def text(data=None):
    data = data or fetch()
    lines = ["🇧🇾 Курсы в Беларуси (Минск), BYN"]
    for cur, name in (("USD", "Доллар"), ("EUR", "Евро")):
        lines.append(f"\n{name}:")
        b = data["best"].get(cur)
        if b:
            lines.append(f"• сдать {cur} выгоднее: {b[0][1]:.4f} — {b[0][0]}")
            lines.append(f"• купить {cur} выгоднее: {b[1][1]:.4f} — {b[1][0]}")
        else:
            lines.append(f"• курсы банков сейчас не получены: https://myfin.by/bank/best_currency/{cur.lower()}/buy/minsk")
        if cur in data["nb"]:
            lines.append(f"• Нацбанк: {data['nb'][cur]:.4f}")
    lines.append("\nПеред обменом проверьте курс в самом банке.")
    return "\n".join(lines)
