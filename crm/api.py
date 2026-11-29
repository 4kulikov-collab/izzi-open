"""HTTP-слой мини-CRM TravelHub63.

Запуск: python3 crm/serve.py      (или uvicorn api:app --port 8097 из каталога crm/)
UI:    /crm/            — канбан (одна HTML-страница)
       /crm/deal?id=N   — карточка сделки с историей
API:   /crm/api/...     — всё JSON, везде обязателен tenant_id
"""
import os
import urllib.parse
from contextlib import asynccontextmanager
from html import escape

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

import admin
import db
import store as S

BASE = os.path.dirname(os.path.abspath(__file__))
TPL = os.path.join(BASE, "templates")


def _page(name: str) -> HTMLResponse:
    with open(os.path.join(TPL, name), "r", encoding="utf-8") as f:
        return HTMLResponse(f.read())


def _login_html(next_url: str = "/crm/", tenant: str = "travelhub63",
                error: str = "") -> str:
    with open(os.path.join(TPL, "login.html"), "r", encoding="utf-8") as f:
        page = f.read()
    err = f'<div class="err">{escape(error)}</div>' if error else ""
    return (page.replace("{{next}}", escape(next_url))
                .replace("{{tenant}}", escape(tenant))
                .replace("{{error}}", err))


def _err(e: db.CrmError) -> HTTPException:
    return HTTPException(e.status, str(e))


# --- модели ---------------------------------------------------------------

class StageIn(BaseModel):
    name: str
    kind: str = "open"
    sort: int | None = None


class FunnelIn(BaseModel):
    tenant_id: str
    name: str
    stages: list[StageIn] = Field(default_factory=list)
    is_default: bool = False


class TenantIn(BaseModel):
    tenant_id: str
    name: str | None = None


class ContactIn(BaseModel):
    tenant_id: str
    name: str
    phone: str | None = None
    email: str | None = None
    note: str | None = None


class LeadIn(BaseModel):
    tenant_id: str
    name: str
    source: str | None = None
    contact_id: int | None = None
    responsible: str | None = None


class ConvertIn(BaseModel):
    title: str | None = None
    amount: int = 0
    stage_id: int | None = None
    funnel_id: int | None = None


class DealIn(BaseModel):
    tenant_id: str
    title: str
    funnel_id: int | None = None
    stage_id: int | None = None
    contact_id: int | None = None
    lead_id: int | None = None
    amount: int = 0
    currency: str = "RUB"
    responsible: str | None = None
    source: str | None = None
    changed_by: str | None = None
    comment: str | None = None


class DealPatch(BaseModel):
    title: str | None = None
    amount: int | None = None
    currency: str | None = None
    responsible: str | None = None
    contact_id: int | None = None
    source: str | None = None
    stage_id: int | None = None


class StageMoveIn(BaseModel):
    stage_id: int
    changed_by: str | None = None
    comment: str | None = None


class TaskIn(BaseModel):
    tenant_id: str
    title: str
    due_at: str | None = None
    deal_id: int | None = None
    contact_id: int | None = None
    assigned_to: str | None = None


class NoteIn(BaseModel):
    tenant_id: str
    body: str
    deal_id: int | None = None
    contact_id: int | None = None
    lead_id: int | None = None
    author: str | None = None


class CallIn(BaseModel):
    tenant_id: str
    deal_id: int | None = None
    contact_id: int | None = None
    direction: str = "out"
    duration_sec: int = 0
    result: str | None = None
    comment: str | None = None
    author: str | None = None


# --- роутер ---------------------------------------------------------------

router = APIRouter(prefix="/crm")


@router.get("/", response_class=HTMLResponse)
def ui_kanban():
    return _page("kanban.html")


@router.get("/deal", response_class=HTMLResponse)
def ui_deal():
    return _page("deal.html")


@router.get("/login", response_class=HTMLResponse)
def ui_login(next: str = "/crm/", err: str = ""):
    """Страница входа: открыта без сессии, пароль принимает только POST."""
    if not next.startswith("/crm"):
        next = "/crm/"
    return HTMLResponse(_login_html(next_url=next, error=err))


@router.post("/login")
async def ui_login_post(request: Request):
    """Вход формой: пароль идёт телом POST (не в URL), ставит cookie crm_session."""
    raw = (await request.body()).decode("utf-8", "replace")
    form = urllib.parse.parse_qs(raw)
    login_name = (form.get("login") or [""])[0].strip()
    password = (form.get("password") or [""])[0]
    tenant = ((form.get("tenant_id") or ["travelhub63"])[0] or "travelhub63").strip()
    next_url = (form.get("next") or ["/crm/"])[0] or "/crm/"
    if not next_url.startswith("/crm"):
        next_url = "/crm/"
    con = S.connect()
    try:
        res = S.login(con, tenant, login_name, password,
                      request.headers.get("user-agent", ""))
    finally:
        con.close()
    if not res:
        return HTMLResponse(_login_html(next_url=next_url, tenant=tenant,
                                        error="Неверный логин или пароль"),
                            status_code=401)
    resp = RedirectResponse(next_url, status_code=303)
    resp.set_cookie("crm_session", res["token"], httponly=True, samesite="lax",
                    max_age=30 * 86400, secure=request.url.scheme == "https")
    return resp


@router.get("/api/health")
def api_health():
    return {"ok": True, "db": db.DB_PATH, "tenants": [t["id"] for t in db.tenants()]}


@router.get("/api/tenants")
def api_tenants():
    return {"items": db.tenants()}


@router.post("/api/tenants")
def api_tenant_create(body: TenantIn):
    return db.ensure_tenant(body.tenant_id, body.name)


@router.get("/api/funnels")
def api_funnels(tenant_id: str = Query(...)):
    try:
        return {"items": db.funnels(tenant_id)}
    except db.CrmError as e:
        raise _err(e)


@router.post("/api/funnels")
def api_funnel_create(body: FunnelIn):
    try:
        return db.create_funnel(
            body.tenant_id, body.name,
            [s.model_dump() for s in body.stages], body.is_default,
        )
    except db.CrmError as e:
        raise _err(e)


@router.post("/api/funnels/{funnel_id}/stages")
def api_stage_create(funnel_id: int, tenant_id: str = Query(...), name: str = Query(...),
                     kind: str = "open", sort: int | None = None):
    try:
        return db.add_stage(tenant_id, funnel_id, name, kind, sort)
    except db.CrmError as e:
        raise _err(e)


@router.get("/api/board")
def api_board(tenant_id: str = Query(...), funnel_id: int | None = None):
    try:
        return db.board(tenant_id, funnel_id)
    except db.CrmError as e:
        raise _err(e)


@router.get("/api/report")
def api_report(tenant_id: str = Query(...)):
    try:
        return db.report(tenant_id)
    except db.CrmError as e:
        raise _err(e)


@router.get("/api/contacts")
def api_contacts(tenant_id: str = Query(...), q: str | None = None):
    try:
        return {"items": db.contacts(tenant_id, q)}
    except db.CrmError as e:
        raise _err(e)


@router.post("/api/contacts")
def api_contact_create(body: ContactIn):
    try:
        return db.create_contact(body.tenant_id, body.name, body.phone, body.email, body.note)
    except db.CrmError as e:
        raise _err(e)


@router.post("/api/leads")
def api_lead_create(body: LeadIn):
    try:
        return db.create_lead(body.tenant_id, body.name, body.source, body.contact_id, body.responsible)
    except db.CrmError as e:
        raise _err(e)


@router.get("/api/leads")
def api_leads_list(tenant_id: str = Query(...), status: str | None = "new", limit: int = 200):
    """Обращения (заявки), ещё не превращённые в сделки."""
    try:
        return {"items": db.list_leads(tenant_id, status, limit)}
    except db.CrmError as e:
        raise _err(e)


@router.get("/api/leads/{lead_id}")
def api_lead(lead_id: int):
    try:
        return db.lead(lead_id)
    except db.CrmError as e:
        raise _err(e)


@router.post("/api/leads/{lead_id}/convert")
def api_lead_convert(lead_id: int, body: ConvertIn):
    try:
        return db.convert_lead(lead_id, body.title, body.amount, body.stage_id, body.funnel_id)
    except db.CrmError as e:
        raise _err(e)


@router.get("/api/deals")
def api_deals(tenant_id: str = Query(...), funnel_id: int | None = None,
              stage_id: int | None = None, status: str | None = None, limit: int = 200):
    """Сделки по этапам: stage_id или funnel_id фильтруют выдачу."""
    try:
        items = db.list_deals(tenant_id, funnel_id, stage_id, status, limit)
    except db.CrmError as e:
        raise _err(e)
    return {"items": items, "count": len(items)}


@router.post("/api/deals")
def api_deal_create(body: DealIn):
    try:
        return db.create_deal(
            body.tenant_id, body.title, body.funnel_id, body.stage_id, body.contact_id,
            body.lead_id, body.amount, body.currency, body.responsible, body.source,
            body.changed_by, body.comment,
        )
    except db.CrmError as e:
        raise _err(e)


@router.get("/api/deals/{deal_id}")
def api_deal(deal_id: int, tenant_id: str | None = Query(None)):
    try:
        return db.get_deal(deal_id, tenant_id=tenant_id)
    except db.CrmError as e:
        raise _err(e)


@router.patch("/api/deals/{deal_id}")
def api_deal_patch(deal_id: int, body: DealPatch):
    try:
        return db.update_deal(deal_id, **{k: v for k, v in body.model_dump().items() if v is not None})
    except db.CrmError as e:
        raise _err(e)


@router.post("/api/deals/{deal_id}/stage")
def api_deal_stage(deal_id: int, body: StageMoveIn):
    """Смена этапа: пишет строку в историю и возвращает карточку целиком."""
    try:
        return db.change_stage(deal_id, body.stage_id, body.changed_by, body.comment)
    except db.CrmError as e:
        raise _err(e)


@router.post("/api/deals/{deal_id}/notes")
def api_deal_note(deal_id: int, body: NoteIn):
    try:
        return db.add_note(body.tenant_id, body.body, deal_id=deal_id,
                           contact_id=body.contact_id, author=body.author)
    except db.CrmError as e:
        raise _err(e)


@router.post("/api/deals/{deal_id}/calls")
def api_deal_call(deal_id: int, body: CallIn):
    try:
        return db.add_call(body.tenant_id, deal_id, body.contact_id, body.direction,
                           body.duration_sec, body.result, body.comment, body.author)
    except db.CrmError as e:
        raise _err(e)


@router.get("/api/tasks")
def api_tasks(tenant_id: str = Query(...), status: str | None = "open",
              due_before: str | None = None, deal_id: int | None = None, limit: int = 200):
    """Задачи с дедлайном: due_before=2026-11-30T23:59 отдаёт всё, что истекает до этой даты."""
    try:
        items = db.list_tasks(tenant_id, status, due_before, deal_id, limit)
    except db.CrmError as e:
        raise _err(e)
    return {"items": items, "count": len(items)}


@router.post("/api/tasks")
def api_task_create(body: TaskIn):
    try:
        return db.create_task(body.tenant_id, body.title, body.due_at, body.deal_id,
                              body.contact_id, body.assigned_to)
    except db.CrmError as e:
        raise _err(e)


@router.post("/api/tasks/{task_id}/done")
def api_task_done(task_id: int, tenant_id: str | None = Query(None)):
    try:
        return db.complete_task(task_id, tenant_id)
    except db.CrmError as e:
        raise _err(e)



# --- люди, вход, журнал ---------------------------------------------------

class LoginIn(BaseModel):
    login: str
    password: str
    tenant_id: str = "travelhub63"


class UserIn(BaseModel):
    login: str
    name: str
    password: str = Field(min_length=8)
    role: str = "manager"
    tenant_id: str = "travelhub63"


def _token(request: Request):
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get("crm_session", "")


def _me(request: Request):
    """Кто пришёл: сессия из middleware (в т.ч. служебный ключ) или cookie/bearer."""
    return getattr(request.state, "crm_user", None) or _who(request)


def _who(request: Request):
    con = S.connect()
    try:
        return S.whoami(con, _token(request))
    finally:
        con.close()


@router.post("/api/login")
def api_login(data: LoginIn, request: Request):
    con = S.connect()
    try:
        res = S.login(con, data.tenant_id, data.login, data.password,
                      request.headers.get("user-agent", ""))
    finally:
        con.close()
    if not res:
        raise HTTPException(401, "неверный логин или пароль")
    resp = JSONResponse({"ok": True, "token": res["token"], "user": res["user"]})
    resp.set_cookie("crm_session", res["token"], httponly=True, samesite="lax",
                    max_age=30 * 86400, secure=True)
    return resp


@router.post("/api/logout")
def api_logout(request: Request):
    con = S.connect()
    try:
        S.revoke(con, _token(request))
    finally:
        con.close()
    resp = JSONResponse({"ok": True})
    resp.delete_cookie("crm_session")
    return resp


@router.get("/api/me")
def api_me(request: Request):
    me = _who(request)
    if not me:
        raise HTTPException(401, "нужен вход")
    return me


@router.get("/api/users")
def api_users(request: Request):
    me = _me(request)
    if not me or me["role"] not in ("owner", "director", "service"):
        raise HTTPException(403, "только владелец или директор")
    con = S.connect()
    try:
        rows = con.execute("SELECT id, login, name, role, active, created_at FROM users"
                           " WHERE tenant_id='travelhub63' ORDER BY id").fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


@router.post("/api/users")
def api_user_create(data: UserIn, request: Request):
    me = _me(request)
    if not me or me["role"] not in ("owner", "director", "service"):
        raise HTTPException(403, "только владелец или директор")
    con = S.connect()
    try:
        if con.execute("SELECT 1 FROM users WHERE tenant_id=? AND login=?",
                       (data.tenant_id, data.login.strip().lower())).fetchone():
            raise HTTPException(409, "логин уже занят в этом арендаторе")
        S.create_user(con, data.tenant_id, data.login, data.name, data.password, data.role)
        row = con.execute("SELECT id, login, name, role FROM users WHERE tenant_id=? AND login=?",
                          (data.tenant_id, data.login.strip().lower())).fetchone()
        S.event(con, data.tenant_id, "user", row["id"], "created", {"role": data.role}, (me.get("login") or "service"))
        con.commit()
        return dict(row)
    finally:
        con.close()


@router.post("/api/users/{user_id}/revoke")
def api_user_revoke(user_id: int, request: Request):
    me = _me(request)
    if not me or me["role"] not in ("owner", "director", "service"):
        raise HTTPException(403, "только владелец или директор")
    con = S.connect()
    try:
        S.revoke_user(con, user_id)
        con.execute("UPDATE users SET active=0 WHERE id=?", (user_id,))
        con.commit()
        S.event(con, "travelhub63", "user", user_id, "revoked", {}, (me.get("login") or "service"))
        return {"ok": True}
    finally:
        con.close()


@router.get("/api/events")
def api_events(entity: str = "", entity_id: str = "", limit: int = Query(50, le=500)):
    con = S.connect()
    try:
        sql = "SELECT * FROM crm_events WHERE tenant_id='travelhub63'"
        args = []
        if entity:
            sql += " AND entity=?"; args.append(entity)
        if entity_id:
            sql += " AND entity_id=?"; args.append(entity_id)
        sql += " ORDER BY id DESC LIMIT ?"; args.append(limit)
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


# --- приложение -----------------------------------------------------------

def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.init()
        # IZZI-PATCH (26.11.2026): на свежей базе не было таблицы users — вход и
        # создание сотрудника падали «no such table: users». Схема store создаётся
        # при старте, повторный вызов безопасен.
        _con = S.connect()
        try:
            S.ensure(_con)
        finally:
            _con.close()
        yield

    app = FastAPI(title="TravelHub63 mini-CRM", version="1.0", docs_url="/crm/docs", lifespan=lifespan)
    app.include_router(router)
    import calls_api
    app.include_router(calls_api.router)
    app.include_router(admin.router, prefix="/crm")

    # IZZI-PATCH 24.11.2026: раньше tenant_id в запросе был пропуском куда угодно —
    # без всякой сессии отдавались доска и заявки любого бренда. Теперь, когда
    # CRM_REQUIRE_SESSION=1, нужен вход (cookie crm_session / bearer) или служебный
    # ключ X-CRM-Token, и чужой бренд в запросе закрыт. Пока флаг выключен (0) —
    # поведение прежнее, чтобы не сломать панель до появления формы входа.
    OPEN_PATHS = ("/crm/api/login", "/crm/api/health", "/health", "/crm/docs",
                  "/crm/openapi.json", "/crm/login")

    def _service_token():
        return os.environ.get("CRM_SERVICE_TOKEN", "")

    def _need_session() -> bool:
        return os.environ.get("CRM_REQUIRE_SESSION", "1") in ("1", "true", "yes")

    @app.middleware("http")
    async def _tenant_guard(request: Request, call_next):
        if not _need_session() or request.url.path in OPEN_PATHS:
            request.state.crm_user = None
            return await call_next(request)
        token = _service_token()
        if token and request.headers.get("x-crm-token") == token:
            request.state.crm_user = {"role": "service", "tenant_id": "*"}
            return await call_next(request)
        con = S.connect()
        try:
            me = S.whoami(con, _token(request))
        finally:
            con.close()
        if not me:
            if request.method == "GET" and not request.url.path.startswith("/crm/api"):
                nxt = request.url.path + (("?" + request.url.query) if request.url.query else "")
                return RedirectResponse("/crm/login?next=" + urllib.parse.quote(nxt, safe="/?=&"),
                                        status_code=303)
            return JSONResponse({"detail": "нужен вход в CRM"}, status_code=401)
        request.state.crm_user = me
        asked = request.query_params.get("tenant_id")
        if not asked and request.method in ("POST", "PUT", "PATCH"):
            try:
                body = await request.json()
            except Exception:  # noqa: BLE001 — тело может быть пустым или не JSON
                body = {}
            if isinstance(body, dict):
                asked = body.get("tenant_id")
        if asked and me.get("role") != "service" and asked != me.get("tenant_id"):
            return JSONResponse({"detail": "чужой бренд"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(db.CrmError)
    def _crm_error(request: Request, exc: db.CrmError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.get("/health")
    def health():
        return {"ok": True, "service": "travelhub63-crm", "db": db.DB_PATH}

    return app


app = create_app()
