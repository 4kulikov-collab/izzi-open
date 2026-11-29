#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Недорогие отели с аквапарком под лендинг FUN&SUN — из общей выдачи Слетата.

Ищем не по одному отелю, а по всему Египту: 4 города вылета × 3 состава
(2 взрослых / 2+1 / 2+2), ровно 7 ночей, ближайшие три недели. Из выдачи берём
только отели с аквапарком в названии и пишем в offers (source='sletat-live'),
чтобы лендинг и панель тура показывали живые цены.

  python3 ops/fs_broad.py                # все города и составы
  python3 ops/fs_broad.py --city Самара  # один город
"""
import argparse
import datetime as dt
import re
import sqlite3
import sys
import time

sys.path.insert(0, "/opt/hermes-izzi/platform")
import offers  # noqa: E402
import sletat  # noqa: E402

DB = "/opt/hermes-izzi/platform/platform.db"
TENANT = "turmarket"
PAXES = [("2AD", 0, None), ("2AD+CHD", 1, "8"), ("2AD+2CHD", 2, "8,5")]
AQUA = re.compile(r"aqua|water\s?park|аквапарк", re.I)
FALLBACK_AQUA = re.compile(r"mirette|triton|royal\s?star|sunny\s?days", re.I)
PAGESIZE = 3000


def log(msg):
    print(f"{dt.datetime.now():%H:%M:%S} {msg}", flush=True)


def search(city, kids, kidage, d0, d1, nights=7):
    """Одна выдача Слетата по стране без фильтра по отелю (+ вторая страница при необходимости)."""
    if not sletat._lock.acquire(timeout=1200):
        raise RuntimeError("Слетат занят")
    try:
        req = dict(timeout=120, s_hasTickets="true", currencyAlias="RUB", s_ticketsIncluded="true",
                   includeOilTaxesAndVisa=0, cityFromId=offers.CITY_ID[city],
                   countryId=offers.COUNTRY_EGYPT, s_adults=2, s_kids=kids,
                   s_nightsMin=nights, s_nightsMax=nights,
                   s_departFrom=d0.strftime("%d/%m/%Y"), s_departTo=d1.strftime("%d/%m/%Y"),
                   requestId=0, pageSize=10, pageNumber=1, updateResult=0)
        if kidage:
            req["s_kidsAges"] = kidage
        r = sletat._get("GetTours", **req)
        if r.get("IsError"):
            raise RuntimeError(f"отказ: {r.get('ErrorMessage')}")
        rid = (r.get("Data") or {}).get("requestId")
        if not rid:
            raise RuntimeError("нет requestId")
        deadline = time.time() + 150
        while time.time() < deadline:
            time.sleep(2)
            st = sletat._get("GetLoadState", requestId=rid).get("Data") or []
            if st and all(x.get("IsProcessed") for x in st):
                break
        rows, page = [], 1
        while page <= 3:
            data = sletat._get("GetTours", requestId=rid, updateResult=1,
                               pageSize=PAGESIZE, pageNumber=page)
            chunk = (data.get("Data") or {}).get("aaData") or []
            rows += chunk
            if len(chunk) < PAGESIZE:
                break
            page += 1
        return rows
    finally:
        sletat._lock.release()


def slug_for(sid, name):
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48]
    return f"{base}-{sid}" if base else f"sletat-{sid}"


def ensure_hotel(con, sid, name, stars, region):
    row = con.execute("SELECT id, slug, tenant_id FROM hotels WHERE sletat_hotel_id=? LIMIT 1",
                      (sid,)).fetchone()
    if row:
        return row["slug"]
    slug = slug_for(sid, name)
    con.execute(
        """INSERT INTO hotels(tenant_id, slug, name, country, region, stars, sletat_hotel_id, sletat_name)
           VALUES (?,?,?,?,?,?,?,?)""",
        (TENANT, slug, name, "Египет", region or "", stars or 0, sid, name))
    con.commit()
    return slug


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", action="append")
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--all", action="store_true",
                    help="брать все отели, а не только с аквапарком (нужно для тихих/семейных подборок)")
    ap.add_argument("--top", type=int, default=120, help="при --all: сколько самых дешёвых отелей на состав")
    ap.add_argument("--nights", default="7",
                    help="длительности через запятую или диапазон: 7 или 6,8,10 или 5-14")
    a = ap.parse_args()
    cities = a.city or [c for c, _ in offers.CITIES]
    nts = []
    for part in str(a.nights).split(","):
        part = part.strip()
        if "-" in part:
            lo, hi = part.split("-", 1)
            nts.extend(range(int(lo), int(hi) + 1))
        elif part:
            nts.append(int(part))
    nts = sorted(set(n for n in nts if 1 <= n <= 28))
    d0 = dt.date.today() + dt.timedelta(days=2)
    d1 = d0 + dt.timedelta(days=a.days)

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    total = 0
    for city in cities:
        for pax, kids, kidage, nn in [(p, k, ka, n) for (p, k, ka) in PAXES for n in nts]:
            t0 = time.time()
            try:
                rows = search(city, kids, kidage, d0, d1, nn)
            except Exception as e:  # noqa: BLE001
                log(f"{city} {pax} {nn}н: ошибка {type(e).__name__}: {e}")
                continue
            best = {}
            for x in rows:
                try:
                    name, region = str(x[7] or ""), str(x[19] or "")
                    m_st = re.match(r"\s*(\d+)", str(x[8] or ""))
                    stars = int(m_st.group(1)) if m_st else 0
                except IndexError:
                    continue
                if not a.all and not (AQUA.search(name) or FALLBACK_AQUA.search(name)):
                    continue
                o = offers.row_offer(x, city, kids_requested=bool(kids))
                if not o or o["nights"] != nn or o["pax"] != pax:
                    continue
                k = (o["hotel_sletat_id"], o["date_from"])
                if k not in best or o["price"] < best[k]["price"]:
                    best[k] = o
                    best[k]["_name"], best[k]["_stars"], best[k]["_region"] = name, stars, region
            by_hotel = {}
            for (sid, _d), o in best.items():
                by_hotel.setdefault(sid, []).append(o)
            if a.all and len(by_hotel) > a.top:
                # при --all держим объём под контролем: самые дешёвые отели на этот состав
                cheap = sorted(by_hotel.items(),
                               key=lambda kv: min(x["price"] for x in kv[1]))[:a.top]
                by_hotel = dict(cheap)
            saved = 0
            for sid, lst in by_hotel.items():
                slug = ensure_hotel(con, sid, lst[0]["_name"], lst[0]["_stars"], lst[0]["_region"])
                for o in lst:
                    o.pop("_name", None)
                    o.pop("_stars", None)
                    o.pop("_region", None)
                offers.save(slug, lst)
                saved += 1
            total += saved
            log(f"{city} {pax} {nn}н: {len(rows)} строк, отелей с аквапарком {saved}, "
                f"дат {len(best)}, {time.time() - t0:.0f} с")
    con.close()
    log(f"итого отелей обновлено: {total}")


if __name__ == "__main__":
    main()
