"""Мини-приложение Telegram: локальный веб-сервер + бесплатный туннель cloudflared. Пускает только владельца."""
import os, json, time, hmac, hashlib, logging, shutil, socket, subprocess, threading, re
from urllib.parse import parse_qsl
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

import requests
import books, kurs, smart
from store import Store, median
from currency import Rates
from core import matches

log = logging.getLogger("bot")
PORT = int(os.getenv("APP_PORT", "8765"))
HERE = os.path.dirname(os.path.abspath(__file__))
URL = None

def check_init(init_data, token, owner, now=None):
    """Проверка подписи Telegram initData: запрос пришёл из Telegram и именно от владельца."""
    try:
        d = dict(parse_qsl(init_data, strict_parsing=True))
        got = d.pop("hash")
        check = "\n".join(f"{k}={d[k]}" for k in sorted(d))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), got):
            return False
        if (now or time.time()) - int(d["auth_date"]) > 86400:
            return False
        return bool(owner) and str(json.loads(d["user"])["id"]) == str(owner)
    except Exception:
        return False

COLS = ("id", "title", "price", "currency", "brand", "model", "storage", "condition", "url", "text",
        "photo", "vip", "city", "first_seen", "last_seen", "fav", "vote")

def list_ads(store, rates, tab="all", coll=None, q="", offset=0, limit=40, chip="", sort="new", only=None):
    filters = {}
    if tab == "coll":
        r = store.db.execute("SELECT filters FROM colls WHERE id=?", (int(coll),)).fetchone()
        if not r:
            return {"items": [], "total": 0}
        filters = json.loads(r[0])
    where = " WHERE fav=1" if tab == "fav" else ""
    rows = [dict(zip(COLS, r)) for r in store.db.execute(f"SELECT {','.join(COLS)} FROM ads{where} ORDER BY first_seen DESC")]
    groups = {}
    for a in rows if tab != "fav" else [dict(zip(COLS, r)) for r in store.db.execute(f"SELECT {','.join(COLS)} FROM ads")]:
        u = rates.to_usd(a["price"], a["currency"]) if a["price"] > 0 else None
        if u and a["model"] and not smart.is_accessory(a["title"]):
            groups.setdefault((a["brand"], a["model"], a["storage"]), []).append(u)
    words = q.lower().split()
    found = [a for a in rows if (not filters or matches(a, filters, rates)) and all(w in a["title"].lower() for w in words)]
    newest = store.db.execute("SELECT MAX(last_seen) FROM ads").fetchone()[0] or 0
    def item(a):
        g = groups.get((a["brand"], a["model"], a["storage"]), [])
        u = rates.to_usd(a["price"], a["currency"]) if a["price"] > 0 else None
        acc = smart.is_accessory(a["title"])
        return {"id": a["id"], "title": a["title"], "price": a["price"], "currency": a["currency"], "url": a["url"],
                "usd": round(u) if u else None, "photo": a["photo"] or None, "vip": bool(a["vip"]), "city": a["city"],
                "fav": bool(a["fav"]), "vote": a["vote"] or 0,
                "market": round((u / median(g) - 1) * 100) if u and len(g) >= 6 and not acc else None,
                "median": round(median(g)) if len(g) >= 6 and not acc else None, "n": len(g),
                "defects": smart.ad_defects(a)[1], "acc": acc, "old": newest - (a["last_seen"] or 0) > 2 * 86400}
    if only is not None:
        return next((dict(item(a), text=(a["text"] or "")[:600]) for a in rows if a["id"] == only), None)
    if chip in ("apple", "samsung", "xiaomi"):
        found = [a for a in found if a["brand"] == chip]
    elif chip == "cheap":
        found = [a for a in found if 0 < (rates.convert(a["price"], a["currency"], ["TMT"]).get("TMT") or 0) <= 5000]
    if sort == "price":
        found.sort(key=lambda a: rates.to_usd(a["price"], a["currency"]) if a["price"] > 0 else 1e12)
    if chip == "deal":                                # реально выгодные: заметно ниже рынка, не подозрительно дёшево, без дефектов
        items = [i for i in map(item, found) if i["market"] is not None and -60 <= i["market"] <= -10 and not i["defects"] and not i["old"]]
        return {"items": items[offset:offset + limit], "total": len(items)}
    return {"items": [item(a) for a in found[offset:offset + limit]], "total": len(found)}

def api(store, rates, action, d):
    if action == "ads":
        return list_ads(store, rates, d.get("tab", "all"), d.get("coll"), str(d.get("q", "")), int(d.get("offset", 0)),
                        chip=str(d.get("chip", "")), sort=str(d.get("sort", "new")))
    if action == "ad":
        a = list_ads(store, rates, only=str(d["id"]))
        if not a:
            raise ValueError("объявление не найдено")
        if a["price"] > 0:
            a["conv"] = {c: round(v) for c, v in rates.convert(a["price"], a["currency"], ["TMT", "USD", "BYN", "EUR"]).items()}
        offer = round(a["price"] * .93, -1) if a["price"] >= 200 else round(a["price"] * .93)
        a["message"] = smart.seller_message(a["title"], a["price"], offer, a["currency"])
        if a["median"]:
            a["median_local"] = round(rates.convert(a["median"], "USD", [a["currency"]]).get(a["currency"], 0))
        return a
    if action in ("fav", "vote"):
        v = int(d["value"])
        store.db.execute(f"UPDATE ads SET {action}=? WHERE id=?", (v, str(d["id"]))); store.db.commit()
        return {}
    if action == "colls":
        return {"colls": [{"id": i, "name": n} for i, n in store.db.execute("SELECT id,name FROM colls ORDER BY id")]}
    if action == "coll_add":
        text = " ".join(str(d.get("text", "")).split())[:80]
        f = smart.parse_phrase(text)
        if not f:
            raise ValueError("не понял модель. Пример: айфон 13 128 до 8000")
        store.db.execute("INSERT INTO colls(name,filters) VALUES(?,?)", (text, json.dumps(f))); store.db.commit()
        return {}
    if action == "coll_del":
        store.db.execute("DELETE FROM colls WHERE id=?", (int(d["id"]),)); store.db.commit()
        return {}
    if action == "report":
        return books.report(store, rates, d.get("cur") if d.get("cur") in books.CURS else "TMT")
    if action == "book":
        books.add(store, rates, d.get("kind"), d)
        return {}
    if action == "kurs":
        return {"text": kurs.text()}
    raise ValueError("неизвестное действие")

def serve(token, db_path, owner):
    class H(BaseHTTPRequestHandler):
        timeout = 20                      # не держим зависшие соединения

        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.split("?")[0] != "/":
                return self._send(404, b"", "text/plain")
            self._send(200, open(os.path.join(HERE, "web", "index.html"), "rb").read(), "text/html; charset=utf-8")

        def do_POST(self):
            code, out = 200, {}
            try:
                n = int(self.headers.get("Content-Length", 0))
                if self.path != "/api" or not 0 < n < 20000:
                    return self._send(404, b"", "text/plain")
                req = json.loads(self.rfile.read(n))
                if not check_init(req.get("init", ""), token, owner()):
                    code, out = 403, {"error": "Откройте приложение из своего чата с ботом"}
                else:
                    store = Store(db_path)
                    try:
                        rates = Rates(store); rates.refresh()
                        out = api(store, rates, req.get("action"), req.get("data") or {})
                    finally:
                        store.db.close()
            except (ValueError, KeyError) as e:
                code, out = 400, {"error": str(e)}
            except Exception as e:
                log.exception("app"); code, out = 500, {"error": "ошибка, смотрите bot.log"}
            self._send(code, json.dumps(out, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv

def open_button():
    return {"inline_keyboard": [[{"text": "📱 Открыть", "web_app": {"url": URL}}]]}

def find_cloudflared():
    local = os.path.join(HERE, "cloudflared")
    return local if os.access(local, os.X_OK) else shutil.which("cloudflared")

URL_RX = re.compile(r"https://(?!api\.)[a-z0-9.-]+\.trycloudflare\.com")
NET_EVERY = 5                                   # как часто смотрим, не сменилась ли сеть
CHECK_EVERY = 60                                # как часто проверяем, что адрес ещё открывается
MAX_FAILS = 3
DEAD_RX = re.compile(r"Unauthorized: Tunnel not found", re.I)
WAIT_URL = 40                                   # секунд ждём адрес, потом пробуем следующий туннель

def providers():
    """Только Cloudflare: данные приложения не идут через запасные туннели."""
    exe = find_cloudflared()
    if not exe:
        return []
    return [("cloudflare", [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{PORT}"])]

def alive(url):
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "phones-bot-check", "X-Pinggy-No-Screen": "1"})
        return r.status_code == 200 and "Мои телефоны" in r.content.decode("utf-8", "replace")
    except requests.RequestException:
        return False

def local_ip():
    """Адрес, с которого Mac сейчас выходит в интернет (пакеты не отправляются). Меняется при вкл/выкл VPN и смене Wi-Fi."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("1.1.1.1", 53))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()

def watch(p, url, name):
    """Закрывает туннель (тогда откроется новый), если сменилась сеть (VPN, Wi-Fi), Mac спал
    или адрес перестал открываться. Если с этого Mac адрес не открывался ни разу, по проверке адреса не закрываем."""
    worked, fails = False, 0
    ip, seen, checked = local_ip(), time.time(), time.time()
    while p.poll() is None:
        time.sleep(NET_EVERY)
        if p.poll() is not None:
            return
        now, cur = time.time(), local_ip()
        slept, seen = now - seen > NET_EVERY + 60, now
        if slept or cur != ip:
            log.warning("Туннель %s: %s, переподключаю", name, "Mac спал" if slept else "сменилась сеть (VPN или Wi-Fi)")
            p.kill()
            return
        if now - checked < CHECK_EVERY:
            continue
        checked = now
        if alive(url):
            worked, fails = True, 0
        elif worked:
            fails += 1
            if fails >= MAX_FAILS:
                log.warning("Туннель %s: адрес перестал открываться, перезапускаю", name)
                p.kill()
                return

def _run_tunnel(name, cmd, owner, tg):
    """Один запуск туннеля; возвращается, когда он закрылся. True — адрес был получен."""
    global URL
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    got, tail = False, []
    timer = threading.Timer(WAIT_URL, p.kill); timer.start()
    try:
        for line in p.stdout:                  # читаем до конца, чтобы туннель не завис
            tail = (tail + [line.strip()[:200]])[-4:] if line.strip() else tail
            if got and DEAD_RX.search(line):
                log.warning("Туннель %s: сервис забыл адрес, перезапускаю", name)
                p.kill()
                break
            m = URL_RX.search(line)
            if m and m.group(0) != URL:
                got, URL = True, m.group(0)
                timer.cancel()
                log.info("Приложение доступно (%s): %s", name, URL)
                threading.Thread(target=watch, args=(p, URL, name), daemon=True).start()
                if owner():
                    try:
                        tg("setChatMenuButton", chat_id=int(owner()),
                           menu_button={"type": "web_app", "text": "Приложение", "web_app": {"url": URL}})
                    except Exception as e:
                        log.warning("Кнопка приложения: %s", e)
        p.wait()
    finally:
        timer.cancel()
        if p.poll() is None:
            p.kill()
        URL = None
        if got and owner():                    # не оставляем на кнопке мёртвый адрес
            try:
                tg("setChatMenuButton", chat_id=int(owner()), menu_button={"type": "default"})
            except Exception as e:
                log.warning("Кнопка приложения: %s", e)
    if not got:
        log.warning("Туннель %s не дал адрес: %s", name, " | ".join(tail) or "нет ответа")
    return got

def _tunnel(owner, tg):
    while True:
        for name, cmd in providers():
            try:
                if _run_tunnel(name, cmd, owner, tg):
                    log.info("Туннель %s закрылся, открываю новый", name)
                    break
            except Exception as e:
                log.warning("Туннель %s: %s", name, e)
        time.sleep(15)

def start(token, db_path, owner, tg):
    if not providers():
        log.info("Мини-приложение выключено: не найден cloudflared")
        return
    try:
        serve(token, db_path, owner)
    except OSError as e:
        log.warning("Приложение не запущено: %s", e); return
    threading.Thread(target=_tunnel, args=(owner, tg), daemon=True).start()
