"""Бухгалтерия: телефоны (купил/ремонт/продал), расходы, долги, статистика. Всё пересчитывается через USD
по курсу на день записи, чтобы прошлая прибыль не менялась вместе с курсом."""
import time, datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS deals(id INTEGER PRIMARY KEY, title TEXT, buy REAL, buy_cur TEXT, buy_rate REAL, buy_date TEXT,
  repair REAL DEFAULT 0, sell REAL, sell_cur TEXT, sell_rate REAL, sell_date TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS expenses(id INTEGER PRIMARY KEY, title TEXT, amount REAL, cur TEXT, rate REAL, date TEXT);
CREATE TABLE IF NOT EXISTS debts(id INTEGER PRIMARY KEY, who TEXT, amount REAL, cur TEXT, rate REAL, dir TEXT, date TEXT, closed INTEGER DEFAULT 0);
"""
CURS = ("TMT", "USD", "BYN", "EUR")

def today():
    return datetime.date.today().isoformat()

def _money(v, required=True):
    if v in (None, ""):
        if required:
            raise ValueError("укажите сумму")
        return None
    n = float(str(v).replace(" ", "").replace(",", "."))
    if not 0 <= n < 1e9:
        raise ValueError("неверная сумма")
    return n

def _rate(rates, cur):
    if cur not in CURS:
        raise ValueError("валюта: " + ", ".join(CURS))
    r = rates.per_usd(cur)
    if not r or (cur != "USD" and cur != "TMT" and r == 1):
        raise ValueError(f"нет курса {cur}, попробуйте позже")
    return r

def _date(v):
    return datetime.date.fromisoformat(v).isoformat() if v else today()

def add(store, rates, kind, d):
    db = store.db
    if kind == "deal":
        if not str(d.get("title", "")).strip():
            raise ValueError("укажите модель")
        cur = d.get("cur", "TMT")
        db.execute("INSERT INTO deals(title,buy,buy_cur,buy_rate,buy_date,repair,note) VALUES(?,?,?,?,?,?,?)",
                   (d["title"].strip()[:80], _money(d.get("buy")), cur, _rate(rates, cur), _date(d.get("date")),
                    _money(d.get("repair"), False) or 0, str(d.get("note", ""))[:200]))
    elif kind == "sell":
        cur = d.get("cur", "TMT")
        db.execute("UPDATE deals SET sell=?, sell_cur=?, sell_rate=?, sell_date=? WHERE id=?",
                   (_money(d.get("sell")), cur, _rate(rates, cur), _date(d.get("date")), int(d["id"])))
    elif kind == "repair":
        db.execute("UPDATE deals SET repair=repair+? WHERE id=?", (_money(d.get("repair")), int(d["id"])))
    elif kind == "expense":
        cur = d.get("cur", "TMT")
        db.execute("INSERT INTO expenses(title,amount,cur,rate,date) VALUES(?,?,?,?,?)",
                   (str(d.get("title") or "расход")[:80], _money(d.get("amount")), cur, _rate(rates, cur), _date(d.get("date"))))
    elif kind == "debt":
        cur = d.get("cur", "TMT")
        db.execute("INSERT INTO debts(who,amount,cur,rate,dir,date) VALUES(?,?,?,?,?,?)",
                   (str(d.get("who") or "?")[:80], _money(d.get("amount")), cur, _rate(rates, cur),
                    "i_owe" if d.get("dir") == "i_owe" else "owe_me", _date(d.get("date"))))
    elif kind == "close_debt":
        db.execute("UPDATE debts SET closed=1 WHERE id=?", (int(d["id"]),))
    elif kind == "delete":
        table = {"deal": "deals", "expense": "expenses", "debt": "debts"}[d["table"]]
        db.execute(f"DELETE FROM {table} WHERE id=?", (int(d["id"]),))
    else:
        raise ValueError("неизвестное действие")
    db.commit()

def _rows(store, q):
    cur = store.db.execute(q)
    names = [c[0] for c in cur.description]
    return [dict(zip(names, r)) for r in cur]

def report(store, rates, show="TMT"):
    k = rates.per_usd(show) or 1
    deals = _rows(store, "SELECT * FROM deals ORDER BY id DESC")
    exps = _rows(store, "SELECT * FROM expenses ORDER BY date DESC, id DESC")
    debts = _rows(store, "SELECT * FROM debts WHERE closed=0 ORDER BY id DESC")
    months, models = {}, {}
    def month(m):
        return months.setdefault(m, {"m": m, "revenue": 0.0, "cost": 0.0, "expenses": 0.0, "count": 0})
    invested, unsold, days = 0.0, 0, []
    for d in deals:
        cost = (d["buy"] + d["repair"]) / d["buy_rate"] * k
        d["cost"] = round(cost, 2)
        if d["sell"] is None:
            invested += cost; unsold += 1; d["profit"] = None
            continue
        rev = d["sell"] / d["sell_rate"] * k
        d["revenue"] = round(rev, 2)
        d["profit"] = round(rev - cost, 2)
        mm = month(d["sell_date"][:7]); mm["revenue"] += rev; mm["cost"] += cost; mm["count"] += 1
        models[d["title"].lower()] = models.get(d["title"].lower(), 0) + rev - cost
        days.append((datetime.date.fromisoformat(d["sell_date"]) - datetime.date.fromisoformat(d["buy_date"])).days)
    for e in exps:
        month(e["date"][:7])["expenses"] += e["amount"] / e["rate"] * k
    for m in months.values():
        m["profit"] = m["revenue"] - m["cost"] - m["expenses"]
        for f in ("revenue", "cost", "expenses", "profit"):
            m[f] = round(m[f], 2)
    now = month(today()[:7]) if today()[:7] not in months else months[today()[:7]]
    now.setdefault("profit", 0.0)
    owe = {"owe_me": 0.0, "i_owe": 0.0}
    for x in debts:
        owe[x["dir"]] += x["amount"] / x["rate"] * k
    return {"cur": show, "deals": deals, "expenses": exps, "debts": debts,
            "months": [months[m] for m in sorted(months)][-12:], "month": now,
            "total_profit": round(sum(m["profit"] for m in months.values()), 2),
            "invested": round(invested, 2), "unsold": unsold,
            "owe_me": round(owe["owe_me"], 2), "i_owe": round(owe["i_owe"], 2),
            "avg_days": round(sum(days) / len(days), 1) if days else None,
            "models": sorted(([n, round(v, 2)] for n, v in models.items()), key=lambda x: -x[1])[:8]}
