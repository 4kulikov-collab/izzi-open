#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Живая цена отеля через шлюз Слетата (module.sletat.ru) — основной источник.

Работает без учётной записи агентства: GetTours создаёт поисковый запрос,
GetLoadState показывает готовность операторов, GetTours?requestId&updateResult=1
отдаёт туры. Один поиск — 5..15 секунд, поэтому результат кешируем на 10 минут
и запускаем не больше одного поиска одновременно.

Поиск сужаем параметром hotels=<id отеля Слетата> — тогда в выдаче ровно один отель.

Проверка:
  python3 platform/sletat.py --slug empire-hotel-aqua-park-ex-the-three-corners-triton-empire-502 \
      --country Египет --date 2026-12-10 --nights 7
"""
import argparse
import datetime as dt
import json
import sqlite3
import sys
import threading
import time
import urllib.parse
import urllib.request

BASE = "https://module.sletat.ru/Main.svc"
PROXY = "http://127.0.0.1:3128"
DB = "/opt/hermes-izzi/platform/platform.db"
CITY_FROM = 1271  # Самара
COUNTRY_IDS = {"Египет": 40, "Турция": 119, "Таиланд": 101, "ОАЭ": 143,
               "Мальдивы": 121, "Шри-Ланка": 138}
TTL = 600
LIVE_SLICE = 6  # сколько предложений кладём в кеш из живого запроса: база, другой номер,
                # другое питание, другой рейс и две ближайшие по цене — этого хватает,
                # чтобы ступени карточки считались, а кеш не распухал от всех рейсов выдачи
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
_lock = threading.Lock()
_cache = {}


def _get(method, timeout=120, **params):
    qs = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    req = urllib.request.Request(f"{BASE}/{method}?{qs}", headers={
        "User-Agent": UA, "Referer": "https://sletat.ru/",
        "Accept": "application/json, text/plain, */*"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}))
    with opener.open(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
    return json.loads(raw)[f"{method}Result"]


def sletat_id(slug):
    """id отеля Слетата по нашему slug (колонка hotels.sletat_hotel_id)."""
    c = sqlite3.connect(DB)
    try:
        row = c.execute("select sletat_hotel_id from hotels where slug=? and sletat_hotel_id is not null",
                        (slug,)).fetchone()
    except sqlite3.OperationalError:
        return None
    finally:
        c.close()
    return row[0] if row else None


def _quote(sl_id, country, date_from, nights, adults, tries=2):
    cid = COUNTRY_IDS.get(country or "")
    if not cid:
        return {"error": f"для страны «{country}» живого поиска нет"}
    d0 = dt.date.fromisoformat(date_from)
    for attempt in range(tries):
        r = _get("GetTours", s_hasTickets="true", currencyAlias="RUB", s_ticketsIncluded="true",
                 includeOilTaxesAndVisa=0, cityFromId=CITY_FROM, countryId=cid, hotels=str(sl_id),
                 s_adults=adults, s_kids=0, s_nightsMin=nights, s_nightsMax=nights,
                 s_departFrom=d0.strftime("%d/%m/%Y"), s_departTo=d0.strftime("%d/%m/%Y"),
                 requestId=0, pageSize=10, pageNumber=1, updateResult=0)
        if r.get("IsError"):
            return {"error": "Оператор не принял запрос — попробуйте через минуту."}
        rid = (r.get("Data") or {}).get("requestId")
        if not rid:
            return {"error": "Оператор не принял запрос — попробуйте через минуту."}
        deadline = time.time() + 40
        ready = False
        while time.time() < deadline:
            time.sleep(1.6)
            st = _get("GetLoadState", requestId=rid).get("Data") or []
            if st and all(s.get("IsProcessed") for s in st):
                ready = True
                break
        data = _get("GetTours", requestId=rid, updateResult=1, pageSize=2500, pageNumber=1)
        rows = (data.get("Data") or {}).get("aaData") or []
        pairs = []
        for x in rows:
            t = _parse(x)
            if (t["hotel_id"] == sl_id and t["date_from"] == d0.strftime("%d.%m.%Y")
                    and t["nights"] == nights):
                pairs.append((t, x))
        tours = [t for t, _ in pairs]
        if tours:
            best = min(tours, key=lambda x: x["price"])
            return {"price": best["price"], "operator": best["operator"], "tour_name": best["name"],
                    "date": date_from, "nights": nights, "adults": adults,
                    "meal": best["meal"], "stars": best["stars"], "offers": len(tours),
                    "room": best["room"],
                    "checked_at": dt.datetime.now().strftime("%H:%M"),
                    "_rows": [x for _, x in pairs]}
        if ready and attempt == tries - 1:
            break
        time.sleep(1.5)
    return {"error": "На эти даты у операторов нет этого отеля — попробуйте соседнюю дату."}


def _parse(row):
    return {"hotel_id": row[3], "hotel": row[7], "stars": row[8], "room": row[9], "meal": row[10],
            "date_from": row[12], "nights": row[14], "price": row[42] if isinstance(row[42], (int, float)) else 0,
            "operator": row[18], "resort": row[19], "name": row[6],
            "hotel_id_src": str(row[0])}


def _cache_from_rows(slug, rows, adults, city_hint="Самара"):
    """Живой ответ оператора → кеш offers (без повторного запроса к оператору).

    Зачем: каждый клик «уточнить цену» — это 5..20 секунд у оператора. Раньше ответ
    показывали и выбрасывали, и следующая дата стоила ещё один живой запрос.
    Теперь то, что оператор уже посчитал, ложится в кеш тем же путём, что и ночной
    сбор (offers.save), поэтому карточка и чужие даты считаются по свежим строкам.

    Город берём из запроса, а не из row[33]: там не город вылета, а служебное поле,
    которое приходит константой «Москва» (проверено 25.11.2026: 730 строк по вылету
    из Самары, r[33] у всех «Москва», а в имени тура — KUF, то есть Курумоч).
    """
    try:
        import offers as O
        items = []
        for r in rows:
            p = O.row_offer(r, city_hint)
            if not p:
                continue
            if p["pax"] == "2AD":
                p["pax"] = f"{adults}AD"      # поиск шёл на adults взрослых, без детей
            items.append(p)
        if not items:
            return {"saved": 0, "note": "строки не разобрались"}
        # В ключе кеша нет рейса: две цены на один и тот же номер (разные рейсы, разное время)
        # попадают в одну строку, и вторая перезаписывает первую. Поэтому по каждому номеру
        # оставляем самую дешёвую — иначе карточка покажет не минимум, а ту, что записалась
        # последней (проверено 25.11.2026: 6 строк на срез сворачивались в 2, цена росла
        # с 171 894 до 172 211 ₽).
        cheapest = {}
        for p in items:
            k = (p["room"], p["meal"], p["operator"], p["pax"])
            if k not in cheapest or p["price"] < cheapest[k]["price"]:
                cheapest[k] = p
        items = list(cheapest.values())
        keep = O.select_slice(items, LIVE_SLICE)
        st = O.save(slug, keep)
        return {"saved": st["added"] + st["updated"], "new": st["added"],
                "kept": len(keep), "found": len(items)}
    except Exception as e:  # noqa: BLE001 — кеш не должен ломать показ цены
        print(f"live-cache: {type(e).__name__}: {e}", file=sys.stderr)
        return {"saved": 0, "note": f"ошибка записи: {type(e).__name__}"}


def quote(slug, country, date_from, nights=7, adults=2):
    key = f"{slug}|{date_from}|{nights}|{adults}"
    hit = _cache.get(key)
    if hit and time.time() - hit["at"] < TTL:
        return dict(hit["value"], cached=True)
    sl_id = sletat_id(slug)
    if not sl_id:
        return {"error": "нет_sletat_id"}
    if not _lock.acquire(timeout=60):
        return {"error": "Сейчас считаю другую цену — попробуйте через полминуты."}
    try:
        res = _quote(sl_id, country, date_from, nights, adults)
    except Exception as e:  # noqa: BLE001
        res = {"error": f"поиск не удался: {type(e).__name__}"}
    finally:
        _lock.release()
    rows = res.pop("_rows", [])
    if res.get("price"):
        res["cache"] = _cache_from_rows(slug, rows, adults)
        _cache[key] = {"at": time.time(), "value": res}
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug", required=True)
    ap.add_argument("--country", default="Египет")
    ap.add_argument("--date", required=True)
    ap.add_argument("--nights", type=int, default=7)
    ap.add_argument("--adults", type=int, default=2)
    a = ap.parse_args()
    t0 = time.time()
    print(json.dumps(quote(a.slug, a.country, a.date, a.nights, a.adults), ensure_ascii=False, indent=1))
    print(f"за {time.time() - t0:.0f} с", file=sys.stderr)


if __name__ == "__main__":
    main()
