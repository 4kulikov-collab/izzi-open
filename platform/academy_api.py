"""Академия: статусы уроков ставит Иззи, а не ученик.

Правило продукта (владелец 21.11.2026): «сдано» — это результат проверки,
поэтому ученик может только отправить работу на проверку, а «сдано»
появляется после того, как Иззи её принял.

Доступ (ревью Opus 25.11.2026, согласовано владельцем): личность — только из
подписанного Telegram initData. uid и lvl из адреса не принимаются, роль ищется
по точному id, неизвестный — без прав. Право на урок проверяется на сервере, а не
в браузере: материал закрытого раздела отдаёт только /api/academy/lesson и только
тому, у кого уровень не ниже «доступ» раздела.

Данные: /opt/hermes-izzi/platform/academy.db (progress, trial),
материал курса — platform/academy_data (lessons.json + content/*.md вне статики).
Кто ставит done — ops/academy_mark.py (серверная сторона, не из браузера).
"""
import base64
import hashlib
import hmac
import json
import os
import sqlite3
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse

import miniapp
import roles_level

DB = os.environ.get("ACADEMY_DB", "/opt/hermes-izzi/platform/academy.db")
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get("ACADEMY_DATA", os.path.join(BASE, "platform", "academy_data"))
LESSONS = os.path.join(DATA, "lessons.json")
CONTENT = os.path.join(DATA, "content")

TRIAL_HOURS = 96

# Тестовый стенд (владелец 23.11.2026): «вход по ip сервера это тест, все права
# на тест максимально расширенные». Флаг ставится ТОЛЬКО на стенде (systemd
# Environment=ACADEMY_TEST_MODE=1), в продакшене переменной нет.
TEST_MODE = os.environ.get("ACADEMY_TEST_MODE", "").strip().lower() in ("1", "true", "on", "yes")
TEST_LEVEL = {"uid": None, "роль": "test", "уровень": 4,
              "название": "тестовый стенд — полный доступ", "полный": True, "тест": True}

router = APIRouter()


def _con():
    con = sqlite3.connect(DB, timeout=15)
    con.execute("""CREATE TABLE IF NOT EXISTS progress(
        uid INTEGER NOT NULL,
        lesson TEXT NOT NULL,
        status TEXT NOT NULL,
        updated_at REAL NOT NULL,
        PRIMARY KEY (uid, lesson))""")
    con.execute("""CREATE TABLE IF NOT EXISTS trial(
        uid INTEGER PRIMARY KEY,
        started_at REAL NOT NULL)""")
    return con


def _lessons():
    try:
        with open(LESSONS, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"разделы": []}


def _owner_of_lesson():
    """Раздел:урок -> доступ раздела. Один справочник для прав и для программы."""
    out = {}
    for s in _lessons().get("разделы", []):
        need = int(s.get("доступ") or 1)
        for l in s.get("уроки", []):
            out["%s:%s" % (s.get("id"), l.get("n"))] = (s.get("id"), need, l)
    return out


# Личная ссылка вместо uid в адресе: uid и срок подписаны ключом бота.
# Нужна потому, что обычная ссылка в Telegram открывается в браузере без initData,
# а ученик должен попасть в кабинет. uid без подписи по-прежнему не принимается.
LINK_TTL = 30 * 24 * 3600


def _secret() -> bytes:
    base = os.environ.get("ACADEMY_LINK_SECRET") or miniapp._bot_token() or "no-secret"
    return hmac.new(b"academy-link", base.encode(), hashlib.sha256).digest()


def make_token(uid, ttl: int = LINK_TTL) -> str:
    exp = int(time.time()) + ttl
    body = "%s.%s" % (int(uid), exp)
    sig = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(("%s.%s" % (body, sig)).encode()).decode().rstrip("=")


def read_token(token: str):
    """uid из подписанной ссылки или None, если подпись/срок не годятся."""
    if not token:
        return None
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
        uid, exp, sig = raw.rsplit(".", 2)
        body = "%s.%s" % (uid, exp)
        calc = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(calc, sig):
            return None
        if int(exp) < time.time():
            return None
        return int(uid)
    except Exception:
        return None


def _init(request: Request, body: dict | None = None) -> dict:
    init = (request.headers.get("X-Telegram-Init-Data")
            or request.query_params.get("init")
            or (body or {}).get("init") or "")
    return miniapp.verify_init_data(init)


def _who(request: Request, body: dict | None = None) -> int:
    """Личность — только из проверенной подписи Telegram. Иначе 401."""
    tg = _init(request, body)
    if tg and tg.get("id"):
        return int(tg["id"])
    token_uid = read_token(request.headers.get("X-Academy-Token")
                           or request.query_params.get("t")
                           or (body or {}).get("t") or "")
    if token_uid:
        return token_uid
    if TEST_MODE:
        # стенд: подписи может не быть, uid из адреса разрешён только флагом
        try:
            return int(request.query_params.get("uid") or 0)
        except Exception:
            return 0
    raise HTTPException(401, "нужна подпись Telegram")


def _trial_until(uid: int, level: int):
    """Срок пробного доступа хранит сервер. Клиент только показывает остаток."""
    if level != 1:
        return None
    with _con() as con:
        row = con.execute("select started_at from trial where uid=?", (uid,)).fetchone()
        if row:
            started = float(row[0])
        else:
            started = time.time()
            con.execute("insert into trial(uid, started_at) values(?,?)", (uid, started))
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(started + TRIAL_HOURS * 3600))


@router.get("/api/academy/who")
def who(request: Request):
    """Кто это и какой у него доступ. Владелец и директор — полный, не демо."""
    uid = _who(request)
    if TEST_MODE and not _init(request):
        out = dict(TEST_LEVEL)
        out["uid"] = uid or None
        return out
    out = roles_level.level_for(uid)
    out["пробный_до"] = _trial_until(uid, out["уровень"])
    return out


@router.get("/api/academy/program")
def program(request: Request):
    """Программа курса: закрытые разделы без материала, только названия и замок."""
    uid = _who(request)
    level = roles_level.level_for(uid)["уровень"]
    data = _lessons()
    out = {"разделы": []}
    for s in data.get("разделы", []):
        need = int(s.get("доступ") or 1)
        sec = {k: v for k, v in s.items() if k != "уроки"}
        sec["уроки"] = [{k: v for k, v in l.items() if k != "текст"} for l in s.get("уроки", [])]
        sec["закрыто"] = level < need
        out["разделы"].append(sec)
    out["уровень"] = level
    return out


@router.get("/api/academy/lesson/{sect}/{n}")
def lesson(sect: str, n: int, request: Request):
    """Текст урока. Закрытый урок не отдаётся, пока уровень ниже доступа раздела."""
    uid = _who(request)
    level = roles_level.level_for(uid)["уровень"]
    key = "%s:%s" % (sect, n)
    found = _owner_of_lesson().get(key)
    if not found:
        raise HTTPException(404, "такого урока нет")
    _s, need, _l = found
    if level < need:
        raise HTTPException(403, "урок открывается после оплаты курса")
    path = os.path.join(CONTENT, "%s-%s.md" % (sect, n))
    if not os.path.isfile(path):
        raise HTTPException(404, "текста урока ещё нет")
    with open(path, encoding="utf-8") as f:
        return PlainTextResponse(f.read(), media_type="text/markdown; charset=utf-8")


@router.get("/api/academy/state")
def state(request: Request):
    uid = _who(request)
    done, pending = [], []
    with _con() as con:
        for lesson_key, status in con.execute("select lesson, status from progress where uid=?", (uid,)):
            (done if status == "done" else pending).append(lesson_key)
    total = sum(len(s.get("уроки", [])) for s in _lessons().get("разделы", []))
    return {"uid": uid, "done": sorted(done), "pending": sorted(pending), "total": total}


@router.post("/api/academy/submit")
async def submit(request: Request):
    body = {}
    try:
        body = await request.json()
    except Exception:
        body = {}
    uid = _who(request, body)
    lesson_key = str(body.get("lesson") or "").strip()
    if not lesson_key or ":" not in lesson_key:
        raise HTTPException(400, "нужен урок вида раздел:номер")
    found = _owner_of_lesson().get(lesson_key)
    if not found:
        raise HTTPException(400, "такого урока нет в программе")
    need = found[1]
    level = roles_level.level_for(uid)["уровень"]
    if level < need:
        return JSONResponse({"error": "урок закрыт до оплаты курса", "lesson": lesson_key}, status_code=403)
    with _con() as con:
        row = con.execute("select status from progress where uid=? and lesson=?", (uid, lesson_key)).fetchone()
        if row and row[0] == "done":
            return {"lesson": lesson_key, "status": "done", "note": "уже сдано"}
        con.execute("insert into progress(uid, lesson, status, updated_at) values(?,?,?,?) "
                    "on conflict(uid, lesson) do update set status='pending', updated_at=excluded.updated_at",
                    (uid, lesson_key, "pending", time.time()))
    return {"lesson": lesson_key, "status": "pending"}
