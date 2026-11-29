#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Классический поиск туров: живые предложения из platform.db.

Роуты (подключаются в platform/app.py):
    GET /api/tours/facets            -> страны, курорты, города вылета, питание, звёзды, диапазон цен
    GET /api/tours/search            -> карточки под фильтры, постранично
    GET /api/tours/hotel?slug=...    -> один отель: все живые предложения по нему

Почему так:
  * берём только живые цены (source='sletat-live' за LIVE_DAYS дней) — «по запросу»
    на массовом направлении закрывает страницу, поэтому мёртвые офферы не показываем;
  * один отель в выдаче = его самое дешёвое предложение под выбранные фильтры
    (ROW_NUMBER по цене), иначе один отель занимает всю страницу;
  * цена в выдаче — за весь состав туристов, а не за человека: клиент сравнивает
    то, что заплатит целиком;
  * звёзды и рейтинг есть у всех отелей, по которым есть живые цены, поэтому
    фильтры по ним честные, а не «серые».
"""
import datetime as dt
import json
import os
import re
import sqlite3
import threading
from typing import Optional

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "platform.db")
LIVE_DAYS = 2                     # сколько суток назад проверяли цену
LIVE_SOURCES = ("sletat-live", "sletat", "tourvisor", "tourvisor-api")
SRC_SQL = "(" + ",".join("?" * len(LIVE_SOURCES)) + ")"
PAX_OPTIONS = [("2AD", "2 взрослых"), ("2AD+CHD", "2 взрослых + ребёнок"),
               ("2AD+2CHD", "2 взрослых + 2 детей"), ("1AD", "1 взрослый")]
PAX_VALUES = tuple(p for p, _ in PAX_OPTIONS)
MEALS = {"UAI": "ультра всё включено", "AI": "всё включено", "FB": "завтрак, обед, ужин",
         "HB": "завтрак и ужин", "BB": "завтрак", "RO": "без питания", "SC": "без питания"}
# Кэш facets: сами цифры фильтров считаются по всей базе ~10 с и на экране висят
# «Загружаем…». Держим 5 минут (IZZI_FACETS_TTL): цены за это время сдвигаются на рубли,
# а фильтры — нет. Ключ: состав туристов + страна + город вылета.
_FAC_CACHE = {}
_FAC_LOCK = threading.Lock()
_FAC_TTL = int(os.environ.get("IZZI_FACETS_TTL", "300"))
# Кэш выдачи: COUNT(DISTINCT h.id) по 205 тыс. офферов — 3 с на каждый заход.
# 60 секунд по одинаковому набору фильтров: цена в рублях за минуту не убежит,
# а человек не смотрит «Загружаем…» после каждого клика по фильтру.
_SEARCH_CACHE = {}
_SEARCH_LOCK = threading.Lock()
_SEARCH_TTL = int(os.environ.get("IZZI_SEARCH_TTL", "60"))
# сортировка применяется к внешнему SELECT, где столбцы уже без префикса таблицы
SORTS = {"price": "price ASC", "price_desc": "price DESC",
         "rating": "rating_sort DESC, price ASC", "stars": "stars_sort DESC, price ASC",
         "date": "date_from ASC, price ASC"}

router = APIRouter()


def _db():
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def _since():
    return (dt.datetime.now() - dt.timedelta(days=LIVE_DAYS)).isoformat(timespec="seconds")


def _photos(raw):
    try:
        v = json.loads(raw) if raw else []
    except Exception:
        v = []
    return [u for u in v if isinstance(u, str) and u.startswith("http")][:12]


def _stars(v):
    try:
        return int(str(v).strip()[0])
    except Exception:
        return 0


def _tag_list(smart):
    """'aqua,firstline' -> ('aqua','firstline'); мусор и повторы отбрасываем."""
    if not smart:
        return []
    out = []
    for t in re.split(r"[,\s]+", str(smart).strip()):
        t = t.strip().lower()
        if t and t not in out and re.match(r"^[a-z_]{2,16}$", t):
            out.append(t)
    return out[:8]


def _where(country=None, region=None, city=None, nights_min=None, nights_max=None,
           pax=None, stars=None, meals=None, price_min=None, price_max=None,
           date_from=None, date_to=None, smart=None, sea_max=None, beach=None,
           features=None, rate_min=None):
    """Общие условия для выдачи и для счётчика: одно место — один результат."""
    sql = [f"o.source IN {SRC_SQL}", "o.seen_at >= ?", "o.price > 0", "h.slug IS NOT NULL"]
    args = list(LIVE_SOURCES) + [_since()]
    if country:
        sql.append("h.country = ?")
        args.append(country)
    if region:
        sql.append("h.region = ?")
        args.append(region)
    if city and city != "any":
        sql.append("o.city = ?")
        args.append(city)
    if nights_min:
        sql.append("o.nights >= ?")
        args.append(int(nights_min))
    if nights_max:
        sql.append("o.nights <= ?")
        args.append(int(nights_max))
    if pax in PAX_VALUES:
        # Сборщики sletat и tourvisor ищут туры на двоих взрослых и состав не пишут:
        # пустой pax у них — это и есть 2AD, иначе половина живых цен выпадала из выдачи.
        if pax == "2AD":
            sql.append("(o.pax = '2AD' OR o.pax IS NULL)")
        else:
            sql.append("o.pax = ?")
            args.append(pax)
    if stars:
        nums = [int(s) for s in re.findall(r"\d", str(stars)) if s.isdigit()]
        if nums:
            sql.append("CAST(SUBSTR(TRIM(h.stars),1,1) AS INTEGER) IN (%s)" % ",".join("?" * len(nums)))
            args += nums
    if meals:
        items = [m.strip().upper() for m in str(meals).split(",") if m.strip()]
        if items:
            sql.append("UPPER(o.meal) IN (%s)" % ",".join("?" * len(items)))
            args += items
    if price_min:
        sql.append("o.price >= ?")
        args.append(int(price_min))
    if price_max:
        sql.append("o.price <= ?")
        args.append(int(price_max))
    if date_from:
        sql.append("o.date_from >= ?")
        args.append(date_from)
    if date_to:
        sql.append("o.date_from <= ?")
        args.append(date_to)
    # Наши умные фильтры: каждый выбранный тег — жёсткое «и», потому что клиент,
    # выбирая «с детьми» и «тихо», ждёт ровно это, а не «хоть что-то из двух».
    for t in _tag_list(smart):
        sql.append("EXISTS (SELECT 1 FROM hotel_tags ht WHERE ht.hotel_id = h.id"
                   " AND ht.tag = ? AND ht.score > 0)")
        args.append(t)
    # Линия пляжа: «до моря не дальше N метров». Клиент мыслит метрами, а не названиями линий,
    # поэтому фильтр задаётся числом, а подпись («1-я линия») делает фронт.
    if sea_max:
        try:
            sm = int(sea_max)
            sql.append("CAST(h.sea_distance AS INTEGER) > 0 AND CAST(h.sea_distance AS INTEGER) <= ?")
            args.append(sm)
        except (TypeError, ValueError):
            pass
    # Тип пляжа — из разбора описания (hotel_features), без улики значения нет вовсе.
    if beach:
        sql.append("EXISTS (SELECT 1 FROM hotel_features f WHERE f.hotel_id = h.id"
                   " AND f.feature = 'beach_type' AND f.value = ?)")
        args.append(beach)
    # Признаки из описания: own_beach, near_center, renovated.
    for f in [x.strip() for x in str(features or "").split(",") if x.strip()]:
        if f == "renovated":
            sql.append("EXISTS (SELECT 1 FROM hotel_features f WHERE f.hotel_id = h.id"
                       " AND f.feature = 'renovated_year')")
        elif re.match(r"^[a-z_]{3,24}$", f):
            sql.append("EXISTS (SELECT 1 FROM hotel_features f WHERE f.hotel_id = h.id"
                       " AND f.feature = ? AND f.value = '1')")
            args.append(f)
    # Оценка: у Слетата шкала 0–10, у нас в карточке показываем её же.
    if rate_min:
        try:
            sql.append("COALESCE(h.rate10, 0) >= ?")
            args.append(float(rate_min))
        except (TypeError, ValueError):
            pass
    return " AND ".join(sql), args


@router.get("/api/tours/facets")
def facets(pax: str = Query("2AD"), country: str = Query(None), city: str = Query(None)):
    """Что вообще можно выбрать: считается по живым ценам, чтобы не было пустых фильтров."""
    if pax not in PAX_VALUES:
        pax = "2AD"
    key = (pax, country or "", city or "")
    with _FAC_LOCK:
        hit = _FAC_CACHE.get(key)
    if hit and (dt.datetime.now() - hit[0]).total_seconds() < _FAC_TTL:
        return hit[1]
    # страны и города — всегда полные (иначе не переключиться); звёзды, питание, цена,
    # ночи и даты считаем под текущий выбор, чтобы цифры сходились с выдачей
    w_all, a_all = _where(pax=pax)
    # Страны считаем с учётом города вылета: иначе в «Куда» стоит 612, а выдача из Самары — 200,
    # и человек думает, что поиск потерял отели.
    w_c, a_c = _where(pax=pax, city=city)
    w, a = _where(pax=pax, country=country, city=city)
    con = _db()
    try:
        countries = [{"name": r["country"], "count": r["n"]} for r in con.execute(
            f"""SELECT h.country, COUNT(DISTINCT h.id) n FROM offers o JOIN hotels h ON h.id=o.hotel_id
                WHERE {w_c} GROUP BY h.country ORDER BY n DESC""", a_c)]
        regions = {}
        for r in con.execute(
                f"""SELECT h.country, h.region, COUNT(DISTINCT h.id) n FROM offers o
                    JOIN hotels h ON h.id=o.hotel_id WHERE {w} AND h.region IS NOT NULL
                    GROUP BY h.country, h.region ORDER BY n DESC""", a):
            regions.setdefault(r["country"], []).append({"name": r["region"], "count": r["n"]})
        cities = [{"name": r["city"], "count": r["n"]} for r in con.execute(
            f"""SELECT o.city, COUNT(*) n FROM offers o JOIN hotels h ON h.id=o.hotel_id
                WHERE {w_all} AND o.city IS NOT NULL GROUP BY o.city ORDER BY n DESC""", a_all)]
        meals = [{"code": r["meal"], "label": MEALS.get(r["meal"], r["meal"]), "count": r["n"]}
                 for r in con.execute(
                     f"""SELECT o.meal, COUNT(DISTINCT h.id) n FROM offers o JOIN hotels h ON h.id=o.hotel_id
                         WHERE {w} AND o.meal IS NOT NULL GROUP BY o.meal ORDER BY n DESC""", a)]
        stars = [{"stars": int(r["s"]), "count": r["n"]} for r in con.execute(
            f"""SELECT CAST(SUBSTR(TRIM(h.stars),1,1) AS INTEGER) s, COUNT(DISTINCT h.id) n
                FROM offers o JOIN hotels h ON h.id=o.hotel_id WHERE {w} AND h.stars IS NOT NULL
                GROUP BY s HAVING s BETWEEN 1 AND 5 ORDER BY s DESC""", a)]
        lo, hi = con.execute(
            f"""SELECT MIN(o.price), MAX(o.price) FROM offers o JOIN hotels h ON h.id=o.hotel_id
                WHERE {w}""", a).fetchone()
        nmin, nmax = con.execute(
            f"""SELECT MIN(o.nights), MAX(o.nights) FROM offers o JOIN hotels h ON h.id=o.hotel_id
                WHERE {w}""", a).fetchone()
        dmin, dmax = con.execute(
            f"""SELECT MIN(o.date_from), MAX(o.date_from) FROM offers o JOIN hotels h ON h.id=o.hotel_id
                WHERE {w}""", a).fetchone()
        try:
            smart = [{"tag": r["tag"], "label": r["label"] or r["tag"], "hint": r["what"] or "",
                      "count": r["n"]} for r in con.execute(
                f"""SELECT t.tag, i.label, i.what, COUNT(DISTINCT h.id) n
                    FROM offers o JOIN hotels h ON h.id = o.hotel_id
                    JOIN hotel_tags t ON t.hotel_id = h.id
                    LEFT JOIN tag_info i ON i.tag = t.tag
                    WHERE {w} AND t.score > 0 GROUP BY t.tag ORDER BY n DESC""", a)]
        except sqlite3.OperationalError:
            smart = []          # теги ещё не считали — поиск работает без них
        # Числа для новых фильтров: линии пляжа, тип пляжа, оценка, реновация.
        # Считаем от того же w, что и выдача, иначе цифра в фильтре врёт.
        def cnt(extra, extra_args=()):
            return con.execute(
                f"""SELECT COUNT(DISTINCT h.id) FROM offers o JOIN hotels h ON h.id=o.hotel_id
                    WHERE {w} AND {extra}""", list(a) + list(extra_args)).fetchone()[0]
        coast = []
        for label, m in (("1-я линия, до 200 м", 200), ("до 500 м", 500), ("до 1000 м", 1000)):
            n = cnt("CAST(h.sea_distance AS INTEGER) > 0 AND CAST(h.sea_distance AS INTEGER) <= ?", (m,))
            if n:
                coast.append({"label": label, "sea_max": m, "count": n})
        beaches = []
        try:
            for r in con.execute(
                    f"""SELECT f.value v, COUNT(DISTINCT h.id) n FROM offers o
                        JOIN hotels h ON h.id=o.hotel_id
                        JOIN hotel_features f ON f.hotel_id=h.id AND f.feature='beach_type'
                        WHERE {w} GROUP BY f.value ORDER BY n DESC""", a):
                beaches.append({"value": r["v"], "count": r["n"]})
            feat = []
            for f_name, label in (("own_beach", "свой пляж"), ("near_center", "близко к центру"),
                                  ("big_territory", "большая территория")):
                n = cnt("EXISTS (SELECT 1 FROM hotel_features f2 WHERE f2.hotel_id=h.id"
                        " AND f2.feature=? AND f2.value='1')", (f_name,))
                if n:
                    feat.append({"value": f_name, "label": label, "count": n})
            n = cnt("EXISTS (SELECT 1 FROM hotel_features f3 WHERE f3.hotel_id=h.id"
                    " AND f3.feature='renovated_year')")
            if n:
                feat.append({"value": "renovated", "label": "после реновации", "count": n})
        except sqlite3.OperationalError:
            beaches, feat = [], []
        rates = []
        for r_min in (7, 8, 9):
            n = cnt("COALESCE(h.rate10,0) >= ?", (r_min,))
            if n:
                rates.append({"rate_min": r_min, "count": n})
        result = {"ok": True, "pax": pax, "pax_options": [{"code": p, "label": l} for p, l in PAX_OPTIONS],
                  "smart": smart, "coast": coast, "beaches": beaches, "features": feat, "rates": rates,
                  "countries": countries, "regions": regions, "cities": cities, "meals": meals,
                  "stars": stars, "price": {"min": lo or 0, "max": hi or 0},
                  "nights": {"min": nmin or 5, "max": nmax or 14},
                  "dates": {"min": dmin, "max": dmax}, "ts": dt.datetime.now().isoformat(timespec="seconds")}
        with _FAC_LOCK:
            _FAC_CACHE[key] = (dt.datetime.now(), result)
        return result
    finally:
        con.close()


@router.get("/api/tours/search")
def search(country: Optional[str] = None, region: Optional[str] = None, city: Optional[str] = None,
           nights_min: Optional[int] = None, nights_max: Optional[int] = None,
           pax: str = Query("2AD"), stars: Optional[str] = None, meal: Optional[str] = None,
           price_min: Optional[int] = None, price_max: Optional[int] = None,
           date_from: Optional[str] = None, date_to: Optional[str] = None,
           smart: Optional[str] = None, sea_max: Optional[int] = None,
           beach: Optional[str] = None, features: Optional[str] = None,
           rate_min: Optional[float] = None,
           sort: str = Query("price"), offset: int = 0, limit: int = 12):
    if pax not in PAX_VALUES:
        pax = "2AD"
    limit = max(1, min(int(limit), 30))
    offset = max(0, int(offset))
    ckey = (country, region, city, nights_min, nights_max, pax, stars, meal, price_min, price_max,
            date_from, date_to, smart, sea_max, beach, features, rate_min, sort, offset, limit)
    with _SEARCH_LOCK:
        shot = _SEARCH_CACHE.get(ckey)
    if shot and (dt.datetime.now() - shot[0]).total_seconds() < _SEARCH_TTL:
        return shot[1]
    w, a = _where(country, region, city, nights_min, nights_max, pax, stars, meal,
                  price_min, price_max, date_from, date_to, smart, sea_max, beach,
                  features, rate_min)
    order = SORTS.get(sort, SORTS["price"])
    con = _db()
    try:
        total = con.execute(
            f"""SELECT COUNT(DISTINCT h.id) FROM offers o JOIN hotels h ON h.id=o.hotel_id
                WHERE {w}""", a).fetchone()[0]
        # сортировка по рейтингу/звёздам идёт через подставные поля окна stars_sort/rating_sort
        sql = f"""
            SELECT * FROM (
              SELECT h.id, h.slug, h.name, h.country, h.region, h.stars, h.rating, h.sea_distance,
                     h.rate10, h.review_count, h.ta_rate, h.ta_count, h.airport_km, h.rooms_count,
                     h.sletat_photos, h.media, o.price, o.meal, o.date_from, o.date_to,
                     o.nights, o.operator, o.city, o.pax, o.tour, o.room, o.flight, o.seen_at,
                     COALESCE(CAST(h.stars AS INTEGER), 0) stars_sort,
                     COALESCE(h.rating, 0) rating_sort,
                     ROW_NUMBER() OVER (PARTITION BY h.id ORDER BY o.price ASC) rn
              FROM offers o JOIN hotels h ON h.id = o.hotel_id WHERE {w}
            ) WHERE rn = 1 ORDER BY {order} LIMIT ? OFFSET ?"""
        rows = con.execute(sql, a + [limit, offset]).fetchall()
        tagmap = {}
        covermap = {}
        beachmap = {}
        thmap = {}
        ids = [r["id"] for r in rows]
        slugs = [r["slug"] for r in rows]
        if ids:
            iq = ",".join("?" * len(ids))
            # Обложку выбирает отдельный проход зрением: первое фото Слетата часто санузел.
            for r in con.execute(
                    f"""SELECT hotel_id, url FROM hotel_photos_ranked
                        WHERE hotel_id IN ({iq}) AND is_cover = 1""", ids):
                covermap[r["hotel_id"]] = r["url"]
            for r in con.execute(
                    f"""SELECT hotel_id, value FROM hotel_features
                        WHERE hotel_id IN ({iq}) AND feature = 'beach_type'""", ids):
                beachmap[r["hotel_id"]] = r["value"]
        if slugs:
            q = ",".join("?" * len(slugs))
            for r in con.execute(
                    f"""SELECT h.slug, t.tag, t.score FROM hotel_tags t JOIN hotels h ON h.id = t.hotel_id
                        WHERE h.slug IN ({q}) AND t.score > 0
                        ORDER BY t.score DESC, t.tag""", slugs):
                tagmap.setdefault(r["slug"], []).append(r["tag"])
            # Оценка «Топ Хотелс» — наша, по отзывам туристов, а не чужие бренды в подписи.
            for r in con.execute(
                    f"""SELECT slug, rating, review_count FROM tophotels
                        WHERE slug IN ({q}) AND rating > 0""", slugs):
                thmap[r["slug"]] = (round(float(r["rating"]), 1), r["review_count"] or None)
        items = []
        for r in rows:
            ph = _photos(r["sletat_photos"]) or _photos(r["media"])
            cover = covermap.get(r["id"])
            if cover:
                ph = [cover] + [u for u in ph if u != cover]
            items.append({
                "slug": r["slug"], "name": r["name"], "country": r["country"], "region": r["region"],
                "stars": _stars(r["stars"]), "rating": (round(float(r["rating"]), 1)
                                                        if r["rating"] is not None else None),
                # Оценка 0–10 с числом отзывов — то, за что цепляется глаз в сравнении.
                "rate10": (round(float(r["rate10"]), 1) if r["rate10"] else None),
                "review_count": r["review_count"] or None,
                "th_rate": (thmap.get(r["slug"]) or (None, None))[0],
                "th_count": (thmap.get(r["slug"]) or (None, None))[1],
                "airport_km": (int(r["airport_km"]) if r["airport_km"] else None),
                "rooms_count": r["rooms_count"] or None,
                "beach": beachmap.get(r["id"]),
                "sea_distance": r["sea_distance"], "photo": ph[0] if ph else None,
                "photos": ph[:4], "price": int(r["price"]), "currency": "RUB",
                "meal": r["meal"], "meal_label": MEALS.get(r["meal"], r["meal"] or ""),
                "date_from": r["date_from"], "date_to": r["date_to"], "nights": r["nights"],
                "operator": r["operator"], "city": r["city"], "pax": r["pax"] or "2AD",
                "seen_at": (r["seen_at"] or "")[:10], "tags": tagmap.get(r["slug"], [])[:5],
                "room": r["room"], "tour": r["tour"],
            })
        result = {"ok": True, "pax": pax, "total": total, "offset": offset, "limit": limit,
                  "shown": len(items), "has_more": offset + len(items) < total,
                  "items": items, "ts": dt.datetime.now().isoformat(timespec="seconds")}
        with _SEARCH_LOCK:
            if len(_SEARCH_CACHE) > 400:      # не растём бесконечно на чужих фильтрах
                _SEARCH_CACHE.clear()
            _SEARCH_CACHE[ckey] = (dt.datetime.now(), result)
        return result
    finally:
        con.close()


@router.get("/api/tours/hotel")
def hotel(slug: str, pax: str = Query("2AD")):
    """Все живые предложения одного отеля — для панели «подробнее»."""
    con = _db()
    try:
        h = con.execute("""SELECT id, slug, name, country, region, stars, rating, sea_distance,
                                  rate10, review_count, ta_rate, ta_count, airport_km, rooms_count,
                                  address, description, expert_desc, expert_who, expert_n,
                                  sletat_photos, media
                           FROM hotels WHERE slug=?""",
                        (slug,)).fetchone()
        if not h:
            return JSONResponse({"ok": False, "error": "отель не найден"}, status_code=404)
        # Обложка, выбранная зрением, идёт первой; удобства — из ответа оператора.
        ph = _photos(h["sletat_photos"]) or _photos(h["media"])
        try:
            cv = con.execute("SELECT url FROM hotel_photos_ranked WHERE hotel_id=? AND is_cover=1",
                             (h["id"],)).fetchone()
            if cv and cv["url"]:
                ph = [cv["url"]] + [u for u in ph if u != cv["url"]]
        except sqlite3.OperationalError:
            pass
        beach = None
        try:
            bv = con.execute("SELECT value FROM hotel_features WHERE hotel_id=?"
                             " AND feature='beach_type'", (h["id"],)).fetchone()
            beach = bv["value"] if bv else None
        except sqlite3.OperationalError:
            pass
        amenities = []
        try:
            for r in con.execute("SELECT category, item FROM hotel_amenities WHERE hotel_id=?"
                                 " ORDER BY category, item LIMIT 200", (h["id"],)):
                amenities.append({"category": r["category"], "item": r["item"]})
        except sqlite3.OperationalError:
            pass
        w = ["o.hotel_id = ?", f"o.source IN {SRC_SQL}", "o.seen_at >= ?", "o.price > 0"]
        a = [h["id"]] + list(LIVE_SOURCES) + [_since()]
        th_rate, th_count = None, None
        try:
            tr = con.execute("SELECT rating, review_count FROM tophotels WHERE slug=? AND rating > 0",
                             (h["slug"],)).fetchone()
            if tr:
                th_rate, th_count = round(float(tr["rating"]), 1), tr["review_count"] or None
        except sqlite3.OperationalError:
            pass
        if pax in PAX_VALUES:
            # в живых предложениях pax часто пустой — это и есть 2AD (как в /search)
            if pax == "2AD":
                w.append("(o.pax = '2AD' OR o.pax IS NULL)")
            else:
                w.append("o.pax = ?")
                a.append(pax)
        rows = con.execute(
            f"""SELECT price, meal, date_from, date_to, nights, operator, city, pax, room, tour,
                       flight FROM offers o WHERE {' AND '.join(w)}
                ORDER BY o.price ASC LIMIT 30""", a).fetchall()
        return {"ok": True, "hotel": {"slug": h["slug"], "name": h["name"], "country": h["country"],
                                      "region": h["region"], "stars": _stars(h["stars"]),
                                      "rating": (round(float(h["rating"]), 1) if h["rating"] is not None else None),
                                      "rate10": (round(float(h["rate10"]), 1) if h["rate10"] else None),
                                      "review_count": h["review_count"] or None,
                                      "th_rate": th_rate, "th_count": th_count,
                                      "airport_km": (int(h["airport_km"]) if h["airport_km"] else None),
                                      "rooms_count": h["rooms_count"] or None,
                                      "address": h["address"], "beach": beach,
                                      "sea_distance": h["sea_distance"],
                                      # операторы отдают текст с markdown-заголовками «##» — в панели они мусор
                                      "description": re.sub(r"(?m)^#{1,6}\s*", "",
                                                            (h["description"] or "")[:2500]).strip(),
                                      "expert_desc": h["expert_desc"] if "expert_desc" in h.keys() else None,
                                      "expert_who": h["expert_who"] if "expert_who" in h.keys() else None,
                                      "expert_n": h["expert_n"] if "expert_n" in h.keys() else None,
                                      "amenities": amenities,
                                      "photos": ph},
                "offers": [{"price": int(r["price"]), "meal": r["meal"],
                            "meal_label": MEALS.get(r["meal"], r["meal"] or ""),
                            "date_from": r["date_from"], "date_to": r["date_to"],
                            "nights": r["nights"], "operator": r["operator"], "city": r["city"],
                            "pax": r["pax"], "room": r["room"], "tour": r["tour"]} for r in rows],
                "count": len(rows)}
    finally:
        con.close()
