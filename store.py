import sqlite3, time, statistics

class Store:
    def __init__(self, path="bot.db"):
        self.db = sqlite3.connect(path, timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS ads(
          id TEXT PRIMARY KEY, title TEXT, price REAL, prev_price REAL, currency TEXT,
          brand TEXT, model TEXT, storage INTEGER, condition TEXT, url TEXT, text TEXT,
          first_seen REAL, last_seen REAL);
        CREATE INDEX IF NOT EXISTS ix_model ON ads(brand, model, storage);
        """)
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(ads)")}
        for name, typ in (("photo", "TEXT"), ("vip", "INTEGER"), ("city", "TEXT"), ("sent", "INTEGER DEFAULT 0"), ("fav", "INTEGER DEFAULT 0"), ("vote", "INTEGER DEFAULT 0")):
            if name not in cols:                       # миграция старой базы
                self.db.execute(f"ALTER TABLE ads ADD COLUMN {name} {typ}")
        if "photo" not in cols and self.db.execute("SELECT COUNT(*) FROM ads").fetchone()[0]:
            self.db.execute("INSERT INTO settings VALUES('last_full','0') ON CONFLICT(key) DO UPDATE SET value='0'")  # обновить фото старых объявлений полным обходом
        import books
        self.db.executescript(books.SCHEMA + """
        CREATE TABLE IF NOT EXISTS colls(id INTEGER PRIMARY KEY, name TEXT, filters TEXT);
        """)
        self.db.commit()

    def get(self, key, default=None):
        r = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r[0] if r else default

    def set(self, key, value):
        self.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))
        self.db.commit()

    def delete(self, key):
        self.db.execute("DELETE FROM settings WHERE key=?", (key,)); self.db.commit()

    def keys(self, prefix):
        return {k: v for k, v in self.db.execute("SELECT key,value FROM settings WHERE key LIKE ?", (prefix + "%",))}

    def get_ad(self, ad_id):
        r = self.db.execute("SELECT id,price,prev_price,first_seen FROM ads WHERE id=?", (ad_id,)).fetchone()
        return dict(zip(("id", "price", "prev_price", "first_seen"), r)) if r else None

    def save_ad(self, ad, now=None):
        now = now or time.time()
        old = self.get_ad(ad["id"])
        if old is None:
            self.db.execute("INSERT INTO ads(id,title,price,prev_price,currency,brand,model,storage,condition,url,text,"
                            "first_seen,last_seen,photo,vip,city,sent) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)", (
                ad["id"], ad["title"], ad["price"], None, ad["currency"], ad["brand"], ad["model"],
                ad["storage"], ad["condition"], ad["url"], ad.get("text", ""), ad.get("posted") or now, now,
                ad.get("photo") or "", int(bool(ad.get("vip"))), ad.get("city") or ""))
        else:
            prev = old["price"] if old["price"] != ad["price"] else old["prev_price"]
            self.db.execute("UPDATE ads SET price=?, prev_price=?, last_seen=?, text=?, photo=?, vip=?, city=? WHERE id=?",
                            (ad["price"], prev, now, ad.get("text", ""), ad.get("photo") or "",
                             int(bool(ad.get("vip"))), ad.get("city") or "", ad["id"]))
        self.db.commit()
        return old

    def is_fav(self, ad_id):
        r = self.db.execute("SELECT fav FROM ads WHERE id=?", (ad_id,)).fetchone()
        return bool(r and r[0])

    def mark_sent(self, ad_id):
        self.db.execute("UPDATE ads SET sent=1 WHERE id=?", (ad_id,)); self.db.commit()

    def comps(self, ad, rates):
        """Цены (в USD) похожих объявлений: та же модель, память и состояние (если известны)."""
        q = "SELECT price,currency,title FROM ads WHERE brand=? AND model=? AND id!=?"
        args = [ad["brand"], ad["model"], ad["id"]]
        if ad["storage"]:
            q += " AND storage=?"; args.append(ad["storage"])
        if ad["condition"]:
            q += " AND (condition=? OR condition IS NULL)"; args.append(ad["condition"])
        vals = []
        from smart import is_accessory
        for p, c, t in self.db.execute(q, args):
            if is_accessory(t):
                continue
            u = rates.to_usd(p, c)
            if u:
                vals.append(u)
        return vals

def median(vals):
    return statistics.median(vals) if vals else None
