#!/usr/bin/env python3
"""Живая цена по одному отелю: спрашиваем операторов прямо сейчас, а не берём из кеша.

Зачем: в базе лежит цена «от» на ближайшие даты, но у человека свои даты.
Кнопка «уточнить цену» на странице отеля вызывает этот модуль: он запускает
поиск Турвизора по стране и вылету из Самары, ждёт выдачу и вытаскивает нужный отель.

Особенности:
  - поиск по одному отелю API не умеет, ищем по стране и фильтруем по hotel id;
  - один поиск — от 5 до 20 секунд, поэтому результат кладём в кеш на 10 минут;
  - одновременно идёт не больше одного поиска (лимит оператора 120 запросов/мин).

Проверка:
  python3 platform/live.py --hotel 502 --country Египет --date 2026-12-05 --nights 7
"""
import argparse
import datetime as dt
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://api.tourvisor.ru/search/api/v1"
ENV = "/opt/hermes-izzi/.hermes/.env"
DEPARTURE = 7  # Самара
COUNTRY_IDS = {"Египет": 1, "Таиланд": 2, "Турция": 4, "Мальдивы": 8, "ОАЭ": 9, "Шри-Ланка": 12}
TTL = 600
_lock = threading.Lock()
_cache = {}


def token():
    with open(ENV, encoding="utf-8") as f:
        for line in f:
            if line.startswith("TOURVISOR_JWT="):
                return line.split("=", 1)[1].strip()
    raise RuntimeError("нет TOURVISOR_JWT")


def _get(path, key, timeout=60):
    req = urllib.request.Request(f"{BASE}{path}", headers={"Authorization": f"Bearer {key}"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read())


def _search(key, country_id, date_from, nights, adults):
    q = {"departureId": DEPARTURE, "countryId": country_id,
         "dateFrom": date_from, "dateTo": date_from,
         "nightsFrom": nights, "nightsTo": nights,
         "adults": adults, "currency": "RUB", "onlyCharter": "false"}
    return _get("/tours/search?" + urllib.parse.urlencode(q), key).get("searchId")


def _poll(key, search_id, deadline):
    """Пока оператор считает — спрашиваем раз в 3 секунды; отдаём первый непустой ответ."""
    while time.time() < deadline:
        time.sleep(3)
        try:
            data = _get(f"/tours/search/{search_id}?limit=500", key)
        except Exception:
            continue
        if isinstance(data, list) and data:
            return data
    return []


def quote(hotel_tv_id, country, date_from, nights=7, adults=2):
    """Цена конкретного отеля на даты. Возвращает dict или {'error': ...}."""
    key = f"{hotel_tv_id}|{date_from}|{nights}|{adults}"
    hit = _cache.get(key)
    if hit and time.time() - hit["at"] < TTL:
        return dict(hit["value"], cached=True)

    cid = COUNTRY_IDS.get(country or "")
    if not cid:
        return {"error": f"для страны «{country}» живого поиска нет"}
    try:
        dt.date.fromisoformat(date_from)
    except Exception:
        return {"error": "дата в формате 2026-12-05"}

    acquired = _lock.acquire(timeout=70)
    try:
        key_tok = token()
        sid = _search(key_tok, cid, date_from, nights, adults)
        if not sid:
            return {"error": "Оператор не принял запрос — попробуйте через минуту."}
        hotels = _poll(key_tok, sid, time.time() + 45)
    except Exception as e:  # noqa: BLE001
        return {"error": f"поиск не удался: {type(e).__name__}"}
    finally:
        if acquired:
            _lock.release()

    me = next((h for h in hotels if str(h.get("id")) == str(hotel_tv_id)), None)
    if not me:
        return {"error": "На эти даты у операторов нет этого отеля — попробуйте соседнюю дату."}
    tours = sorted(me.get("tours") or [], key=lambda x: x.get("price") or 10 ** 9)
    best = tours[0] if tours else {}
    value = {
        "price": me.get("price") or best.get("price"),
        "operator": ((best.get("operator") or {}).get("russianName")
                     or (best.get("operator") or {}).get("name") or ""),
        "tour_name": best.get("name") or "",
        "date": date_from, "nights": nights, "adults": adults,
        "offers": len(tours),
        "checked_at": dt.datetime.now().strftime("%H:%M"),
    }
    _cache[key] = {"at": time.time(), "value": value}
    return value


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hotel", required=True, type=int, help="номер отеля в Турвизоре")
    ap.add_argument("--country", default="Египет")
    ap.add_argument("--date", required=True)
    ap.add_argument("--nights", type=int, default=7)
    ap.add_argument("--adults", type=int, default=2)
    a = ap.parse_args()
    t0 = time.time()
    print(json.dumps(quote(a.hotel, a.country, a.date, a.nights, a.adults),
                     ensure_ascii=False, indent=1))
    print(f"за {time.time() - t0:.0f} с", file=sys.stderr)


if __name__ == "__main__":
    main()
