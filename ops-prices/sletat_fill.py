#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Наполнение витрины ценами «от» из шлюза Слетата.

Берёт выдачу по курорту и нескольким окнам дат, для каждого отеля находит
минимальную цену и записывает наблюдение в offers + price_history (source='sletat').

Пример:
  python3 ops/sletat_fill.py --cities 1592,1642 --label Хургада-Шарм --windows 4
"""
import argparse
import datetime as dt
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import date, timedelta

sys.path.insert(0, "/opt/hermes-izzi/ops")
import sletat_probe as sp  # noqa: E402

DB = "/opt/hermes-izzi/platform/platform.db"
TENANT = "turmarket"


def log(msg):
    print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def window_tours(country_id, city_id, d0, days, nmin, nmax, tries=3):
    for attempt in range(tries):
        try:
            r = sp._get("GetTours", s_hasTickets="true", currencyAlias="RUB", s_ticketsIncluded="true",
                        includeOilTaxesAndVisa=0, cityFromId=1271, countryId=country_id,
                        cities=str(city_id) if city_id else None,
                        s_adults=2, s_kids=0, s_nightsMin=nmin, s_nightsMax=nmax,
                        s_departFrom=d0.strftime("%d/%m/%Y"),
                        s_departTo=(d0 + timedelta(days=days)).strftime("%d/%m/%Y"),
                        requestId=0, pageSize=10, pageNumber=1, updateResult=0)
            if r.get("IsError"):
                log(f"  ! запрос не принят: {r.get('ErrorMessage')}")
                time.sleep(5 * (attempt + 1))
                continue
            rid = (r.get("Data") or {}).get("requestId")
            sp.wait_ready(rid, 150)
            data = sp.fetch(rid)
            rows = data.get("aaData") or []
            return [sp.parse_tour(x) for x in rows], data.get("hotelsCount") or 0
        except Exception as e:  # noqa: BLE001
            log(f"  ! попытка {attempt + 1}: {type(e).__name__} {str(e)[:120]}")
            time.sleep(8 * (attempt + 1))
    return [], 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--country-id", type=int, default=40)
    ap.add_argument("--cities", default="")
    ap.add_argument("--label", default="")
    ap.add_argument("--windows", type=int, default=4)
    ap.add_argument("--start", default="")
    ap.add_argument("--nights", default="5-15")
    a = ap.parse_args()

    nmin, nmax = (int(x) for x in a.nights.split("-"))
    d0 = date.fromisoformat(a.start) if a.start else date.today() + timedelta(days=1)
    cities = [int(x) for x in a.cities.split(",") if x.strip()] or [0]

    con = sqlite3.connect(DB, timeout=60)
    con.execute("PRAGMA busy_timeout=60000")
    ids = {r[0]: r[1] for r in con.execute(
        "select sletat_hotel_id, id from hotels where tenant_id=? and sletat_hotel_id is not null", (TENANT,))}
    log(f"=== {a.label or a.cities}: {a.windows} окон по 14 дней от {d0}; связано отелей в базе {len(ids)}")

    best = {}
    seen_hotels = set()
    for cid in cities:
        for i in range(a.windows):
            w0 = d0 + timedelta(days=14 * i)
            tours, nh = window_tours(a.country_id, cid, w0, 13, nmin, nmax)
            in_base = 0
            for t in tours:
                seen_hotels.add(t["hotel_id"])
                hid = ids.get(t["hotel_id"])
                if not hid:
                    continue
                in_base += 1
                cur = best.get(t["hotel_id"])
                if not cur or t["price"] < cur["price"]:
                    best[t["hotel_id"]] = dict(t, hotel_row=hid)
            log(f"  окно {w0}..{w0 + timedelta(days=13)}: туров {len(tours)}, отелей в выдаче {nh}, "
                f"из них наших {in_base}")

    ts = dt.datetime.now().isoformat(timespec="seconds")
    written = 0
    for sl_id, t in best.items():
        d_from = dt.datetime.strptime(t["date_from"], "%d.%m.%Y").date()
        d_to = dt.datetime.strptime(t["date_to"], "%d.%m.%Y").date()
        con.execute(
            "INSERT INTO offers(tenant_id, hotel_id, operator, date_from, date_to, nights, meal, room, "
            "price, source, seen_at, city) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (TENANT, t["hotel_row"], t["operator"], d_from.isoformat(), d_to.isoformat(), t["nights"],
             t["meal"], t["room"], int(t["price"]), "sletat", ts,
             (t.get("city_from") or "Самара").strip() or "Самара"))
        con.execute("INSERT INTO price_history(tenant_id, hotel_id, operator, price, seen_at) VALUES(?,?,?,?,?)",
                    (TENANT, t["hotel_row"], t["operator"], int(t["price"]), ts))
        written += 1
    con.commit()

    priced = con.execute(
        "SELECT count(DISTINCT h.id) FROM hotels h JOIN offers o ON o.hotel_id=h.id AND o.tenant_id=h.tenant_id "
        "WHERE h.tenant_id=? AND o.seen_at>=datetime('now','-24 hours') AND h.sletat_hotel_id is not null",
        (TENANT,)).fetchone()[0]
    log(f"ИТОГ {a.label}: записано цен {written}, отелей Слетата в выдаче {len(seen_hotels)}, "
        f"наших с ценой за 24 ч {priced}")
    if best:
        lo = min(best.items(), key=lambda kv: kv[1]["price"])
        log(f"  минимум: {lo[1]['price']} ₽ — {lo[1]['hotel'][:40]} на {lo[1]['date_from']} "
            f"({lo[1]['nights']} ночей, {lo[1]['operator']})")
    con.close()


if __name__ == "__main__":
    main()
