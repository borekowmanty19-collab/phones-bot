"""Разговор обычными словами (без платного ИИ): бот отвечает по вашим данным."""
import re, json, time
import books, kurs, smart
from currency import fmt
from core import matches, get_filters

KEYBOARD = [["🆕 Что нового", "💰 Мой заработок"], ["💱 Курс", "📱 Приложение"], ["🔎 Мои фильтры", "❓ Что ты умеешь"]]

HELLO = ("Привет! Я слежу за телефонами на TMCARS и веду ваш учёт.\n\n"
         "Пишите мне как человеку:\n• что нового?\n• самый дешёвый айфон 13\n• сколько я заработал?\n"
         "• кто мне должен?\n• какой курс?\n• айфон 13 до 5000 манат (поставлю фильтр)")

INTENTS = [
    ("hello", r"^(привет\w*|салам\w*|salam\w*|здравствуй\w*|добр\w+ (утро|день|вечер))\b[\s!.)]*$"),
    ("thanks", r"^(спасибо|благодарю|sag ?bol\w*|саг ?бол\w*)\b"),
    ("howare", r"как (дела|ты|жизнь)"),
    ("help", r"что ты (умеешь|можешь)|что умеешь|помощь|помоги$"),
    ("app", r"^\W*приложени\w*\W*$"),
    ("filters", r"(мои|какие) фильтр\w*"),
    ("cheap", r"сам(ый|ые|ую|ое) деш[её]в\w+|подешевле|дешевле всего"),
    ("new", r"что (там )?нов\w+|нов(ое|ые) объявлени\w*|есть что(-| )?(то|нибудь)"),
    ("profit", r"заработ\w*|прибыл\w*|доход\w*|статистик\w*|отч[её]т\w*|выручк\w*"),
    ("debts", r"долг\w*|должен|должны"),
    ("unsold", r"не ?продан\w*|на руках|остат(ок|ки)|сколько вложен\w*"),
    ("kurs", r"\bкурс\w*"),
    ("status", r"ты (тут|здесь|работаешь|живой)|статус"),
]

def intent(text):
    t = " ".join(text.lower().replace("ё", "е").split())
    if not t or t.startswith("/") or len(t) > 80 or "\n" in text:
        return None
    for name, rx in INTENTS:
        if re.search(rx.replace("ё", "е"), t):
            return name
    return None

def _new(store, rates, say):
    day = time.time() - 86400
    f = get_filters(store)
    cols = ("title", "price", "currency", "brand", "model", "storage", "condition", "url")
    rows = [dict(zip(cols, r)) for r in store.db.execute(
        f"SELECT {','.join(cols)} FROM ads WHERE first_seen>? ORDER BY first_seen DESC", (day,))]
    mine = [a for a in rows if matches(a, f, rates) and not smart.is_accessory(a["title"])]
    if not mine:
        return say(f"За сутки новых объявлений: {len(rows)}. Под ваши фильтры пока ничего.")
    lines = [f"За сутки новых: {len(rows)}, под ваши фильтры: {len(mine)}. Свежие:"]
    for a in mine[:5]:
        price = fmt(a["price"], a["currency"]) if a["price"] > 0 else "цена не указана"
        lines.append(f"• {a['title'][:50]} — {price}\n  {a['url']}")
    say("\n".join(lines))

def _cheap(store, rates, say, text):
    q = re.sub(r"сам\w* деш[её]в\w+|подешевле|дешевле всего|найди|покажи|какой|где|есть|\?", " ", text.lower())
    f = smart.parse_phrase(" ".join(q.split())) or get_filters(store)
    f = {k: v for k, v in f.items() if k not in ("price_min", "discount")}
    cols = ("title", "price", "currency", "brand", "model", "storage", "condition", "url", "text")
    newest = store.db.execute("SELECT MAX(last_seen) FROM ads").fetchone()[0] or 0
    rows = [dict(zip(cols, r)) for r in store.db.execute(
        f"SELECT {','.join(cols)} FROM ads WHERE price>0 AND last_seen>?", (newest - 2 * 86400,))]
    found = [a for a in rows if matches(a, f, rates) and not smart.is_accessory(a["title"]) and rates.to_usd(a["price"], a["currency"])]
    if not found:
        return say("Не нашёл. Напишите модель точнее, например: самый дешёвый айфон 13")
    found.sort(key=lambda a: rates.to_usd(a["price"], a["currency"]))
    lines = ["Самые дешёвые из того, что есть:"]
    for a in found[:5]:
        d = smart.ad_defects(a)[1]
        lines.append(f"• {a['title'][:50]} — {fmt(a['price'], a['currency'])}" + (f" ⚠️ {', '.join(d)}" if d else "") + f"\n  {a['url']}")
    lines.append("Слишком низкая цена часто значит копию или обман: проверяйте при встрече.")
    say("\n".join(lines))

def answer(name, text, store, rates, say):
    if name == "hello":
        return say("Привет! Чем помочь? Можно спросить «что нового?» или «сколько я заработал?»")
    if name == "thanks":
        return say("Пожалуйста! Обращайтесь.")
    if name == "howare":
        n = store.db.execute("SELECT COUNT(*) FROM ads").fetchone()[0]
        return say(f"Работаю, в базе {n} объявлений. Спросите «что нового?»")
    if name == "help":
        return say(HELLO)
    if name == "new":
        return _new(store, rates, say)
    if name == "cheap":
        return _cheap(store, rates, say, text)
    if name == "kurs":
        return say(kurs.text())
    r = books.report(store, rates, "TMT")
    n = lambda v: fmt(v, "TMT")
    if name == "profit":
        if not r["deals"] and not r["expenses"]:
            return say("В учёте пока пусто. Добавьте покупки в приложении, раздел «Учёт».")
        m = r["month"]
        return say(f"За этот месяц: прибыль {n(m['profit'])}, продано {m['count']}, расходы {n(m['expenses'])}.\n"
                   f"За всё время: {n(r['total_profit'])}.\nВ непроданных ({r['unsold']}): {n(r['invested'])}.")
    if name == "unsold":
        items = [d for d in r["deals"] if d["sell"] is None]
        return say(f"Непроданных: {len(items)}, вложено {n(r['invested'])}" + "".join(f"\n• {d['title']} — {n(d['cost'])}" for d in items[:10]))
    if name == "debts":
        if not r["debts"]:
            return say("Открытых долгов нет.")
        return say(f"Мне должны: {n(r['owe_me'])}, я должен: {n(r['i_owe'])}" + "".join(
            f"\n• {'я должен' if d['dir'] == 'i_owe' else 'мне должен'} {d['who']}: {fmt(d['amount'], d['cur'])}" for d in r["debts"][:10]))
