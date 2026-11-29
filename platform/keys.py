#!/usr/bin/env python3
"""Ключи доступа людей к инструментам TravelHub63 (расширение, платформа).

Смысл: право выдаётся человеку, а не устройству. Ключ живёт в расширении/на телефоне,
отзыв — одна запись в базе, и ключ гаснет мгновенно везде, где он есть.

Хранится только хеш ключа. Сам ключ показывается один раз при выдаче.
"""
import hashlib
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

DB_PATH = os.environ.get("KEYS_DB", "/opt/hermes-izzi/platform/keys.db")
ROLES_JSON = os.environ.get("ROLES_JSON", "/opt/hermes-izzi/knowledge/roles.json")

# Кто что видит в расширении. Уровень берём из knowledge/roles.json, а не из воздуха:
# ключ без роли не даёт ни наценки, ни сбора данных, ни питомца.
RANK = {"owner": 5, "director": 4, "senior_manager": 4, "deputy": 4, "manager": 3,
        "marketer": 3, "finance": 3, "assistant": 2, "student": 2, "client": 1,
        "freelancer": 1, "none": 0}
MIN_RANK = 3  # с уровня менеджера

# Роли можно совмещать (владелец 26.11.2026): «менеджер + маркетолог» и любые другие
# пары. Права при совмещении складываются, а не усредняются, поэтому в базе и в
# roles.json роль хранится строкой через плюс: "manager+marketer".

# Запасное сопоставление, если человек в roles.json ещё не заведён.
ROLE_ALIASES = {"менеджер": "manager", "старший менеджер": "senior_manager",
                "директор": "director", "владелец": "owner", "ученик": "student",
                "новичок": "student", "практик": "assistant", "эксперт": "expert",
                "маркетолог": "marketer", "финансист": "finance"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS access_keys (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person TEXT NOT NULL,
  label TEXT,
  token_prefix TEXT NOT NULL,
  token_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  last_used_at TEXT,
  revoked_at TEXT,
  revoked_reason TEXT,
  role TEXT
);
CREATE INDEX IF NOT EXISTS idx_keys_person ON access_keys(person);

-- Код доступа: расширение (или кабинет) показывает короткий код, человек присылает
-- его Иззи в Telegram, и только после этого выдаётся ключ. Право привязано к человеку
-- и его ролям, а не к устройству: чужой код бесполезен без чужого Telegram.
CREATE TABLE IF NOT EXISTS access_codes (
  code TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  used_at TEXT,
  key_id INTEGER,
  person TEXT,
  role TEXT,
  source TEXT
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")


def connect(db_path: str | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(db_path or DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    # Старые базы живут без колонки role — добавляем на ходу, данные не теряются.
    cols = {r[1] for r in con.execute("PRAGMA table_info(access_keys)")}
    if "role" not in cols:
        con.execute("ALTER TABLE access_keys ADD COLUMN role TEXT")
        con.commit()
    return con


def _norm(s: str) -> str:
    return (s or "").strip().lower().replace("\u0451", "\u0435")


def roles_for(person: str) -> list[str]:
    """Все роли человека из knowledge/roles.json: «роли» списком или одна «роль».

    Пусто — значит прав нет: роль не выдумываем.
    """
    try:
        data = json.load(open(ROLES_JSON, encoding="utf-8"))
    except Exception:
        return []
    want = _norm(person)
    for rec in (data.get("\u043b\u044e\u0434\u0438") or {}).values():
        name = _norm(rec.get("\u0438\u043c\u044f"))
        if name and (name == want or name.split()[0] == want.split()[0]):
            got = rec.get("\u0440\u043e\u043b\u0438") or rec.get("\u0440\u043e\u043b\u044c") or ""
            if isinstance(got, str):
                got = re.split(r"[,+/]", got)
            return [str(r).strip() for r in got if str(r).strip()]
    alias = ROLE_ALIASES.get(want)
    return [alias] if alias else []


def role_for(person: str) -> str:
    """Роль человека строкой; при совмещении — через плюс: manager+marketer."""
    return "+".join(roles_for(person)) or "none"


def level_of(role: str) -> dict:
    """Что разрешено роли в расширении. Совмещение ролей — права складываются."""
    parts = [p.strip() for p in re.split(r"[,+/]", role or "") if p.strip()] or ["none"]
    rank = max(RANK.get(p, 0) for p in parts)
    return {"rank": rank, "collect": rank >= MIN_RANK, "markup": rank >= MIN_RANK,
            "pet": rank >= MIN_RANK, "roles": parts}


# Ключ должен влезать в блокнот и надиктовываться по телефону, поэтому он короткий:
# 12 знаков из алфавита без похожих друг на друга символов (нет 0/O, 1/l/I).
# Энтропии 12 × log2(31) ≈ 59 бит хватает с запасом: перебор по сети бессмыслен,
# а в базе всё равно лежит только SHA-256.
KEY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
KEY_LEN = 12


def _new_token() -> str:
    body = "".join(secrets.choice(KEY_ALPHABET) for _ in range(KEY_LEN))
    return "izzi_" + body


def _hash(token: str) -> str:
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def _row(r) -> dict | None:
    return dict(r) if r else None


def issue(person: str, label: str | None = None, db_path: str | None = None,
          role: str | None = None, token: str | None = None) -> dict:
    """Выдаёт новый ключ человеку. Возвращает сам ключ — показать один раз.

    token — только для временного тестового ключа, который человек диктует вслух
    (владелец 24.11.2026: «мой постоянный пароль для теста будет izzi_123»).
    Для рабочих ключей token не передавать: там нужен случайный, иначе его подберут.
    """
    person = (person or "").strip()
    if not person:
        raise ValueError("кому выдаём ключ?")
    role = (role or role_for(person) or "none").strip()
    if token:
        token = token.strip()
        if len(token) < 6:
            raise ValueError("ключ короче 6 знаков — такой откроется перебором за минуту")
    else:
        token = _new_token()
    con = connect(db_path)
    try:
        cur = con.execute(
            "INSERT INTO access_keys(person, label, token_prefix, token_hash, created_at, role) "
            "VALUES (?,?,?,?,?,?)",
            (person, label, token[:12], _hash(token), _now(), role),
        )
        con.commit()
        rec = con.execute("SELECT * FROM access_keys WHERE id=?", (cur.lastrowid,)).fetchone()
    finally:
        con.close()
    out = _row(rec)
    out["token"] = token
    out.pop("token_hash", None)
    return out


def check(token: str, db_path: str | None = None) -> dict:
    """Проверяет ключ. Возвращает {ok, person, id} или {ok: False, reason}."""
    token = (token or "").strip()
    if not token:
        return {"ok": False, "reason": "пусто"}
    con = connect(db_path)
    try:
        rec = con.execute(
            "SELECT * FROM access_keys WHERE token_hash=?", (_hash(token),)).fetchone()
        if not rec:
            return {"ok": False, "reason": "неизвестный ключ"}
        rec = dict(rec)
        if rec["revoked_at"]:
            return {"ok": False, "reason": "ключ отозван", "person": rec["person"]}
        con.execute("UPDATE access_keys SET last_used_at=? WHERE id=?", (_now(), rec["id"]))
        con.commit()
        role = rec.get("role") or role_for(rec["person"])
        if role == "none" and not rec.get("role"):
            try:
                con.execute("UPDATE access_keys SET role=? WHERE id=?", (role, rec["id"]))
                con.commit()
            except Exception:
                pass
        return {"ok": True, "person": rec["person"], "id": rec["id"],
                "role": role, "level": level_of(role)}
    finally:
        con.close()


def revoke(key_id: int, reason: str | None = None, db_path: str | None = None) -> dict:
    con = connect(db_path)
    try:
        rec = con.execute("SELECT * FROM access_keys WHERE id=?", (key_id,)).fetchone()
        if not rec:
            raise ValueError("нет такого ключа")
        con.execute("UPDATE access_keys SET revoked_at=?, revoked_reason=? WHERE id=?",
                    (_now(), reason, key_id))
        con.commit()
        return {"ok": True, "id": key_id, "person": rec["person"], "revoked": True}
    finally:
        con.close()


def revoke_person(person: str, reason: str | None = None, db_path: str | None = None) -> dict:
    """Гасит все ключи человека — то, что нужно при увольнении."""
    con = connect(db_path)
    try:
        cur = con.execute(
            "UPDATE access_keys SET revoked_at=?, revoked_reason=? "
            "WHERE person=? AND revoked_at IS NULL",
            (_now(), reason, person.strip()))
        con.commit()
        return {"ok": True, "person": person, "revoked_count": cur.rowcount}
    finally:
        con.close()


def listing(db_path: str | None = None, person: str | None = None) -> list[dict]:
    con = connect(db_path)
    try:
        sql = ("SELECT id, person, label, token_prefix, created_at, last_used_at, "
               "revoked_at, revoked_reason, role FROM access_keys")
        args: tuple = ()
        if person:
            sql += " WHERE person=?"
            args = (person,)
        sql += " ORDER BY id DESC"
        return [dict(r) for r in con.execute(sql, args)]
    finally:
        con.close()


CODE_TTL_MIN = 15
CODE_ALPHABET = "23456789"  # цифры без нуля и единицы: код диктуют голосом


def _local_now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def new_code(source: str = "extension", ttl_min: int = CODE_TTL_MIN,
             db_path: str | None = None) -> dict:
    """Короткий одноразовый код для расширения/кабинета. Живёт 15 минут."""
    con = connect(db_path)
    try:
        con.execute("DELETE FROM access_codes WHERE expires_at < ?",
                    (_local_now().isoformat(timespec="seconds"),))
        for _ in range(20):
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
            if con.execute("SELECT 1 FROM access_codes WHERE code=?", (code,)).fetchone():
                continue
            now = _local_now()
            exp = now + timedelta(minutes=ttl_min)
            con.execute("INSERT INTO access_codes(code, created_at, expires_at, source) "
                        "VALUES (?,?,?,?)",
                        (code, now.isoformat(timespec="seconds"),
                         exp.isoformat(timespec="seconds"), source))
            con.commit()
            return {"ok": True, "code": code, "ttl_min": ttl_min,
                    "expires_at": exp.strftime("%H:%M")}
        raise RuntimeError("не удалось подобрать свободный код")
    finally:
        con.close()


def code_status(code: str, db_path: str | None = None) -> dict:
    con = connect(db_path)
    try:
        rec = con.execute("SELECT * FROM access_codes WHERE code=?",
                          ((code or "").strip(),)).fetchone()
        if not rec:
            return {"ok": False, "reason": "нет такого кода"}
        rec = dict(rec)
        rec["ok"] = not rec["used_at"]
        return rec
    finally:
        con.close()


def claim_code(code: str, person: str, db_path: str | None = None) -> dict:
    """Человек прислал код Иззи → выдаём ключ по его ролям и гасим код.

    Порядок задан владельцем 26.11.2026: код в расширении, человек шлёт его в Telegram,
    ключ открывается по роли. Роль берём только из roles.json — не из кода и не из чата.
    """
    code = (code or "").strip()
    person = (person or "").strip()
    con = connect(db_path)
    try:
        rec = con.execute("SELECT * FROM access_codes WHERE code=?", (code,)).fetchone()
        if not rec:
            return {"ok": False, "reason": "нет такого кода", "code": code}
        rec = dict(rec)
        if rec["used_at"]:
            return {"ok": False, "reason": "код уже использован", "code": code}
        if datetime.fromisoformat(rec["expires_at"]) < _local_now():
            return {"ok": False, "reason": "код истёк", "code": code}
        if not person:
            return {"ok": False, "reason": "не понял, кто прислал код", "code": code}
        roles = roles_for(person)
        if not roles:
            return {"ok": False, "reason": "роль не назначена", "person": person,
                    "code": code, "need_role": True}
        role = "+".join(roles)
        label = "код " + code + (" · " + rec["source"] if rec.get("source") else "")
        out = issue(person, label=label, role=role)
        con.execute("UPDATE access_codes SET used_at=?, key_id=?, person=?, role=? "
                    "WHERE code=?",
                    (_local_now().isoformat(timespec="seconds"), out["id"], person,
                     role, code))
        con.commit()
        out["level"] = level_of(role)
        return {"ok": True, **out}
    finally:
        con.close()


def main(argv):
    """python3 platform/keys.py issue "Матвей" [метка] | list | revoke <id> [причина] | revoke-person "Матвей" | check <ключ>"""
    if not argv:
        print(__doc__)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "issue":
        print(json.dumps(issue(rest[0], rest[1] if len(rest) > 1 else None), ensure_ascii=False))
    elif cmd == "list":
        for k in listing(person=rest[0] if rest else None):
            state = "отозван " + k["revoked_at"] if k["revoked_at"] else "живой"
            print(f'{k["id"]:>3}  {k["person"]:<20} {k["token_prefix"]}…  {state}')
    elif cmd == "revoke":
        print(json.dumps(revoke(int(rest[0]), rest[1] if len(rest) > 1 else None), ensure_ascii=False))
    elif cmd == "revoke-person":
        print(json.dumps(revoke_person(rest[0], rest[1] if len(rest) > 1 else None), ensure_ascii=False))
    elif cmd == "check":
        print(json.dumps(check(rest[0]), ensure_ascii=False))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
