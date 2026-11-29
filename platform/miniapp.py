"""Мини-ап Иззи: один экран в Telegram, содержимое зависит от роли человека.

Правило ролей — knowledge/roles.json (читается на каждом запросе, правки летят на лету).
Личность проверяем по подписи Telegram: initData приходит из WebApp и подписан токеном бота,
поэтому id из него можно верить. Без подписи — гость (только витрина).
"""
import hashlib
import hmac
import json
import os
import sqlite3
import time
import urllib.parse

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROLES = os.path.join(BASE, "knowledge", "roles.json")
STATIC_APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "app")
CRM_DB = "/opt/hermes-izzi/platform/crm/crm.db"

router = APIRouter()


def _bot_token() -> str:
    """Токен B2B-бота — им подписан initData мини-апа."""
    for path in ("/opt/hermes-izzi/.hermes/.env",
                 "/opt/hermes-izzi/.hermes/profiles/default/.env"):
        if not os.path.exists(path):
            continue
        for line in open(path, encoding="utf-8", errors="ignore"):
            if line.startswith("TELEGRAM_BOT_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return os.environ.get("TELEGRAM_BOT_TOKEN", "")


def _max_token() -> str:
    """Токен MAX-бота: в MAX мини-ап открывается тем же HMAC, но подпись его токеном."""
    path = "/opt/hermes-izzi/.hermes/profiles/max.env"
    if os.path.exists(path):
        for line in open(path, encoding="utf-8", errors="ignore"):
            if line.startswith("MAX_BOT_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


# Привязка MAX-пользователей к нашим людям: {"<max_user_id>": "<telegram_uid>"}.
# Пока человек не привязан — он гость, а его заход пишется в журнал, чтобы связать руками.
MAX_IDS = os.path.join(BASE, "knowledge", "max_ids.json")
MAX_SEEN = os.path.join(BASE, "ops", "logs", "max-miniapp-users.json")


def _max_links() -> dict:
    try:
        return json.load(open(MAX_IDS, encoding="utf-8"))
    except Exception:
        return {}


def _remember_max(user: dict) -> None:
    try:
        seen = json.load(open(MAX_SEEN, encoding="utf-8")) if os.path.exists(MAX_SEEN) else {}
        uid = str(user.get("id") or "")
        if uid:
            seen[uid] = {"name": " ".join(x for x in [user.get("first_name"), user.get("last_name")] if x),
                         "username": user.get("username") or "", "last_seen": int(time.time())}
            os.makedirs(os.path.dirname(MAX_SEEN), exist_ok=True)
            json.dump(seen, open(MAX_SEEN, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception:
        pass


def _roles() -> dict:
    try:
        return json.load(open(ROLES, encoding="utf-8"))
    except Exception:
        return {"роли": {}, "люди": {}}


def verify_init_data(init_data: str, token: str = "") -> dict:
    """Проверка подписи initData (Telegram и MAX — один алгоритм). Пользователь или {}."""
    if not init_data:
        return {}
    token = token or _bot_token()
    if not token:
        return {}
    pairs = urllib.parse.parse_qsl(init_data, keep_blank_values=True)
    data = dict(pairs)
    received = data.pop("hash", "")
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, received):
        return {}
    try:
        if int(data.get("auth_date", "0")) + 86400 < time.time():
            return {}
        return json.loads(data.get("user") or "{}")
    except Exception:
        return {}


def identify(request: Request) -> dict:
    """Кто открыл мини-ап: Telegram или MAX. Возвращает карточку человека с ролью.

    В MAX свой user_id — сначала ищем привязку в knowledge/max_ids.json, без неё
    человек гость, а заход запоминаем, чтобы привязать его к карточке команды.
    """
    init_data = request.query_params.get("init") or request.headers.get("X-Telegram-Init-Data", "")
    tg = verify_init_data(init_data)
    if tg:
        p = person(tg.get("id"), " ".join(x for x in [tg.get("first_name"), tg.get("last_name")] if x))
        p.update(verified=True, photo=tg.get("photo_url") or "", platform="telegram")
        return p
    mx = verify_init_data(init_data, _max_token())
    if mx:
        _remember_max(mx)
        linked = _max_links().get(str(mx.get("id")))
        if linked:
            p = person(linked, " ".join(x for x in [mx.get("first_name"), mx.get("last_name")] if x))
            p.update(verified=True, photo=mx.get("photo_url") or "", platform="max")
            return p
        return {"uid": str(mx.get("id")), "name": mx.get("first_name") or "гость",
                "role": "client", "role_name": "Клиент", "level": 0,
                "rights": [], "known": False, "verified": True, "platform": "max",
                "photo": mx.get("photo_url") or ""}
    return {"uid": "", "name": "гость", "role": "client", "role_name": "Клиент",
            "level": 0, "rights": ["подбор тура", "своя заявка"],
            "known": False, "verified": False, "platform": ""}


def person(uid: str | int, name: str = "") -> dict:
    """Роль человека и его возможности. Незнакомец — ученик в b2b, клиент в b2c."""
    book = _roles()
    who = (book.get("люди") or {}).get(str(uid)) or {}
    role = who.get("роль") or ("student" if who else "client")
    info = (book.get("роли") or {}).get(role) or {}
    return {
        "uid": str(uid),
        "name": who.get("имя") or name or "друг",
        "role": role,
        "role_name": info.get("имя") or role,
        "level": info.get("уровень", 0),
        "rights": info.get("права") or [],
        "known": bool(who),
    }


# Перечень того, что Иззи умеет — свой для каждой роли. Это витрина возможностей,
# а не пульт: действия всё равно идут через чат, здесь человек видит, зачем ему бот.
# Куда ведёт карточка умения: страница или чат со мной.
BOT_CHAT = "https://t.me/IzzI_travelhub_bot"
MAX_BOT_CHAT = "https://max.ru/id631219827328_bot"
LINKS = {
    # адрес /workshop/ включим, когда в nginx сайта появится правило; пока рабочий /academy/
    "Воркшоп": "https://izzitravel.ru/academy/",
    "Подборки": "https://izzitravel.ru/bereg/",
}

CAPS = {
    "owner": [
        ("sun", "Подбор тура", "Соберу страницу для туриста: отели, цены операторов, выгоды. Без ОТА."),
        ("bed", "Отели", "Отвечу по отелю и курорту из инспекций и кеша, всегда с пометкой источника."),
        ("list", "Заявки", "Срез по CRM: сколько заявок, на каком шаге, что изменилось за сутки."),
        ("chart", "Отчёт по отделу", "Цифры по менеджерам, конверсия, где просели."),
        ("users", "Команда", "Кто есть кто, у кого какие права и кому что поручено."),
        ("chat", "Посты и реклама", "Черновики для канала и карусели, тексты объявлений и заголовки."),
        ("check", "Приёмка", "Проверю страницу, макет, расширение или подборку перед выдачей."),
        ("book", "Воркшоп", "СТАРТ, PRO, карточки-ситуации и проверка заданий учеников."),
        ("money", "Расходы", "Сколько стоили картинки, видео, запросы — по каждому делу."),
        ("key", "Доступы", "Кто в системе, с какой ролью и что ему открыто."),
        ("check", "Въездная декларация", "Таиланд: пришли номер заявки — назову туристов поимённо, заполню TDAC, QR придёт на почту."),
    ],
    "director": [
        ("list", "Заявки отдела", "Все заявки менеджеров: шаги, суммы, что буксёт."),
        ("chart", "Отчёт по отделу", "Цифры по каждому менеджеру и конверсия в успешные."),
        ("users", "Команда", "Кто чем занят и где нужен второй глаз."),
        ("chat", "Подсказки менеджерам", "Готовая формулировка туристу, если менеджер застрял."),
        ("sun", "Подборки", "Страницы подборок и разбор, почему тур дороже или дешевле."),
        ("bed", "Отели", "Сравню отели и покажу, что писать туристу про каждый."),
        ("book", "Воркшоп", "Ступени учеников, задания, что сдано и что висит."),
        ("check", "Въездная декларация", "Таиланд: пришли номер заявки — назову туристов поимённо, заполню TDAC, QR придёт на почту."),
    ],
    "manager": [
        ("sun", "Подборки", "Соберу подборку туров с ценами операторов и выгодами для туриста."),
        ("list", "Мои заявки", "Где стоит заявка, что по оплате, что напомнить туристу."),
        ("bed", "Отели", "Ответ по отелю и курорту с пометкой источника — можно отправлять."),
        ("chat", "Ответы туристу", "Черновик сообщения под ситуацию: возражение, перенос, доплата."),
        ("book", "Воркшоп", "СТАРТ и PRO, карточки-ситуации, разбор моих ошибок."),
        ("sun", "Рекламник", "Что написать в пост по отелю, который сам смотрел."),
        ("check", "Въездная декларация", "Таиланд: пришли номер заявки — назову туристов поимённо, заполню TDAC, QR придёт на почту."),
    ],
    "assistant": [
        ("book", "СТАРТ", "База по Турции и Египту: отель, сезон, что входит в цену."),
        ("book", "ОАЭ PRO", "Шарджа, Аджман, Рас-эль-Хайма, Фуджейра — отличия и кому что."),
        ("sun", "Подборки", "Соберу вариант под запрос туриста, покажу выгоды."),
        ("chat", "Разбор ситуаций", "Игровые карточки: возражение, доплата, отказ — тренируюсь со мной."),
        ("bed", "Отели", "Проверю отель по кешу, чтобы не сказать лишнего."),
    ],
    "student": [
        ("book", "СТАРТ", "Турция, Египет, ОАЭ: как читать отель и что входит в цену."),
        ("chat", "Вопросы по учебе", "Спроси что угодно по СТАРТу — объясню без воды."),
        ("chat", "Карточки-ситуации", "Тренируюсь на живых случаях: турист сомневается, возражение, доплата."),
        ("sun", "Первая подборка", "Помогу собрать первую подборку и проверю её по шагам."),
    ],
    "client": [
        ("sun", "Подбор тура", "Найду варианты под даты, бюджет и состав — с ценами операторов."),
        ("list", "Моя заявка", "Покажу, на каком шаге заявка и что нужно от тебя."),
        ("bed", "Вопрос по отелю", "Расскажу про отель и курорт: пляж, питание, кому подойдёт."),
        ("chat", "Документы и вопросы", "Напомню про документы, визы и что взять с собой."),
    ],
}

ROLE_TITLES = {
    "owner": "Владелец", "director": "Директор", "manager": "Менеджер",
    "assistant": "Практик", "expert": "Эксперт", "student": "Новичок", "client": "Клиент",
}

# Старшие и служебные роли — это тот же уровень доступа, а не отдельная витрина.
# Без этой замены senior_manager попадал в ветку client и видел клиентские плитки
# вместо рабочих (проверено 24.11.2026: у Абрамкиной роль senior_manager).
ROLE_ALIAS = {
    "senior_manager": "manager", "administrator": "manager", "accountant": "manager",
    "deputy": "director", "service": "owner",
}


def caps_role(role: str, level: int) -> str:
    """Роль для витрины умений по уровню доступа."""
    role = ROLE_ALIAS.get(role, role)
    if role in CAPS:
        return role
    if level >= 4:
        return "director"
    if level == 3:
        return "manager"
    return "client"


@router.get("/api/app/me")
async def api_me(request: Request):
    p = identify(request)
    role = caps_role(p.get("role") or "", p.get("level") or 0)
    p["role_name"] = ROLE_TITLES.get(role, p.get("role_name") or "Клиент")
    chat = MAX_BOT_CHAT if p.get("platform") == "max" else BOT_CHAT
    p["items"] = [{"icon": i, "title": t, "text": d, "link": LINKS.get(t, chat)} for i, t, d in CAPS[role]]
    return p


@router.get("/api/app/report")
async def api_report(request: Request):
    p = identify(request)
    if p["role"] not in ("owner", "director"):
        raise HTTPException(403, "отчёт по отделу — только владельцу и директору")
    out = {"ok": True, "stage": {}, "total": 0, "events_today": 0}
    if os.path.exists(CRM_DB):
        try:
            con = sqlite3.connect(f"file:{CRM_DB}?mode=ro", uri=True, timeout=5)
            cur = con.cursor()
            names = {"open": "в работе", "won": "успешные", "lost": "отказ"}
            for status, cnt in cur.execute("select status, count(*) from deals group by status"):
                out["stage"][names.get(status, status or "без этапа")] = cnt
                out["total"] += cnt
            out["events_today"] = cur.execute(
                "select count(*) from crm_events where date(created_at)=date('now')").fetchone()[0]
            con.close()
        except Exception as e:
            out["error"] = f"{type(e).__name__}: {e}"[:160]
    return out


@router.get("/api/app/team")
async def api_team(request: Request):
    p = identify(request)
    if p["role"] not in ("owner", "director"):
        raise HTTPException(403, "список команды — только владельцу и директору")
    book = _roles()
    rows = []
    for uid, who in (book.get("люди") or {}).items():
        info = (book.get("роли") or {}).get(who.get("роль")) or {}
        rows.append({"name": who.get("имя") or uid, "role": who.get("роль"),
                     "role_name": info.get("имя") or who.get("роль"),
                     "rights": info.get("права") or [], "channel": who.get("канал", "b2b")})
    rows.sort(key=lambda r: (-((book.get("роли") or {}).get(r["role"]) or {}).get("уровень", 0), r["name"]))
    return {"ok": True, "people": rows}


@router.get("/api/app/deals")
async def api_deals(request: Request):
    """Срез по заявкам для менеджера: сколько на каком шаге и что шевелилось последним."""
    p = identify(request)
    if p["role"] not in ("owner", "director", "manager"):
        raise HTTPException(403, "заявки — менеджеру, директору и владельцу")
    out = {"ok": True, "stage": {}, "recent": [], "me": p["name"]}
    if not os.path.exists(CRM_DB):
        return out
    try:
        con = sqlite3.connect(f"file:{CRM_DB}?mode=ro", uri=True, timeout=5)
        cur = con.cursor()
        names = {"open": "в работе", "won": "успешные", "lost": "отказ"}
        for status, cnt in cur.execute("select status, count(*) from deals group by status"):
            out["stage"][names.get(status, status or "без этапа")] = cnt
        rows = cur.execute("select title, status, responsible, updated_at from deals "
                           "order by updated_at desc limit 6").fetchall()
        out["recent"] = [{"title": r[0] or "без названия", "status": names.get(r[1], r[1] or ""),
                          "who": r[2] or "", "when": (r[3] or "")[:16].replace("T", " ")} for r in rows]
        con.close()
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"[:160]
    return out


CARDS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills_cards.json")


def _cards() -> dict:
    """Карточки умений: зелёные (наработано), синие (дала платформа), охра (чего нет).

    Файл собирает ops/build_skills_cards.py; мини-ап только показывает готовое.
    """
    try:
        return json.load(open(CARDS_PATH, encoding="utf-8"))
    except Exception:
        return {"green": [], "blue": [], "ochre": []}


@router.get("/api/app/skills")
async def api_skills(request: Request):
    """Что Иззи умеет — для этой роли. Без чужих навыков и без внутренней кухни."""
    p = identify(request)
    role = caps_role(p.get("role") or "", p.get("level") or 0)
    book = _cards()
    take = lambda key: [c for c in (book.get(key) or []) if role in (c.get("roles") or [])]
    green, blue, ochre = take("green"), take("blue"), take("ochre")
    return {
        "ok": True,
        "role": role,
        "role_name": ROLE_TITLES.get(role, role),
        "counts": {"green": len(green), "blue": len(blue), "ochre": len(ochre)},
        "green": green, "blue": blue, "ochre": ochre,
        "updated": book.get("updated") or "",
    }


@router.get("/app", response_class=HTMLResponse)
@router.get("/app/", response_class=HTMLResponse)
def app_page():
    path = os.path.join(STATIC_APP, "index.html")
    if not os.path.exists(path):
        raise HTTPException(404, "мини-ап не собран")
    return HTMLResponse(open(path, encoding="utf-8").read())


@router.get("/app/app.css")
def app_css():
    from fastapi.responses import FileResponse
    return FileResponse(os.path.join(STATIC_APP, "app.css"), media_type="text/css")


@router.get("/app/app.js")
def app_js():
    from fastapi.responses import FileResponse
    return FileResponse(os.path.join(STATIC_APP, "app.js"), media_type="application/javascript")


@router.get("/app/izzi.jpg")
def app_avatar():
    from fastapi.responses import FileResponse
    return FileResponse(os.path.join(STATIC_APP, "izzi.jpg"), media_type="image/jpeg")
