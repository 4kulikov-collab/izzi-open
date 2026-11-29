# -*- coding: utf-8 -*-
"""Звонки в мини-CRM: записи с телефонии, расшифровка, сверка со скриптом.

Первый блок «одного окна»: что было на линии, о чём говорили, где менеджер
отступил от скрипта. Телефония (U-ON/Mango) наполняет таблицу call_records,
расшифровка кладёт текст, сверка ставит оценку и цитаты.

Таблицы создаются здесь и только добавляются (IF NOT EXISTS) — старые данные
CRM не трогаются. Арендатор по умолчанию travelhub63: система мультиарендная,
у каждого своя таблица звонков по tenant_id.
"""
from __future__ import annotations

import json
import time

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS call_records (
  id INTEGER PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  manager_id INTEGER,
  manager_name TEXT,
  direction TEXT,
  phone TEXT,
  start_ts INTEGER,
  duration_sec INTEGER DEFAULT 0,
  record_link TEXT,
  line TEXT,
  transcript TEXT,
  transcript_at TEXT,
  asr_state TEXT,
  script_id INTEGER,
  score INTEGER,
  verdict TEXT,
  checked_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_callrec_start ON call_records(tenant_id, start_ts DESC);
CREATE INDEX IF NOT EXISTS ix_callrec_mgr ON call_records(tenant_id, manager_id, start_ts DESC);
CREATE INDEX IF NOT EXISTS ix_callrec_asr ON call_records(asr_state);

CREATE TABLE IF NOT EXISTS call_managers (
  tenant_id TEXT NOT NULL,
  manager_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  updated_at TEXT,
  PRIMARY KEY (tenant_id, manager_id)
);

CREATE TABLE IF NOT EXISTS call_scripts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL,
  name TEXT NOT NULL,
  body TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_scripts_tenant ON call_scripts(tenant_id, active);
"""

DEFAULT_SCRIPT = """Скрипт входящего звонка (черновик — замените своим):
1. Поздороваться, назвать агентство и своё имя.
2. Узнать имя клиента.
3. Выяснить: город вылета, даты, состав (взрослые и дети с возрастом), сколько ночей.
4. Спросить, что важнее: море, отель, цена, экскурсии.
5. Назвать 2 варианта с ценой за двоих и объяснить разницу.
6. Спросить про бюджет, если цена выше ожиданий — предложить альтернативу.
7. Взять телефон и имя для заявки, договориться, когда перезвонить.
8. Не обещать того, чего нет: наличие, цена и рейс подтверждаются только запросом.
9. Попрощаться тепло и назвать своё имя ещё раз."""


def ensure(con) -> None:
    con.executescript(SCHEMA)
    con.commit()


router = APIRouter(prefix="/crm")


def _con():
    con = db.connect()
    ensure(con)
    return con


class ScriptIn(BaseModel):
    tenant_id: str = "travelhub63"
    name: str = "Скрипт звонка"
    body: str


@router.get("/calls", response_class=HTMLResponse)
def ui_calls():
    """Страница звонков: тот самый первый блок «одного окна»."""
    import api as A
    return A._page("calls.html")


@router.get("/script", response_class=HTMLResponse)
def ui_script():
    """Страница скрипта: пользователь системы сам закладывает пункты разговора."""
    import api as A
    return A._page("script.html")


@router.get("/api/calls/list")
def calls_list(tenant_id: str = Query("travelhub63"), days: int = Query(7),
               limit: int = Query(100), manager_id: int | None = None,
               only_recorded: bool = False):
    con = _con()
    try:
        since = int(time.time()) - days * 86400
        sql = ("SELECT id, manager_id, COALESCE(manager_name,"
               " (SELECT m.name FROM call_managers m WHERE m.tenant_id=call_records.tenant_id"
               "  AND m.manager_id=call_records.manager_id)) AS manager_name,"
               " direction, phone, start_ts, duration_sec,"
               " record_link, transcript IS NOT NULL AND transcript<>'' AS has_text,"
               " asr_state, score, verdict IS NOT NULL AS checked"
               " FROM call_records WHERE tenant_id=? AND start_ts>=?")
        args: list = [tenant_id, since]
        if manager_id:
            sql += " AND manager_id=?"
            args.append(manager_id)
        if only_recorded:
            sql += " AND record_link IS NOT NULL AND record_link<>''"
        sql += " ORDER BY start_ts DESC LIMIT ?"
        args.append(limit)
        rows = [dict(r) for r in con.execute(sql, args)]
        agg = con.execute(
            "SELECT COUNT(*) n, SUM(duration_sec) sec,"
            " SUM(CASE WHEN record_link IS NOT NULL AND record_link<>'' THEN 1 ELSE 0 END) rec,"
            " SUM(CASE WHEN transcript IS NOT NULL AND transcript<>'' THEN 1 ELSE 0 END) txt"
            " FROM call_records WHERE tenant_id=? AND start_ts>=?", (tenant_id, since)).fetchone()
        return {"ok": True, "days": days, "calls": rows,
                "summary": {"всего": agg["n"], "минут": round((agg["sec"] or 0) / 60),
                            "с_записью": agg["rec"] or 0, "расшифровано": agg["txt"] or 0}}
    finally:
        con.close()


@router.get("/api/calls/{call_id}")
def call_one(call_id: int, tenant_id: str = Query("travelhub63")):
    con = _con()
    try:
        r = con.execute("SELECT * FROM call_records WHERE id=? AND tenant_id=?",
                        (call_id, tenant_id)).fetchone()
        if not r:
            raise HTTPException(404, "звонок не найден")
        d = dict(r)
        if d.get("verdict"):
            try:
                d["verdict"] = json.loads(d["verdict"])
            except Exception:  # noqa: BLE001
                pass
        return {"ok": True, "call": d}
    finally:
        con.close()


class ManagerIn(BaseModel):
    tenant_id: str = "travelhub63"
    manager_id: int
    name: str


@router.get("/api/call-managers")
def managers_list(tenant_id: str = Query("travelhub63")):
    con = _con()
    try:
        rows = [dict(r) for r in con.execute(
            "SELECT m.manager_id, m.name,"
            " (SELECT COUNT(*) FROM call_records c WHERE c.tenant_id=m.tenant_id"
            "  AND c.manager_id=m.manager_id) AS calls"
            " FROM call_managers m WHERE m.tenant_id=? ORDER BY calls DESC", (tenant_id,))]
        return {"ok": True, "managers": rows}
    finally:
        con.close()


@router.post("/api/call-managers")
def manager_save(m: ManagerIn):
    con = _con()
    try:
        con.execute("INSERT INTO call_managers(tenant_id, manager_id, name, updated_at)"
                    " VALUES(?,?,?,?) ON CONFLICT(tenant_id, manager_id)"
                    " DO UPDATE SET name=excluded.name, updated_at=excluded.updated_at",
                    (m.tenant_id, m.manager_id, m.name.strip(), db.now()))
        con.commit()
        return {"ok": True}
    finally:
        con.close()


@router.get("/api/call-scripts")
def scripts_list(tenant_id: str = Query("travelhub63")):
    con = _con()
    try:
        rows = [dict(r) for r in con.execute(
            "SELECT id, name, body, active, created_at, updated_at FROM call_scripts"
            " WHERE tenant_id=? ORDER BY active DESC, id DESC", (tenant_id,))]
        if not rows:
            now = db.now()
            con.execute("INSERT INTO call_scripts(tenant_id, name, body, active, created_at, updated_at)"
                        " VALUES(?,?,?,1,?,?)",
                        (tenant_id, "Скрипт звонка (черновик)", DEFAULT_SCRIPT, now, now))
            con.commit()
            rows = [dict(r) for r in con.execute(
                "SELECT id, name, body, active, created_at, updated_at FROM call_scripts"
                " WHERE tenant_id=? ORDER BY id DESC", (tenant_id,))]
        return {"ok": True, "scripts": rows}
    finally:
        con.close()


@router.post("/api/call-scripts")
def script_save(s: ScriptIn):
    con = _con()
    try:
        now = db.now()
        con.execute("UPDATE call_scripts SET active=0 WHERE tenant_id=?", (s.tenant_id,))
        cur = con.execute(
            "INSERT INTO call_scripts(tenant_id, name, body, active, created_at, updated_at)"
            " VALUES(?,?,?,1,?,?)", (s.tenant_id, s.name, s.body, now, now))
        con.commit()
        return {"ok": True, "id": cur.lastrowid, "note": "скрипт сохранён и стал действующим"}
    finally:
        con.close()
