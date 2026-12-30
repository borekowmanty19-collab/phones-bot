import time, logging
from currency import fmt, SYMBOL
from haggle import haggle_score, level
from store import median
from smart import ad_defects, taste, is_accessory

log = logging.getLogger("bot")
MIN_COMPS = 5
FILTER_KEYS = ["brand", "model", "storage", "condition", "price_max", "price_min", "currency", "discount"]

def get_filters(store):
    return {k: store.get(f"f_{k}") for k in FILTER_KEYS if store.get(f"f_{k}")}

VARIANTS = {"pro", "max", "plus", "ultra", "mini", "se", "fe", "lite", "flip", "fold", "note", "edge", "air",
            "neo", "turbo", "power", "prime", "active", "xl", "go", "play", "pocket", "x", "gt"}

def model_matches(want, have):
    """Строго: «iphone 13» — только iPhone 13, не 13 Pro/Mini/Pro Max; «s21» — не S21 Ultra."""
    w, h = want.lower().split(), (have or "").lower().split()
    if not w or not h:
        return False
    for i in range(len(h) - len(w) + 1):
        if h[i:i + len(w)] == w:
            extra = set(h[:i] + h[i + len(w):])
            return not (extra & VARIANTS - set(w))
    return False

def matches(ad, f, rates):
    if f.get("brand") and f["brand"].lower().strip() != (ad["brand"] or ""):
        return False
    if f.get("model") and not model_matches(f["model"], ad["model"]):
        return False
    if f.get("storage") and ad["storage"] != int(f["storage"]):
        return False
    if f.get("condition") and ad["condition"] != {"новый": "new", "б/у": "used"}.get(f["condition"].lower(), f["condition"].lower()):
        return False                                   # состояние не указано в объявлении — не подходит
    cur = f.get("currency")
    for key, op in (("price_max", float.__le__), ("price_min", float.__ge__)):
        if f.get(key):
            if ad["price"] <= 0:                       # цена не указана, а лимит задан — не подходит
                return False
            lim = float(f[key])
            val = ad["price"] if (not cur or cur.upper() == ad["currency"]) else \
                rates.convert(ad["price"], ad["currency"], [cur.upper()]).get(cur.upper())
            if val is None or not op(float(val), lim):
                return False
    return True

AD_COLS = ("id", "title", "price", "currency", "brand", "model", "storage", "condition", "url", "text")

def preview(store, rates, f, limit=5, max_eval=500):
    """Что уже лежит в базе под ваши фильтры (для проверки: бот шлёт только НОВЫЕ объявления).
    -> (сколько подходит, у скольких есть оценка рынка, [(скидка, объявление, медиана_usd, n_похожих)])"""
    rows = store.db.execute(f"SELECT {','.join(AD_COLS)} FROM ads").fetchall()
    found, rated = 0, []
    for row in rows:
        ad = dict(zip(AD_COLS, row))
        if not matches(ad, f, rates):
            continue
        found += 1
        if found > max_eval:                      # не считаем рынок для каждого из тысяч совпадений
            continue
        if is_accessory(ad["title"]):
            continue
        comps = store.comps(ad, rates)
        p_usd = rates.to_usd(ad["price"], ad["currency"])
        if len(comps) >= MIN_COMPS and p_usd:
            med = median(comps)
            rated.append((1 - p_usd / med, ad, med, len(comps)))
    rated.sort(key=lambda x: -x[0])
    return found, len(rated), rated[:limit]

def _notes(store, ad):
    out, found = [], ad_defects(ad)[1]
    if found:
        out.append("⚠️ Внимание: " + ", ".join(found))
    if taste(store, ad) > 0:
        out.append("👍 Вам такое нравится")
    return out

def build_message(ad, med_usd, n, rates, store, now=None):
    now = now or time.time()
    p_usd = rates.to_usd(ad["price"], ad["currency"])
    disc = 1 - p_usd / med_usd
    old = store.get_ad(ad["id"]) or {}
    score, why, pct = haggle_score(ad.get("text", ""), p_usd, med_usd, old.get("first_seen") or now,
                                   old.get("prev_price"), ad["price"], now)
    targets = [c for c in store.get("currencies", "USD,TMT,BYN,EUR,RUB").split(",") if c != ad["currency"]]
    conv = rates.convert(ad["price"], ad["currency"], targets)
    conv_line = " · ".join(fmt(v, c) for c, v in conv.items())
    med_local = rates.convert(med_usd, "USD", [ad["currency"]]).get(ad["currency"], med_usd)
    offer = ad["price"] * (1 - pct)
    offer = round(offer, -1) if offer >= 200 else round(offer)
    tags = " ".join(x for x in (f"{ad['storage']}GB" if ad["storage"] else "",
                                {"new": "новый", "used": "б/у"}.get(ad["condition"], "")) if x)
    lines = [f"🔥 {ad['title']}" + (f"  [{tags}]" if tags else "") + ("  ⭐ VIP" if ad.get("vip") else ""),
             f"💰 {fmt(ad['price'], ad['currency'])}" + (f"  ≈ {conv_line}" if conv_line else ""),
             f"📉 Ниже рынка на {disc:.0%}: медиана {fmt(med_local, ad['currency'])} по {n} похожим",
             f"🤝 Торг: {level(score)} ({score}/100). Начните с ~{fmt(offer, ad['currency'])} (−{pct:.0%})"]
    if why:
        lines.append("   · " + "; ".join(why))
    lines += _notes(store, ad)
    if not ad.get("photo") and not ad.get("photo_unknown"):
        lines.append("📷 Без фото")
    lines.append(f"🔗 {ad['url']}")
    return "\n".join(lines)

def backlog(store, rates, f, limit=10, max_eval=400):
    """Старые объявления из базы под фильтры, которые ещё не отправлялись.
    Сначала самые выгодные (ниже рынка), потом остальные. -> (всего подходит, [(текст, фото, id)])"""
    cols = AD_COLS + ("photo", "vip", "city", "first_seen")
    rows = store.db.execute(f"SELECT {','.join(cols)} FROM ads WHERE COALESCE(sent,0)=0").fetchall()
    thr = float(f.get("discount", 15)) / 100
    ranked, found = [], 0
    for row in rows:
        ad = dict(zip(cols, row))
        if not matches(ad, f, rates):
            continue
        found += 1
        disc = med = n = None
        if ad["price"] > 0 and found <= max_eval and not is_accessory(ad["title"]):
            comps = store.comps(ad, rates)
            p_usd = rates.to_usd(ad["price"], ad["currency"])
            if len(comps) >= MIN_COMPS and p_usd:
                med, n = median(comps), len(comps)
                disc = 1 - p_usd / med - ad_defects(ad)[0]
        ranked.append((disc, ad, med, n))
    ranked.sort(key=lambda x: (x[0] is None, -(x[0] or 0), -(x[1]["first_seen"] or 0)))
    out = []
    for disc, ad, med, n in ranked[:limit]:
        ad["photo_unknown"] = ad["photo"] is None      # NULL = база старая, фото ещё не читали; '' = фото нет
        ad["photo"] = ad["photo"] or None
        out.append((_old_message(ad, disc, med, n, thr, rates, store), ad["photo"], ad["id"]))
    return found, out

def _old_message(ad, disc, med, n, thr, rates, store):
    if is_accessory(ad["title"]):
        return build_accessory_message(ad, rates, store)
    if ad["price"] > 0 and disc is not None and disc >= thr:
        return build_message(ad, med, n, rates, store)
    if ad["price"] <= 0:
        return build_noprice_message(ad, store)
    tags = " ".join(x for x in (f"{ad['storage']}GB" if ad["storage"] else "",
                                {"new": "новый", "used": "б/у"}.get(ad["condition"], "")) if x)
    targets = [c for c in store.get("currencies", "USD,TMT,BYN,EUR,RUB").split(",") if c != ad["currency"]]
    conv = " · ".join(fmt(v, c) for c, v in rates.convert(ad["price"], ad["currency"], targets).items())
    lines = [f"📦 {ad['title']}" + (f"  [{tags}]" if tags else "") + ("  ⭐ VIP" if ad.get("vip") else ""),
             f"💰 {fmt(ad['price'], ad['currency'])}" + (f"  ≈ {conv}" if conv else "")]
    lines.append(f"📊 К рынку: {(lambda v: f'{v:+d}%' if v else '≈ на уровне')(round(-disc * 100))} (по {n} похожим)" if disc is not None
                 else "📊 Оценки рынка нет: мало похожих объявлений")
    lines += _notes(store, ad)
    if ad.get("city"):
        lines.append(f"📍 {ad['city']}")
    if not ad.get("photo") and not ad.get("photo_unknown"):
        lines.append("📷 Без фото")
    lines.append(f"🔗 {ad['url']}")
    return "\n".join(lines)

def build_accessory_message(ad, rates, store):
    lines = [f"🧩 Аксессуар / запчасть: {ad['title']}" + ("  ⭐ VIP" if ad.get("vip") else "")]
    if ad["price"] > 0:
        targets = [c for c in store.get("currencies", "USD,TMT,BYN,EUR,RUB").split(",") if c != ad["currency"]]
        conv = " · ".join(fmt(v, c) for c, v in rates.convert(ad["price"], ad["currency"], targets).items())
        lines.append(f"💰 {fmt(ad['price'], ad['currency'])}" + (f"  ≈ {conv}" if conv else ""))
    if ad.get("city"):
        lines.append(f"📍 {ad['city']}")
    if not ad.get("photo") and not ad.get("photo_unknown"):
        lines.append("📷 Без фото")
    lines.append(f"🔗 {ad['url']}")
    return "\n".join(lines)

def build_noprice_message(ad, store=None):
    """Объявление без цены: сравнить с рынком нельзя, поэтому присылаем как есть."""
    tags = " ".join(x for x in (f"{ad['storage']}GB" if ad["storage"] else "",
                                {"new": "новый", "used": "б/у"}.get(ad["condition"], "")) if x)
    lines = [f"💬 {ad['title']}" + (f"  [{tags}]" if tags else "") + ("  ⭐ VIP" if ad.get("vip") else ""),
             "💰 Цена не указана: уточните у продавца (оценить выгоду нельзя)"]
    if store:
        lines += _notes(store, ad)
    if ad.get("city"):
        lines.append(f"📍 {ad['city']}")
    if not ad.get("photo") and not ad.get("photo_unknown"):
        lines.append("📷 Без фото")
    lines.append(f"🔗 {ad['url']}")
    return "\n".join(lines)

def _fetch(listings, page, retries=2):
    for i in range(retries + 1):
        try:
            return listings(page)
        except Exception as e:
            log.warning("Страница %d: %s (попытка %d)", page, e, i + 1)
            time.sleep(10 * (i + 1))
    raise RuntimeError(f"не удалось прочитать страницу {page}")

def scan(store, rates, listings, send, mode="quick", max_pages=1000, fetch_detail=None, now=None):
    """Проход по страницам списка.
    - Первый запуск (baseline): читает ВСЕ страницы, уведомлений нет; при обрыве продолжит с места остановки.
    - mode="full": читает все страницы (раз в сутки: новые объявления, смена цен).
    - mode="quick": читает страницы, пока не встретит 2 страницы подряд без новых объявлений."""
    now = now or time.time()
    rates.refresh()
    baseline = store.get("baseline_done") != "1"
    full = baseline or mode == "full"
    page = int(store.get("crawl_page", 1)) if baseline else 1
    delay = float(store.get("page_delay", 2))
    f, paused = get_filters(store), store.get("paused") == "1"
    prev_ids, streak, total, new, finished = None, 0, 0, 0, False
    while page <= max_pages:
        try:
            ads = _fetch(listings, page)
        except RuntimeError as e:
            log.warning("%s; прогресс сохранён (страница %d)", e, page)
            break
        ids = tuple(a["id"] for a in ads)
        if not ads or ids == prev_ids:                 # конец списка (или сайт отдаёт одну и ту же страницу)
            finished = True
            break
        prev_ids, new_here = ids, 0
        total += len(ads)
        for ad in ads:
            old = store.get_ad(ad["id"])
            is_new = old is None
            store.save_ad(ad, now)
            if not is_new:
                if not paused and 0 < ad["price"] < old["price"] and store.is_fav(ad["id"]):
                    send(f"⭐ Подешевело: {ad['title']}\n💰 {fmt(old['price'], ad['currency'])} → {fmt(ad['price'], ad['currency'])} "
                         f"(−{fmt(old['price'] - ad['price'], ad['currency'])})\n🔗 {ad['url']}")
                continue
            new_here += 1
            if baseline or paused or not matches(ad, f, rates) or taste(store, ad) < 0:
                continue
            if is_accessory(ad["title"]):              # не телефон: без сравнения с рынком
                msg = build_accessory_message(ad, rates, store)
                send(msg, photo=ad["photo"]) if ad.get("photo") else send(msg)
                store.mark_sent(ad["id"])
                continue
            if ad["price"] <= 0:                       # цены нет: присылаем без оценки рынка
                msg = build_noprice_message(ad, store)
                send(msg, photo=ad["photo"]) if ad.get("photo") else send(msg)
                store.mark_sent(ad["id"])
                continue
            comps = store.comps(ad, rates)
            if len(comps) < MIN_COMPS:
                continue
            med = median(comps)
            p_usd = rates.to_usd(ad["price"], ad["currency"])
            if p_usd and 1 - p_usd / med >= float(f.get("discount", 15)) / 100:
                if fetch_detail:
                    ad["text"] = (ad.get("text", "") + " " + fetch_detail(ad["url"])).strip()
                if 1 - p_usd / med - ad_defects(ad)[0] < float(f.get("discount", 15)) / 100:
                    continue                           # дёшево только из-за дефектов
                msg = build_message(ad, med, len(comps), rates, store, now)
                if ad.get("photo"):
                    send(msg, photo=ad["photo"])
                else:
                    send(msg)                          # без фото: объявление всё равно приходит
                store.mark_sent(ad["id"])
        new += new_here
        streak = 0 if new_here else streak + 1
        page += 1
        if baseline:
            store.set("crawl_page", page)
        if not full and streak >= 2:
            finished = True
            break
        time.sleep(delay)
    else:
        finished = True                                # дошли до лимита страниц
    if baseline and finished:
        store.set("baseline_done", "1"); store.delete("crawl_page")
        n = store.db.execute("SELECT COUNT(*) FROM ads").fetchone()[0]
        send(f"✅ База собрана: {n} объявлений. Теперь присылаю только новые выгодные.")
    store.set("last_scan", int(now))
    log.info("[%s] прочитано объявлений %d, новых %d, дошли до страницы %d%s", "база" if baseline else mode,
             total, new, page - 1, "" if finished else " (прервано)")
    return total, new
