"""Наполнение мини-CRM конфигурацией: бренды из ../tenants.json + рабочая воронка.

Скрипт идемпотентен: повторный запуск ничего не дублирует и не перезаписывает.
Демо-сделки НЕ создаются — только структура (воронка и этапы), чтобы пустая база
не выглядела сломанной. Дела создаются через API (см. test_crm.py).

    python3 crm/seed.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import db  # noqa: E402

TENANTS_JSON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tenants.json")

# Стандартная воронка турагентства: от нового обращения до оплаты.
STAGES = [
    {"name": "Новое обращение", "kind": "open"},
    {"name": "Квалификация", "kind": "open"},
    {"name": "Подбор вариантов", "kind": "open"},
    {"name": "Предложение отправлено", "kind": "open"},
    {"name": "Бронь / предоплата", "kind": "open"},
    {"name": "Оплачено", "kind": "won"},
    {"name": "Отказ", "kind": "lost"},
]


def seed_tenant(tenant_id: str, name: str | None = None) -> None:
    db.ensure_tenant(tenant_id, name)
    try:
        db.default_funnel(tenant_id)
        print(f"  {tenant_id}: воронка уже есть, пропускаю")
        return
    except db.CrmError:
        pass
    f = db.create_funnel(tenant_id, "Новые обращения", STAGES, is_default=True)
    print(f"  {tenant_id}: создана воронка «{f['name']}» ({len(f['stages'])} этапов)")


def main() -> int:
    db.init()
    print(f"база: {db.DB_PATH}")

    ids: list[str] = []
    if os.path.exists(TENANTS_JSON):
        with open(TENANTS_JSON, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        for tid, body in data.items():
            seed_tenant(tid, body.get("name"))
            ids.append(tid)
    else:
        print(f"  нет {TENANTS_JSON} — бренды не подтянулись")

    seed_tenant("crm-test", "Проверочный бренд")
    print("готово")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
