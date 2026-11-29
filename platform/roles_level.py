"""Уровни Академии: кто какой доступ получает.

Правило владельца (23.11.2026):
  - новичок (бывш. ученик) — уровень «старт» и счётчик, PRO открыт пробно на 96 часов;
  - практик (бывш. ученик средней школы, ассистент) — оплаченный курс: СТАРТ и PRO;
  - эксперт (бывш. ученик высшей школы) — PRO и материалы эксперта;
  - менеджер и выше — курс открыт полностью, таймера нет;
  - владелец и директор — полный доступ, а не демо.

Источник роли — knowledge/roles.json (не память агента и не query-параметр).
"""
from __future__ import annotations

import json
import os
import time

ROLES = "/opt/hermes-izzi/knowledge/roles.json"
LOG = "/opt/hermes-izzi/platform/roles_unknown.log"


def _log_unknown(uid, role):
    """Ошибка конфигурации должна быть видна, а не превращаться в «ученика»."""
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s uid=%s роль=%r\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), uid, role))
    except Exception:
        pass

LEVEL_BY_ROLE = {
    "guest": 0,
    "client": 0,
    "student": 1,
    "assistant": 2,
    "expert": 2,
    "student_vak": 2,
    "manager": 3,
    "senior_manager": 3,
    "administrator": 3,
    "accountant": 3,
    "director": 4,
    "owner": 4,
    "service": 4,
}

# Ступени ученика (владелец 23.11.2026): новичок → практик → эксперт.
# Название берём по РОЛИ, а не по номеру уровня: у менеджера тоже уровень 3,
# и раньше в кабинете менеджер подписывался ученической ступенью.
LABEL_BY_ROLE = {
    "guest": "гость",
    "client": "клиент",
    "student": "новичок",
    "assistant": "практик",
    "student_vak": "практик",
    "expert": "эксперт",
    "manager": "менеджер",
    "senior_manager": "старший менеджер",
    "administrator": "администратор",
    "accountant": "бухгалтер",
    "director": "директор",
    "owner": "владелец",
    "service": "служебный",
}

NAMES = {
    0: "клиент",
    1: "новичок",
    2: "практик",
    3: "менеджер",
    4: "полный доступ",
}


def _people() -> dict:
    try:
        with open(ROLES, encoding="utf-8") as f:
            return json.load(f).get("люди", {})
    except Exception:
        return {}


def role_for(uid) -> str:
    """Роль ТОЛЬКО по точному Telegram id.

    Имя из авторизации убрано после ревью 25.11.2026: поиск по имени (в том числе по
    первому слову) отдавал роль тёзке, а одноимённые записи решались порядком обхода.
    Неизвестный id — это отсутствие роли, а не «гость по имени».
    """
    key = str(uid or "").strip()
    if not key.isdigit():
        if key:
            _log_unknown(key, "не id")
        return ""
    person = _people().get(key) or {}
    role = (person.get("роль") or "").strip()
    if not role:
        _log_unknown(key, "")
    return role


def level_for(uid) -> dict:
    role = role_for(uid)
    level = LEVEL_BY_ROLE.get(role) if role else 0
    if level is None:
        _log_unknown(uid, role)
        level = 0
    return {
        "uid": str(uid),
        "роль": role or "unknown",
        "уровень": level,
        "название": LABEL_BY_ROLE.get(role) or NAMES.get(level, "гость"),
        "полный": level >= 3,
    }


def can_grow_pet(uid) -> bool:
    """Питомец растёт только со второго уровня: ученик выбирает, но не растит."""
    return level_for(uid)["уровень"] >= 2
