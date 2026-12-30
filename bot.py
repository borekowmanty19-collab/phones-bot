import os, re, sys, time, logging, requests, json
from store import Store
from currency import Rates, parse_query, calculator_text, SHOW
import threading
from core import scan, get_filters, preview, backlog, FILTER_KEYS
from currency import fmt
import smart, kurs, webapp, chat
from store import median
from haggle import haggle_score
from sources import get_source, fetch_detail_text, SITE, HEADERS

SECRET_RX = re.compile(r"(bot)?\d{6,}:[A-Za-z0-9_-]{30,}")

def hide_token(text):
    """Токен не должен попадать в bot.log и в чат: в тексте сетевых ошибок есть адрес с токеном."""
    return SECRET_RX.sub("***", str(text))

class SafeFormatter(logging.Formatter):
    def format(self, record):
        return hide_token(super().format(record))          # вместе с текстом исключения

logging.basicConfig(level=logging.INFO)
for h in logging.getLogger().handlers:
    h.setFormatter(SafeFormatter("%(asctime)s %(message)s"))
log = logging.getLogger("bot")

def _log_crash(kind, value, tb):
    """Непредвиденное падение тоже пишем через журнал: там токен заменяется на ***."""
    log.critical("Сбой программы", exc_info=(kind, value, tb))

sys.excepthook = _log_crash
threading.excepthook = lambda a: _log_crash(a.exc_type, a.exc_value, a.exc_traceback)

def _read_token():
    t = os.environ.get("BOT_TOKEN", "").strip()
    if not t and os.path.exists("token.txt"):            # токен можно положить в файл token.txt рядом с bot.py
        t = open("token.txt", encoding="utf-8").read().strip()
    return t

TOKEN = _read_token()
TG_PROXY = os.getenv("TELEGRAM_PROXY", "").strip() or None   # например http://127.0.0.1:8080 — только для Telegram
API = f"https://api.telegram.org/bot{TOKEN}"
INTERVAL = int(os.getenv("SCAN_INTERVAL", "300"))
FULL_EVERY = float(os.getenv("FULL_EVERY_HOURS", "24")) * 3600
MAX_PAGES = int(os.getenv("MAX_PAGES", "1000"))
DB_PATH = os.getenv("DB_PATH", "bot.db")

HELP = """Я слежу за телефонами и присылаю выгодные объявления.

Можно писать обычными словами: «айфон 13 до 5000 манат», «samsung s21 128 бу».
/app  — приложение: объявления, подборки, избранное, бухгалтерия
/kurs — лучшие курсы доллара и евро в Минске
Под объявлением: 👍 👎 (бот учится), ⭐ следить за ценой, ✍️ текст продавцу.

Фильтры:
/set brand Apple
/set model iPhone 13
/set storage 128
/set condition new  (или used)
/set price_max 6000 · /set price_min 1000
/set currency TMT  (в какой валюте price_max/min)
/set discount 15  (на сколько % ниже рынка)
Можно отправить сразу несколько строк /set одним сообщением.
/filters · /reset brand · /reset all
/old 20  — прислать старые объявления из базы под фильтры (по умолчанию 10; после /set приходят сами)
/match  — что уже есть в базе под ваши фильтры (для проверки)
/pause · /resume · /status
/rebuild  — заново собрать базу цен (после смены режима чтения)

Валюты:
Просто напишите «500 usd», «11200 tmt», «$300», «100 евро» — получите пересчёт.
/rate  — показать курсы
/rate TMT 19.5  — задать свой курс (сколько TMT за $1)
/rate TMT auto  — вернуть авто-курс
/currencies USD,TMT,EUR,RUB  — что показывать"""

def tg(method, **params):
    proxies = {"http": TG_PROXY, "https": TG_PROXY} if TG_PROXY else None
    r = requests.post(f"{API}/{method}", json=params, timeout=40, proxies=proxies)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram {method}: {data.get('description', r.status_code)}")
    return data

NUM_KEYS = ("storage", "price_max", "price_min", "discount")
CONDITIONS = {"new": "new", "новый": "new", "новая": "new", "нов": "new",
              "used": "used", "б/у": "used", "бу": "used"}

def check_filter(k, v):
    """Проверка значения фильтра -> (значение, None) или (None, текст ошибки)."""
    v = " ".join(v.split())
    if k in NUM_KEYS:
        try:
            n = float(v.replace(" ", "").replace(",", "."))
        except ValueError:
            return None, f"{k}: нужно число, например /set {k} 6000"
        if n <= 0:
            return None, f"{k}: число должно быть больше нуля"
        if k == "discount" and not 1 <= n <= 90:
            return None, "discount: процент от 1 до 90 (на сколько % ниже рынка), например /set discount 15"
        if k == "storage" and n not in (16, 32, 64, 128, 256, 512, 1024):
            return None, "storage: объём памяти в ГБ: 32, 64, 128, 256, 512 или 1024"
        return (str(int(n)) if n == int(n) else str(n)), None
    if k == "condition":
        c = CONDITIONS.get(v.lower())
        return (c, None) if c else (None, "condition: new или used")
    if k == "currency":
        return (v.upper(), None) if v.isalpha() and len(v) == 3 else (None, "currency: код валюты, например TMT или USD")
    if len(v) > 40:
        return None, f"{k}: слишком длинное значение"
    return v, None

def tg_upload(method, params, files):
    """Запрос к Telegram с загрузкой файла (multipart)."""
    proxies = {"http": TG_PROXY, "https": TG_PROXY} if TG_PROXY else None
    r = requests.post(f"{API}/{method}", data=params, files=files, timeout=60, proxies=proxies)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram {method}: {data.get('description', r.status_code)}")
    return data

def buttons(text):
    m = re.search(r"/others/(\d+)", text)
    if not m:
        return {}
    i = m.group(1)
    b = lambda t, a: {"text": t, "callback_data": f"{a}:{i}"}
    return {"reply_markup": {"inline_keyboard": [[b("👍", "like"), b("👎", "dis"), b("⭐ Следить", "fav"), b("✍️ Написать", "msg")]]}}

def on_button(store, rates, cq):
    """Нажатие кнопки под объявлением -> короткий ответ (всплывающий) ."""
    action, _, ad_id = cq.get("data", "").partition(":")
    row = store.db.execute("SELECT title,price,currency,brand,model,storage,condition,text,first_seen,prev_price,fav FROM ads WHERE id=?",
                           (ad_id,)).fetchone()
    if not row:
        return "Объявления нет в базе"
    ad = dict(zip(("title", "price", "currency", "brand", "model", "storage", "condition", "text", "first_seen", "prev_price", "fav"), row))
    ad["id"] = ad_id
    if action in ("like", "dis"):
        store.db.execute("UPDATE ads SET vote=? WHERE id=?", (1 if action == "like" else -1, ad_id)); store.db.commit()
        return "👍 Запомнил: такое нравится" if action == "like" else "👎 Запомнил. После трёх 👎 эту модель слать не буду"
    if action == "fav":
        on = 0 if ad["fav"] else 1
        store.db.execute("UPDATE ads SET fav=? WHERE id=?", (on, ad_id)); store.db.commit()
        return "⭐ Слежу: напишу, если подешевеет" if on else "Больше не слежу"
    if action == "msg":
        price, offer = ad["price"], 0
        if price > 0:
            p_usd = rates.to_usd(price, ad["currency"])
            comps = store.comps(ad, rates)
            med = median(comps) if len(comps) >= 5 else None
            pct = haggle_score(ad["text"], p_usd, med, ad["first_seen"], ad["prev_price"], price)[2]
            offer = price * (1 - pct)
            offer = round(offer, -1) if offer >= 200 else round(offer)
        tg("sendMessage", chat_id=cq["message"]["chat"]["id"], text=smart.seller_message(ad["title"], price, offer, ad["currency"]))
        return "Текст готов"
    return ""

def send_ad(chat_id, text, photo=None):
    """Отправляет объявление. С фото: сначала по ссылке, затем загрузкой файла; если не вышло — просто текстом.
    Объявление не теряется ни при каких проблемах с картинкой."""
    if photo:
        caption, extra = (text, None) if len(text) <= 1024 else (None, text)   # подпись к фото — не длиннее 1024
        try:
            tg("sendPhoto", chat_id=chat_id, photo=photo, **({"caption": caption} if caption else {}), **({} if extra else buttons(text)))
            if extra:
                tg("sendMessage", chat_id=chat_id, text=extra, disable_web_page_preview=True, **buttons(text))
            return
        except Exception as e:
            log.warning("Фото по ссылке не отправилось (%s), пробую загрузить файл", e)
        try:
            img = SITE.get(photo, headers=HEADERS, timeout=20)
            img.raise_for_status()
            name = photo.split("?")[0].rsplit("/", 1)[-1] or "photo.jpg"
            tg_upload("sendPhoto", {"chat_id": chat_id, **({"caption": caption} if caption else {}), **({"reply_markup": json.dumps(buttons(text)["reply_markup"])} if not extra and buttons(text) else {})},
                      {"photo": (name, img.content)})
            if extra:
                tg("sendMessage", chat_id=chat_id, text=extra, disable_web_page_preview=True, **buttons(text))
            return
        except Exception as e:
            log.warning("Фото не удалось отправить (%s), отправляю текстом", e)
    tg("sendMessage", chat_id=chat_id, text=text, disable_web_page_preview=True, **buttons(text))

def send_backlog(store, rates, chat_id, limit=10, say=None):
    """Старые объявления из базы под текущие фильтры (ещё не присланные)."""
    f = get_filters(store)
    found, items = backlog(store, rates, f, limit)
    say = say or (lambda t: tg("sendMessage", chat_id=chat_id, text=t, disable_web_page_preview=True))
    if not found:
        return say("📭 Старых объявлений под фильтры нет (или все уже присланы). Проверьте /filters.")
    flt = ", ".join(f"{k}={v}" for k, v in f.items()) or "не заданы"
    say("━━━━━━━━━━━━━━\n📚 СТАРЫЕ ОБЪЯВЛЕНИЯ ПОД ФИЛЬТРЫ\n"
        f"Фильтры: {flt}\nПодходит {found}, присылаю {len(items)} (сначала самые выгодные)."
        + (" Ещё: /old 30" if found > len(items) else "") + "\n━━━━━━━━━━━━━━")
    for text, photo, ad_id in items:
        send_ad(chat_id, text, photo)
        store.mark_sent(ad_id)
        time.sleep(0.7)                                # лимит Telegram ~1 сообщение в секунду
    say("━━━━━━━━━━━━━━\n✅ Конец старых объявлений. Дальше — только новые.\n━━━━━━━━━━━━━━")

def handle(store, rates, chat_id, text, auto=True):
    def say(t): tg("sendMessage", chat_id=chat_id, text=t, disable_web_page_preview=True)
    text = text.strip()
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if len(lines) > 1 and len(lines) <= 20 and all(x.startswith("/") for x in lines):
        for line in lines:                        # несколько команд в одном сообщении
            handle(store, rates, chat_id, line, auto=False)
        if any(x.lower().split()[0] in ("/set", "/reset") for x in lines):
            send_backlog(store, rates, chat_id)   # старые объявления под новые фильтры — один раз в конце
        return
    what = chat.intent(text)
    if what == "app":
        text = "/app"
    elif what == "filters":
        text = "/filters"
    elif what == "status":
        text = "/status"
    elif what:
        return chat.answer(what, text, store, rates, say)
    q = parse_query(text)
    if q:
        return say(calculator_text(rates, *q))
    phrase = smart.parse_phrase(text)
    if phrase:
        for k in ("brand", "model", "storage", "condition", "price_max", "price_min", "currency"):
            store.delete(f"f_{k}")
        for k, v in phrase.items():
            store.set(f"f_{k}", v)
        say("✅ Понял, фильтры: " + ", ".join(f"{k}={v}" for k, v in phrase.items()) + "\nСбросить: /reset all")
        return send_backlog(store, rates, chat_id)
    cmd, _, arg = text.partition(" ")
    cmd, arg = cmd.lower().split("@")[0], arg.strip()
    if cmd == "/start":
        tg("sendMessage", chat_id=chat_id, text=chat.HELLO,
           reply_markup={"keyboard": chat.KEYBOARD, "resize_keyboard": True, "is_persistent": True})
    elif cmd == "/help":
        say(HELP)
    elif cmd == "/set":
        k, _, v = arg.partition(" ")
        k, v = k.lower(), v.strip()
        if k not in FILTER_KEYS or not v:
            return say("Пример: /set brand Apple\nДоступно: " + ", ".join(FILTER_KEYS))
        v, err = check_filter(k, v)
        if err:
            return say("❌ " + err)
        store.set(f"f_{k}", v); say(f"✅ {k} = {v}")
        if auto:
            send_backlog(store, rates, chat_id)
    elif cmd == "/filters":
        f = get_filters(store)
        say("Фильтры:\n" + ("\n".join(f"{k}: {v}" for k, v in f.items()) or "не заданы (все телефоны)") +
            ("\n⏸ на паузе" if store.get("paused") == "1" else ""))
    elif cmd == "/match":
        f = get_filters(store)
        found, rated, top = preview(store, rates, f)
        if not found:
            return say("В базе нет объявлений под ваши фильтры. Проверьте /filters "
                       "или ослабьте их (например, /reset model).")
        lines = [f"🔎 Под фильтры подходит {found} объявл. из базы. "
                 f"Оценка рынка есть у {min(rated, found)} (нужно минимум 5 похожих)."]
        if top:
            lines.append("Самые выгодные из уже имеющихся:")
            for i, (disc, ad, med, n) in enumerate(top, 1):
                med_local = rates.convert(med, "USD", [ad["currency"]]).get(ad["currency"], med)
                lines.append(f"{i}. {ad['title'][:60]} — {fmt(ad['price'], ad['currency'])} "
                             f"({disc:+.0%} к рынку {fmt(med_local, ad['currency'])}, {n} похожих)\n   {ad['url']}")
        else:
            lines.append("Пока ни у одного нет оценки рынка: мало похожих объявлений.")
        lines.append(f"Уведомления идут при скидке от {f.get('discount', 15)}% и только по НОВЫМ объявлениям.")
        say("\n".join(lines))
    elif cmd == "/kurs":
        say(kurs.text())
    elif cmd == "/app":
        if webapp.URL:
            tg("sendMessage", chat_id=chat_id, text="Приложение:", reply_markup=webapp.open_button())
        else:
            say("Приложение ещё подключается. Подождите 2 минуты и напишите /app снова. Причины сбоев — в bot.log.")
    elif cmd == "/old":
        n = int(arg) if arg.isdigit() else 10
        send_backlog(store, rates, chat_id, max(1, min(n, 50)))
    elif cmd == "/reset":
        if arg != "all" and arg.lower() not in FILTER_KEYS:
            return say("Пример: /reset brand или /reset all\nДоступно: " + ", ".join(FILTER_KEYS))
        keys = FILTER_KEYS if arg == "all" else [arg.lower()]
        for k in keys:
            store.delete(f"f_{k}")
        say("Сброшено: " + arg)
        if auto:
            send_backlog(store, rates, chat_id)
    elif cmd == "/status":
        n = store.db.execute("SELECT COUNT(*) FROM ads").fetchone()[0]
        if store.get("baseline_done") == "1":
            ls = store.get("last_scan"); lf = store.get("last_full")
            ago = lambda x: f"{int((time.time() - float(x)) / 60)} мин назад" if x else "ещё не было"
            say(f"В базе {n} объявлений.\nПоследняя проверка: {ago(ls)}\nПолный обход: {ago(lf)}")
        else:
            say(f"Идёт первый сбор базы: прочитано до страницы {int(store.get('crawl_page', 1)) - 1}, в базе {n} объявлений.")
    elif cmd == "/rebuild":
        store.set("baseline_done", 0); store.delete("crawl_page")
        say("Ок, база будет собрана заново в ближайшую проверку (до 5 минут). Прогресс: /status")
    elif cmd == "/pause":
        store.set("paused", 1); say("⏸ Уведомления отключены")
    elif cmd == "/resume":
        store.set("paused", 0); say("▶️ Уведомления включены")
    elif cmd == "/currencies":
        cur = [c.strip().upper() for c in arg.split(",") if c.strip()]
        if cur:
            store.set("currencies", ",".join(cur)); say("✅ " + ", ".join(cur))
    elif cmd == "/rate":
        parts = arg.split()
        if len(parts) == 2:
            cur, val = parts[0].upper(), parts[1]
            if val.lower() == "auto":
                store.delete(f"rate_{cur}"); return say(f"✅ {cur}: авто-курс")
            try:
                store.set(f"rate_{cur}", float(val.replace(",", "."))); return say(f"✅ {cur}: {val} за $1")
            except ValueError:
                return say("Пример: /rate TMT 19.5")
        rates.refresh()
        say("Курсы (за $1):\n" + "\n".join(
            f"{c}: {rates.per_usd(c):g}" + (" (ручной)" if store.get(f"rate_{c}") else "")
            for c in store.get("currencies", ",".join(SHOW)).split(",") if rates.per_usd(c)))
    else:
        say("Пока не понял. Спросите «что ты умеешь» или напишите модель, например: айфон 13 до 5000.")

def setup_profile(tg):
    """Описание бота и список команд в Telegram. Сбой здесь не мешает работе."""
    cmds = [("start", "Приветствие и кнопки"), ("app", "Открыть приложение"), ("kurs", "Курс в Минске"),
            ("old", "Старые объявления под фильтры"), ("filters", "Мои фильтры"), ("status", "Как идёт работа"), ("help", "Все команды")]
    for method, params in (
            ("setMyCommands", {"commands": [{"command": c, "description": d} for c, d in cmds]}),
            ("setMyDescription", {"description": "Слежу за телефонами на TMCARS, присылаю выгодные объявления и веду ваш учёт. Пишите обычными словами."}),
            ("setMyShortDescription", {"short_description": "Выгодные телефоны с TMCARS и учёт сделок"})):
        try:
            tg(method, **params)
        except Exception as e:
            log.warning("Оформление бота (%s): %s", method, e)

def scanner(owner_getter, listings):
    """Фоновый поток: сканирование не блокирует ответы бота."""
    store = Store(DB_PATH); rates = Rates(store); told = False
    send = lambda t, photo=None: send_ad(owner_getter(), t, photo)
    while True:
        try:
            if owner_getter():
                if store.get("baseline_done") != "1" and not told:
                    send("Начинаю собирать базу цен: читаю все страницы списка. Это может занять от 20 минут до часа, "
                         "уведомлений пока не будет. Прогресс: /status")
                    told = True
                mode = "quick"
                if store.get("baseline_done") == "1" and time.time() - float(store.get("last_full", 0)) >= FULL_EVERY:
                    mode = "full"
                scan(store, rates, listings, send, mode=mode, max_pages=MAX_PAGES, fetch_detail=fetch_detail_text)
                if mode == "full" and store.get("baseline_done") == "1":
                    store.set("last_full", int(time.time()))
        except Exception as e:
            log.exception("scan: %s", e)
        time.sleep(INTERVAL)

def main():
    if not TOKEN:
        raise SystemExit("Нет токена: задайте BOT_TOKEN или положите токен в файл token.txt рядом с bot.py")
    try:
        me = tg("getMe")["result"]
    except Exception as e:
        raise SystemExit(f"Не удалось проверить токен: {hide_token(e)}\nЕсли это ошибка Telegram, вставьте настоящий токен из @BotFather (не слова «ваш_токен», без пробелов).")
    log.info("Telegram: бот @%s", me.get("username"))
    store = Store(DB_PATH)
    rates = Rates(store)
    for k in FILTER_KEYS:                    # чистим фильтры, испорченные вставкой нескольких строк в одно поле
        v = store.get(f"f_{k}")
        if v and ("\n" in v or "/set" in v):
            store.delete(f"f_{k}")
            log.warning("Фильтр %s был испорчен (несколько строк в одном значении) и сброшен: задайте его заново", k)
    owner = os.getenv("OWNER_ID", "").strip() or store.get("owner")    # иначе владельцем станет первый написавший
    if owner:
        store.set("owner", owner)
    listings = get_source()
    offset = None
    store_owner = [owner]
    threading.Thread(target=scanner, args=(lambda: store_owner[0], listings), daemon=True).start()
    webapp.start(TOKEN, DB_PATH, lambda: store_owner[0], tg)
    setup_profile(tg)
    log.info("Бот запущен")
    while True:
        try:
            upd = tg("getUpdates", timeout=20, offset=offset).get("result", [])
        except Exception as e:
            log.warning("Telegram: %s", e); time.sleep(5); continue
        for u in upd:
            offset = u["update_id"] + 1
            cq = u.get("callback_query")
            if cq:
                if str(cq["from"]["id"]) == owner:
                    try:
                        tg("answerCallbackQuery", callback_query_id=cq["id"], text=on_button(store, rates, cq))
                    except Exception:
                        log.exception("button")
                continue
            m = u.get("message")
            if not m or "text" not in m:
                continue
            if m["chat"].get("type", "private") != "private":
                continue                     # в группах бот не работает и владельцем их не делает
            cid = m["chat"]["id"]
            if not owner:
                owner = str(cid); store.set("owner", owner); store_owner[0] = owner
            if str(cid) != owner:
                continue                     # бот личный
            try:
                handle(store, rates, cid, m["text"])
            except Exception as e:
                log.exception("handle")
                try:
                    tg("sendMessage", chat_id=cid, text=f"Ошибка: {hide_token(e)}")
                except Exception as e2:                  # нет связи: бот не должен из-за этого падать
                    log.warning("Не удалось сообщить об ошибке: %s", e2)

if __name__ == "__main__":
    main()
