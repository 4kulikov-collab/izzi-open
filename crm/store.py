"""Дополнительный слой мини-CRM: журнал событий, сырые заявки U-ON, люди и сессии.

Правила:
  * журнал событий неизменяем — только дописываем (append-only);
  * сырая заявка U-ON хранится целиком, чтобы ничего не терялось при смене API;
  * вход — персональный: в базе только scrypt-хеш, сессии живут в БД и отзываются.
"""
import datetime as dt
import hashlib
import hmac
import json
import os
import secrets
import sqlite3

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("CRM_DB", os.path.join(BASE, "crm.db"))
SCHEME = "scrypt$16384$8$1$"


def now() -> str:
    return dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


def connect(path: str | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(path or DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


EXTRA = """
CREATE TABLE IF NOT EXISTS crm_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL,
  entity TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL,
  actor TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_entity ON crm_events(tenant_id, entity, entity_id, id);
CREATE INDEX IF NOT EXISTS idx_events_created ON crm_events(created_at DESC);

CREATE TABLE IF NOT EXISTS uon_leads (
  uon_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  manager_id TEXT,
  status TEXT,
  fingerprint TEXT NOT NULL,
  payload TEXT NOT NULL,
  first_seen TEXT NOT NULL,
  last_seen TEXT NOT NULL,
  changed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL,
  login TEXT NOT NULL,
  name TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'manager',
  pass_hash TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  UNIQUE (tenant_id, login)
);

CREATE TABLE IF NOT EXISTS crm_link (
  entity TEXT NOT NULL,
  ext_id TEXT NOT NULL,
  local_id INTEGER NOT NULL,
  tenant_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (entity, ext_id)
);

CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  user_agent TEXT
);
"""


def ensure(con: sqlite3.Connection) -> None:
    con.executescript(EXTRA)
    con.commit()


def link(con, tenant_id, entity, ext_id, local_id) -> None:
    con.execute(
        "INSERT OR REPLACE INTO crm_link(entity, ext_id, local_id, tenant_id, created_at) VALUES (?,?,?,?,?)",
        (entity, str(ext_id), local_id, tenant_id, now()),
    )


def linked(con, entity, ext_id):
    row = con.execute("SELECT local_id FROM crm_link WHERE entity=? AND ext_id=?", (entity, str(ext_id))).fetchone()
    return row["local_id"] if row else None


def event(con, tenant_id, entity, entity_id, kind, payload=None, actor=None):
    """Дописать событие в журнал. Возвращает id."""
    cur = con.execute(
        "INSERT INTO crm_events(tenant_id, entity, entity_id, kind, payload, actor, created_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (tenant_id, entity, str(entity_id), kind,
         json.dumps(payload or {}, ensure_ascii=False), actor, now()),
    )
    return cur.lastrowid


def fingerprint(obj) -> str:
    norm = json.dumps(obj, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(norm.encode()).hexdigest()[:32]


def put_uon_lead(con, tenant_id, lead: dict) -> tuple[bool, bool]:
    """Записать заявку U-ON. Возвращает (новая, изменилась). Только дописывает."""
    uid = str(lead.get("id"))
    fp = fingerprint(lead)
    row = con.execute("SELECT fingerprint FROM uon_leads WHERE uon_id=?", (uid,)).fetchone()
    ts = now()
    payload = json.dumps(lead, ensure_ascii=False)
    manager = str(lead.get("manager_id") or "")
    status = str(lead.get("status") or "")
    if row is None:
        con.execute(
            "INSERT INTO uon_leads(uon_id, tenant_id, manager_id, status, fingerprint, payload,"
            " first_seen, last_seen, changed_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (uid, tenant_id, manager, status, fp, payload, ts, ts, ts),
        )
        event(con, tenant_id, "uon_lead", uid, "created", {"status": status, "manager_id": manager}, "uon-sync")
        return True, True
    changed = row["fingerprint"] != fp
    con.execute(
        "UPDATE uon_leads SET manager_id=?, status=?, fingerprint=?, payload=?, last_seen=?, changed_at=?"
        " WHERE uon_id=?",
        (manager, status, fp, payload, ts, ts if changed else con.execute(
            "SELECT changed_at FROM uon_leads WHERE uon_id=?", (uid,)).fetchone()[0], uid),
    )
    if changed:
        prev = json.loads(con.execute("SELECT payload FROM uon_leads WHERE uon_id=?", (uid,)).fetchone()[0])
        diffs = {k: [prev.get(k), lead.get(k)] for k in set(prev) | set(lead) if prev.get(k) != lead.get(k)}
        event(con, tenant_id, "uon_lead", uid, "changed", {"diff": diffs}, "uon-sync")
    return False, changed


# ---------- люди и вход ----------
def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)
    return SCHEME + salt.hex() + "$" + dk.hex()


def check_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_hex, dk_hex = stored.split("$")
    except ValueError:
        return False
    dk = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=int(n), r=int(r), p=int(p))
    return hmac.compare_digest(dk.hex(), dk_hex)


def create_user(con, tenant_id, login, name, password, role="manager"):
    role = role if role in ("owner", "director", "manager", "marketer", "finance") else "manager"
    con.execute(
        "INSERT INTO users(tenant_id, login, name, role, pass_hash, created_at) VALUES (?,?,?,?,?,?)",
        (tenant_id, login.strip().lower(), name, role, hash_password(password), now()),
    )
    con.commit()


def login(con, tenant_id, login_name, password, ua=""):
    row = con.execute(
        "SELECT * FROM users WHERE tenant_id=? AND login=? AND active=1",
        (tenant_id, login_name.strip().lower()),
    ).fetchone()
    if not row or not check_password(password, row["pass_hash"]):
        return None
    token = secrets.token_urlsafe(32)
    tok_hash = hashlib.sha256(token.encode()).hexdigest()
    created = dt.datetime.now().astimezone()
    con.execute(
        "INSERT INTO sessions(token_hash, user_id, created_at, expires_at, user_agent) VALUES (?,?,?,?,?)",
        (tok_hash, row["id"], created.replace(microsecond=0).isoformat(),
         (created + dt.timedelta(days=30)).replace(microsecond=0).isoformat(), ua[:200]),
    )
    con.commit()
    return {"token": token, "user": {"id": row["id"], "name": row["name"], "role": row["role"], "login": row["login"]}}


def whoami(con, token: str):
    if not token:
        return None
    th = hashlib.sha256(token.encode()).hexdigest()
    row = con.execute(
        "SELECT u.id, u.name, u.role, u.login, u.tenant_id, s.expires_at"
        " FROM sessions s JOIN users u ON u.id=s.user_id"
        " WHERE s.token_hash=?", (th,)).fetchone()
    if not row:
        return None
    # 24.11.2026: expires_at пишется наивным локальным временем, а now() — с поясом.
    # Сравнение падало TypeError, и любая проверка сессии давала 500.
    exp = dt.datetime.fromisoformat(row["expires_at"])
    now = dt.datetime.now()
    if exp.tzinfo is not None:
        exp = exp.astimezone().replace(tzinfo=None)
    if exp < now:
        return None
    return {"id": row["id"], "name": row["name"], "role": row["role"],
            "login": row["login"], "tenant_id": row["tenant_id"]}


def revoke(con, token: str) -> None:
    th = hashlib.sha256(token.encode()).hexdigest()
    con.execute("DELETE FROM sessions WHERE token_hash=?", (th,))
    con.commit()


def revoke_user(con, user_id: int) -> None:
    con.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
    con.commit()
