#!/usr/bin/env python3
"""Реальные цены одного отеля из API Tourvisor по всему окну продаж.

Зачем: карточка отеля должна показывать не «случайную» цену из кеша, а честную
цену за конкретные даты и число ночей. Tourvisor отдаёт список туров по отелю:
дата вылета, ночей, оператор, питание, размещение, цена.

Ограничение API: dateTo не дальше 27 дней от dateFrom, поэтому окно режем на
шаги по --step дней (по умолчанию 20).

  python3 ops/tv_scan.py --hotel amwaj --from 2026-11-29 --to 2027-10-15 \
      --nights-from 6 --nights-to 14 --departure 7 --adults 2 \
      --out data/amwaj_prices.json

Код выхода 0 — прошли всё окно; 2 — часть окон пустая (это нормально: сезон
ещё не в продаже), в файл пишется поле empty_windows.
"""
import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ENV = "/opt/hermes-izzi/.hermes/.env"
BASE = "https://api.tourvisor.ru/search/api/v1"


def key():
    for line in open(ENV, encoding="utf-8"):
        if line.startswith("TOURVISOR_JWT="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("нет TOURVISOR_JWT")


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(path, k, timeout=120):
    req = urllib.request.Request(BASE + path, headers={"Authorization": "Bearer " + k})
    with OPENER.open(req, timeout=timeout) as f:
        return json.loads(f.read())


def search(k, dep, country, dfrom, dto, nfrom, nto, adults):
    q = {"departureId": dep, "countryId": country, "dateFrom": dfrom, "dateTo": dto,
         "nightsFrom": nfrom, "nightsTo": nto, "adults": adults,
         "currency": "RUB", "onlyCharter": "false"}
    r = get("/tours/search?" + urllib.parse.urlencode(q), k)
    return r.get("searchId")


def wait_result(k, sid, tries=14, pause=4):
    for _ in range(tries):
        time.sleep(pause)
        try:
            d = get(f"/tours/search/{sid}?limit=2000", k)
        except urllib.error.HTTPError:
            continue
        if d:
            return d
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hotel", required=True, help="подстрока имени отеля, напр. amwaj")
    ap.add_argument("--country", type=int, default=1, help="Египет = 1")
    ap.add_argument("--departure", type=int, default=7, help="Самара = 7")
    ap.add_argument("--from", dest="dfrom", required=True)
    ap.add_argument("--to", dest="dto", required=True)
    ap.add_argument("--nights-from", type=int, default=6)
    ap.add_argument("--nights-to", type=int, default=14)
    ap.add_argument("--adults", type=int, default=2)
    ap.add_argument("--step", type=int, default=20, help="шаг окна в днях, не больше 27")
    ap.add_argument("--out", default="/opt/hermes-izzi/data/tv_scan.json")
    args = ap.parse_args()

    k = key()
    d0 = dt.date.fromisoformat(args.dfrom)
    d1 = dt.date.fromisoformat(args.dto)
    want = args.hotel.lower()

    tours, hotels, windows, empty = [], {}, 0, []
    cur = d0
    while cur <= d1:
        end = min(cur + dt.timedelta(days=args.step), d1)
        windows += 1
        sid = None
        try:
            sid = search(k, args.departure, args.country, str(cur), str(end),
                         args.nights_from, args.nights_to, args.adults)
        except urllib.error.HTTPError as e:
            print(f"{cur}..{end}: API {e.code} {e.read()[:80]!r}", file=sys.stderr)
        data = wait_result(k, sid) if sid else []
        got = 0
        for h in data:
            if want not in (h.get("name") or "").lower():
                continue
            hid = h.get("id")
            hotels[hid] = {"id": hid, "name": h.get("name"), "category": h.get("category"),
                           "region": (h.get("region") or {}).get("name"),
                           "rating": h.get("rating"), "seaDistance": h.get("seaDistance")}
            for t in h.get("tours") or []:
                tours.append({
                    "hotel_id": hid,
                    "date": t.get("date"),
                    "nights": t.get("nights"),
                    "price": t.get("price"),
                    "operator": ((t.get("operator") or {}).get("russianName")
                                 or (t.get("operator") or {}).get("name")),
                    "meal": (t.get("meal") or {}).get("name") or t.get("meal"),
                    "placement": t.get("placement"),
                    "adults": t.get("adults"),
                    "childs": t.get("childs"),
                })
                got += 1
        if not got:
            empty.append([str(cur), str(end)])
        print(f"{cur}..{end}: отелей в выдаче {len(data)}, туров отеля {got}", flush=True)
        cur = end + dt.timedelta(days=1)

    out = {"checked_at": dt.datetime.now().isoformat(timespec="seconds"),
           "from": args.dfrom, "to": args.dto,
           "nights": [args.nights_from, args.nights_to],
           "departure_id": args.departure, "adults": args.adults,
           "windows": windows, "empty_windows": empty,
           "hotels": list(hotels.values()), "tours": tours}
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    json.dump(out, open(args.out, "w"), ensure_ascii=False, indent=1)
    print(f"\nитог: туров {len(tours)}, отелей {len(hotels)}, окон {windows}, пустых {len(empty)}")
    print("файл:", args.out)
    return 0 if len(empty) < windows else 2


if __name__ == "__main__":
    sys.exit(main())
