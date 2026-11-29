"""Ядро платформы: база, кеш цен, бренды (tenants).

Принципы (решение владельца 20.11.2026):
  * кеш цен — единственный источник правды; сайты и подборки читают только его;
  * в каждой таблице tenant_id — один движок, разные бренды;
  * история наблюдений неизменяема: цену не перезаписываем, а добавляем наблюдение.

Модуль сознательно без внешних зависимостей, кроме стандартной библиотеки.
"""
import datetime as dt
import json
import os
import sqlite3

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("PLATFORM_DB", os.path.join(BASE, "platform.db"))
TENANTS_PATH = os.path.join(BASE, "tenants.json")

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS tenants (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  domain TEXT,
  brand_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hotels (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL,
  slug TEXT NOT NULL,
  name TEXT NOT NULL,
  country TEXT,
  region TEXT,
  stars INTEGER,
  official_name_checked INTEGER DEFAULT 0,
  famtrip_card TEXT,
  media TEXT,
  UNIQUE(tenant_id, slug)
);

CREATE TABLE IF NOT EXISTS offers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL,
  hotel_id INTEGER NOT NULL,
  operator TEXT NOT NULL,
  date_from TEXT,
  date_to TEXT,
  nights INTEGER,
  meal TEXT,
  room TEXT,
  price INTEGER NOT NULL,
  currency TEXT NOT NULL DEFAULT 'RUB',
  source TEXT,
  seen_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_offers_hotel ON offers(tenant_id, hotel_id, seen_at DESC);

CREATE TABLE IF NOT EXISTS price_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL,
  hotel_id INTEGER NOT NULL,
  operator TEXT,
  price INTEGER NOT NULL,
  seen_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hist_hotel ON price_history(tenant_id, hotel_id, seen_at DESC);

CREATE TABLE IF NOT EXISTS leads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL,
  name TEXT,
  phone TEXT,
  hotel_slug TEXT,
  dates TEXT,
  comment TEXT,
  utm TEXT,
  source TEXT,
  status TEXT NOT NULL DEFAULT 'new',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL,
  lead_id INTEGER,
  title TEXT,
  stage TEXT NOT NULL DEFAULT 'new',
  manager TEXT,
  amount INTEGER,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL,
  created_at TEXT NOT NULL
);
"""


def connect():
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    return con


def init():
    con = connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


# ---------- бренды ----------

def tenants():
    if not os.path.exists(TENANTS_PATH):
        return {}
    return json.load(open(TENANTS_PATH, encoding="utf-8"))


def tenant(tid):
    t = tenants().get(tid)
    if not t:
        raise KeyError(f"нет бренда {tid}")
    return t


def ensure_tenant(tid):
    t = tenant(tid)
    con = connect()
    row = con.execute("SELECT id FROM tenants WHERE id=?", (tid,)).fetchone()
    if not row:
        con.execute("INSERT INTO tenants(id,name,domain,brand_json,created_at) VALUES (?,?,?,?,?)",
                    (tid, t.get("name", tid), t.get("domain", ""), json.dumps(t, ensure_ascii=False), now()))
        con.commit()
    con.close()
    return t


# ---------- кеш ----------

def upsert_hotel(tid, slug, name, country="", region="", stars=None,
                 official_name_checked=0, famtrip_card=None, media=None):
    con = connect()
    con.execute("""INSERT INTO hotels(tenant_id,slug,name,country,region,stars,official_name_checked,famtrip_card,media)
                   VALUES (?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(tenant_id,slug) DO UPDATE SET
                     name=excluded.name, country=excluded.country, region=excluded.region,
                     stars=COALESCE(excluded.stars, hotels.stars),
                     official_name_checked=MAX(hotels.official_name_checked, excluded.official_name_checked),
                     famtrip_card=COALESCE(excluded.famtrip_card, hotels.famtrip_card),
                     media=COALESCE(excluded.media, hotels.media)""",
                (tid, slug, name, country, region, stars, official_name_checked, famtrip_card, media))
    con.commit()
    hid = con.execute("SELECT id FROM hotels WHERE tenant_id=? AND slug=?", (tid, slug)).fetchone()["id"]
    con.close()
    return hid


def add_observation(tid, hotel_id, operator, price, date_from="", date_to="", nights=None,
                    meal="", room="", source="manual"):
    """Записывает наблюдение цены. Пишет и в offers (актуальное), и в неизменяемую историю."""
    con = connect()
    ts = now()
    con.execute("""INSERT INTO offers(tenant_id,hotel_id,operator,date_from,date_to,nights,meal,room,price,source,seen_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (tid, hotel_id, operator, date_from, date_to, nights, meal, room, int(price), source, ts))
    con.execute("""INSERT INTO price_history(tenant_id,hotel_id,operator,price,seen_at)
                   VALUES (?,?,?,?,?)""", (tid, hotel_id, operator, int(price), ts))
    con.execute("INSERT INTO events(tenant_id,kind,payload,created_at) VALUES (?,?,?,?)",
                (tid, "price_seen", json.dumps({"hotel_id": hotel_id, "price": int(price), "operator": operator},
                                               ensure_ascii=False), ts))
    con.commit()
    con.close()
    return ts


def current_offer(tid, hotel_id, max_age_hours=24, allow_past=False):
    """Актуальная цена отеля: последнее наблюдение + признак устаревания.

    IZZI-PATCH (26.11.2026, приказ владельца «вырезай протухший кеш»): предложение
    с датой вылета в прошлом актуальной ценой не считается — иначе витрина годами
    показывает вылет, который уже улетел. Берём только вылет не раньше сегодняшнего дня.
    allow_past=True — для истории и отчётов, где нужен последний снимок как есть.
    """
    con = connect()
    today = dt.date.today().isoformat()
    if allow_past:
        sql = """SELECT * FROM offers WHERE tenant_id=? AND hotel_id=?
                 ORDER BY seen_at DESC, id DESC LIMIT 1"""
        args = (tid, hotel_id)
    else:
        sql = """SELECT * FROM offers WHERE tenant_id=? AND hotel_id=?
                 AND (date_from IS NULL OR date_from='' OR substr(date_from,1,10) >= ?)
                 ORDER BY seen_at DESC, id DESC LIMIT 1"""
        args = (tid, hotel_id, today)
    row = con.execute(sql, args).fetchone()
    con.close()
    if not row:
        return None
    d = dict(row)
    try:
        seen = dt.datetime.fromisoformat(d["seen_at"])
        age_h = (dt.datetime.now() - seen).total_seconds() / 3600
    except Exception:
        age_h = 10 ** 6
    d["age_hours"] = round(age_h, 1)
    d["stale"] = age_h > max_age_hours
    return d


def hotels_with_price(tid, limit=24, country=None, max_age_hours=24):
    con = connect()
    q = "SELECT * FROM hotels WHERE tenant_id=?"
    args = [tid]
    if country:
        q += " AND lower(country)=lower(?)"
        args.append(country)
    q += " ORDER BY name LIMIT ?"
    args.append(limit)
    rows = [dict(r) for r in con.execute(q, args)]
    con.close()
    out = []
    for h in rows:
        off = current_offer(tid, h["id"], max_age_hours)
        h["offer"] = off
        con = connect()
        hist = [dict(r) for r in con.execute(
            "SELECT price, seen_at FROM price_history WHERE tenant_id=? AND hotel_id=? ORDER BY seen_at DESC LIMIT 12",
            (tid, h["id"]))]
        con.close()
        h["history"] = hist
        if len(hist) >= 2 and hist[0]["price"] != hist[-1]["price"]:
            h["price_change_pct"] = round((hist[0]["price"] - hist[-1]["price"]) / hist[-1]["price"] * 100, 1)
        else:
            h["price_change_pct"] = 0
        out.append(h)
    return out


def apply_markup(price, markup_pct):
    """Наценка: процент от цены оператора, округление до целых рублей."""
    return int(round(price * (1 + markup_pct / 100.0)))


# ---------- заявки ----------

def add_lead(tid, name, phone, hotel_slug="", dates="", comment="", utm="", source=""):
    if not name or not phone:
        raise ValueError("нужны имя и телефон")
    con = connect()
    cur = con.execute("""INSERT INTO leads(tenant_id,name,phone,hotel_slug,dates,comment,utm,source,created_at)
                         VALUES (?,?,?,?,?,?,?,?,?)""",
                      (tid, name, phone, hotel_slug, dates, comment, utm, source, now()))
    lead_id = cur.lastrowid
    con.execute("""INSERT INTO deals(tenant_id,lead_id,title,stage,updated_at) VALUES (?,?,?,?,?)""",
                (tid, lead_id, f"Заявка: {name} · {hotel_slug or 'без отеля'}", "new", now()))
    con.execute("INSERT INTO events(tenant_id,kind,payload,created_at) VALUES (?,?,?,?)",
                (tid, "lead_created", json.dumps({"lead_id": lead_id, "name": name}, ensure_ascii=False), now()))
    con.commit()
    con.close()
    return lead_id
