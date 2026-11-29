#!/usr/bin/env python3
"""Цены для первого экрана: собирает prices.json из выгрузок Tourvisor.

Источник — data/demand_*.json (реальные медианы и минимумы по странам,
7 ночей, двое взрослых). Ничего не выдумываем: если файла нет, страна
в prices.json не попадает.
"""
import json
import os
import glob
from datetime import datetime

ROOT = "/opt/hermes-izzi"
OUT = os.path.join(ROOT, "platform/static/tm-ocean/prices.json")

ALIASES = {
    "Египет": ["egypt", "eg", "egipet", "хургада", "hurghada", "шарм", "sharm", "red-sea"],
    "Турция": ["turkey", "tr", "turciya", "turtsiya", "antalya", "антaлья", "белек", "belek"],
    "ОАЭ": ["uae", "ae", "emirates", "dubai", "дубай", "оаэ"],
    "Таиланд": ["thailand", "th", "tailand", "таиланд", "пхукет", "phuket"],
    "Вьетнам": ["vietnam", "vn", "вьетнам", "нячанг", "nhatrang"],
    "Шри-Ланка": ["srilanka", "lk", "шри-ланка", "шриланка"],
}

MONTHS = {
    "01": "январь", "02": "февраль", "03": "март", "04": "апрель",
    "05": "май", "06": "июнь", "07": "июль", "08": "август",
    "09": "сентябрь", "10": "октябрь", "11": "ноябрь", "12": "декабрь",
}


def main():
    countries = {}
    month = ""
    checked = None
    for path in sorted(glob.glob(os.path.join(ROOT, "data/demand_*.json"))):
        try:
            d = json.load(open(path))
        except Exception:
            continue
        month = d.get("month") or month
        ts = d.get("checked_at")
        if ts:
            try:
                when = datetime.fromisoformat(ts)
            except ValueError:
                when = None
            if when and (checked is None or when > checked):
                checked = when
        for row in d.get("rows", []):
            name = row.get("country")
            if not name:
                continue
            cur = countries.get(name)
            if cur is None or row.get("min", 10**9) < cur["from"]:
                countries[name] = {
                    "name": name,
                    "from": int(row.get("min") or 0),
                    "median": int(row.get("median") or 0),
                    "nights": int(row.get("nights") or 7),
                }
            else:
                if row.get("median") and row["median"] < cur["median"]:
                    cur["median"] = int(row["median"])

    aliases = {}
    for name in countries:
        for a in ALIASES.get(name, []):
            aliases[a.lower()] = name

    mm = month[5:7] if len(month) >= 7 else ""
    payload = {
        "checked": checked.strftime("%-d %B %Y") if checked else "",
        "checked_short": checked.strftime("%-d %B") if checked else "",
        "month_label": MONTHS.get(mm, ""),
        "countries": countries,
        "aliases": aliases,
        "default": min(countries, key=lambda k: countries[k]["from"]) if countries else "",
    }
    # «21 ноября» по-русски
    if checked:
        ru = {"January": "января", "February": "февраля", "March": "марта", "April": "апреля",
              "May": "мая", "June": "июня", "July": "июля", "August": "августа",
              "September": "сентября", "October": "октября", "November": "ноября", "December": "декабря"}
        day = checked.strftime("%-d")
        mon = ru.get(checked.strftime("%B"), checked.strftime("%B"))
        payload["checked_short"] = f"{day} {mon}"
        payload["checked"] = f"{day} {mon} {checked.year}"
    json.dump(payload, open(OUT, "w"), ensure_ascii=False, indent=1)
    print("prices.json:", OUT, "| стран:", len(countries), "| на:", payload["checked_short"])
    for k, v in countries.items():
        print(" ", k, v["from"], "медиана", v["median"])


if __name__ == "__main__":
    main()
