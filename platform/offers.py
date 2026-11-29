#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Живые предложения отеля: сбор из Слетата, хранение в offers, витрина и страницы-срезы.

Зачем: карточка отеля должна показывать не одну цену «от», а выбор — город вылета,
дата ±5 дней, ступени «перелёт / номер / питание». Все цифры берутся из живой
выдачи операторов (Sletat GetTours), ничего не придумывается: если разницы в цене
между вариантами нет, ступень не показывается.

Хранение: offers + колонки city, pax, airline, flight, room_class, times.
Только source='sletat-live' (демо-цены в витрину не попадают никогда).

Проверка:
  python3 platform/offers.py --slug amwaj-beach-club-abu-soma-ex-pickalbatros-beach-club-1960
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import sqlite3
import sys
import time

DB = "/opt/hermes-izzi/platform/platform.db"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

CITIES = [("Самара", 1271), ("Ульяновск", 1295), ("Казань", 1266), ("Москва", 832)]
CITY_ID = dict(CITIES)
CITY_ORDER = [c for c, _ in CITIES]
COUNTRY_EGYPT = 40
CENTER = "2026-12-15"          # запасной центр полосы (только для явного вызова)
SPAN = 5                        # ±5 дней вокруг явного центра
DATES_AHEAD = 14                # по умолчанию полоса идёт от завтрашнего дня на 14 дней вперёд
NIGHTS = (6, 9)
KID_AGE = 8
MAX_SLICE = 12                  # сколько предложений держим на один срез
MAX_KIDS = 6
MAX_KIDS2 = 4
SOURCE = "sletat-live"

MEALS = {"RO": "Без питания", "BB": "Завтраки", "HB": "Полупансион", "FB": "Полный пансион",
         "AI": "Всё включено", "UAI": "Ультра всё включено", "AL": "Всё включено"}
MEAL_RANK = {"RO": 0, "BB": 1, "HB": 2, "FB": 3, "AI": 4, "UAI": 5, "AL": 4}

CLASS_LABEL = {"standard": "Стандарт", "standard_pool": "Стандарт · вид на бассейн",
               "standard_sea": "Стандарт · вид на море", "standard_side": "Стандарт · боковой вид на море",
               "standard_garden": "Стандарт · вид на сад", "deluxe": "Делюкс",
               "deluxe_sea": "Делюкс · вид на море", "suite": "Люкс", "junior_suite": "Джуниор сюит",
               "family": "Семейный", "family_pool": "Семейный · вид на бассейн",
               "family_sea": "Семейный · вид на море", "family_garden": "Семейный · вид на сад",
               "bungalow": "Бунгало", "other": "Номер"}


# ── деньги и даты ──────────────────────────────────────────────────────────────
def money(v):
    return f"{int(round(v)):,}".replace(",", " ") + " ₽"


def pretty_name(n):
    """«AMWAJ BEACH CLUB (EX. PICKALBATROS)» → «Amwaj Beach Club (Ex. Pickalbatros)»."""
    n = (n or "").strip()
    if n and n == n.upper():
        n = n.title()
        for a, b in ((" (Ex.", " (Ex."), ("(Ex.", "(Ex."), ("'S", "'s")):
            n = n.replace(a, b)
    return n


def esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def iso(dmy):
    """12.12.2026 -> 2026-12-12"""
    try:
        d, m, y = str(dmy).split(".")
        return f"{y}-{m}-{d}"
    except Exception:
        return str(dmy)[:10]


def ru_date(yyyy_mm_dd, with_year=False):
    try:
        d = dt.date.fromisoformat(yyyy_mm_dd[:10])
    except Exception:
        return yyyy_mm_dd
    m = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
         "сентября", "октября", "ноября", "декабря"][d.month - 1]
    return f"{d.day} {m}" + (f" {d.year}" if with_year else "")


def short_date(yyyy_mm_dd):
    try:
        d = dt.date.fromisoformat(yyyy_mm_dd[:10])
    except Exception:
        return yyyy_mm_dd
    return f"{d.day:02d}.{d.month:02d}"


# ── схема ──────────────────────────────────────────────────────────────────────
COLS = [("city", "TEXT"), ("pax", "TEXT"), ("airline", "TEXT"),
        ("flight", "TEXT"), ("room_class", "TEXT"), ("times", "TEXT"), ("tour", "TEXT")]


def ensure_schema(con):
    have = {r[1] for r in con.execute("PRAGMA table_info(offers)")}
    for name, typ in COLS:
        if name not in have:
            con.execute(f"ALTER TABLE offers ADD COLUMN {name} {typ}")
    con.execute("CREATE INDEX IF NOT EXISTS ix_offers_city ON offers(hotel_id, city, date_from)")
    con.commit()
    return [n for n, _ in COLS if n not in have]


def connect():
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    ensure_schema(con)
    return con


# ── разбор названия тура ──────────────────────────────────────────────────────
AIR_WORDS = re.compile(
    r"(Аэрофлот|Aeroflot|Россия|Rossiya|S7|Сибирь|Уральские|Ural|Nordwind|I-Fly|IFly|iFly|"
    r"Азур|Azur|Smartavia|Победа|Pobeda|Red Wings|ЮТэйр|Utair|Almasria|Nesma|Nile|Flynas|"
    r"Gulf Air|Emirates|Etihad|Oman Air|Air Arabia|EgyptAir|Egypt Air|Ellinair|Corendon|"
    r"Pegasus|Turkish|Emirates|Flydubai|Wizz|Somon|Tajik|Белавиа|Belavia|Qanot)", re.I)


AIR_ALIAS = [
    (re.compile(r"аэрофлот|aeroflot", re.I), "Аэрофлот"),
    (re.compile(r"\bроссия\b|rossiya", re.I), "Россия"),
    (re.compile(r"\bs7\b|сибирь|siberia", re.I), "S7"),
    (re.compile(r"уральск|ural", re.I), "Уральские авиалинии"),
    (re.compile(r"nordwind|нордвинд", re.I), "Nordwind"),
    (re.compile(r"i-?fly|ай флай", re.I), "iFly"),
    (re.compile(r"азур|azur", re.I), "Azur Air"),
    (re.compile(r"smartavia|смартавиа", re.I), "Smartavia"),
    (re.compile(r"победа|pobeda", re.I), "Победа"),
    (re.compile(r"red wings|ред вингс", re.I), "Red Wings"),
    (re.compile(r"ютэйр|utair", re.I), "Utair"),
    (re.compile(r"almasria", re.I), "Almasria Universal Airlines"),
    (re.compile(r"nesma", re.I), "Nesma Airlines"),
    (re.compile(r"flynas|флайнас", re.I), "flynas"),
    (re.compile(r"gulf air", re.I), "Gulf Air"),
    (re.compile(r"emirates", re.I), "Emirates"),
    (re.compile(r"etihad", re.I), "Etihad"),
    (re.compile(r"oman air", re.I), "Oman Air"),
    (re.compile(r"air arabia", re.I), "Air Arabia"),
    (re.compile(r"egyptair|egypt air", re.I), "EgyptAir"),
    (re.compile(r"pegasus", re.I), "Pegasus"),
    (re.compile(r"turkish", re.I), "Turkish Airlines"),
    (re.compile(r"flydubai", re.I), "flydubai"),
    (re.compile(r"белавиа|belavia", re.I), "Belavia"),
    (re.compile(r"qanot", re.I), "Qanot Sharq"),
    (re.compile(r"ellinair", re.I), "Ellinair"),
    (re.compile(r"corendon", re.I), "Corendon"),
]

# коды аэропортов, которые не являются номером рейса
AIRPORT_CODES = re.compile(r"^(KUF|ULV|ULN|KZN|SVO|DME|VKO|LED|AER|HRG|SSH|RMF|CAI|AYT)$")


def parse_name(name):
    """Авиакомпания, номер рейса и время — ТОЛЬКО из текста названия тура.

    Ничего не додумываем: не нашлось — возвращаем None, и в вёрстке будет
    «рейс уточнит менеджер».
    """
    out = {"airline": None, "flight": None, "times": None}
    s = (name or "").strip()
    if not s:
        return out

    # 1) явный маркер оператора: «(АК Россия (группа Аэрофлот))», «(а/к Azur Air)»
    m = re.search(r"\((?:АК|а/к|авиакомпания)\s+([^()]{2,40})", s, re.I) or \
        re.search(r"(?:^|\s)(?:АК|а/к)\s+([А-ЯЁA-Z][^(),;]{1,30})", s)
    cand = m.group(1).strip(" .-") if m else None
    if cand:
        for rx, label in AIR_ALIAS:
            if rx.search(cand):
                cand = label
                break
        out["airline"] = cand[:40]

    # 2) иначе — узнаваемое имя авиакомпании, но только если оно одно:
    #    «(Аэрофлот/АК Россия/Al Masria)» — это выбор рейса, а не конкретный рейс
    if not out["airline"]:
        found = []
        for rx, label in AIR_ALIAS:
            if rx.search(s) and label not in found:
                found.append(label)
        if len(found) == 1:
            out["airline"] = found[0]

    # 3) номер рейса: «SU 1234», «5N 233», «N4 801»
    for m in re.finditer(r"\b([A-Z0-9]{2})\s?(\d{3,4})\b", s):
        if AIRPORT_CODES.match(m.group(1)):
            continue
        out["flight"] = f"{m.group(1)} {m.group(2)}"
        break

    # 4) время вылета в названии: «12:35», «12.35»
    tm = re.findall(r"\b([01]?\d|2[0-3])[:.](\d{2})\b", s)
    if tm:
        out["times"] = ", ".join(f"{h}:{mi}" for h, mi in tm[:2])
    return out


def _w(s, *words):
    """Слово целиком, иначе «Люкс» находится внутри «Делюкс»."""
    return any(re.search(r"(?<![а-яёa-z])" + w + r"(?![а-яёa-z])", s) for w in words)


def room_class(room):
    """Класс номера: база (standard/deluxe/family/suite) + вид. Только по названию номера."""
    s = (room or "").lower()
    if _w(s, "junior suite", "junior", "джун"):
        base = "junior_suite"
    elif _w(s, "suite", "люкс"):
        base = "suite"
    elif _w(s, "deluxe", "делюкс", "де-люкс"):
        base = "deluxe"
    elif _w(s, "family", "семей", "bunk", "bunkbed", "bedroom", "спальн", "connecting", "connected", "смежн"):
        base = "family"
    elif _w(s, "bungalow", "бунгало"):
        base = "bungalow"
    elif _w(s, "standard", "стандарт", "double", "двухмест", "triple", "promo", "room", "номер"):
        base = "standard"
    else:
        base = "other"
    if _w(s, "side", "боков", "partial", "част", "lateral") or "боков" in s:
        view = "side"
    elif _w(s, "sea", "seaview", "seaside") or "на море" in s:
        view = "sea"
    elif _w(s, "pool", "бассейн"):
        view = "pool"
    elif _w(s, "garden", "сад"):
        view = "garden"
    else:
        view = ""
    if view and base in ("standard", "family", "deluxe"):
        return f"{base}_{view}"
    return base


def pax_text(row):
    """Состав из строки выдачи: '2 AD + 2 CHD (without extrabed)' → '2AD+2CHD'.
    Ничего не додумываем: считаем только числа, которые вернул оператор."""
    t = str(row[11] or "").upper().replace(" ", "")
    ad = re.search(r"(\d+)\s*(?:ADL|ADT|AD|ВЗР)", t)
    chd = re.search(r"(\d+)\s*(?:CHD|РЕБ|REB)", t)
    a = int(ad.group(1)) if ad else 2
    c = int(chd.group(1)) if chd else 0
    if a <= 0:
        a = 2
    return f"{a}AD" + (f"+{c}CHD" if c else "")


def row_offer(row, city, kids_requested=False):
    """Строка aaData → нормализованное предложение (или None, если мусор)."""
    try:
        price = int(round(float(row[42] or 0)))
        nights = int(row[14] or 0)
    except Exception:
        return None
    if not price or not nights:
        return None
    name = str(row[6] or "")
    parsed = parse_name(name)
    airline = parsed["airline"]
    if not airline and isinstance(row[99], list):
        for f in row[99]:
            if isinstance(f, list) and len(f) > 1 and f[1]:
                airline = str(f[1])
                break
    pax = pax_text(row) if kids_requested else "2AD"
    if pax == "2AD+1CHD":       # Слетат пишет «2AD + 1 CHD», у нас в базе «2AD+CHD»
        pax = "2AD+CHD"
    if kids_requested and pax not in ("2AD+CHD", "2AD+2CHD"):
        return None
    meal = str(row[10] or "").upper()[:3]
    room = str(row[9] or "").strip()
    return {
        "operator": str(row[18] or "оператор").strip(),
        "date_from": iso(row[12]),
        "date_to": iso(row[13]),
        "nights": nights,
        "meal": meal,
        "room": room,
        "room_class": room_class(room),
        "price": price,
        "city": city,
        "pax": pax,
        "airline": airline,
        "flight": parsed["flight"],
        "times": parsed["times"],
        "tour": name,
        "hotel_sletat_id": int(row[3] or 0),
    }


# ── живой сбор ────────────────────────────────────────────────────────────────
def fetch(city, sl_id, d0, d1, kids=0, kidage=None, tries=2):
    """Один поиск за раз: у Слетата ограничение на параллельные запросы (общий lock в sletat)."""
    import sletat
    if not sletat._lock.acquire(timeout=300):
        raise RuntimeError("Слетат занят другим поиском")
    try:
        return _fetch_locked(city, sl_id, d0, d1, kids, kidage, tries)
    finally:
        sletat._lock.release()


def _fetch_locked(city, sl_id, d0, d1, kids, kidage, tries):
    import sletat
    for attempt in range(tries):
        r = sletat._get(
            "GetTours", timeout=120, s_hasTickets="true", currencyAlias="RUB",
            s_ticketsIncluded="true", includeOilTaxesAndVisa=0, cityFromId=CITY_ID[city],
            countryId=COUNTRY_EGYPT, hotels=str(sl_id), s_adults=2, s_kids=kids,
            s_kidsAges=(kidage if kids else None), s_nightsMin=NIGHTS[0], s_nightsMax=NIGHTS[1],
            s_departFrom=d0.strftime("%d/%m/%Y"), s_departTo=d1.strftime("%d/%m/%Y"),
            requestId=0, pageSize=10, pageNumber=1, updateResult=0)
        if r.get("IsError"):
            raise RuntimeError(f"Слетат отказал: {r.get('ErrorMessage')}")
        rid = (r.get("Data") or {}).get("requestId")
        if not rid:
            raise RuntimeError("Слетат не выдал requestId")
        deadline = time.time() + 90
        while time.time() < deadline:
            time.sleep(2)
            st = sletat._get("GetLoadState", requestId=rid).get("Data") or []
            if st and all(x.get("IsProcessed") for x in st):
                break
        # Слетат иногда выбрасывает запрос («request was discarded due to server reconfiguration»)
        # и отдаёт пустой результат — это их сбой, повторяем, а не пишем «нет предложений»
        if any(x.get("IsError") for x in st):
            if attempt + 1 < tries:
                time.sleep(8)
                continue
            raise RuntimeError("Слетат выбросил запрос: " +
                               str(next((x.get("ErrorMessage") for x in st if x.get("IsError")), "")))
        rows, page = [], 1
        while page <= 6:
            dd = (sletat._get("GetTours", requestId=rid, updateResult=1,
                              pageSize=2500, pageNumber=page).get("Data") or {})
            chunk = dd.get("aaData") or []
            rows += chunk
            if len(chunk) < 2500:
                break
            page += 1
        if rows:
            return rows
        time.sleep(2)
    return []


def select_slice(items, limit=MAX_SLICE):
    """Отбор предложений на один срез (город + дата).

    Набираем не просто «самые дешёвые», а так, чтобы три ступени считались
    по честным парам: база, другие номера того же тура, варианты питания того же
    тура, варианты рейса при том же номере и питании. Остальное — по цене.
    """
    ok = [x for x in items if x["room_class"] != "other"]
    if not ok:
        return []
    base = min(ok, key=lambda x: x["price"])
    key = (base["operator"], base["tour"] or "")
    picked, seen = [], set()

    def add(x):
        k = (x["operator"], x["tour"], x["room"], x["meal"], x["price"])
        if k in seen:
            return
        seen.add(k)
        picked.append(x)

    add(base)
    same = [x for x in ok if (x["operator"], x["tour"] or "") == key]
    for x in sorted([x for x in same if x["meal"] == base["meal"]], key=lambda x: x["price"])[:4]:
        add(x)                                    # номера того же тура и питания
    for x in sorted([x for x in same if x["room_class"] == base["room_class"]],
                    key=lambda x: x["price"])[:3]:
        add(x)                                    # питание того же тура и номера
    for x in sorted([x for x in ok if x["room_class"] == base["room_class"]
                     and x["meal"] == base["meal"] and x["airline"]],
                    key=lambda x: x["price"])[:4]:
        add(x)                                    # другие рейсы при том же номере и питании
    for x in sorted(ok, key=lambda x: x["price"]):
        if len(picked) >= limit:
            break
        add(x)
    return picked[:limit]


def save(slug, offers):
    con = connect()
    row = con.execute("SELECT id, tenant_id FROM hotels WHERE slug=?", (slug,)).fetchone()
    if not row:
        con.close()
        raise SystemExit(f"нет отеля {slug}")
    hotel_id, tenant_id = row["id"], row["tenant_id"]
    now = dt.datetime.now().isoformat(timespec="seconds")
    added = upd = 0
    for o in offers:
        cur = con.execute(
            """SELECT id FROM offers WHERE tenant_id=? AND hotel_id=? AND source=? AND city=?
                 AND date_from=? AND nights=? AND meal=? AND room=? AND operator=? AND pax=?""",
            (tenant_id, hotel_id, SOURCE, o["city"], o["date_from"], o["nights"], o["meal"],
             o["room"], o["operator"], o["pax"]))
        hit = cur.fetchone()
        if hit:
            con.execute("""UPDATE offers SET price=?, date_to=?, airline=?, flight=?, room_class=?,
                             times=?, tour=?, seen_at=?, currency='RUB' WHERE id=?""",
                        (o["price"], o["date_to"], o["airline"], o["flight"], o["room_class"],
                         o["times"], o["tour"], now, hit["id"]))
            upd += 1
        else:
            con.execute(
                """INSERT INTO offers(tenant_id, hotel_id, operator, date_from, date_to, nights, meal,
                     room, price, currency, source, seen_at, city, pax, airline, flight, room_class,
                     times, tour)
                   VALUES (?,?,?,?,?,?,?,?,?, 'RUB', ?,?,?,?,?,?,?,?,?)""",
                (tenant_id, hotel_id, o["operator"], o["date_from"], o["date_to"], o["nights"],
                 o["meal"], o["room"], o["price"], SOURCE, now, o["city"], o["pax"],
                 o["airline"], o["flight"], o["room_class"], o["times"], o["tour"]))
            added += 1
    con.commit()
    con.close()
    return {"added": added, "updated": upd, "hotel_id": hotel_id}


def collect(slug, d0=None, d1=None, quiet=False):
    import sletat
    sl = sletat.sletat_id(slug)
    if not sl:
        raise SystemExit(f"у {slug} нет sletat_hotel_id")
    d0 = dt.date.fromisoformat(d0 or CENTER)
    d1 = dt.date.fromisoformat(d1 or CENTER)
    # Слетат не принимает интервал дат заезда больше 14 дней — вокруг окна
    # расширяемся только если запас есть
    if (d1 - d0).days + SPAN * 2 <= 14:
        d0 -= dt.timedelta(days=SPAN)
        d1 += dt.timedelta(days=SPAN)
    if (d1 - d0).days > 14:
        d1 = d0 + dt.timedelta(days=14)
    stats = {}
    for city, _cid in CITIES:
        try:
            rows = fetch(city, sl, d0, d1)
        except Exception as e:
            print(city, "ошибка:", e, flush=True)
            stats[city] = {"error": str(e)}
            continue
        parsed = [p for p in (row_offer(r, city) for r in rows) if p and p["hotel_sletat_id"] == int(sl)]
        by_date = {}
        for p in parsed:
            by_date.setdefault(p["date_from"], []).append(p)
        keep = []
        for d in sorted(by_date):
            keep += select_slice(by_date[d], MAX_SLICE)
        stats[city] = {"rows": len(rows), "offers": len(parsed), "kept": len(keep)}
        if keep:
            s = save(slug, keep)
            stats[city].update(s)
        if not quiet:
            print(city, stats[city], flush=True)
    # варианты с детьми: 1 ребёнок (8 лет) и 2 ребёнка (8 и 5 лет)
    for kids, ages, want, lim in ((1, KID_AGE, "2AD+CHD", MAX_KIDS),
                                  (2, "8,5", "2AD+2CHD", MAX_KIDS2)):
        for city, _cid in CITIES:
            try:
                rows = fetch(city, sl, d0, d1, kids=kids, kidage=ages)
            except Exception as e:
                print(city, f"дети {kids}: ошибка:", e, flush=True)
                continue
            parsed = [p for p in (row_offer(r, city, kids_requested=True) for r in rows)
                      if p and p["hotel_sletat_id"] == int(sl) and p["pax"] == want]
            by_date = {}
            for p in parsed:
                by_date.setdefault(p["date_from"], []).append(p)
            keep = []
            for d in sorted(by_date):
                keep += select_slice(by_date[d], lim)
            stats.setdefault(city, {})
            stats[city][f"kids{kids}_rows"] = len(rows)
            stats[city][f"kids{kids}_kept"] = len(keep)
            if keep:
                save(slug, keep)
            if not quiet:
                print(city, f"детей {kids}:", len(keep), flush=True)
    return stats


# ── выборки ───────────────────────────────────────────────────────────────────

CITY_GEN = {
    "Самара": "Самары", "Ульяновск": "Ульяновска", "Казань": "Казани", "Москва": "Москвы",
    "Уфа": "Уфы", "Оренбург": "Оренбурга", "Екатеринбург": "Екатеринбурга",
    "Сочи": "Сочи", "Санкт-Петербург": "Санкт-Петербурга",
}


def cities_block(slug, pax="2AD", nights=7):
    """Цены по городам вылета — только из живых предложений Слетата, на ближнее окно.

    Никакого Турвизора и зашитых дат: город без живых цен на страницу не попадает.
    Возвращает (html, info) — info с первой и последней датой окна для подписей.
    """
    import importlib.util
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "..", "ops", "departure_geo.py")
    spec = importlib.util.spec_from_file_location("departure_geo", path)
    geo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(geo)
    con = connect()
    h = hotel_row(con, slug)
    if not h:
        con.close()
        return "", {}
    dates = dates_of()
    rows = con.execute(
        "SELECT city, MIN(price) AS p, MIN(date_from) AS d FROM offers"
        " WHERE hotel_id=? AND source=? AND pax=? AND nights=? AND date_from BETWEEN ? AND ?"
        " GROUP BY city", (h["id"], SOURCE, pax, nights, dates[0], dates[-1])).fetchall()
    con.close()
    if not rows:
        return "", {}
    by_name = {v[0]: k for k, v in geo.AIRPORTS.items()}
    home = geo.AIRPORTS[geo.HOME][0]
    items = []
    for r in rows:
        dep = by_name.get(r["city"])
        d = 0 if r["city"] == home else (geo.km(geo.HOME, dep) if dep else None)
        items.append((r["city"], int(r["p"]), d))
    items.sort(key=lambda x: (0 if x[0] == home else 1, x[2] if x[2] is not None else 9999))
    parts, far_open = [], False
    for city, price, km in items:
        if city == home:
            badge, note, cls = "ваш аэропорт", "ваш аэропорт", "city home"
        else:
            if km is not None and km > geo.NEAR_KM and not far_open:
                parts.append('<div class="city sep"><b>Дальше, но может быть дешевле</b>'
                             '<div class="n">если разница в цене перекроет дорогу</div></div>')
                far_open = True
            badge = f"вылет · {km} км" if km else "вылет"
            note, cls = badge, "city"
        parts.append(
            f'<button type="button" class="{cls}" data-city="{esc(city)}" data-price="{price}"'
            f' data-gen="{esc(CITY_GEN.get(city, city))}"'
            f' onclick="openLead(this.dataset.city, this.dataset.price, this.dataset.gen)">'
            f'<b>{esc(city)}</b><div class="v">{money(price)}</div>'
            f'<div class="n">{esc(note)}</div><div class="go">выбрать даты →</div></button>')
    con2 = connect()
    span = con2.execute(
        "SELECT MIN(date_from) a, MAX(date_from) b FROM offers"
        " WHERE hotel_id=? AND source=? AND pax=? AND nights=? AND date_from BETWEEN ? AND ?",
        (h["id"], SOURCE, pax, nights, dates[0], dates[-1])).fetchone()
    con2.close()
    first = (span["a"] if span else None) or min(r["d"] for r in rows)
    last = (span["b"] if span else None) or max(r["d"] for r in rows)
    parts.append(
        f'<div class="sub" style="grid-column:1/-1">Цены за двоих на 7 ночей, '
        f'вылет {ru_date(first)} – {ru_date(last)}. Считаем от {CITY_GEN.get(home, home)}: '
        f'сначала свой аэропорт и те, куда можно доехать.</div>')
    return '<div class="cities">' + "".join(parts) + "</div>", {"first": first, "last": last, "home": home}

def hotel_row(con, slug):
    return con.execute("SELECT * FROM hotels WHERE slug=?", (slug,)).fetchone()


def live_offers(con, hotel_id, city=None, pax="2AD"):
    q = ("SELECT * FROM offers WHERE hotel_id=? AND source=? AND city IS NOT NULL AND pax=?"
         + (" AND city=?" if city else "") + " ORDER BY price")
    args = [hotel_id, SOURCE, pax] + ([city] if city else [])
    return [dict(r) for r in con.execute(q, args)]


def dates_of(center=None, span=None):
    """Полоса дат. По умолчанию — от завтрашнего дня на DATES_AHEAD вперёд,
    чтобы клиент видел ближайшие вылеты, а не фиксированное декабря."""
    if center:
        c = dt.date.fromisoformat(center)
        s = span or SPAN
        return [(c + dt.timedelta(days=i)).isoformat() for i in range(-s, s + 1)]
    start = dt.date.today() + dt.timedelta(days=1)
    return [(start + dt.timedelta(days=i)).isoformat() for i in range(DATES_AHEAD)]


def slice_map(con, hotel_id, pax="2AD"):
    """{(город, дата): [предложения по возрастанию цены]}"""
    out = {}
    for o in live_offers(con, hotel_id, pax=pax):
        out.setdefault((o["city"], o["date_from"]), []).append(o)
    for v in out.values():
        v.sort(key=lambda x: x["price"])
    return out


def offers_for(con, hotel_id, city, date_from, pax="2AD"):
    return [dict(r) for r in con.execute(
        """SELECT * FROM offers WHERE hotel_id=? AND source=? AND city=? AND date_from=? AND pax=?
             ORDER BY price""", (hotel_id, SOURCE, city, date_from, pax))]


# ── ступени: только реальные разницы цен ──────────────────────────────────────
def _cheapest(items, key):
    """Самый дешёвый вариант на каждое значение ключа."""
    by = {}
    for it in items:
        k = key(it)
        if not k:
            continue
        if k not in by or it["price"] < by[k]["price"]:
            by[k] = it
    return sorted(by.values(), key=lambda x: x["price"])


def steps(items):
    """Три ступени — только из разницы цен живой выдачи, без выдумок.

    Правило владельца: доплата за номер = цена того же рейса и питания с другим номером;
    доплата за рейс = цена того же номера и питания с другим рейсом. Прочие условия
    (ночи, состав туристов) всегда одинаковые. Нет разницы — ступени нет.
    """
    if not items:
        return None
    base = min(items, key=lambda x: x["price"])
    air0, meal0, room0 = base["airline"] or "", base["meal"], base["room_class"]
    same_nights = [x for x in items if x["nights"] == base["nights"]]
    # «тот же рейс» = тот же тур того же оператора: тариф и перелёт в нём не меняются
    tour0 = (base["operator"], base["tour"] or "")
    same_tour = [x for x in same_nights if (x["operator"], x["tour"] or "") == tour0]
    res = {"base": base, "room": [], "meal": [], "flight": []}

    # ── номер: тот же тур (тот же рейс) и то же питание
    seq = _cheapest([x for x in same_tour if x["meal"] == meal0], lambda x: x["room_class"])
    if len(seq) >= 2:
        low = seq[0]["price"]
        res["room"] = [{"label": CLASS_LABEL.get(x["room_class"], x["room_class"]),
                        "extra": x["price"] - low, "price": x["price"],
                        "note": x["room"] or ""} for x in seq[:3]]

    # ── питание: тот же тур и тот же номер; показываем, только если дороже = сытнее
    seq = _cheapest([x for x in same_tour if x["room_class"] == room0], lambda x: x["meal"])
    seq.sort(key=lambda x: MEAL_RANK.get(x["meal"], 9))
    if len(seq) >= 2:
        prices = [x["price"] for x in seq]
        if all(prices[k] < prices[k + 1] for k in range(len(prices) - 1)):
            res["meal"] = [{"label": MEALS.get(x["meal"], x["meal"]), "extra": x["price"] - prices[0],
                            "price": x["price"], "meal": x["meal"]} for x in seq[:3]]

    # ── перелёт: тот же номер и то же питание, разные авиакомпании (только известные)
    pool = [x for x in same_nights if x["room_class"] == room0 and x["meal"] == meal0 and x["airline"]]
    seq = _cheapest(pool, lambda x: x["airline"])
    if len(seq) >= 2:
        low = seq[0]["price"]
        res["flight"] = [{"label": x["airline"] + (f" · вылет {x['times']}" if x["times"] else ""),
                          "extra": x["price"] - low, "price": x["price"],
                          "times": x["times"] or ""} for x in seq[:3]]
        if not air0 and base["price"] < low:
            # самый дешёвый вариант — без распознанной авиакомпании, показываем его первым
            res["flight"].insert(0, {"label": "рейс уточнит менеджер", "extra": 0,
                                     "price": base["price"], "times": ""})
            res["flight"] = res["flight"][:3]
    return res


# ── вёрстка витрины ───────────────────────────────────────────────────────────
CSS = """
.ofr{margin:16px 0 6px;border:1px solid #e7e0d6;border-radius:12px;overflow:hidden;background:#fff}
.ofr .oh{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;padding:12px 15px 8px}
.ofr .oh b{font-size:10.5px;letter-spacing:1.2px;text-transform:uppercase;color:#16202a}
.ofr .oh span{font-size:11.5px;color:#8b9aa6}
.ofr .oc{display:flex;gap:6px;padding:0 15px 10px;flex-wrap:wrap}
.ofr .oc button{border:1px solid #d8d2c7;background:#fff;border-radius:999px;padding:6px 13px;
  font:inherit;font-size:13px;font-weight:600;color:#0d4653;cursor:pointer}
.ofr .oc button.on{background:#0d4653;border-color:#0d4653;color:#fff}
.ofr .od{display:flex;gap:5px;padding:0 15px;overflow-x:auto;scrollbar-width:none}
.ofr .od::-webkit-scrollbar{display:none}
.ofr .od button{flex:0 0 auto;border:1px solid #e7e0d6;background:#faf8f4;border-radius:9px;padding:5px 9px;
  font:inherit;font-size:11.5px;line-height:1.25;color:#51606d;cursor:pointer;text-align:center;min-width:62px}
.ofr .od button b{display:block;font-size:12.5px;color:#0d4653}
.ofr .od button.on{background:#fff4ec;border-color:#ffb08e}
.ofr .od button.on b{color:#c2410c}
.ofr .od button i{font-style:normal;display:block;margin-top:2px;font-size:10.5px}
.ofr .op{display:none;padding:12px 15px 4px}
.ofr .op.on{display:block}
.ofr .obig{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin:0 0 10px}
.ofr .obig em{font-style:normal;font-size:11.5px;color:#8b9aa6}
.ofr .obig i{font-style:normal;font-size:14px;color:#8b9aa6;align-self:flex-end;padding-bottom:5px}
.ofr .obig b{font-size:30px;letter-spacing:-.6px;color:#0d4653;line-height:1}
.ofr .osteps{display:grid;grid-template-columns:repeat(3,1fr);gap:1px;background:#eee8dd;
  border:1px solid #eee8dd;border-radius:10px;overflow:hidden;margin:0 0 12px}
.ofr .ost{background:#fff;padding:9px 11px}
.ofr .ost>b{display:block;font-size:10px;letter-spacing:.9px;text-transform:uppercase;color:#8b9aa6;margin-bottom:5px}
.ofr .os{display:flex;justify-content:space-between;gap:8px;font-size:12.5px;line-height:1.35;padding:2px 0}
.ofr .os span{color:#243440}
.ofr .opx{display:flex;gap:6px;flex-wrap:wrap;padding:0 15px 8px}
.ofr .opx button{border:1px solid #dbe3e8;background:#fff;border-radius:16px;padding:5px 11px;
 font:inherit;font-size:12.5px;color:#2b3a46;cursor:pointer}
.ofr .opx button.on{background:#0d4653;border-color:#0d4653;color:#fff}
.ofr .osearch{display:block;margin:6px 15px 14px;padding:10px 12px;border:1px solid #0d4653;
 border-radius:8px;text-align:center;font-size:13.5px;color:#0d4653;text-decoration:none;font-weight:600}
.ofr .osearch u{text-decoration:none;font-weight:400;color:#51606d;font-size:12px;display:block;margin-top:2px}
.ofr .os em{font-style:normal;color:#16202a;font-weight:600;margin-right:8px}
.ofr .os i{font-style:normal;font-weight:700;color:#0d4653;white-space:nowrap}
.ofr .os.pick span{font-weight:700}
.ofr .os.pick i{color:#c2410c}
.ofr .onote{font-size:11.5px;color:#8b9aa6;margin:-4px 0 8px}
.ofr .olist{list-style:none;margin:0;padding:0;border-top:1px solid #f0ece4}
.ofr .olist li{border-bottom:1px solid #f0ece4}
.ofr .olist a{display:flex;gap:10px;align-items:flex-start;text-decoration:none;color:inherit;padding:9px 2px}
.ofr .olist a:hover{background:#fdf8f2}
.ofr .olist b{min-width:96px;font-size:14px;color:#0d4653}
.ofr .olist span{font-size:12.5px;color:#51606d;line-height:1.4}
.ofr .olist u{text-decoration:none;color:#c2410c;font-weight:600;font-size:11.5px;margin-left:auto;white-space:nowrap}
.ofr .omore{width:100%;border:0;border-top:1px solid #f0ece4;background:#fff;color:#0d4653;
  font:inherit;font-size:12.5px;font-weight:600;padding:10px;cursor:pointer}
.ofr .omore:hover{background:#fdf8f2}
.ofr .oempty{padding:12px 2px 14px;font-size:13.5px;color:#51606d}
.ofr .oempty a{display:inline-block;margin-left:8px;background:linear-gradient(90deg,#ff5a3c,#ff9f1c);
  color:#fff;text-decoration:none;border-radius:6px;padding:7px 14px;font-size:13px;font-weight:600}
@media(max-width:900px){.ofr .osteps{grid-template-columns:1fr}.ofr .obig b{font-size:26px}}
"""

JS = r"""
(function(){
  var box=document.getElementById('ofr'); if(!box) return;
  var cityTabs=[].slice.call(box.querySelectorAll('.oc > button'));
  var paxTabs=[].slice.call(box.querySelectorAll('.opx > button'));
  var groups=[].slice.call(box.querySelectorAll('.oc-city'));
  var st={city:(cityTabs[0]||{dataset:{}}).dataset.city,
          pax:(paxTabs[0]||{dataset:{}}).dataset.pax,
          date:box.dataset.center};
  function qp(){try{return new URLSearchParams(location.search);}catch(e){return null;}}
  var q=qp();
  if(q){ if(q.get('city')) st.city=q.get('city'); if(q.get('pax')) st.pax=q.get('pax'); if(q.get('from')) st.date=q.get('from'); }
  function group(){return groups.filter(function(g){return g.dataset.city===st.city&&g.dataset.pax===st.pax;})[0];}
  function paint(){
    cityTabs.forEach(function(b){b.classList.toggle('on',b.dataset.city===st.city);});
    paxTabs.forEach(function(b){b.classList.toggle('on',b.dataset.pax===st.pax);});
    groups.forEach(function(g){g.style.display=(g.dataset.city===st.city&&g.dataset.pax===st.pax)?'':'none';});
    var g=group(); if(!g) return;
    var btns=[].slice.call(g.querySelectorAll('.od button'));
    if(btns.length&&!btns.some(function(b){return b.dataset.date===st.date;})) st.date=btns[0].dataset.date;
    btns.forEach(function(b){b.classList.toggle('on',b.dataset.date===st.date);});
    [].slice.call(g.querySelectorAll('.op')).forEach(function(p){p.classList.toggle('on',p.dataset.date===st.date);});
    var a=document.getElementById('ofr-search');
    if(a){
      var op=g.querySelector('.op.on'), n=op?(op.dataset.nights||''):'';
      var k=st.pax==='2AD'?0:(st.pax==='2AD+CHD'?1:2);
      a.href='/poisk/?city='+encodeURIComponent(st.city)+'&from='+st.date+'&nights='+encodeURIComponent(n)+
             '&adults=2&kids='+k+'&country='+encodeURIComponent('Египет');
    }
  }
  cityTabs.forEach(function(b){b.onclick=function(){st.city=b.dataset.city;paint();};});
  paxTabs.forEach(function(b){b.onclick=function(){st.pax=b.dataset.pax;paint();};});
  [].slice.call(box.querySelectorAll('.od button')).forEach(function(b){
    b.onclick=function(){var g=b.closest('.oc-city'); st.city=g.dataset.city; st.pax=g.dataset.pax; st.date=b.dataset.date; paint();};
  });
  [].slice.call(box.querySelectorAll('.omore')).forEach(function(b){
    b.onclick=function(){
      var l=b.parentNode.querySelector('.olist'); if(!l) return;
      if(l.hasAttribute('hidden')){l.removeAttribute('hidden');b.textContent='свернуть';}
      else{l.setAttribute('hidden','');b.textContent=b.dataset.more;}
    };
  });
  paint();
})();
"""


def _steps_html(st):
    rows = []
    # перелёт
    if st["flight"]:
        r = "".join(f'<div class="os{" pick" if i==0 else ""}"><span>{esc(x["label"])}</span>'
                    f'<em>{money(x["price"])}</em><i>{"в цене" if x["extra"]==0 else "+"+money(x["extra"])}</i></div>'
                    for i, x in enumerate(st["flight"]))
        rows.append(f'<div class="ost"><b>Перелёт</b>{r}</div>')
    else:
        air = st["base"].get("airline") or st["base"].get("times")
        if st["base"].get("airline"):
            label = esc(st["base"]["airline"]) + (f' · {esc(st["base"]["times"])}' if st["base"].get("times") else "")
            rows.append(f'<div class="ost"><b>Перелёт</b><div class="os pick"><span>{label}</span><i>в цене</i></div>'
                        '<div class="os"><span>время вылета уточнит менеджер</span><i></i></div></div>')
        else:
            rows.append('<div class="ost"><b>Перелёт</b><div class="os pick"><span>туда-обратно, в цене · авиакомпанию и время уточнит менеджер</span><i>в цене</i></div></div>')
    # номер
    if st["room"]:
        r = "".join(f'<div class="os{" pick" if i==0 else ""}"><span title="{esc(x["note"])}">{esc(x["label"])}</span>'
                    f'<em>{money(x["price"])}</em><i>{"в цене" if x["extra"]==0 else "+"+money(x["extra"])}</i></div>'
                    for i, x in enumerate(st["room"]))
        rows.append(f'<div class="ost"><b>Номер</b>{r}</div>')
    else:
        rows.append(f'<div class="ost"><b>Номер</b><div class="os"><span>{esc(st["base"]["room"] or "номер по наличию")}</span>'
                    '<i>в цене</i></div></div>')
    # питание
    if st["meal"]:
        r = "".join(f'<div class="os{" pick" if i==0 else ""}"><span>{esc(x["label"])}</span>'
                    f'<em>{money(x["price"])}</em><i>{"в цене" if x["extra"]==0 else "+"+money(x["extra"])}</i></div>'
                    for i, x in enumerate(st["meal"]))
        rows.append(f'<div class="ost"><b>Питание</b>{r}</div>')
    else:
        rows.append(f'<div class="ost"><b>Питание</b><div class="os"><span>{esc(MEALS.get(st["base"]["meal"], st["base"]["meal"]))}</span>'
                    '<i>в цене</i></div></div>')
    return f'<div class="osteps">{"".join(rows)}</div>'


def _list_html(path, items):
    li = []
    for o in items:
        bits = [o["operator"], f'{o["nights"]} ноч.', MEALS.get(o["meal"], o["meal"] or ""), o["room"]]
        if o.get("airline"):
            bits.append(o["airline"] + (f' · {o["times"]}' if o.get("times") else ""))
        else:
            bits.append("рейс уточнит менеджер")
        li.append(f'<li><a href="/otel/{esc(path)}/p/{o["id"]}/"><b>{money(o["price"])}</b>'
                  f'<span>{esc(" · ".join(b for b in bits if b))}</span><u>подробнее →</u></a></li>')
    return f'<ul class="olist" hidden>{"".join(li)}</ul>' if li else ""


PAX_KIDS = {"2AD+CHD": "8 лет", "2AD+2CHD": "8 и 5 лет"}
PAX_LIMIT = {"2AD": None, "2AD+CHD": None, "2AD+2CHD": None}


def tenant_phone(tenant="turmarket"):
    """Телефон бренда из platform.db (tenants.brand_json), чтобы кнопка «позвонить» звонила."""
    try:
        con = connect()
        row = con.execute("SELECT brand_json FROM tenants WHERE id=?", (tenant,)).fetchone()
        con.close()
        if row and row[0]:
            return (json.loads(row[0]) or {}).get("phone", "") or ""
    except Exception:
        pass
    return ""


def pax_words(pax):
    """'2AD+2CHD' → '2 взрослых + 2 детей'. Состав всегда словами, не 2+2."""
    m = re.match(r"(\d+)AD(?:\+(\d*)CHD)?", pax or "")
    a = int(m.group(1)) if m else 2
    k = 0
    if m and m.group(2) is not None:
        k = int(m.group(2)) if m.group(2) else 1
    out = f"{a} взрослых" if a != 1 else "1 взрослый"
    if k:
        out += f" + {k} " + ("ребёнок" if k == 1 else "детей")
    return out


def pax_tab_label(pax):
    if pax == "2AD":
        return pax_words(pax)
    ages = PAX_KIDS.get(pax)
    return pax_words(pax) + (f" ({ages})" if ages else "")


def card_block(slug, center=None, phone="", path=None):
    """HTML витрины «Предложения» для карточки: цена → три ступени → полоса дат ±5
    → полный список → «другие варианты» с параметрами в поиск. Пусто, если живых данных нет."""
    path = path or slug
    con = connect()
    h = hotel_row(con, slug)
    if not h:
        con.close()
        return ""
    dates = dates_of(center)
    have = [r[0] for r in con.execute(
        "SELECT DISTINCT pax FROM offers WHERE hotel_id=? AND source=?", (h["id"], SOURCE))
        if r[0] in PAX_LIMIT]
    order = [p for p in ("2AD", "2AD+CHD", "2AD+2CHD") if p in have]
    panels = {}
    for pax in order:
        panels[pax] = slice_map(con, h["id"], pax=pax)
    if not any(panels.values()):
        con.close()
        return ""
    # если в окне «от завтра» цен нет — показываем ближайшие даты, где они есть
    if not any(sm.get((c, d)) for sm in panels.values() for c, _ in CITIES for d in dates):
        today = dt.date.today().isoformat()
        near = sorted({d for sm in panels.values() for (_c, d) in sm if d >= today})[:DATES_AHEAD]
        if not near:
            near = sorted({d for sm in panels.values() for (_c, d) in sm})[:DATES_AHEAD]
        if near:
            dates = near
    seen = con.execute("SELECT max(seen_at) FROM offers WHERE hotel_id=? AND source=?", (h["id"], SOURCE)).fetchone()[0]
    con.close()
    seen_txt = ""
    if seen:
        try:
            seen_txt = dt.datetime.fromisoformat(seen).strftime("%d.%m.%Y %H:%M")
        except Exception:
            seen_txt = seen
    if not phone:
        phone = tenant_phone(h["tenant_id"] or "turmarket")
    call = f'href="tel:{esc(phone)}"' if phone else 'href="#zayavka"'

    def default_for(pax):
        sm = panels[pax]
        cands = [(sm[(c, d)][0]["price"], d) for c, _ in CITIES for d in dates if sm.get((c, d))]
        return min(cands)[1] if cands else (dates[0] if dates else dt.date.today().isoformat())

    d0pax = order[0]
    dflt = default_for(d0pax)
    out = [f'<div class="ofr" id="ofr" data-center="{dflt}"><style>', CSS, '</style>',
           '<div class="oh"><b>Предложения</b><span>живые цены операторов · проверено ',
           esc(seen_txt), '</span></div>']
    # город вылета
    out.append('<div class="oc">')
    for city, _ in CITIES:
        out.append(f'<button type="button" data-city="{esc(city)}">{esc(city)}</button>')
    out.append('</div>')
    # состав — словами
    if len(order) > 1:
        out.append('<div class="opx">')
        for pax in order:
            out.append(f'<button type="button" data-pax="{esc(pax)}">{esc(pax_tab_label(pax))}</button>')
        out.append('</div>')

    for pax in order:
        sm = panels[pax]
        dpax = dflt
        for city, _ in CITIES:
            out.append(f'<div class="oc-city" data-city="{esc(city)}" data-pax="{esc(pax)}" style="display:none">')
            out.append('<div class="od">')
            for d in dates:
                items = sm.get((city, d), [])
                if items:
                    out.append(f'<button type="button" data-date="{d}"><b>{short_date(d)}</b>'
                               f'<i>от {money(items[0]["price"]).replace(" ₽","")}</i></button>')
                else:
                    out.append(f'<button type="button" data-date="{d}"><b>{short_date(d)}</b><i>нет</i></button>')
            out.append('</div>')
            for d in dates:
                items = sm.get((city, d), [])
                out.append(f'<div class="op" data-date="{d}" data-nights="{items[0]["nights"] if items else ""}">')
                if not items:
                    out.append(f'<div class="oempty">по этой дате вариантов нет · <a {call}>позвонить</a></div>')
                else:
                    stt = steps(items)
                    bb = stt["base"]
                    lim = MAX_SLICE if pax == "2AD" else (MAX_KIDS if pax == "2AD+CHD" else MAX_KIDS2)
                    out.append(f'<div class="obig"><i class="ofrom">от</i><b>{money(bb["price"])}</b>'
                               f'<em>{esc(pax_words(pax))} · {bb["nights"]} ночей · '
                               f'вылет {esc(ru_date(d))} · возврат {esc(ru_date(bb["date_to"]))}</em></div>')
                    out.append(_steps_html(stt))
                    out.append(f'<div class="onote">цена за {esc(pax_words(pax).split(" + ")[0])}, с перелётом и трансфером'
                               f' · вариантов на дату: {len(items)}</div>')
                    out.append(_list_html(path, items[:lim]))
                    n = min(len(items), lim)
                    out.append(f'<button type="button" class="omore" data-more="показать все предложения · {n}">'
                               f'показать все предложения · {n}</button>')
                out.append('</div>')
            out.append('</div>')

    out.append('<a class="osearch" id="ofr-search" href="/poisk/">другие варианты — поиск с этими параметрами'
               '<u>город, дата, состав и ночи подставятся в форму</u></a>')
    out.append('<div class="onote" style="padding:0 15px 12px">Цены операторов на ' + esc(seen_txt) +
               '. Итоговую стоимость подтверждает менеджер: тарифы меняются до момента бронирования.</div>')
    out.append('<script>' + JS + '</script></div><!--/ofr-->')
    return "".join(out)


# ── страница-срез ─────────────────────────────────────────────────────────────
SLICE_CSS = """
*{box-sizing:border-box}body{margin:0;background:#faf8f4;color:#16202a;
 font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif}
.wrap{max-width:760px;margin:0 auto;padding:16px 18px 48px}
a{color:#0d4653}
.top{font-size:12.5px;color:#8b9aa6;margin-bottom:10px}
.top a{text-decoration:none}
.h{position:relative;border-radius:10px;overflow:hidden;height:250px;background:#0d4653}
.h img{width:100%;height:100%;object-fit:cover;display:block}
.h .cap{position:absolute;left:0;right:0;bottom:0;padding:26px 16px 12px;color:#fff;
 background:linear-gradient(to top,rgba(8,14,18,.86),rgba(8,14,18,0))}
.h h1{margin:0;font-size:21px;line-height:1.2}
.h .m{font-size:12.5px;opacity:.9;margin-top:3px}
.buy{background:#fff;border:1px solid #e7e0d6;border-radius:10px;padding:14px 16px;margin:-26px 8px 14px;
 position:relative;box-shadow:0 8px 20px rgba(13,70,83,.12)}
.buy .s{font-size:30px;font-weight:700;color:#0d4653;letter-spacing:-.6px;line-height:1}
.buy .d{font-size:12.5px;color:#6b7c8c;margin-top:5px}
dl{display:grid;grid-template-columns:150px 1fr;gap:0;margin:0 0 16px;background:#fff;
 border:1px solid #e7e0d6;border-radius:10px;overflow:hidden}
dt,dd{margin:0;padding:9px 14px;font-size:13.5px;border-bottom:1px solid #f0ece4}
dt{color:#8b9aa6;font-size:12px;letter-spacing:.4px;text-transform:uppercase}
dd{font-weight:600;color:#16202a}
form{background:#fff;border:1px solid #e7e0d6;border-radius:10px;padding:14px 16px;margin:0 0 16px}
form b{display:block;font-size:14px;color:#0d4653;margin-bottom:3px}
form p{margin:0 0 10px;font-size:12.5px;color:#6b7c8c}
input{width:100%;border:1px solid #d8d2c7;border-radius:8px;padding:10px 12px;font:inherit;margin-bottom:8px}
.btn{border:0;border-radius:8px;padding:11px 18px;font:inherit;font-size:14px;font-weight:700;color:#fff;
 background:linear-gradient(90deg,#ff5a3c,#ff9f1c);cursor:pointer;width:100%}
.btn[disabled]{opacity:.6}
.res{font-size:13px;margin-top:9px;min-height:18px;color:#0d4653}
.res.err{color:#b42318}
.back{display:inline-block;margin-top:6px;font-size:13px;text-decoration:none;font-weight:600}
.oth{font-size:12.5px;color:#8b9aa6;margin:18px 0 6px}
.oth ul{list-style:none;padding:0;margin:0}
.oth li{padding:7px 0;border-bottom:1px solid #f0ece4;font-size:13px}
.oth li a{text-decoration:none;font-weight:600}
.note{font-size:11.5px;color:#8b9aa6;margin-top:18px;line-height:1.5}
@media(max-width:560px){dl{grid-template-columns:1fr}dt{padding-bottom:0;border:0}}
"""


def slice_html(slug, offer_id, tenant="turmarket", path=None):
    path = path or slug
    con = connect()
    h = hotel_row(con, slug)
    o = con.execute("SELECT * FROM offers WHERE id=? AND hotel_id=? AND source=?",
                    (offer_id, h["id"] if h else -1, SOURCE)).fetchone()
    if not h or not o:
        con.close()
        return None
    o = dict(o)
    others = [dict(r) for r in con.execute(
        """SELECT * FROM offers WHERE hotel_id=? AND source=? AND city=? AND date_from=? AND pax=?
             AND id<>? ORDER BY price LIMIT 5""",
        (h["id"], SOURCE, o["city"], o["date_from"], o["pax"], o["id"]))]
    con.close()
    photos = []
    try:
        photos = [p for p in json.loads(h["sletat_photos"] or "[]") if str(p).startswith("http")]
    except Exception:
        pass
    if not photos:
        try:
            m = json.loads(h["media"] or "[]")
            photos = [p for p in (m if isinstance(m, list) else [m]) if str(p).startswith("http")]
        except Exception:
            photos = []
    img = photos[0] if photos else ""
    airline = o["airline"] or ""
    flight = o["flight"] or ""
    if airline and flight:
        flight_txt = f"{airline} · рейс {flight}"
    elif airline:
        flight_txt = airline
    else:
        flight_txt = "рейс уточнит менеджер"
    if o["times"]:
        flight_txt += f" · вылет {o['times']}"
    meal = MEALS.get(o["meal"], o["meal"] or "—")
    dates_txt = f'{ru_date(o["date_from"])} — {ru_date(o["date_to"])} {o["date_to"][:4]}'
    pax_txt = pax_words(o["pax"])
    people = ("двоих взрослых" if (o["pax"] or "2AD") == "2AD" else pax_words(o["pax"]))
    title = f'{pretty_name(h["name"])} · {o["city"]} · {ru_date(o["date_from"])}, {o["nights"]} ноч. — {money(o["price"])}'
    seen = (o["seen_at"] or "")[:16].replace("T", " ")          # 2026-11-24 10:12
    if len(seen) >= 16:
        seen = f"{seen[8:10]}.{seen[5:7]}.{seen[:4]}, {seen[11:16]}"

    li = "".join(
        f'<li><a href="/otel/{esc(path)}/p/{x["id"]}/">{money(x["price"])}</a> · '
        f'{esc(x["operator"])} · {x["nights"]} ноч. · {esc(MEALS.get(x["meal"], x["meal"] or ""))} · '
        f'{esc(x["room"])} · {esc(x["room_class"] and CLASS_LABEL.get(x["room_class"], "") or "")}</li>'
        for x in others)

    return f'''<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(pretty_name(h["name"]))}, вылет из {esc(o["city"])} {esc(ru_date(o["date_from"], True))}, {o["nights"]} ночей, {esc(meal)}, {money(o["price"])}">
<link rel="canonical" href="https://izzitravel.ru/otel/{esc(path)}/p/{o["id"]}/">
<style>{SLICE_CSS}</style></head><body><div class="wrap">
<div class="top"><a href="/otel/{esc(path)}/">← {esc(pretty_name(h["name"]))}</a> · все предложения отеля</div>
<div class="h">{f'<img src="{esc(img)}" alt="{esc(pretty_name(h["name"]))}">' if img else ''}
<div class="cap"><h1>{esc(pretty_name(h["name"]))} — {esc(o["city"])}, {esc(dates_txt)}</h1>
<div class="m">{esc(h["country"] or "")} · {o["nights"]} ночей · {esc(pax_txt)}</div></div></div>

<div class="buy"><div class="s">{money(o["price"])}</div>
<div class="d">цена за {esc(people)} с перелётом и трансфером · оператор {esc(o["operator"])} · проверено {esc(seen)}</div></div>

<dl>
<dt>Дата вылета</dt><dd>{esc(ru_date(o["date_from"], True))}</dd>
<dt>Дата возвращения</dt><dd>{esc(ru_date(o["date_to"], True))}</dd>
<dt>Ночей</dt><dd>{o["nights"]}</dd>
<dt>Город вылета</dt><dd>{esc(o["city"])}</dd>
<dt>Оператор</dt><dd>{esc(o["operator"])}</dd>
<dt>Питание</dt><dd>{esc(meal)}</dd>
<dt>Номер</dt><dd>{esc(o["room"] or "по наличию")}{f' · {esc(CLASS_LABEL.get(o["room_class"] or "", ""))}' if o["room_class"] in CLASS_LABEL else ''}</dd>
<dt>Перелёт</dt><dd>{esc(flight_txt)}</dd>
<dt>Цена</dt><dd>{money(o["price"])}</dd>
</dl>

<form id="lf" onsubmit="return false">
<b>Оставить заявку на этот вариант</b>
<p>{esc(pretty_name(h["name"]))} · {esc(o["city"])} · {esc(dates_txt)} · {money(o["price"])}</p>
<input id="nm" placeholder="Как вас зовут" autocomplete="name">
<input id="ph" placeholder="Телефон" inputmode="tel" autocomplete="tel">
<button class="btn" id="sb">Отправить заявку</button>
<div class="res" id="rs"></div>
</form>

<div class="oth">Другие варианты на {esc(ru_date(o["date_from"]))}:
<ul>{li or '<li>на эту дату больше вариантов нет</li>'}</ul></div>
<a class="back" href="/otel/{esc(path)}/">← вернуться к карточке отеля</a>
<div class="note">Цена получена от оператора {esc(o["operator"])} и может измениться до момента бронирования.
Итоговую стоимость подтверждает менеджер. Данные обновлены {esc(seen)}.</div>
</div>
<script>
var HOTEL={json.dumps(slug)}, TENANT={json.dumps(tenant)},
    DATES={json.dumps(ru_date(o["date_from"], True) + " — " + ru_date(o["date_to"], True))};
document.getElementById('sb').onclick=function(){{
  var n=document.getElementById('nm').value.trim(), p=document.getElementById('ph').value.trim(),
      r=document.getElementById('rs'), b=this;
  if(n.length<2||p.replace(/\\D/g,'').length<10){{r.className='res err';r.textContent='Нужны имя и телефон — перезвоним.';return;}}
  b.disabled=true; r.className='res'; r.textContent='Отправляю…';
  fetch('/api/lead',{{method:'POST',headers:{{'Content-Type':'application/json'}},
    body:JSON.stringify({{tenant:TENANT,name:n,phone:p,hotel:HOTEL,dates:DATES,
      comment:'Срез: {esc(o["city"])}, {o["nights"]} ноч., {money(o["price"])}, предложение #'+{json.dumps(o["id"])},source:'site-slice'}})}})
   .then(function(x){{return x.json().then(function(j){{return {{ok:x.ok,j:j}};}});}})
   .then(function(o2){{
     if(o2.ok&&o2.j.ok){{r.className='res';r.textContent='Заявка принята. Менеджер свяжется в рабочее время.';}}
     else{{b.disabled=false;r.className='res err';r.textContent=(o2.j.detail||'Не получилось отправить — позвоните нам.');}}
   }}).catch(function(){{b.disabled=false;r.className='res err';r.textContent='Связь пропала — попробуйте ещё раз.';}});
}};
</script></body></html>'''


# ── CLI ───────────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug", required=True)
    ap.add_argument("--from", dest="d0")
    ap.add_argument("--to", dest="d1")
    a = ap.parse_args()
    t0 = time.time()
    st = collect(a.slug, a.d0, a.d1)
    print(json.dumps(st, ensure_ascii=False, indent=1))
    print(f"за {time.time()-t0:.0f} с", file=sys.stderr)


if __name__ == "__main__":
    main()
