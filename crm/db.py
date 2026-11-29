"""Мини-CRM TravelHub63: слой данных (SQLite).

Принципы (решение владельца, T009):
  * в каждой таблице tenant_id — один движок, несколько брендов;
  * история этапов неизменяема: переход только ДОБАВЛЯЕТ запись, прошлые не правим;
  * статус сделки (open/won/lost) выводится из вида этапа, а не задаётся руками;
  * модуль без внешних зависимостей, кроме стандартной библиотеки.

База лежит рядом с модулем: crm/crm.db (переопределяется CRM_DB).
"""
import datetime as dt
import os
import sqlite3

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("CRM_DB", os.path.join(BASE, "crm.db"))

STAGE_KINDS = ("open", "won", "lost")
TASK_STATUSES = ("open", "done")
DEAL_STATUSES = ("open", "won", "lost")
LEAD_STATUSES = ("new", "qualified", "converted", "rejected")

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS tenants (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS funnels (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  name TEXT NOT NULL,
  is_default INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  UNIQUE (tenant_id, name)
);

CREATE TABLE IF NOT EXISTS stages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  funnel_id INTEGER NOT NULL REFERENCES funnels(id),
  name TEXT NOT NULL,
  sort INTEGER NOT NULL DEFAULT 0,
  kind TEXT NOT NULL DEFAULT 'open' CHECK (kind IN ('open','won','lost')),
  created_at TEXT NOT NULL,
  UNIQUE (funnel_id, name)
);
CREATE INDEX IF NOT EXISTS idx_stages_funnel ON stages(tenant_id, funnel_id, sort);

CREATE TABLE IF NOT EXISTS contacts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  name TEXT NOT NULL,
  phone TEXT,
  email TEXT,
  note TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_contacts_tenant ON contacts(tenant_id, name);

CREATE TABLE IF NOT EXISTS leads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  name TEXT NOT NULL,
  source TEXT,
  contact_id INTEGER REFERENCES contacts(id),
  status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new','qualified','converted','rejected')),
  responsible TEXT,
  deal_id INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_leads_tenant ON leads(tenant_id, status, created_at DESC);

CREATE TABLE IF NOT EXISTS deals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  title TEXT NOT NULL,
  funnel_id INTEGER NOT NULL REFERENCES funnels(id),
  stage_id INTEGER NOT NULL REFERENCES stages(id),
  contact_id INTEGER REFERENCES contacts(id),
  lead_id INTEGER REFERENCES leads(id),
  amount INTEGER NOT NULL DEFAULT 0,
  currency TEXT NOT NULL DEFAULT 'RUB',
  responsible TEXT,
  source TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','won','lost')),
  closed_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_deals_board ON deals(tenant_id, funnel_id, stage_id);
CREATE INDEX IF NOT EXISTS idx_deals_contact ON deals(tenant_id, contact_id);

CREATE TABLE IF NOT EXISTS deal_stage_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  deal_id INTEGER NOT NULL REFERENCES deals(id),
  from_stage_id INTEGER REFERENCES stages(id),
  to_stage_id INTEGER NOT NULL REFERENCES stages(id),
  changed_by TEXT,
  comment TEXT,
  changed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_history_deal ON deal_stage_history(deal_id, changed_at);

CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  deal_id INTEGER REFERENCES deals(id),
  contact_id INTEGER REFERENCES contacts(id),
  title TEXT NOT NULL,
  due_at TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done')),
  assigned_to TEXT,
  created_at TEXT NOT NULL,
  done_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks(tenant_id, status, due_at);

CREATE TABLE IF NOT EXISTS notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  deal_id INTEGER REFERENCES deals(id),
  contact_id INTEGER REFERENCES contacts(id),
  lead_id INTEGER REFERENCES leads(id),
  body TEXT NOT NULL,
  author TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_deal ON notes(tenant_id, deal_id, created_at DESC);

CREATE TABLE IF NOT EXISTS calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL REFERENCES tenants(id),
  deal_id INTEGER REFERENCES deals(id),
  contact_id INTEGER REFERENCES contacts(id),
  direction TEXT NOT NULL DEFAULT 'out' CHECK (direction IN ('in','out')),
  duration_sec INTEGER NOT NULL DEFAULT 0,
  result TEXT,
  comment TEXT,
  author TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_calls_deal ON calls(tenant_id, deal_id, created_at DESC);
"""


QA_PATTERNS = ("Лид ", "Приёмка T")


def guard_test_data(value: str | None) -> None:
    """Боевая база не принимает данные приёмки: тесты идут в своей базе.

    Приёмка (test_crm.py) писала «Лид 022024» и «Приёмка T009 …» прямо в рабочую
    базу — по 6 в час, и цифры в воронке переставали значить реальные заявки.
    Обойти можно только явным CRM_ALLOW_QA=1 на тестовом стенде.
    """
    if os.environ.get("CRM_ALLOW_QA") == "1":
        return
    text = (value or "").strip()
    for pat in QA_PATTERNS:
        if text.startswith(pat) and any(ch.isdigit() for ch in text):
            raise CrmError(
                "похоже на данные приёмки — боевая база их не принимает; "
                "тесты запускайте на отдельной базе (CRM_ALLOW_QA=1 там)",
                409,
            )


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def connect(db_path: str | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(db_path or DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init(db_path: str | None = None) -> str:
    con = connect(db_path)
    try:
        con.executescript(SCHEMA)
        con.commit()
    finally:
        con.close()
    return db_path or DB_PATH


class CrmError(Exception):
    """Ошибка бизнес-правила CRM (превращается в HTTP 400/404 на слое API)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _row(r) -> dict | None:
    return dict(r) if r is not None else None


def _rows(rs) -> list[dict]:
    return [dict(r) for r in rs]


# --- тенанты ---------------------------------------------------------------

def ensure_tenant(tenant_id: str, name: str | None = None) -> dict:
    tenant_id = (tenant_id or "").strip()
    if not tenant_id:
        raise CrmError("tenant_id обязателен")
    con = connect()
    try:
        row = con.execute("SELECT * FROM tenants WHERE id=?", (tenant_id,)).fetchone()
        if row:
            return dict(row)
        con.execute(
            "INSERT INTO tenants(id,name,created_at) VALUES(?,?,?)",
            (tenant_id, name or tenant_id, now()),
        )
        con.commit()
        return _row(con.execute("SELECT * FROM tenants WHERE id=?", (tenant_id,)).fetchone())
    finally:
        con.close()


def tenant(tenant_id: str) -> dict:
    con = connect()
    try:
        row = con.execute("SELECT * FROM tenants WHERE id=?", (tenant_id,)).fetchone()
    finally:
        con.close()
    if not row:
        raise CrmError(f"нет тенанта {tenant_id!r}", 404)
    return dict(row)


def tenants() -> list[dict]:
    con = connect()
    try:
        return _rows(con.execute("SELECT * FROM tenants ORDER BY id"))
    finally:
        con.close()


# --- воронки и этапы -------------------------------------------------------

def create_funnel(tenant_id: str, name: str, stages: list[dict], is_default: bool = False) -> dict:
    if not stages:
        raise CrmError("у воронки должен быть хотя бы один этап")
    for st in stages:
        kind = st.get("kind", "open")
        if kind not in STAGE_KINDS:
            raise CrmError(f"неизвестный вид этапа {kind!r}, допустимо {STAGE_KINDS}")
    tenant(tenant_id)
    ts = now()
    con = connect()
    try:
        if is_default:
            con.execute("UPDATE funnels SET is_default=0 WHERE tenant_id=?", (tenant_id,))
        try:
            cur = con.execute(
                "INSERT INTO funnels(tenant_id,name,is_default,created_at) VALUES(?,?,?,?)",
                (tenant_id, name, 1 if is_default else 0, ts),
            )
        except sqlite3.IntegrityError:
            raise CrmError(f"воронка {name!r} у тенанта {tenant_id} уже есть", 409)
        funnel_id = cur.lastrowid
        for i, st in enumerate(stages):
            con.execute(
                "INSERT INTO stages(tenant_id,funnel_id,name,sort,kind,created_at) VALUES(?,?,?,?,?,?)",
                (tenant_id, funnel_id, st["name"], int(st.get("sort", i)), st.get("kind", "open"), ts),
            )
        con.commit()
        return get_funnel(funnel_id)
    finally:
        con.close()


def get_funnel(funnel_id: int) -> dict:
    con = connect()
    try:
        f = con.execute("SELECT * FROM funnels WHERE id=?", (funnel_id,)).fetchone()
        if not f:
            raise CrmError("воронка не найдена", 404)
        out = dict(f)
        out["stages"] = _rows(
            con.execute(
                "SELECT * FROM stages WHERE funnel_id=? ORDER BY sort, id", (funnel_id,)
            )
        )
        return out
    finally:
        con.close()


def funnels(tenant_id: str) -> list[dict]:
    tenant(tenant_id)
    con = connect()
    try:
        return [get_funnel(r["id"]) for r in con.execute(
            "SELECT id FROM funnels WHERE tenant_id=? ORDER BY is_default DESC, id", (tenant_id,)
        )]
    finally:
        con.close()


def default_funnel(tenant_id: str) -> dict:
    con = connect()
    try:
        row = con.execute(
            "SELECT id FROM funnels WHERE tenant_id=? ORDER BY is_default DESC, id LIMIT 1",
            (tenant_id,),
        ).fetchone()
    finally:
        con.close()
    if not row:
        raise CrmError(f"у тенанта {tenant_id} нет ни одной воронки", 404)
    return get_funnel(row["id"])


def stage(stage_id: int) -> dict:
    con = connect()
    try:
        row = con.execute("SELECT * FROM stages WHERE id=?", (stage_id,)).fetchone()
    finally:
        con.close()
    if not row:
        raise CrmError("этап не найден", 404)
    return dict(row)


def add_stage(tenant_id: str, funnel_id: int, name: str, kind: str = "open", sort: int | None = None) -> dict:
    if kind not in STAGE_KINDS:
        raise CrmError(f"неизвестный вид этапа {kind!r}")
    f = get_funnel(funnel_id)
    if f["tenant_id"] != tenant_id:
        raise CrmError("воронка принадлежит другому тенанту", 403)
    con = connect()
    try:
        if sort is None:
            row = con.execute(
                "SELECT COALESCE(MAX(sort),0)+1 AS s FROM stages WHERE funnel_id=?", (funnel_id,)
            ).fetchone()
            sort = row["s"]
        try:
            cur = con.execute(
                "INSERT INTO stages(tenant_id,funnel_id,name,sort,kind,created_at) VALUES(?,?,?,?,?,?)",
                (tenant_id, funnel_id, name, sort, kind, now()),
            )
        except sqlite3.IntegrityError:
            raise CrmError(f"этап {name!r} в этой воронке уже есть", 409)
        con.commit()
        return stage(cur.lastrowid)
    finally:
        con.close()


# --- контакты --------------------------------------------------------------

def create_contact(tenant_id: str, name: str, phone: str | None = None,
                   email: str | None = None, note: str | None = None) -> dict:
    tenant(tenant_id)
    ts = now()
    con = connect()
    try:
        cur = con.execute(
            "INSERT INTO contacts(tenant_id,name,phone,email,note,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (tenant_id, name, phone, email, note, ts, ts),
        )
        con.commit()
        return contact(cur.lastrowid)
    finally:
        con.close()


def contact(contact_id: int) -> dict:
    con = connect()
    try:
        row = con.execute("SELECT * FROM contacts WHERE id=?", (contact_id,)).fetchone()
    finally:
        con.close()
    if not row:
        raise CrmError("контакт не найден", 404)
    return dict(row)


def contacts(tenant_id: str, q: str | None = None) -> list[dict]:
    tenant(tenant_id)
    sql = "SELECT * FROM contacts WHERE tenant_id=?"
    args: list = [tenant_id]
    if q:
        sql += " AND (name LIKE ? OR phone LIKE ? OR email LIKE ?)"
        args += [f"%{q}%"] * 3
    sql += " ORDER BY id DESC"
    con = connect()
    try:
        return _rows(con.execute(sql, args))
    finally:
        con.close()


# --- лиды ------------------------------------------------------------------

def create_lead(tenant_id: str, name: str, source: str | None = None,
                contact_id: int | None = None, responsible: str | None = None) -> dict:
    tenant(tenant_id)
    guard_test_data(name)
    if contact_id and contact(contact_id)["tenant_id"] != tenant_id:
        raise CrmError("контакт принадлежит другому тенанту", 403)
    ts = now()
    con = connect()
    try:
        cur = con.execute(
            "INSERT INTO leads(tenant_id,name,source,contact_id,status,responsible,created_at,updated_at)"
            " VALUES(?,?,?,?, 'new', ?,?,?)",
            (tenant_id, name, source, contact_id, responsible, ts, ts),
        )
        con.commit()
        return lead(cur.lastrowid)
    finally:
        con.close()


def lead(lead_id: int) -> dict:
    con = connect()
    try:
        row = con.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()
    finally:
        con.close()
    if not row:
        raise CrmError("лид не найден", 404)
    return dict(row)


def list_leads(tenant_id: str, status: str | None = "new", limit: int = 200) -> list[dict]:
    """Обращения для панели канбана: заявки, которые ещё не стали сделками."""
    con = connect()
    try:
        sql = ("SELECT l.*, c.phone AS phone, c.name AS contact_name,"
               " (SELECT d.id FROM deals d WHERE d.lead_id=l.id ORDER BY d.id DESC LIMIT 1) AS deal_id_exist"
               " FROM leads l LEFT JOIN contacts c ON c.id=l.contact_id WHERE l.tenant_id=?")
        args: list = [tenant_id]
        if status:
            sql += " AND l.status=?"
            args.append(status)
        sql += " ORDER BY l.id DESC LIMIT ?"
        args.append(int(limit))
        rs = con.execute(sql, args).fetchall()
    finally:
        con.close()
    return _rows(rs)


def convert_lead(lead_id: int, title: str | None = None, amount: int = 0,
                 stage_id: int | None = None, funnel_id: int | None = None) -> dict:
    """Лид → сделка: сделка создаётся на первом (или указанном) этапе, лид помечается converted."""
    ld = lead(lead_id)
    if ld["status"] == "converted":
        raise CrmError("лид уже сконвертирован в сделку", 409)
    deal = create_deal(
        tenant_id=ld["tenant_id"],
        title=title or ld["name"],
        funnel_id=funnel_id,
        stage_id=stage_id,
        contact_id=ld["contact_id"],
        lead_id=ld["id"],
        amount=amount,
        responsible=ld["responsible"],
        source=ld["source"],
        changed_by="convert_lead",
        comment="лид сконвертирован в сделку",
    )
    con = connect()
    try:
        con.execute(
            "UPDATE leads SET status='converted', deal_id=?, updated_at=? WHERE id=?",
            (deal["id"], now(), lead_id),
        )
        con.commit()
    finally:
        con.close()
    return deal


# --- сделки ----------------------------------------------------------------

def create_deal(tenant_id: str, title: str, funnel_id: int | None = None,
                stage_id: int | None = None, contact_id: int | None = None,
                lead_id: int | None = None, amount: int = 0, currency: str = "RUB",
                responsible: str | None = None, source: str | None = None,
                changed_by: str | None = None, comment: str | None = None) -> dict:
    tenant(tenant_id)
    guard_test_data(title)
    if not (title or "").strip():
        raise CrmError("title обязателен")
    if amount < 0:
        raise CrmError("amount не может быть отрицательным")

    if stage_id is not None:
        st = stage(stage_id)
        if st["tenant_id"] != tenant_id:
            raise CrmError("этап принадлежит другому тенанту", 403)
        if funnel_id is not None and st["funnel_id"] != funnel_id:
            raise CrmError("этап не из указанной воронки", 400)
        funnel_id = st["funnel_id"]
    else:
        f = get_funnel(funnel_id) if funnel_id else default_funnel(tenant_id)
        if f["tenant_id"] != tenant_id:
            raise CrmError("воронка принадлежит другому тенанту", 403)
        funnel_id = f["id"]
        if not f["stages"]:
            raise CrmError("в воронке нет этапов", 400)
        st = f["stages"][0]

    if contact_id is not None and contact(contact_id)["tenant_id"] != tenant_id:
        raise CrmError("контакт принадлежит другому тенанту", 403)
    if lead_id is not None and lead(lead_id)["tenant_id"] != tenant_id:
        raise CrmError("лид принадлежит другому тенанту", 403)

    status = "open" if st["kind"] == "open" else st["kind"]
    ts = now()
    con = connect()
    try:
        cur = con.execute(
            "INSERT INTO deals(tenant_id,title,funnel_id,stage_id,contact_id,lead_id,amount,currency,"
            "responsible,source,status,closed_at,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (tenant_id, title.strip(), funnel_id, st["id"], contact_id, lead_id, int(amount), currency,
             responsible, source, status, ts if status != "open" else None, ts, ts),
        )
        deal_id = cur.lastrowid
        con.execute(
            "INSERT INTO deal_stage_history(tenant_id,deal_id,from_stage_id,to_stage_id,changed_by,comment,changed_at)"
            " VALUES(?,?,NULL,?,?,?,?)",
            (tenant_id, deal_id, st["id"], changed_by or "api", comment or "сделка создана", ts),
        )
        con.commit()
    finally:
        con.close()
    return get_deal(deal_id)


def get_deal(deal_id: int, with_children: bool = True, tenant_id: str | None = None) -> dict:
    con = connect()
    try:
        row = con.execute(
            "SELECT d.*, s.name AS stage_name, s.kind AS stage_kind, f.name AS funnel_name,"
            " c.name AS contact_name, c.phone AS contact_phone"
            " FROM deals d JOIN stages s ON s.id=d.stage_id JOIN funnels f ON f.id=d.funnel_id"
            " LEFT JOIN contacts c ON c.id=d.contact_id WHERE d.id=?",
            (deal_id,),
        ).fetchone()
        if not row:
            raise CrmError("сделка не найдена", 404)
        if tenant_id is not None and row["tenant_id"] != tenant_id:
            raise CrmError("сделка принадлежит другому тенанту", 403)
        out = dict(row)
        if with_children:
            out["history"] = _rows(con.execute(
                "SELECT h.*, fs.name AS from_stage_name, ts.name AS to_stage_name"
                " FROM deal_stage_history h"
                " LEFT JOIN stages fs ON fs.id=h.from_stage_id"
                " JOIN stages ts ON ts.id=h.to_stage_id"
                " WHERE h.deal_id=? ORDER BY h.changed_at, h.id", (deal_id,)
            ))
            out["tasks"] = _rows(con.execute(
                "SELECT * FROM tasks WHERE deal_id=? ORDER BY status, due_at, id", (deal_id,)
            ))
            out["notes"] = _rows(con.execute(
                "SELECT * FROM notes WHERE deal_id=? ORDER BY created_at DESC, id DESC", (deal_id,)
            ))
            out["calls"] = _rows(con.execute(
                "SELECT * FROM calls WHERE deal_id=? ORDER BY created_at DESC, id DESC", (deal_id,)
            ))
        return out
    finally:
        con.close()


def list_deals(tenant_id: str, funnel_id: int | None = None, stage_id: int | None = None,
               status: str | None = None, limit: int = 200) -> list[dict]:
    tenant(tenant_id)
    sql = ("SELECT d.*, s.name AS stage_name, s.kind AS stage_kind, c.name AS contact_name"
           " FROM deals d JOIN stages s ON s.id=d.stage_id LEFT JOIN contacts c ON c.id=d.contact_id"
           " WHERE d.tenant_id=?")
    args: list = [tenant_id]
    if funnel_id:
        sql += " AND d.funnel_id=?"
        args.append(funnel_id)
    if stage_id:
        sql += " AND d.stage_id=?"
        args.append(stage_id)
    if status:
        if status not in DEAL_STATUSES:
            raise CrmError(f"неизвестный статус {status!r}")
        sql += " AND d.status=?"
        args.append(status)
    sql += " ORDER BY d.updated_at DESC, d.id DESC LIMIT ?"
    args.append(int(limit))
    con = connect()
    try:
        return _rows(con.execute(sql, args))
    finally:
        con.close()


def change_stage(deal_id: int, stage_id: int, changed_by: str | None = None,
                 comment: str | None = None) -> dict:
    """Единственный способ двинуть сделку: пишет историю и обновляет статус по виду этапа."""
    d = get_deal(deal_id, with_children=False)
    st = stage(stage_id)
    if st["tenant_id"] != d["tenant_id"]:
        raise CrmError("этап принадлежит другому тенанту", 403)
    if st["funnel_id"] != d["funnel_id"]:
        raise CrmError("нельзя перенести сделку в этап другой воронки", 400)
    if st["id"] == d["stage_id"]:
        raise CrmError("сделка уже на этом этапе", 409)
    status = "open" if st["kind"] == "open" else st["kind"]
    ts = now()
    con = connect()
    try:
        con.execute(
            "UPDATE deals SET stage_id=?, status=?, closed_at=?, updated_at=? WHERE id=?",
            (st["id"], status, (None if status == "open" else ts), ts, deal_id),
        )
        con.execute(
            "INSERT INTO deal_stage_history(tenant_id,deal_id,from_stage_id,to_stage_id,changed_by,comment,changed_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (d["tenant_id"], deal_id, d["stage_id"], st["id"], changed_by or "api", comment, ts),
        )
        con.commit()
    finally:
        con.close()
    return get_deal(deal_id)


def update_deal(deal_id: int, **fields) -> dict:
    allowed = {"title", "amount", "currency", "responsible", "contact_id", "source", "stage_id"}
    clean = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not clean:
        raise CrmError("нечего обновлять")
    if "stage_id" in clean:
        # смена этапа — только через change_stage, чтобы не потерять историю
        return change_stage(deal_id, clean.pop("stage_id"), changed_by="api")
    d = get_deal(deal_id, with_children=False)
    if "contact_id" in clean and contact(clean["contact_id"])["tenant_id"] != d["tenant_id"]:
        raise CrmError("контакт принадлежит другому тенанту", 403)
    sets = ", ".join(f"{k}=?" for k in clean)
    con = connect()
    try:
        con.execute(f"UPDATE deals SET {sets}, updated_at=? WHERE id=?",
                    (*clean.values(), now(), deal_id))
        con.commit()
    finally:
        con.close()
    return get_deal(deal_id)


# --- канбан и отчёт --------------------------------------------------------

def board(tenant_id: str, funnel_id: int | None = None) -> dict:
    """Канбан: воронка + этапы с карточками, суммами и счётчиками."""
    f = get_funnel(funnel_id) if funnel_id else default_funnel(tenant_id)
    if f["tenant_id"] != tenant_id:
        raise CrmError("воронка принадлежит другому тенанту", 403)
    con = connect()
    try:
        deals = _rows(con.execute(
            "SELECT d.*, c.name AS contact_name, c.phone AS contact_phone"
            " FROM deals d LEFT JOIN contacts c ON c.id=d.contact_id"
            " WHERE d.tenant_id=? AND d.funnel_id=?"
            " ORDER BY d.updated_at DESC, d.id DESC",
            (tenant_id, f["id"]),
        ))
        open_tasks = {
            r["deal_id"]: r["n"] for r in con.execute(
                "SELECT deal_id, COUNT(*) AS n FROM tasks WHERE tenant_id=? AND status='open'"
                " GROUP BY deal_id", (tenant_id,)
            )
        }
    finally:
        con.close()
    cols = []
    for st in f["stages"]:
        cards = [d for d in deals if d["stage_id"] == st["id"]]
        for c in cards:
            c["open_tasks"] = open_tasks.get(c["id"], 0)
        cols.append({
            "stage": st,
            "deals": cards,
            "count": len(cards),
            "amount": sum(int(c["amount"] or 0) for c in cards),
        })
    won = [d for d in deals if d["status"] == "won"]
    lost = [d for d in deals if d["status"] == "lost"]
    return {
        "tenant_id": tenant_id,
        "funnel": {"id": f["id"], "name": f["name"]},
        "columns": cols,
        "totals": {
            "deals": len(deals),
            "open": len([d for d in deals if d["status"] == "open"]),
            "won": len(won),
            "lost": len(lost),
            "won_amount": sum(int(d["amount"] or 0) for d in won),
            "currency": "RUB",
        },
    }


def report(tenant_id: str) -> dict:
    tenant(tenant_id)
    con = connect()
    try:
        per_stage = _rows(con.execute(
            "SELECT f.name AS funnel, s.name AS stage, s.kind, COUNT(d.id) AS deals,"
            " COALESCE(SUM(d.amount),0) AS amount"
            " FROM funnels f JOIN stages s ON s.funnel_id=f.id"
            " LEFT JOIN deals d ON d.stage_id=s.id"
            " WHERE f.tenant_id=? GROUP BY s.id ORDER BY f.id, s.sort, s.id", (tenant_id,)
        ))
        totals = dict(con.execute(
            "SELECT COUNT(*) AS deals,"
            " COALESCE(SUM(CASE WHEN status='won' THEN amount ELSE 0 END),0) AS won_amount,"
            " COALESCE(SUM(CASE WHEN status='open' THEN amount ELSE 0 END),0) AS open_amount"
            " FROM deals WHERE tenant_id=?", (tenant_id,)
        ).fetchone())
        totals["statuses"] = {
            r["status"]: r["n"] for r in con.execute(
                "SELECT status, COUNT(*) AS n FROM deals WHERE tenant_id=? GROUP BY status", (tenant_id,)
            )
        }
        totals["tasks"] = {
            "open": con.execute("SELECT COUNT(*) FROM tasks WHERE tenant_id=? AND status='open'",
                                (tenant_id,)).fetchone()[0],
            "overdue": con.execute(
                "SELECT COUNT(*) FROM tasks WHERE tenant_id=? AND status='open'"
                " AND due_at IS NOT NULL AND due_at < ?", (tenant_id, now())).fetchone()[0],
            "done": con.execute("SELECT COUNT(*) FROM tasks WHERE tenant_id=? AND status='done'",
                                (tenant_id,)).fetchone()[0],
        }
        totals["notes"] = con.execute("SELECT COUNT(*) FROM notes WHERE tenant_id=?",
                                      (tenant_id,)).fetchone()[0]
        totals["calls"] = con.execute("SELECT COUNT(*) FROM calls WHERE tenant_id=?",
                                     (tenant_id,)).fetchone()[0]
        totals["history_rows"] = con.execute(
            "SELECT COUNT(*) FROM deal_stage_history WHERE tenant_id=?", (tenant_id,)).fetchone()[0]
        return {"tenant_id": tenant_id, "per_stage": per_stage, "totals": totals}
    finally:
        con.close()


# --- задачи ----------------------------------------------------------------

def create_task(tenant_id: str, title: str, due_at: str | None = None,
                deal_id: int | None = None, contact_id: int | None = None,
                assigned_to: str | None = None) -> dict:
    tenant(tenant_id)
    if not (title or "").strip():
        raise CrmError("title задачи обязателен")
    if deal_id is not None and get_deal(deal_id, with_children=False)["tenant_id"] != tenant_id:
        raise CrmError("сделка принадлежит другому тенанту", 403)
    if due_at:
        _check_dt(due_at)
    con = connect()
    try:
        cur = con.execute(
            "INSERT INTO tasks(tenant_id,deal_id,contact_id,title,due_at,status,assigned_to,created_at)"
            " VALUES(?,?,?,?,?, 'open', ?,?)",
            (tenant_id, deal_id, contact_id, title.strip(), due_at, assigned_to, now()),
        )
        con.commit()
        return task(cur.lastrowid)
    finally:
        con.close()


def _check_dt(value: str) -> str:
    try:
        dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise CrmError(f"дата {value!r} не в формате ISO 8601 (например 2026-11-25T18:00)")
    return value


def task(task_id: int) -> dict:
    con = connect()
    try:
        row = con.execute(
            "SELECT t.*, d.title AS deal_title FROM tasks t LEFT JOIN deals d ON d.id=t.deal_id"
            " WHERE t.id=?", (task_id,)
        ).fetchone()
    finally:
        con.close()
    if not row:
        raise CrmError("задача не найдена", 404)
    out = dict(row)
    out["overdue"] = bool(out["status"] == "open" and out["due_at"] and out["due_at"] < now())
    return out


def list_tasks(tenant_id: str, status: str | None = "open", due_before: str | None = None,
               deal_id: int | None = None, limit: int = 200) -> list[dict]:
    tenant(tenant_id)
    sql = ("SELECT t.*, d.title AS deal_title FROM tasks t LEFT JOIN deals d ON d.id=t.deal_id"
           " WHERE t.tenant_id=?")
    args: list = [tenant_id]
    if status:
        if status not in TASK_STATUSES:
            raise CrmError(f"неизвестный статус задачи {status!r}")
        sql += " AND t.status=?"
        args.append(status)
    if due_before:
        sql += " AND t.due_at IS NOT NULL AND t.due_at <= ?"
        args.append(_check_dt(due_before))
    if deal_id:
        sql += " AND t.deal_id=?"
        args.append(deal_id)
    sql += " ORDER BY t.status, COALESCE(t.due_at,'9999'), t.id LIMIT ?"
    args.append(int(limit))
    con = connect()
    try:
        out = _rows(con.execute(sql, args))
    finally:
        con.close()
    stamp = now()
    for t in out:
        t["overdue"] = bool(t["status"] == "open" and t["due_at"] and t["due_at"] < stamp)
    return out


def complete_task(task_id: int, tenant_id: str | None = None) -> dict:
    t = task(task_id)
    if tenant_id is not None and t["tenant_id"] != tenant_id:
        raise CrmError("задача принадлежит другому тенанту", 403)
    if t["status"] == "done":
        raise CrmError("задача уже закрыта", 409)
    con = connect()
    try:
        con.execute("UPDATE tasks SET status='done', done_at=? WHERE id=?", (now(), task_id))
        con.commit()
    finally:
        con.close()
    return task(task_id)


# --- примечания и звонки ---------------------------------------------------

def add_note(tenant_id: str, body: str, deal_id: int | None = None, contact_id: int | None = None,
             lead_id: int | None = None, author: str | None = None) -> dict:
    tenant(tenant_id)
    if not (body or "").strip():
        raise CrmError("текст примечания пуст")
    if deal_id is not None and get_deal(deal_id, with_children=False)["tenant_id"] != tenant_id:
        raise CrmError("сделка принадлежит другому тенанту", 403)
    con = connect()
    try:
        cur = con.execute(
            "INSERT INTO notes(tenant_id,deal_id,contact_id,lead_id,body,author,created_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (tenant_id, deal_id, contact_id, lead_id, body.strip(), author, now()),
        )
        con.commit()
        row = con.execute("SELECT * FROM notes WHERE id=?", (cur.lastrowid,)).fetchone()
        return dict(row)
    finally:
        con.close()


def add_call(tenant_id: str, deal_id: int | None = None, contact_id: int | None = None,
             direction: str = "out", duration_sec: int = 0, result: str | None = None,
             comment: str | None = None, author: str | None = None) -> dict:
    tenant(tenant_id)
    if direction not in ("in", "out"):
        raise CrmError("direction: только in или out")
    if deal_id is not None and get_deal(deal_id, with_children=False)["tenant_id"] != tenant_id:
        raise CrmError("сделка принадлежит другому тенанту", 403)
    con = connect()
    try:
        cur = con.execute(
            "INSERT INTO calls(tenant_id,deal_id,contact_id,direction,duration_sec,result,comment,author,created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (tenant_id, deal_id, contact_id, direction, int(duration_sec), result, comment, author, now()),
        )
        con.commit()
        return dict(con.execute("SELECT * FROM calls WHERE id=?", (cur.lastrowid,)).fetchone())
    finally:
        con.close()
