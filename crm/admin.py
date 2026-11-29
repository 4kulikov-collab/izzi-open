"""Настройки мини-CRM TravelHub63 — то, что заполняет собственник системы.

Что здесь есть:
  /crm/settings                     — страница настроек (три вкладки)
  /crm/api/settings/schema          — какие поля и подписи показывать
  /crm/api/requisites[...]          — юрлица: создать, изменить, удалить
  /crm/api/operators[...]           — туроператоры и их финансовое обеспечение
  /crm/api/doc-templates[...]       — шаблоны документов: текст, файл, версии, удаление
  /crm/api/contracts/render         — собрать договор по заявке в PDF

Правило: менять настройки может только владелец (owner) или директор.
Каждое изменение пишется в crm_events и в историю версий шаблона.
"""
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

import store as S
import registry as REG

BASE = os.path.dirname(os.path.abspath(__file__))
TPL = os.path.join(BASE, "templates")
ROOT = "/opt/hermes-izzi"
DB_PATH = os.environ.get("CRM_DB", os.path.join(BASE, "crm.db"))
UPLOADS = os.path.join(ROOT, "data", "contract_templates", "uploads")
OUTBOX = os.path.join(ROOT, "outbox", "contracts")
EXTRACTS = os.path.join(ROOT, "data", "contract_templates", "registry")


# --- кеш сведений реестра (ФЗ-132) ---------------------------------------
# Финобеспечение меняется раз в год, поэтому карточку туроператора и готовый
# блок для договора держим в кеше: реестр дёргаем один раз в год либо по
# кнопке «Сверить с реестром», остальное время договор собирается без сети.

CACHE_YEAR_DAYS = 365
CACHE_RENEW_BEFORE = 30          # за 30 дней до конца гарантии обновляем сами


def _guarantee_block(op: dict, checked_at: str, source: str, url: str) -> str:
    """Готовый текст блока о туроператоре и его финобеспечении для договора."""
    rn = (op.get("reg_number") or "").strip()
    parts = [
        f"Туроператор: {op.get('full_name') or op.get('name') or ''}"
        + (f" ({op['name']})" if op.get("name") and op.get("full_name") and op["name"] != op["full_name"] else "")
        + (f", {rn}" if rn.upper().startswith("РТО") else (f", РТО {rn}" if rn else ""))
        + (f", ИНН {op['inn']}" if op.get("inn") else "")
        + (f", ОГРН {op['ogrn']}" if op.get("ogrn") else "") + ".",
    ]
    if op.get("address"):
        parts.append(f"Адрес: {op['address']}.")
    if op.get("site"):
        parts.append(f"Сайт: {op['site']}.")
    g = []
    if op.get("guarantee_method"):
        g.append(op["guarantee_method"])
    if op.get("guarantee_amount") and op["guarantee_amount"] != "не требуется":
        g.append(f"размер {op['guarantee_amount']} руб.")
    elif op.get("guarantee_amount") == "не требуется":
        g.append("финансовое обеспечение не требуется")
    if op.get("guarantee_contract"):
        g.append(f"договор {op['guarantee_contract']}")
    if op.get("guarantee_period"):
        g.append(f"срок действия {op['guarantee_period']}")
    if op.get("guarantee_company"):
        g.append(op["guarantee_company"])
    if g:
        scope = (op.get("guarantee_scope") or "").strip()
        parts.append("Финансовое обеспечение ответственности туроператора"
                     + (f" (виды туризма: {scope})" if scope else "") + ": " + ", ".join(g) + ".")
    parts.append(f"Сведения получены из {source} {checked_at}"
                 + (f", {url}" if url else "") + ".")
    return " ".join(parts)


def _cache_write(con, op_id: int, op: dict, payload: dict, extract_path: str,
                 subject_id: str, stype: str, source: str, url: str) -> dict:
    checked = payload.get("registry_checked_at") or time.strftime("%Y-%m-%d %H:%M")
    today = dt.date.today()
    refresh = today + dt.timedelta(days=CACHE_YEAR_DAYS)
    try:
        vt = dt.date.fromisoformat(str(payload.get("guarantee_valid_to") or "")[:10])
        if vt >= today:
            # гарантия ещё действует — держим кеш до дня после её окончания,
            # за 14 дней до срока оператора ежедневно проверяет ops/registry_guard.py
            refresh = min(refresh, vt + dt.timedelta(days=1))
        else:
            # срок вышел — переспросим через неделю (и страж ежедневно, пока не продлят)
            refresh = min(refresh, today + dt.timedelta(days=7))
    except ValueError:
        pass
    block = _guarantee_block(payload, checked, source, url)
    con.execute(
        "INSERT INTO registry_cache(operator_id,payload,block,extract_path,subject_id,subject_type,"
        "checked_at,refresh_after,source,hits) VALUES (?,?,?,?,?,?,?,?,?,0)"
        " ON CONFLICT(operator_id) DO UPDATE SET payload=excluded.payload, block=excluded.block,"
        " extract_path=COALESCE(excluded.extract_path, registry_cache.extract_path),"
        " subject_id=excluded.subject_id, subject_type=excluded.subject_type,"
        " checked_at=excluded.checked_at, refresh_after=excluded.refresh_after, source=excluded.source",
        (op_id, json.dumps(payload, ensure_ascii=False), block, extract_path or "",
         subject_id, stype, checked, refresh.isoformat(), source))
    con.commit()
    return {"operator_id": op_id, "payload": payload, "block": block, "extract_path": extract_path,
            "subject_id": subject_id, "subject_type": stype, "checked_at": checked,
            "refresh_after": refresh.isoformat(), "source": source,
            "from_cache": False, "stale": False}


def registry_cache(op_id: int, force: bool = False, want_extract: bool = True) -> dict:
    """Сведения туроператора из кеша; к реестру обращаемся только если кеш устарел."""
    con = _con()
    try:
        row = con.execute("SELECT * FROM tour_operators WHERE id=?", (op_id,)).fetchone()
        if not row:
            raise HTTPException(404, "туроператора нет")
        op = dict(row)
        c = con.execute("SELECT * FROM registry_cache WHERE operator_id=?", (op_id,)).fetchone()
        today = dt.date.today().isoformat()
        if c and not force and (c["refresh_after"] or "") >= today:
            con.execute("UPDATE registry_cache SET hits=hits+1 WHERE operator_id=?", (op_id,))
            con.commit()
            return {"operator_id": op_id, "payload": json.loads(c["payload"]), "block": c["block"],
                    "extract_path": c["extract_path"], "subject_id": c["subject_id"],
                    "subject_type": c["subject_type"] or "TOUROPERATOR", "checked_at": c["checked_at"],
                    "refresh_after": c["refresh_after"], "source": c["source"],
                    "from_cache": True, "stale": False}
        subject_id = (op.get("registry_subject_id") or "").strip()
        stype = (op.get("registry_subject_type") or "TOUROPERATOR").upper()
        try:
            if not subject_id:
                found = REG.find_operator(op.get("reg_number") or op.get("inn") or op.get("name") or "")
                if not found:
                    raise REG.RegistryError("в реестре не найден туроператор по этим данным")
                subject_id = found["id"]
            card = REG.subject(subject_id, "TOUROPERATOR")
            payload = REG.normalize(card, "TOUROPERATOR")
            payload["registry_subject_id"] = subject_id
            payload["registry_subject_type"] = "TOUROPERATOR"
            extract_path = ""
            if want_extract:
                try:
                    extract_path = REG.save_extract(subject_id, "TOUROPERATOR", EXTRACTS,
                                                    payload.get("name") or subject_id)
                    payload["registry_extract"] = extract_path
                except REG.RegistryError:
                    extract_path = (c["extract_path"] if c else "") or ""
        except REG.RegistryError as exc:
            if not c:
                raise HTTPException(502, f"реестр не ответил: {exc}; повторите сверку позже") from exc
            # реестр недоступен — работаем на прошлом кеше, но помечаем, что он не обновлён
            con.execute("UPDATE registry_cache SET hits=hits+1 WHERE operator_id=?", (op_id,))
            con.commit()
            return {"operator_id": op_id, "payload": json.loads(c["payload"]), "block": c["block"],
                    "extract_path": c["extract_path"], "subject_id": c["subject_id"],
                    "subject_type": c["subject_type"] or "TOUROPERATOR", "checked_at": c["checked_at"],
                    "refresh_after": c["refresh_after"], "source": c["source"],
                    "from_cache": True, "stale": True, "error": str(exc)}
        cols = {r[1] for r in con.execute("PRAGMA table_info(tour_operators)")}
        safe = {}
        for k, v in payload.items():
            key = "guarantees_json" if k == "guarantees" else k
            if key in cols:
                safe[key] = json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
        sets = ", ".join(f"{k}=?" for k in safe)
        con.execute(f"UPDATE tour_operators SET {sets} WHERE id=?", (*safe.values(), op_id))
        con.commit()
        return _cache_write(con, op_id, op, payload, extract_path, subject_id, "TOUROPERATOR",
                            REG.SOURCE_NAME, payload.get("registry_url") or "")
    finally:
        con.close()
RENDER = os.path.join(ROOT, "ops", "contract_render.py")

router = APIRouter()

# --- поля для форм --------------------------------------------------------

REQ_FIELDS = [
    ("full_name", "Полное наименование / ФИО ИП"),
    ("short_name", "Короткое название"),
    ("agent_reg_number", "Номер в реестре турагентов (РТА)"),
    ("ogrn", "ОГРН / ОГРНИП"),
    ("inn", "ИНН"),
    ("kpp", "КПП (для ООО)"),
    ("legal_address", "Юридический адрес"),
    ("postal_address", "Почтовый адрес"),
    ("office_hours", "Режим работы офиса"),
    ("bank_name", "Банк"),
    ("rs", "Расчётный счёт"),
    ("ks", "Корреспондентский счёт"),
    ("bik", "БИК"),
    ("director_position", "Должность подписанта"),
    ("director_name", "ФИО подписанта"),
    ("phone", "Телефон"),
    ("email", "Почта"),
    ("site", "Сайт"),
]

OP_FIELDS = [
    ("name", "Короткое название"),
    ("full_name", "Полное наименование"),
    ("reg_number", "Номер в реестре туроператоров (РТО)"),
    ("address", "Адрес"),
    ("phone", "Телефон"),
    ("site", "Сайт"),
    ("agent_contract", "Номер договора с турагентом"),
    ("guarantee_method", "Способ финобеспечения"),
    ("guarantee_amount", "Размер финобеспечения"),
    ("guarantee_contract", "Договор / гарантия №"),
    ("guarantee_period", "Срок действия обеспечения"),
    ("guarantee_company", "Организация, выдавшая обеспечение"),
    ("guarantee_company_address", "Адрес этой организации"),
    ("association_name", "Объединение туроператоров"),
    ("association_address", "Адрес объединения"),
    ("association_phone", "Телефон объединения"),
    ("association_site", "Сайт объединения"),
]

DOC_KINDS = [
    ("contract", "Договор"),
    ("act", "Акт"),
    ("consent", "Согласие"),
    ("invoice", "Счёт"),
    ("other", "Другое"),
]


def _con() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def init() -> None:
    os.makedirs(UPLOADS, exist_ok=True)
    os.makedirs(OUTBOX, exist_ok=True)
    os.makedirs(EXTRACTS, exist_ok=True)
    con = _con()
    try:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS doc_templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL DEFAULT 'travelhub63',
                code TEXT NOT NULL,
                name TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'contract',
                body TEXT DEFAULT '',
                file_name TEXT,
                file_path TEXT,
                version INTEGER NOT NULL DEFAULT 1,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                updated_by TEXT,
                UNIQUE (tenant_id, code)
            );
            CREATE TABLE IF NOT EXISTS doc_template_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                template_id INTEGER NOT NULL,
                version INTEGER NOT NULL,
                body TEXT,
                file_name TEXT,
                note TEXT,
                created_at TEXT NOT NULL,
                created_by TEXT
            );
            -- кеш сведений реестра ЕФРТ: тянем раз в год, договор собираем из кеша
            CREATE TABLE IF NOT EXISTS registry_cache (
                operator_id INTEGER PRIMARY KEY,
                payload TEXT NOT NULL,
                block TEXT NOT NULL,
                extract_path TEXT,
                subject_id TEXT,
                subject_type TEXT,
                checked_at TEXT NOT NULL,
                refresh_after TEXT NOT NULL,
                source TEXT,
                hits INTEGER NOT NULL DEFAULT 0
            );
            -- полный перечень туроператоров реестра: обновляем раз в месяц,
            -- исчезнувших помечаем, новых добавляем
            CREATE TABLE IF NOT EXISTS registry_operators (
                efrt_uuid TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                reg_number TEXT,
                ogrn TEXT,
                in_registry INTEGER NOT NULL DEFAULT 1,
                ours INTEGER NOT NULL DEFAULT 0,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                operator_id INTEGER,
                details_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_regop_name ON registry_operators(name);
            CREATE INDEX IF NOT EXISTS idx_regop_ours ON registry_operators(ours, in_registry);
            -- журнал сверок полного перечня
            CREATE TABLE IF NOT EXISTS registry_sync_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                synced_at TEXT NOT NULL,
                total INTEGER NOT NULL,
                added INTEGER NOT NULL,
                returned INTEGER NOT NULL,
                gone INTEGER NOT NULL,
                by_login TEXT
            );
            """
        )
        # IZZI-PATCH (26.11.2026): эти пять таблиц до сих пор существовали только в
        # боевой базе — их когда-то создали руками. На свежей базе (новый офис,
        # приёмка) падал init и не работали тур в сделке, реквизиты и договоры.
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS company_requisites (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL, code TEXT,
                full_name TEXT NOT NULL, short_name TEXT,
                ogrn TEXT, inn TEXT, kpp TEXT,
                legal_address TEXT, postal_address TEXT,
                bank_name TEXT, rs TEXT, ks TEXT, bik TEXT,
                director_name TEXT, director_position TEXT,
                email TEXT, site TEXT, phone TEXT, office_hours TEXT,
                is_default INTEGER DEFAULT 0, agent_reg_number TEXT,
                created_at TEXT DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS tour_operators (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL, code TEXT, name TEXT NOT NULL,
                reg_name TEXT, reg_number TEXT, guarantee_info TEXT,
                full_name TEXT, address TEXT, phone TEXT, site TEXT,
                agent_contract TEXT, guarantee_method TEXT, guarantee_amount TEXT,
                guarantee_contract TEXT, guarantee_period TEXT, guarantee_company TEXT,
                guarantee_company_address TEXT, association_name TEXT, association_address TEXT,
                association_phone TEXT, association_site TEXT,
                created_at TEXT DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS deal_tour (
                deal_id INTEGER PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                operator_id INTEGER REFERENCES tour_operators(id),
                company_id INTEGER REFERENCES company_requisites(id),
                deal_number TEXT, country TEXT, departure_city TEXT,
                date_from TEXT, date_to TEXT, nights INTEGER,
                hotel_info TEXT, flight_info TEXT, transfer_info TEXT, visa_info TEXT,
                extra_services TEXT, insurance_note TEXT,
                adults INTEGER DEFAULT 1, children INTEGER DEFAULT 0,
                tour_price REAL, tour_price_usd REAL, currency_rate REAL,
                info_service_price REAL DEFAULT 0, payment_deadline TEXT,
                updated_at TEXT DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS deal_tourists (
                id INTEGER PRIMARY KEY AUTOINCREMENT, deal_id INTEGER NOT NULL,
                fio TEXT NOT NULL, birth_date TEXT, passport TEXT,
                is_child INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS contracts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL, deal_id INTEGER NOT NULL,
                kind TEXT DEFAULT 'turist_product', number TEXT, doc_date TEXT,
                template_version TEXT, pdf_path TEXT, sha256 TEXT,
                status TEXT DEFAULT 'draft', sign_channel TEXT,
                sign_code_hash TEXT, sign_code_sent_at TEXT, signed_at TEXT, sign_ip TEXT,
                created_at TEXT DEFAULT (datetime('now'))
            );
            CREATE INDEX IF NOT EXISTS idx_contracts_deal ON contracts(deal_id);
            """
        )
        # поля, которые приходят из реестра туроператоров (ЕФРТ)
        have = {r[1] for r in con.execute("PRAGMA table_info(tour_operators)")}
        for col, ddl in (
            ("reg_agent_number", "TEXT"), ("inn", "TEXT"), ("kpp", "TEXT"), ("ogrn", "TEXT"),
            ("registry_site", "TEXT"), ("registry_spheres", "TEXT"),
            ("guarantee_valid_from", "TEXT"), ("guarantee_valid_to", "TEXT"),
            ("guarantee_document", "TEXT"), ("guarantee_document_date", "TEXT"),
            ("personal_fund", "TEXT"), ("outbound_total_price", "TEXT"),
            ("outbound_travelers", "TEXT"), ("registry_checked_at", "TEXT"),
            ("registry_source", "TEXT"), ("registry_url", "TEXT"), ("registry_json", "TEXT"),
            ("registry_subject_id", "TEXT"), ("registry_subject_type", "TEXT"),
            ("registry_extract", "TEXT"),
            ("guarantee_scope", "TEXT"), ("guarantees_json", "TEXT"),
        ):
            if col not in have:
                con.execute(f"ALTER TABLE tour_operators ADD COLUMN {col} {ddl}")
        # поиск по кириллице: SQLite не умеет UPPER() для русских букв — держим отдельную колонку
        rcols = {r[1] for r in con.execute("PRAGMA table_info(registry_operators)")}
        if rcols and "name_uc" not in rcols:
            con.execute("ALTER TABLE registry_operators ADD COLUMN name_uc TEXT")
        miss = con.execute("SELECT efrt_uuid, name FROM registry_operators WHERE name_uc IS NULL").fetchall()
        for uid, nm in miss:
            con.execute("UPDATE registry_operators SET name_uc=? WHERE efrt_uuid=?",
                        ((nm or "").upper(), uid))
        con.commit()
    finally:
        con.close()


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


# --- доступ ---------------------------------------------------------------

def _token(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get("crm_session", "")


def _me(request: Request, roles=("owner", "director")) -> dict:
    con = S.connect()
    try:
        me = S.whoami(con, _token(request))
    finally:
        con.close()
    if not me:
        raise HTTPException(401, "нужен вход в систему")
    if me.get("role") not in roles:
        raise HTTPException(403, "настройки меняет только собственник системы")
    return me


def _log(entity: str, entity_id, action: str, payload: dict, login: str) -> None:
    con = _con()
    try:
        S.event(con, "travelhub63", entity, str(entity_id), action, payload, login)
        con.commit()
    finally:
        con.close()


# --- страница -------------------------------------------------------------

@router.get("/settings", response_class=HTMLResponse)
def page_settings():
    with open(os.path.join(TPL, "settings.html"), "r", encoding="utf-8") as f:
        return HTMLResponse(f.read())


@router.get("/api/settings/schema")
def api_schema(request: Request):
    _me(request, ("owner", "director", "manager"))
    return {"requisites": REQ_FIELDS, "operators": OP_FIELDS, "kinds": DOC_KINDS}


# --- юрлица ---------------------------------------------------------------

def _rows(sql: str, args=()) -> list:
    con = _con()
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


@router.get("/api/requisites")
def api_req_list(request: Request):
    _me(request, ("owner", "director", "manager"))
    return _rows("SELECT * FROM company_requisites WHERE tenant_id='travelhub63' ORDER BY is_default DESC, id")


@router.post("/api/requisites")
async def api_req_save(request: Request):
    me = _me(request)
    data = await request.json()
    cols = [c for c, _ in REQ_FIELDS] + ["code", "is_default"]
    vals = {c: (data.get(c) or "").strip() for c in cols if c != "is_default"}
    vals["is_default"] = 1 if data.get("is_default") else 0
    if not vals.get("full_name"):
        raise HTTPException(400, "нужно полное наименование")
    con = _con()
    try:
        rid = data.get("id")
        if rid:
            sets = ", ".join(f"{k}=?" for k in vals)
            con.execute(f"UPDATE company_requisites SET {sets} WHERE id=? AND tenant_id='travelhub63'",
                        (*vals.values(), rid))
        else:
            vals["code"] = vals.get("code") or re.sub(r"\W+", "-", vals["full_name"].lower())[:24]
            vals["tenant_id"] = "travelhub63"
            vals["created_at"] = _now()
            collist = ", ".join(vals)
            con.execute(f"INSERT INTO company_requisites ({collist}) VALUES ({', '.join('?' * len(vals))})",
                        tuple(vals.values()))
            rid = con.execute("SELECT last_insert_rowid()").fetchone()[0]
        if vals["is_default"]:
            con.execute("UPDATE company_requisites SET is_default=0 WHERE tenant_id='travelhub63' AND id<>?", (rid,))
        con.commit()
    finally:
        con.close()
    _log("company_requisites", rid, "saved", {"full_name": vals["full_name"]}, me["login"])
    return {"ok": True, "id": rid}


@router.delete("/api/requisites/{rid}")
def api_req_delete(rid: int, request: Request):
    me = _me(request)
    con = _con()
    try:
        con.execute("DELETE FROM company_requisites WHERE id=? AND tenant_id='travelhub63'", (rid,))
        con.commit()
    finally:
        con.close()
    _log("company_requisites", rid, "deleted", {}, me["login"])
    return {"ok": True}


# --- туроператоры ---------------------------------------------------------

@router.get("/api/operators")
def api_op_list(request: Request):
    _me(request, ("owner", "director", "manager"))
    rows = _rows("SELECT o.*, c.checked_at AS cache_checked_at, c.refresh_after AS cache_until,"
                 " c.hits AS cache_hits, c.extract_path AS cache_extract"
                 " FROM tour_operators o LEFT JOIN registry_cache c ON c.operator_id=o.id"
                 " WHERE o.tenant_id='travelhub63' ORDER BY o.name")
    today = dt.date.today().isoformat()
    for r in rows:
        st = REG.guarantee_status(r)
        r["guarantee_state"] = st["state"]
        r["guarantee_text"] = st["text"]
        r["cache_fresh"] = (r.get("cache_until") or "") >= today
    return rows


# --- реестр туроператоров (ЕФРТ) -----------------------------------------
# По ФЗ-132 сведения о туроператоре и его финансовом обеспечении берутся
# из реестра: их подставляем в договор, руками не сочиняем.

@router.get("/api/registry/search")
def api_reg_search(request: Request, q: str = ""):
    _me(request, ("owner", "director", "manager"))
    if not q.strip():
        raise HTTPException(400, "что искать: номер РТО/РТА, ИНН или название")
    try:
        return {"ok": True, "items": REG.search(q)}
    except REG.RegistryError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post("/api/operators/{oid}/registry-sync")
async def api_op_registry_sync(oid: int, request: Request):
    """Сверить данные туроператора с реестром ЕФРТ и положить их в кеш."""
    me = _me(request)
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    cache = registry_cache(oid, force=True, want_extract=True)
    fresh = cache["payload"]
    st = REG.guarantee_status(fresh)
    _log("tour_operators", oid, "registry_sync",
         {"reg_number": fresh.get("reg_number"), "checked": cache["checked_at"],
          "refresh_after": cache["refresh_after"]}, me["login"])
    return {"ok": True, "reg_number": fresh.get("reg_number"), "checked_at": cache["checked_at"],
            "guarantee": st, "extract": os.path.basename(cache.get("extract_path") or ""),
            "cached": True, "refresh_after": cache["refresh_after"],
            "from_cache": cache["from_cache"], "stale": cache.get("stale", False),
            "fields": {k: fresh.get(k) for k in (
                "name", "full_name", "reg_number", "reg_agent_number", "inn", "kpp", "ogrn",
                "address", "site", "registry_spheres", "guarantee_method", "guarantee_amount",
                "guarantee_contract", "guarantee_period", "guarantee_company",
                "personal_fund", "outbound_total_price", "outbound_travelers")}}


@router.get("/api/registry/cache")
def api_registry_cache(request: Request):
    """Что лежит в кеше реестра: когда сверено, когда обновим, сколько раз брали."""
    _me(request, ("owner", "director", "manager"))
    rows = _rows(
        "SELECT c.operator_id, o.name, o.reg_number, c.checked_at, c.refresh_after, c.hits,"
        " c.extract_path, c.source FROM registry_cache c"
        " LEFT JOIN tour_operators o ON o.id=c.operator_id ORDER BY c.checked_at DESC")
    today = dt.date.today().isoformat()
    for r in rows:
        r["fresh"] = (r.get("refresh_after") or "") >= today
        r["extract"] = os.path.basename(r.pop("extract_path") or "")
    return rows


@router.get("/api/operators/{oid}/extract")
def api_op_extract(oid: int, request: Request):
    """Выписка из реестра по туроператору (PDF). Скачиваем заново, если файла нет."""
    _me(request, ("owner", "director", "manager"))
    con = _con()
    try:
        row = con.execute("SELECT * FROM tour_operators WHERE id=?", (oid,)).fetchone()
    finally:
        con.close()
    if not row:
        raise HTTPException(404, "туроператора нет")
    path = row["registry_extract"] if "registry_extract" in row.keys() else ""
    if not path or not os.path.exists(path):
        sid = row["registry_subject_id"] if "registry_subject_id" in row.keys() else ""
        if not sid:
            raise HTTPException(409, "сначала сверьте оператора с реестром")
        try:
            path = REG.save_extract(sid, "TOUROPERATOR", EXTRACTS, row["name"] or sid)
        except REG.RegistryError as exc:
            raise HTTPException(502, f"реестр: {exc}") from exc
        con = _con()
        try:
            con.execute("UPDATE tour_operators SET registry_extract=? WHERE id=?", (path, oid))
            con.commit()
        finally:
            con.close()
    return FileResponse(path, media_type="application/pdf",
                        filename=f"Выписка_ЕФРТ_{row['reg_number'] or oid}.pdf")


def _sync_registry_all(login: str = "system") -> dict:
    """Полная сверка перечня туроператоров с реестром: новые добавляем, исчезнувших помечаем."""
    items = REG.all_operators()
    now = _now()
    con = _con()
    try:
        existing = {r["efrt_uuid"]: dict(r) for r in
                    con.execute("SELECT efrt_uuid, in_registry, ours FROM registry_operators")}
        seen, added, returned = set(), 0, 0
        for it in items:
            uid = it["id"]
            seen.add(uid)
            old = existing.get(uid)
            if old is None:
                con.execute(
                    "INSERT INTO registry_operators (efrt_uuid,name,name_uc,reg_number,ogrn,in_registry,ours,"
                    "first_seen,last_seen) VALUES (?,?,?,?,?,1,0,?,?)",
                    (uid, it["name"], it["name"].upper(), it["reg_number"], it["ogrn"], now, now))
                added += 1
            else:
                if not old["in_registry"]:
                    returned += 1
                con.execute(
                    "UPDATE registry_operators SET name=?, name_uc=?, reg_number=?, ogrn=?, in_registry=1,"
                    " last_seen=? WHERE efrt_uuid=?",
                    (it["name"], it["name"].upper(), it["reg_number"], it["ogrn"], now, uid))
        gone = [u for u, r in existing.items() if u not in seen and r["in_registry"]]
        for u in gone:
            con.execute("UPDATE registry_operators SET in_registry=0 WHERE efrt_uuid=?", (u,))
        con.execute(
            "INSERT INTO registry_sync_log (synced_at,total,added,returned,gone,by_login)"
            " VALUES (?,?,?,?,?,?)", (now, len(items), added, returned, len(gone), login))
        # связываем наши карточки операторов с реестром по номеру РТО
        con.execute(
            "UPDATE registry_operators SET operator_id=("
            " SELECT o.id FROM tour_operators o WHERE o.tenant_id='travelhub63'"
            " AND (o.reg_number=registry_operators.reg_number OR o.reg_number LIKE '%'||registry_operators.reg_number||'%')"
            " LIMIT 1) WHERE operator_id IS NULL")
        con.commit()
        active = con.execute("SELECT COUNT(*) FROM registry_operators WHERE in_registry=1").fetchone()[0]
        ours = con.execute("SELECT COUNT(*) FROM registry_operators WHERE ours=1").fetchone()[0]
    finally:
        con.close()
    return {"ok": True, "synced_at": now, "total": len(items), "active": active,
            "added": added, "returned": returned, "gone": len(gone), "ours": ours}


@router.post("/api/registry/sync-all")
def api_registry_sync_all(request: Request):
    """Кнопка «Подтянуть из реестра»: забирает весь перечень туроператоров."""
    me = _me(request)
    try:
        res = _sync_registry_all(me["login"])
    except REG.RegistryError as exc:
        raise HTTPException(502, f"реестр не ответил: {exc}") from exc
    _log("registry_operators", "all", "sync_all",
         {"total": res["total"], "added": res["added"], "gone": res["gone"]}, me["login"])
    return res


@router.get("/api/registry/operators")
def api_registry_operators(request: Request, q: str = "", ours: int = 0, limit: int = 40):
    """Поиск по полному перечню реестра (название, РТО, ОГРН)."""
    _me(request, ("owner", "director", "manager"))
    sql = ("SELECT efrt_uuid,name,reg_number,ogrn,in_registry,ours,operator_id,details_at,last_seen"
           " FROM registry_operators WHERE 1=1")
    args: list = []
    if ours:
        sql += " AND ours=1"
    if q.strip():
        sql += " AND (name_uc LIKE ? ESCAPE '\\' OR reg_number LIKE ? OR ogrn LIKE ?)"
        esc = q.strip().upper().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        args += [f"%{esc}%", f"%{q.strip()}%", f"%{q.strip()}%"]
    sql += " ORDER BY ours DESC, in_registry DESC, name LIMIT ?"
    args.append(max(1, min(int(limit), 200)))
    rows = _rows(sql, tuple(args))
    con = _con()
    try:
        last = con.execute("SELECT * FROM registry_sync_log ORDER BY id DESC LIMIT 1").fetchone()
    finally:
        con.close()
    return {"items": rows, "last_sync": dict(last) if last else None}


@router.post("/api/registry/operators/{efrt_uuid}/add")
def api_registry_operator_add(efrt_uuid: str, request: Request):
    """Взять оператора из перечня в работу: карточка + финобеспечение из реестра."""
    me = _me(request)
    con = _con()
    try:
        r = con.execute("SELECT * FROM registry_operators WHERE efrt_uuid=?", (efrt_uuid,)).fetchone()
    finally:
        con.close()
    if not r:
        raise HTTPException(404, "такого оператора нет в перечне")
    con = _con()
    try:
        oid = r["operator_id"] or 0
        if oid:
            row = con.execute("SELECT id FROM tour_operators WHERE id=?", (oid,)).fetchone()
            oid = row["id"] if row else 0
        if not oid:
            con.execute(
                "INSERT INTO tour_operators (tenant_id,code,name,reg_number,created_at)"
                " VALUES ('travelhub63',?,?,?,?)",
                (re.sub(r"\W+", "-", (r["name"] or "").lower())[:24], r["name"],
                 r["reg_number"] or "", _now()))
            oid = con.execute("SELECT last_insert_rowid()").fetchone()[0]
        con.execute("UPDATE registry_operators SET ours=1, operator_id=? WHERE efrt_uuid=?",
                    (oid, efrt_uuid))
        con.commit()
    finally:
        con.close()
    try:
        cache = registry_cache(oid, force=True, want_extract=True)
    except HTTPException as exc:
        _log("tour_operators", oid, "registry_add", {"efrt_uuid": efrt_uuid,
                                                     "error": str(exc.detail)}, me["login"])
        return {"ok": False, "id": oid, "error": str(exc.detail)}
    st = REG.guarantee_status(cache["payload"])
    con = _con()
    try:
        con.execute("UPDATE registry_operators SET details_at=? WHERE efrt_uuid=?", (_now(), efrt_uuid))
        con.commit()
    finally:
        con.close()
    _log("tour_operators", oid, "registry_add", {"efrt_uuid": efrt_uuid,
                                                 "reg_number": cache["payload"].get("reg_number")},
         me["login"])
    return {"ok": True, "id": oid, "reg_number": cache["payload"].get("reg_number"),
            "checked_at": cache["checked_at"], "refresh_after": cache["refresh_after"],
            "guarantee": st, "block": cache["block"]}


@router.post("/api/operators")
async def api_op_save(request: Request):
    me = _me(request)
    data = await request.json()
    vals = {c: (data.get(c) or "").strip() for c, _ in OP_FIELDS}
    if not vals.get("name"):
        raise HTTPException(400, "нужно название туроператора")
    con = _con()
    try:
        oid = data.get("id")
        if oid:
            sets = ", ".join(f"{k}=?" for k in vals)
            con.execute(f"UPDATE tour_operators SET {sets} WHERE id=? AND tenant_id='travelhub63'",
                        (*vals.values(), oid))
        else:
            vals["code"] = re.sub(r"\W+", "-", vals["name"].lower())[:24]
            vals["tenant_id"] = "travelhub63"
            vals["created_at"] = _now()
            con.execute(f"INSERT INTO tour_operators ({', '.join(vals)}) VALUES ({', '.join('?' * len(vals))})",
                        tuple(vals.values()))
            oid = con.execute("SELECT last_insert_rowid()").fetchone()[0]
        con.commit()
    finally:
        con.close()
    _log("tour_operators", oid, "saved", {"name": vals["name"]}, me["login"])
    return {"ok": True, "id": oid}


@router.delete("/api/operators/{oid}")
def api_op_delete(oid: int, request: Request):
    me = _me(request)
    con = _con()
    try:
        con.execute("DELETE FROM tour_operators WHERE id=? AND tenant_id='travelhub63'", (oid,))
        con.commit()
    finally:
        con.close()
    _log("tour_operators", oid, "deleted", {}, me["login"])
    return {"ok": True}


# --- шаблоны документов ---------------------------------------------------

def _read_upload(name: str, raw: bytes) -> str:
    """Достать текст из загруженного файла: txt/docx/pdf."""
    low = name.lower()
    if low.endswith(".txt"):
        return raw.decode("utf-8", "replace")
    tmp = os.path.join(UPLOADS, f"_tmp_{int(time.time()*1000)}_{os.path.basename(name)}")
    with open(tmp, "wb") as f:
        f.write(raw)
    try:
        if low.endswith(".pdf"):
            from pypdf import PdfReader
            return "\n".join((p.extract_text() or "") for p in PdfReader(tmp).pages)
        if low.endswith(".docx"):
            import zipfile
            with zipfile.ZipFile(tmp) as z:
                xml = z.read("word/document.xml").decode("utf-8", "replace")
            xml = re.sub(r"</w:p>", "\n", xml)
            return re.sub(r"<[^>]+>", "", xml)
        return ""
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


@router.get("/api/doc-templates")
def api_docs(request: Request):
    _me(request, ("owner", "director", "manager"))
    return _rows("SELECT id, code, name, kind, version, is_active, file_name, updated_at, updated_by,"
                 " length(body) AS body_len FROM doc_templates WHERE tenant_id='travelhub63' ORDER BY kind, name")


@router.get("/api/doc-templates/{tid}")
def api_doc_get(tid: int, request: Request):
    _me(request, ("owner", "director", "manager"))
    r = _rows("SELECT * FROM doc_templates WHERE id=?", (tid,))
    if not r:
        raise HTTPException(404, "шаблона нет")
    return r[0]


@router.get("/api/doc-templates/{tid}/versions")
def api_doc_versions(tid: int, request: Request):
    _me(request, ("owner", "director", "manager"))
    return _rows("SELECT id, version, file_name, note, created_at, created_by, length(body) AS body_len"
                 " FROM doc_template_versions WHERE template_id=? ORDER BY version DESC", (tid,))


@router.post("/api/doc-templates")
async def api_doc_create(request: Request):
    me = _me(request)
    data = await request.json()
    name = (data.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "нужно название шаблона")
    code = (data.get("code") or "").strip() or re.sub(r"\W+", "-", name.lower())[:24]
    con = _con()
    try:
        con.execute("INSERT INTO doc_templates (tenant_id, code, name, kind, body, created_at, updated_at, updated_by)"
                    " VALUES ('travelhub63',?,?,?,?,?,?,?)",
                    (code, name, data.get("kind") or "contract", data.get("body") or "", _now(), _now(), me["login"]))
        con.commit()
        tid = con.execute("SELECT last_insert_rowid()").fetchone()[0]
    finally:
        con.close()
    _log("doc_template", tid, "created", {"name": name}, me["login"])
    return {"ok": True, "id": tid}


@router.post("/api/doc-templates/{tid}")
async def api_doc_save(tid: int, request: Request):
    me = _me(request)
    data = await request.json()
    con = _con()
    try:
        row = con.execute("SELECT * FROM doc_templates WHERE id=?", (tid,)).fetchone()
        if not row:
            raise HTTPException(404, "шаблона нет")
        body = data.get("body", row["body"])
        name = (data.get("name") or row["name"]).strip()
        kind = data.get("kind") or row["kind"]
        changed = body != (row["body"] or "")
        ver = row["version"] + (1 if changed else 0)
        con.execute("INSERT INTO doc_template_versions (template_id, version, body, file_name, note, created_at, created_by)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (tid, row["version"], row["body"], row["file_name"],
                     (data.get("note") or "правка текста") if changed else "без изменений", _now(), me["login"]))
        con.execute("UPDATE doc_templates SET name=?, kind=?, body=?, version=?, updated_at=?, updated_by=? WHERE id=?",
                    (name, kind, body, ver, _now(), me["login"], tid))
        con.commit()
    finally:
        con.close()
    _log("doc_template", tid, "saved", {"version": ver}, me["login"])
    return {"ok": True, "version": ver}


@router.post("/api/doc-templates/{tid}/upload")
async def api_doc_upload(tid: int, request: Request, file: UploadFile = File(...)):
    me = _me(request)
    raw = await file.read()
    name = os.path.basename(file.filename or "file.txt")
    text = _read_upload(name, raw)
    con = _con()
    try:
        row = con.execute("SELECT * FROM doc_templates WHERE id=?", (tid,)).fetchone()
        if not row:
            raise HTTPException(404, "шаблона нет")
        safe = re.sub(r"[^\w.\-]+", "_", name)[:80]
        path = os.path.join(UPLOADS, f"t{tid}_v{row['version']+1}_{safe}")
        with open(path, "wb") as f:
            f.write(raw)
        new_body = text or row["body"] or ""
        ver = row["version"] + 1
        con.execute("INSERT INTO doc_template_versions (template_id, version, body, file_name, note, created_at, created_by)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (tid, row["version"], row["body"], row["file_name"], f"загружен файл {name}", _now(), me["login"]))
        con.execute("UPDATE doc_templates SET body=?, file_name=?, file_path=?, version=?, updated_at=?, updated_by=?"
                    " WHERE id=?", (new_body, name, path, ver, _now(), me["login"], tid))
        con.commit()
    finally:
        con.close()
    _log("doc_template", tid, "uploaded", {"file": name, "chars": len(text)}, me["login"])
    return {"ok": True, "version": ver, "chars": len(text), "file": name}


@router.get("/api/doc-templates/{tid}/file")
def api_doc_file(tid: int, request: Request):
    _me(request, ("owner", "director", "manager"))
    r = _rows("SELECT file_path, file_name FROM doc_templates WHERE id=?", (tid,))
    if not r or not r[0]["file_path"] or not os.path.exists(r[0]["file_path"]):
        raise HTTPException(404, "файла нет")
    return FileResponse(r[0]["file_path"], filename=r[0]["file_name"])


@router.delete("/api/doc-templates/{tid}")
def api_doc_delete(tid: int, request: Request):
    me = _me(request)
    con = _con()
    try:
        con.execute("DELETE FROM doc_templates WHERE id=?", (tid,))
        con.commit()
    finally:
        con.close()
    _log("doc_template", tid, "deleted", {}, me["login"])
    return {"ok": True}


# --- сборка договора по заявке -------------------------------------------

def _words(amount: float) -> str:
    units = ["", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять",
             "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать",
             "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать"]
    tens = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят",
            "восемьдесят", "девяносто"]
    hund = ["", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот",
            "восемьсот", "девятьсот"]
    fem = list(units)
    fem[1], fem[2] = "одна", "две"

    def trio(n, female=False):
        out = []
        h, t, u = n // 100, (n // 10) % 10, n % 10
        if h:
            out.append(hund[h])
        if t >= 2:
            out.append(tens[t])
            if u:
                out.append(fem[u] if female else units[u])
        else:
            k = t * 10 + u
            if k:
                out.append(fem[k] if female else units[k])
        return " ".join(out)

    def plural(n, forms):
        n = abs(n) % 100
        if 11 <= n <= 19:
            return forms[2]
        n %= 10
        if n == 1:
            return forms[0]
        if 2 <= n <= 4:
            return forms[1]
        return forms[2]

    rub = int(amount)
    kop = int(round((amount - rub) * 100))
    parts = []
    groups = [(10 ** 9, ("миллиард", "миллиарда", "миллиардов"), False),
              (10 ** 6, ("миллион", "миллиона", "миллионов"), False),
              (1000, ("тысяча", "тысячи", "тысяч"), True)]
    for base, forms, female in groups:
        n = rub // base % 1000
        if n:
            parts.append(f"{trio(n, female)} {plural(n, forms)}")
    if rub % 1000:
        parts.append(trio(rub % 1000))
    text = " ".join(p for p in parts if p).strip().capitalize() or "Ноль"
    return f"{text} руб. {kop:02d} коп."


def _deal_data(deal_id: int) -> dict:
    con = _con()
    try:
        q = """SELECT d.*, c.name AS client_name, c.phone AS client_phone, c.email AS client_email
               FROM deals d LEFT JOIN contacts c ON c.id=d.contact_id WHERE d.id=?"""
        deal = con.execute(q, (deal_id,)).fetchone()
        if not deal:
            raise HTTPException(404, "заявки нет")
        deal = dict(deal)
        tour = con.execute("SELECT * FROM deal_tour WHERE deal_id=?", (deal_id,)).fetchone()
        tour = dict(tour) if tour else {}
        tourists = [dict(r) for r in con.execute("SELECT * FROM deal_tourists WHERE deal_id=? ORDER BY id", (deal_id,))]
        company = con.execute("SELECT * FROM company_requisites WHERE tenant_id='travelhub63'"
                              " AND id=(SELECT COALESCE(?, (SELECT id FROM company_requisites WHERE tenant_id='travelhub63'"
                              " ORDER BY is_default DESC, id LIMIT 1)))", (tour.get("company_id"),)).fetchone()
        company = dict(company) if company else {}
        op = None
        if tour.get("operator_id"):
            op = con.execute("SELECT * FROM tour_operators WHERE id=?", (tour["operator_id"],)).fetchone()
        if not op:
            op = con.execute("SELECT * FROM tour_operators WHERE tenant_id='travelhub63' ORDER BY id LIMIT 1").fetchone()
        op = dict(op) if op else {}
    finally:
        con.close()

    price = float(tour.get("tour_price") or deal.get("amount") or 0)
    info_price = float(tour.get("info_service_price") or 0)
    main_price = max(price - info_price, 0)
    first = tourists[0] if tourists else {}
    travelers = "; ".join(
        f"{t['fio']}" + (f", паспорт {t['passport']}" if t.get("passport") else "")
        + (f", дата рождения {t['birth_date']}" if t.get("birth_date") else "")
        for t in tourists) or (deal.get("client_name") or "")
    return {
        "deal_number": tour.get("deal_number") or f"{deal['id']}/26",
        "deal_date": (deal.get("created_at") or "")[:10],
        "print_date": time.strftime("%d.%m.%Y"),
        "print_datetime": time.strftime("%d.%m.%Y (%H:%M)"),
        "company_full_name": company.get("full_name", ""),
        "company_short_name": company.get("short_name", ""),
        "agent_reg_number": company.get("agent_reg_number", ""),
        "company_ogrn": company.get("ogrn", ""),
        "company_inn": company.get("inn", ""),
        "company_legal_address": company.get("legal_address", ""),
        "company_postal_address": company.get("postal_address", ""),
        "office_address": company.get("postal_address", ""),
        "office_hours": company.get("office_hours", ""),
        "company_phone": company.get("phone", ""),
        "company_email": company.get("email", ""),
        "company_site": company.get("site", ""),
        "bank_name": company.get("bank_name", ""),
        "bank_rs": company.get("rs", ""),
        "bank_ks": company.get("ks", ""),
        "bank_bik": company.get("bik", ""),
        "director_position": company.get("director_position", ""),
        "director_name": company.get("director_name", ""),
        "client_fio": deal.get("client_name") or first.get("fio", ""),
        "client_phone": deal.get("client_phone") or "",
        "client_email": deal.get("client_email") or "",
        "client_passport": first.get("passport", ""),
        "client_birth_date": first.get("birth_date", ""),
        "client_address": "",
        "travelers_block": travelers,
        "travelers_short": travelers,
        "adults_count": str(tour.get("adults") or len(tourists) or 1),
        "children_count": str(tour.get("children") or sum(1 for t in tourists if t.get("is_child"))),
        "operator_name": op.get("name", ""),
        "operator_full_name": op.get("full_name", ""),
        "operator_reg_number": op.get("reg_number", ""),
        "operator_address": op.get("address", ""),
        "operator_phone": op.get("phone", ""),
        "operator_site": op.get("site", ""),
        "agent_operator_contract": op.get("agent_contract", ""),
        "guarantee_method": op.get("guarantee_method", ""),
        "guarantee_amount": op.get("guarantee_amount", ""),
        "guarantee_contract": op.get("guarantee_contract", ""),
        "guarantee_period": op.get("guarantee_period", ""),
        "guarantee_company": op.get("guarantee_company", ""),
        "guarantee_company_address": op.get("guarantee_company_address", ""),
        "association_name": op.get("association_name", ""),
        "association_address": op.get("association_address", ""),
        "association_phone": op.get("association_phone", ""),
        "association_site": op.get("association_site", ""),
        "country": tour.get("country", ""),
        "departure_city": tour.get("departure_city", ""),
        "date_from": tour.get("date_from", ""),
        "date_to": tour.get("date_to", ""),
        "hotel_info": tour.get("hotel_info", ""),
        "flight_info": tour.get("flight_info", ""),
        "transfer_info": tour.get("transfer_info", ""),
        "visa_info": tour.get("visa_info", ""),
        "extra_services": tour.get("extra_services", ""),
        "insurance_note": tour.get("insurance_note", ""),
        "tour_price": f"{main_price:.2f}",
        "tour_price_words": _words(main_price),
        "info_service_price": f"{info_price:.0f}",
        "info_service_price_words": _words(info_price),
        "info_service_deadline": (deal.get("created_at") or "")[:10],
        "payment_deadline": tour.get("payment_deadline") or "",
        "currency_rate": str(tour.get("currency_rate") or ""),
        "tour_price_usd": str(tour.get("tour_price_usd") or ""),
    }


@router.post("/api/contracts/render")
async def api_render(request: Request):
    me = _me(request, ("owner", "director", "manager"))
    data = await request.json()
    deal_id = data.get("deal_id")
    if not deal_id:
        raise HTTPException(400, "нужен номер заявки")
    payload = _deal_data(int(deal_id))
    # ФЗ-132: сведения о финобеспечении берём из кеша реестра, а не из сети на каждый договор
    con = _con()
    try:
        op_row = con.execute(
            "SELECT o.* FROM tour_operators o JOIN deal_tour t ON t.operator_id=o.id WHERE t.deal_id=?",
            (deal_id,)).fetchone()
        if not op_row:
            op_row = con.execute("SELECT * FROM tour_operators WHERE tenant_id='travelhub63'"
                                 " ORDER BY id LIMIT 1").fetchone()
    finally:
        con.close()
    cache = None
    if op_row:
        try:
            cache = registry_cache(op_row["id"], want_extract=False)
        except HTTPException:
            cache = None
    if cache:
        gst = REG.guarantee_status(cache["payload"])
        payload["operator_guarantee_block"] = cache["block"]
        payload["guarantee_source"] = cache["source"] or REG.SOURCE_NAME
        payload["guarantee_checked_at"] = cache["checked_at"] or ""
    else:
        gst = {"state": "missing", "text": "туроператор не выбран или не сверен с реестром",
               "days_left": None}
    if gst["state"] in ("expired", "missing") and not data.get("force"):
        raise HTTPException(409, {
            "error": "финансовое обеспечение туроператора не подтверждено реестром",
            "guarantee": gst,
            "hint": "откройте Настройки → Туроператоры → «Сверить с реестром»",
        })
    tpl_id = data.get("template_id")
    tpl_file = None
    if tpl_id:
        con = _con()
        try:
            r = con.execute("SELECT body, code FROM doc_templates WHERE id=?", (tpl_id,)).fetchone()
        finally:
            con.close()
        if r and r["body"]:
            tpl_file = os.path.join(ROOT, "data", "contract_templates", f"from_db_{r['code']}.txt")
            with open(tpl_file, "w", encoding="utf-8") as f:
                f.write(r["body"])
    json_path = os.path.join(OUTBOX, f"deal_{deal_id}.json")
    out_path = os.path.join(OUTBOX, f"deal_{deal_id}_{int(time.time())}.pdf")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    cmd = ["python3", RENDER, "--data", json_path, "--out", out_path]
    if tpl_file:
        cmd += ["--template", tpl_file]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if p.returncode != 0 or not os.path.exists(out_path):
        raise HTTPException(500, f"не собралось: {(p.stderr or p.stdout)[-400:]}")
    _log("deal", deal_id, "contract_rendered", {"file": os.path.basename(out_path)}, me["login"])
    # договор — не одноразовый PDF, а документ с номером, датой и отпечатком:
    # его надо найти в карточке сделки и предъявить клиенту через месяц
    con = _con()
    try:
        con.row_factory = sqlite3.Row
        number = _next_contract_number(con)
        with open(out_path, "rb") as f:
            sha = hashlib.sha256(f.read()).hexdigest()
        con.execute(
            "INSERT INTO contracts(tenant_id, deal_id, kind, number, doc_date, template_version,"
            " pdf_path, sha256, status, created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            ("travelhub63", deal_id, "turist_product", number, dt.date.today().isoformat(),
             str(tpl_id or "default"), out_path, sha, "draft", _now()))
        con.commit()
    finally:
        con.close()
    return FileResponse(out_path, media_type="application/pdf",
                        filename=f"Договор_{number.replace('/', '-')}.pdf")


def _next_contract_number(con) -> str:
    """Сквозной номер в году: 1/2026, 2/2026 — без дыр от удалённых черновиков."""
    year = dt.date.today().year
    rows = con.execute("SELECT number FROM contracts WHERE tenant_id='travelhub63'"
                       " AND number LIKE ?", (f"%/{year}",)).fetchall()
    top = 0
    for r in rows:
        try:
            top = max(top, int(str(r[0] if not hasattr(r, "keys") else r["number"]).split("/")[0]))
        except (ValueError, IndexError):
            continue
    return f"{top + 1}/{year}"


# --- тур и туристы в сделке ----------------------------------------------
# Без этих данных договор собирается с прочерками: шаблон ждёт страну, даты,
# отель, состав и цену. До сих пор заполнять их было негде — deal_tour стоял
# пустым, а договор печатался «в никуда».

TOUR_FIELDS = ("operator_id", "company_id", "deal_number", "country", "departure_city",
               "date_from", "date_to", "nights", "hotel_info", "flight_info", "transfer_info",
               "visa_info", "extra_services", "insurance_note", "adults", "children",
               "tour_price", "tour_price_usd", "currency_rate", "info_service_price",
               "payment_deadline")


@router.get("/api/deals/{deal_id}/tour")
def api_tour_get(deal_id: int, request: Request):
    me = _me(request, ("owner", "director", "manager"))
    con = _con()
    try:
        con.row_factory = sqlite3.Row
        tour = con.execute("SELECT * FROM deal_tour WHERE deal_id=?", (deal_id,)).fetchone()
        tourists = con.execute("SELECT id, fio, birth_date, passport, is_child FROM deal_tourists"
                               " WHERE deal_id=? ORDER BY id", (deal_id,)).fetchall()
        ops = con.execute("SELECT id, name FROM tour_operators WHERE tenant_id='travelhub63'"
                          " ORDER BY name").fetchall()
        comps = con.execute("SELECT id, short_name, full_name FROM company_requisites"
                            " WHERE tenant_id='travelhub63' ORDER BY is_default DESC, id").fetchall()
    finally:
        con.close()
    return {"tour": dict(tour) if tour else {}, "tourists": [dict(t) for t in tourists],
            "operators": [dict(o) for o in ops], "companies": [dict(c) for c in comps],
            "by": me["login"]}


@router.post("/api/deals/{deal_id}/tour")
async def api_tour_save(deal_id: int, request: Request):
    me = _me(request, ("owner", "director", "manager"))
    data = await request.json()
    con = _con()
    try:
        con.row_factory = sqlite3.Row
        exists = con.execute("SELECT 1 FROM deals WHERE id=?", (deal_id,)).fetchone()
        if not exists:
            raise HTTPException(404, "сделки нет")
        vals = {k: data.get(k) for k in TOUR_FIELDS}
        cols = ", ".join(TOUR_FIELDS)
        marks = ", ".join("?" * len(TOUR_FIELDS))
        updates = ", ".join(f"{k}=excluded.{k}" for k in TOUR_FIELDS)
        con.execute(
            f"INSERT INTO deal_tour(deal_id, tenant_id, {cols}, updated_at)"
            f" VALUES(?,?,{marks},?)"
            f" ON CONFLICT(deal_id) DO UPDATE SET {updates}, updated_at=excluded.updated_at",
            (deal_id, "travelhub63", *[vals[k] for k in TOUR_FIELDS], _now()))
        con.execute("DELETE FROM deal_tourists WHERE deal_id=?", (deal_id,))
        for t in data.get("tourists") or []:
            if not str(t.get("fio") or "").strip():
                continue
            con.execute("INSERT INTO deal_tourists(deal_id, fio, birth_date, passport, is_child)"
                        " VALUES(?,?,?,?,?)",
                        (deal_id, str(t["fio"]).strip(), t.get("birth_date") or None,
                         t.get("passport") or None, 1 if t.get("is_child") else 0))
        con.commit()
    finally:
        con.close()
    _log("deal", deal_id, "tour_saved",
         {"country": vals.get("country"), "price": vals.get("tour_price"),
          "tourists": len(data.get("tourists") or [])}, me["login"])
    return {"ok": True}


@router.get("/api/deals/{deal_id}/contracts")
def api_contracts_list(deal_id: int, request: Request):
    me = _me(request, ("owner", "director", "manager"))
    con = _con()
    try:
        con.row_factory = sqlite3.Row
        rows = con.execute("SELECT id, number, doc_date, status, kind, pdf_path, created_at"
                           " FROM contracts WHERE deal_id=? ORDER BY id DESC", (deal_id,)).fetchall()
    finally:
        con.close()
    return {"items": [{**dict(r), "file_exists": os.path.exists(r["pdf_path"] or "")} for r in rows]}


@router.get("/api/contracts/{cid}/file")
def api_contract_file(cid: int, request: Request):
    me = _me(request, ("owner", "director", "manager"))
    con = _con()
    try:
        con.row_factory = sqlite3.Row
        r = con.execute("SELECT * FROM contracts WHERE id=?", (cid,)).fetchone()
    finally:
        con.close()
    if not r or not r["pdf_path"] or not os.path.exists(r["pdf_path"]):
        raise HTTPException(404, "файл договора не найден")
    return FileResponse(r["pdf_path"], media_type="application/pdf",
                        filename=f"Договор_{str(r['number']).replace('/', '-')}.pdf")


init()
