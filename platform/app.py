"""HTTP-слой платформы: сайты брендов, API кеша, приём заявок, окно-чат.

Запуск: uvicorn app:app --host 127.0.0.1 --port 8099
"""
import asyncio
import json
import os
import re
import time

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from fastapi.middleware.cors import CORSMiddleware

import core
import keys
import pets
import miniapp
import academy_api
import browser_panel
import render
import render_modern
import guide
import card2
import card3
import live
import sletat
import bg_secret
import shorts
import b2b
import fstravel

# Формы приёма доступов (ssh, панель, reg.ru, ключи, токены) в публичную
# выгрузку не входят: в них адреса серверов и пути хранения паролей.
app = FastAPI(title="TravelHub platform prototype")

# Страница питомца может лежать на статике бренда (travelhub63.ru), а API — здесь:
# без CORS браузер её запросы не пропустит. Источники — через PLATFORM_CORS.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.environ.get(
        "PLATFORM_CORS", "https://travelhub63.ru,https://tyrmarket.ru").split(",") if o.strip()],
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
# визор принимает события с любого сайта (WordPress, Tilda, Joomla): писать может кто угодно,
# читать — никто, чтение идёт через наши скрипты на сервере.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=".*",
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)
PREMIUM_FROM = 200000  # с этой цены (за двоих) подборка собирается в премиальном стиле
app.include_router(miniapp.router)
# Правда-матка под паролем (24.11.2026): страницы для менеджеров вне корня сайта,
# отдаются только по ключу доступа — ссылка без ключа ничего не открывает.
app.include_router(b2b.ROUTER)
app.include_router(academy_api.router)
# Одноразовая страница приёма двух ключей DeepSeek (жена/дочь): /p/api/<tok>
# Чат офиса FUN&SUN на странице /fstravel (Виктория) + заявка в U-ON.
# Своя база platform/fstravel.db: чат не трогает данные мини-CRM.
try:
    fstravel.init()
    app.include_router(fstravel.router)
except Exception as _e:  # чат не должен ронять платформу
    print('fstravel не подключён:', _e)
try:
    app.include_router(browser_panel.router)
except Exception as _e:  # панель браузера не должна ронять платформу
    print('browser_panel не подключён:', _e)
# Классический поиск туров (24.11.2026): /api/tours/facets, /api/tours/search, /api/tours/hotel.
try:
    import search as tour_search
    app.include_router(tour_search.router)
except Exception as _e:  # поиск не должен ронять платформу
    print('search не подключён:', _e)
app.mount("/static", StaticFiles(directory=os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")), name="static")
# Шортсы из отелей (индекс T018) отдаются статикой: в карточке подставляются по клику.
if os.path.isdir(shorts.ROOT):
    app.mount(shorts.URL_PREFIX, StaticFiles(directory=shorts.ROOT), name="shorts")
# Воркшоп (бывш. «Академия») — только у нас, на внутреннем адресе.
# Решение владельца 23.11.2026: для покупателя слово «академия» и «курс» не используем
# (модерация читает это как образовательную деятельность), короткий адрес — /workshop/.
# Старый /academy/ остаётся редиректом: ссылки уже раздавали, ломать их нельзя.
_ACADEMY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "academy")
if os.path.isdir(_ACADEMY):
    # Оба адреса отдают одни и те же файлы: /workshop/ — новый, /academy/ — старый.
    # Редирект тут не годится, пока в nginx сайта нет правила на /workshop/:
    # редирект увёл бы живую ссылку в 404. Когда правило появится — старый адрес
    # можно перевести на 308.
    app.mount("/workshop", StaticFiles(directory=_ACADEMY, html=True), name="workshop")
    app.mount("/academy", StaticFiles(directory=_ACADEMY, html=True), name="academy")

# ЭТАЛОН ВИДА (владелец 26.11.2026: «может адрес заведём эталонной странице, закроем её,
# и ты будешь к ней обращаться»). Один адрес, один файл, noindex, ниоткуда не ссылается.
@app.get("/etalon/otel-card", response_class=HTMLResponse)
def etalon_otel_card():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates/otel-card.html")
    if not os.path.exists(path):
        raise HTTPException(404, "эталон не найден")
    with open(path, encoding="utf-8") as f:
        return HTMLResponse(f.read(), headers={"X-Robots-Tag": "noindex, nofollow"})


@app.on_event("startup")
def _startup():
    core.init()


@app.get("/app/bg-setup", response_class=HTMLResponse)
def bg_setup_page(k: str = ""):
    if not bg_secret.valid(k):
        raise HTTPException(403, "Ссылка не действует")
    return bg_secret.PAGE


@app.post("/app/bg-setup")
async def bg_setup_save(request: Request, k: str = ""):
    if not bg_secret.valid(k):
        return {"ok": False, "answer": "Ссылка не действует — попроси у меня новую."}
    body = await request.json()
    try:
        bg_secret.save(body.get("login"), body.get("pwd"))
    except ValueError as e:
        return {"ok": False, "answer": str(e)}
    return {"ok": True}


@app.get("/health")
def health(request: Request):
    # IZZI-PATCH (24.11.2026, инкогнито): наружу отдаём только «жив», без списка брендов.
    real = (request.headers.get("x-real-ip") or (request.client.host if request.client else "")).strip()
    local = real in ("127.0.0.1", "::1", "")
    return {"ok": True, "tenants": list(core.tenants().keys()) if local else None}


@app.get("/api/hotels")
def api_hotels(tenant: str = "travelhub63", country: str | None = None, limit: int = 24):
    try:
        core.tenant(tenant)
    except KeyError:
        raise HTTPException(404, "нет такого бренда")
    hotels = core.hotels_with_price(tenant, limit=limit, country=country)
    out = []
    for h in hotels:
        off = h.get("offer") or {}
        price = off.get("price")
        out.append({
            "slug": h["slug"], "name": h["name"], "country": h["country"], "region": h["region"],
            "stars": h["stars"], "famtrip": bool(h.get("famtrip_card")),
            "price_operator": price,
            "price_client": core.apply_markup(price, core.tenant(tenant).get("markup_pct", 0)) if price else None,
            "seen_at": off.get("seen_at"), "stale": off.get("stale"),
            "price_source": off.get("source"),
            "price_change_pct": h.get("price_change_pct"),
        })
    live = sum(1 for x in out if x["price_source"] == "tourvisor-api" and not x["stale"])
    return {"tenant": tenant, "count": len(out), "live_prices": live, "hotels": out}


def _notify_lead(lead_id: int, data: dict) -> bool:
    """Сигнал о заявке с карточки: Telegram владельцу. Сбой не ломает заявку."""
    import urllib.request
    import urllib.parse
    try:
        tok = ""
        for line in open("/opt/hermes-izzi/.hermes/.env", encoding="utf-8"):
            if line.startswith("TELEGRAM_BOT_TOKEN="):
                tok = line.split("=", 1)[1].strip().strip('"').strip("'")
                break
        if not tok:
            return False
        text = "\n".join([
            f"🔔 Заявка №{lead_id} с сайта",
            f"Имя: {data.get('name', '-')}",
            f"Телефон: {data.get('phone', '-')}",
            f"Отель: {data.get('hotel') or '-'}",
            f"Даты: {data.get('dates') or '-'}",
            f"Комментарий: {(data.get('comment') or '-')[:200]}",
            f"Источник: {data.get('source', '-')} · {data.get('utm') or 'без меток'}",
        ])
        body = urllib.parse.urlencode({"chat_id": "223028401", "text": text,
                                       "disable_web_page_preview": "true"}).encode()
        prx = urllib.request.ProxyHandler({"https": "http://127.0.0.1:3128",
                                           "http": "http://127.0.0.1:3128"})
        res = json.loads(urllib.request.build_opener(prx).open(
            urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=body),
            timeout=15).read())
        try:
            with open("/opt/hermes-izzi/ops/logs/lead_notify.log", "a", encoding="utf-8") as fh:
                fh.write(f"{lead_id} ok={res.get('ok')}\n")
        except OSError:
            pass
        return bool(res.get("ok"))
    except Exception as exc:  # noqa: BLE001
        try:
            with open("/opt/hermes-izzi/ops/logs/lead_notify.log", "a", encoding="utf-8") as fh:
                fh.write(f"{lead_id} err={exc}\n")
        except OSError:
            pass
        return False


@app.post("/api/lead")
async def api_lead(request: Request):
    data = await request.json()
    tid = data.get("tenant", "travelhub63")
    try:
        core.tenant(tid)
    except KeyError:
        raise HTTPException(404, "нет такого бренда")
    if not data.get("name") or not data.get("phone"):
        raise HTTPException(400, "нужны имя и телефон")
    try:
        lead_id = core.add_lead(tid, data["name"], data["phone"],
                                hotel_slug=data.get("hotel", ""), dates=data.get("dates", ""),
                                comment=data.get("comment", ""), utm=data.get("utm", ""),
                                source=data.get("source", "site"))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    _notify_lead(lead_id, dict(data))
    return {"ok": True, "lead_id": lead_id}


@app.get("/api/deals")
def api_deals(tenant: str = "travelhub63", limit: int = 50):
    con = core.connect()
    rows = [dict(r) for r in con.execute(
        "SELECT * FROM deals WHERE tenant_id=? ORDER BY id DESC LIMIT ?", (tenant, limit))]
    con.close()
    return {"count": len(rows), "deals": rows}


# ---------- питомец (T010) ----------
# Личность в прототипе — owner_id из запроса (в Академии это Telegram id).
# Проверки подписи запроса здесь нет: платформа пока за контуром, наружу
# отдавать без авторизации нельзя.

@app.get("/api/pet")
def api_pet(owner_id: str, tenant: str = "travelhub63", say: int = 0):
    """Питомец человека + справочник видов; say=1 — ещё и реплика."""
    if not owner_id.strip():
        raise HTTPException(400, "нужен owner_id")
    pet = pets.get(owner_id)
    grows = pets._grows(owner_id)
    out = {"ok": True, "owner_id": owner_id, "tenant": tenant,
           "pet": pet, "виды": pets.species_list(), "этапов": 3,
           "очки_за_сделку": pets.XP["deal"], "очки_за_занятие": pets.XP["lesson"],
           "пороги": pets.THRESHOLD,
           "растёт": grows,
           "подсказка": None if grows else "На ступени «новичок» питомец выбирается, но не растёт. "
                                           "Рост откроется со ступени «практик»."}
    if pet and say:
        out["реплика"] = pets.say(owner_id)
    return out


@app.post("/api/pet")
async def api_pet_save(request: Request):
    """Создание питомца, скрыть/показать, переименовать."""
    data = await request.json()
    owner_id = (data.get("owner_id") or "").strip()
    if not owner_id:
        raise HTTPException(400, "нужен owner_id")
    action = data.get("action") or "create"
    existed = bool(pets.get(owner_id))
    try:
        if action == "create":
            pet = pets.create(owner_id, data.get("species", ""), data.get("name", ""),
                              data.get("tenant", "travelhub63"))
        elif action == "hide":
            pet = pets.hide(owner_id, bool(data.get("hidden", True)))
        elif action == "show":
            pet = pets.hide(owner_id, False)
        elif action == "rename":
            pet = pets.rename(owner_id, data.get("name", ""))
        else:
            raise HTTPException(400, f"неизвестное действие: {action}")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if not pet:
        raise HTTPException(404, "питомца нет — сначала создайте")
    return {"ok": True, "pet": pet, "существовал": existed}


@app.post("/api/pet/xp")
async def api_pet_xp(request: Request):
    """Опыт: очки напрямую, за сделку (deal_id) или за занятие (lesson)."""
    data = await request.json()
    owner_id = (data.get("owner_id") or "").strip()
    if not owner_id:
        raise HTTPException(400, "нужен owner_id")
    before = pets.get(owner_id)
    if not before:
        raise HTTPException(404, "питомца нет — сначала создайте")
    kind = (data.get("kind") or "").strip()
    try:
        if kind == "deal":
            if data.get("deal_id") in (None, ""):
                raise HTTPException(400, "нужен deal_id")
            pet = pets.credit_deal(owner_id, data["deal_id"], data.get("points"))
        elif kind == "lesson":
            if not (data.get("lesson") or "").strip():
                raise HTTPException(400, "нужен ключ занятия")
            pet = pets.credit_lesson(owner_id, data["lesson"], data.get("points"))
        else:
            if data.get("points") in (None, ""):
                raise HTTPException(400, "нужны очки (points) или вид события (kind)")
            pet = pets.add_xp(owner_id, data["points"], kind=kind or "manual",
                              note=(data.get("note") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "pet": pet,
            "было": {"xp": before["xp"], "stage": before["stage"]},
            "вырос": pet["stage"] > before["stage"],
            "уже_начислено": bool(pet.get("уже_начислено")),
            "реплика": pets.say(owner_id)}


@app.get("/pet", response_class=HTMLResponse)
def pet_page():
    """Страница питомца из academy/pet.html — на том же источнике, что и API.

    Так же отдаётся статикой с /academy/pet.html; тогда адрес API передаётся
    в ссылке: ?api=https://host:port
    """
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(base, "academy", "pet.html")
    if not os.path.exists(path):
        raise HTTPException(404, "нет страницы питомца")
    with open(path, encoding="utf-8") as f:
        return HTMLResponse(f.read())


@app.post("/api/podbor")
async def api_podbor(request: Request):
    """Приём подборки из расширения: отели из кеша оператора + наценка -> страница со ссылкой.

    Фото и описания берём из нашего справочника (28 800 отелей), а не только со страницы
    оператора: на чужой вёрстке картинку поймать удаётся редко. Если оператор прислал фото —
    оно остаётся главным. Клиент и телефон нужны для кабинета: кто, когда и по кому собрал.
    """
    import uuid
    import podbory
    data = await request.json()
    tid = data.get("tenant", "turmarket")
    # Ключ человека: если он передан — он обязан быть живым. Кто не прислал ключ,
    # пока пропускаем (совместимость), но подборка помечается как «без ключа».
    key_token = (data.get("key") or request.headers.get("X-Izzi-Key") or "").strip()
    if not key_token:
        raise HTTPException(403, "нужен ключ доступа")
    key_info = keys.check(key_token)
    if not key_info.get("ok"):
        raise HTTPException(403, f"доступ закрыт: {key_info.get('reason')}")
    hotels = data.get("hotels") or []
    # Пустые карточки туристу не показываем: без названия или без цены строка бессмысленна.
    # Такое приходит, когда на чужой вёрстке вместо отеля прочитан идентификатор.
    def _real_name(h):
        n = str(h.get("name") or "").strip()
        # Название без букв — это идентификатор отеля у оператора, а не отель.
        return bool(n) and len(re.findall(r"[^\W\d_]", n)) >= 2

    hotels = [h for h in hotels if _real_name(h) and (h.get("price") or 0) > 0]
    if not hotels:
        raise HTTPException(400, "нечего показывать: у отмеченных строк нет названия или цены")
    t = core.tenant(tid)
    items = []
    for h in hotels:
        price = h.get("price")
        item = {
            "slug": h.get("slug") or uuid.uuid4().hex[:8],
            "name": h.get("name", "Отель"),
            "country": h.get("country", ""),
            "region": h.get("region", ""),
            "stars": h.get("stars"),
            "famtrip_card": 1 if h.get("famtrip") else None,
            "media": json.dumps(h.get("image") and [h["image"]] or [], ensure_ascii=False),
            "desc": h.get("desc") or "",
            "offer": {"price": price, "nights": h.get("nights"), "meal": h.get("meal", ""),
                      "stale": False, "seen_at": core.now()},
            # Рейс и состав пакета: оператор отдаёт их только менеджеру в своём кабинете,
            # поэтому клиенту показываем то, что прочитало расширение — рейс туда-обратно,
            # трансфер и страховку. Нет данных — карточка рендерится как раньше.
            "flight": h.get("packet") or None,
            "dep_time": str(h.get("dep_time") or "")[:24],
            "date_from": str(h.get("date_from") or "")[:10],
            "nights_text": str(h.get("nights_text") or "")[:24],
            "packet_name": str(h.get("packet_name") or "")[:80],
            "price_change_pct": 0,
        }
        # фото, описание, звёзды и проверку наличия на Booking берём из справочника
        item = podbory.enrich_item(tid, item)
        items.append(item)
    # Наценка 0 — это чистая цена оператора (решение владельца 21.11.2026), верх — 10%.
    markup = max(0, min(10, int(data.get("markup") if data.get("markup") is not None
                                else t.get("markup_pct", 0))))
    # Визуал по цене (решение владельца 20.11.2026): дорогие — премиальный, обычные — мягкий объём.
    style = data.get("style")
    if style not in ("premium", "bright"):
        prices = sorted(float(h.get("price") or 0) for h in hotels if h.get("price"))
        median = prices[len(prices) // 2] if prices else 0
        style = "premium" if median >= PREMIUM_FROM else "bright"
    client_name = str(data.get("client_name") or "").strip()[:80]
    pid = uuid.uuid4().hex[:10]
    # Витрина подборки — журнальная раскладка (render_modern): главный отель крупно,
    # рядом компактные варианты. Старый render.page оставлен для страниц путеводителя.
    # Профиль менеджера: имя, роль, телефон, telegram и фото приходят из панели расширения
    # (там же, где менеджер заполняет свой профиль). Нет фото — на странице монограмма.
    mgr = (key_info or {}).get("person")
    mgr_name = str(data.get("manager_name") or "").strip()[:60] or mgr
    mgr_role = str(data.get("manager_role") or "").strip()[:60]
    mgr_phone = str(data.get("manager_phone") or "").strip()[:40]
    mgr_tg = str(data.get("manager_tg") or "").strip()[:60]
    mgr_photo = str(data.get("manager_photo") or "").strip()[:900000]
    if mgr_photo and not (mgr_photo.startswith("data:image/") or mgr_photo.startswith("https://")):
        mgr_photo = ""
    page = render_modern.page({**t, "markup_pct": markup, "style": style, "pid": pid}, items,
                              title=data.get("title"), client=client_name or None,
                              manager=mgr_name, manager_photo=mgr_photo,
                              manager_role=mgr_role, manager_phone=mgr_phone,
                              manager_tg=mgr_tg)
    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sites", "p")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{pid}.html")
    open(path, "w", encoding="utf-8").write(page)
    # В кабинете нужен итог для клиента (с наценкой), а не голая сумма оператора.
    base = sum(int(float(i["offer"]["price"] or 0)) for i in items)
    total = int(round(base * (1 + markup / 100.0)))
    podbory.save(pid, tid, (key_info or {}).get("person"), client_name,
                 data.get("client_phone"), data.get("title"), len(items), total, markup, style,
                 manager=mgr_name, manager_photo=mgr_photo, manager_role=mgr_role,
                 manager_phone=mgr_phone, manager_tg=mgr_tg)
    return {"ok": True, "id": pid, "url": f"/p/{pid}", "hotels": len(items), "markup": markup,
            "style": style, "by": (key_info or {}).get("person"), "client": client_name,
            "photos": sum(1 for i in items if i.get("media") and i["media"] != "[]"),
            "described": sum(1 for i in items if i.get("desc"))}


@app.post("/api/hotel-info")
async def api_hotel_info(request: Request):
    """Фото и описание отеля из нашего справочника по названию — для панели расширения.

    На странице оператора фотографии отеля часто нет вовсе, и в панели оставалась пустая
    плитка (жалоба владельца 24.11.2026). Ключ доступа обязателен, как у подборки: наружу
    без ключа справочник не отдаём.
    """
    import podbory
    data = await request.json()
    token = (request.headers.get("x-izzi-key") or data.get("key") or "").strip()
    info = keys.check(token)
    if not info.get("ok"):
        raise HTTPException(403, "доступ закрыт")
    tid = str(data.get("tenant") or "turmarket")
    out = {}
    for name in (data.get("names") or [])[:40]:
        name = str(name or "").strip()
        if not name or name in out:
            continue
        d = podbory.lookup_hotel(tid, name, str(data.get("region") or ""))
        if not d:
            continue
        out[name] = {
            "photo": podbory._media_first(d) or "",
            "desc": podbory.clean_text(d.get("description") or "", 190),
            "stars": d.get("stars"),
            "hotel_ref": d.get("slug") or "",
        }
    return {"ok": True, "items": out}


@app.get("/api/place")
def api_place(name: str, region: str = "", tenant: str = "turmarket"):
    """Карточка отеля для панели расширения: фото, описание, звёзды и ссылка для названия."""
    import podbory
    d = podbory.lookup_hotel(tenant, name, region)
    if not d:
        return {"ok": False}
    link, src = podbory.name_link({"name": d.get("name"), "region": d.get("region"),
                                   "country": d.get("country"), "booking_ok": d.get("booking_ok")})
    return {"ok": True, "name": d.get("name"), "region": d.get("region"),
            "country": d.get("country"), "stars": d.get("stars"),
            "photo": podbory._media_first(d),
            "desc": podbory.cut_words(d.get("description") or "", 190),
            "rating": d.get("rating"), "sea": d.get("sea_distance"),
            "link": link, "link_src": src}


@app.get("/api/keys/check")
def api_key_check(token: str = ""):
    """Проверка ключа: расширение спрашивает при старте, живой ли доступ."""
    return keys.check(token)


_CODE_HITS: dict[str, list[float]] = {}


def _code_rate_ok(host: str) -> bool:
    """Пять кодов с одного адреса за десять минут — больше человеку не нужно."""
    now = time.time()
    hits = [t for t in _CODE_HITS.get(host, []) if now - t < 600]
    if len(hits) >= 5:
        _CODE_HITS[host] = hits
        return False
    hits.append(now)
    _CODE_HITS[host] = hits
    return True


@app.post("/api/keys/request")
def api_key_request(request: Request, source: str = "extension"):
    """Короткий код для расширения: человек присылает его Иззи и получает свой ключ.

    Открыто нарочно — код ничего не даёт без Telegram человека, а ключ выдаётся по
    роли из реестра (владелец 26.11.2026: «показываешь код, они скидывают, открываешь
    доступ согласно их ролям»). Частоту ограничиваем, чтобы код нельзя было подобрать
    перебором.
    """
    host = ""
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        host = fwd.split(",")[0].strip()
    if not host:
        host = (request.client.host if request.client else "") or "?"
    if not _code_rate_ok(host):
        raise HTTPException(429, "слишком часто: подождите десять минут")
    out = keys.new_code(source=source[:32] or "extension")
    out["hint"] = ("Отправьте этот код Иззи в Telegram — @IzzI_travelhub_bot. "
                   "Ключ придёт в ответ.")
    return out


def _local_only(request: Request) -> None:
    """Управление ключами — только с самого сервера.

    Проверка ключа (`/api/keys/check`) остаётся открытой: её дёргает расширение с любого
    компьютера. А выдача, список и отзыв — это выдача прав, поэтому снаружи закрыты:
    иначе первый же, кто узнает адрес, наштампует себе ключей.
    """
    host = (request.client.host if request.client else "") or ""
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(403, "управление ключами только с сервера")


@app.get("/api/keys")
def api_keys_list(request: Request, person: str | None = None):
    _local_only(request)
    return {"ok": True, "keys": keys.listing(person=person)}


@app.post("/api/keys")
async def api_keys_issue(request: Request):
    _local_only(request)
    data = await request.json()
    out = keys.issue(data.get("person", ""), data.get("label"))
    return {"ok": True, **out}


@app.post("/api/keys/{key_id}/revoke")
async def api_keys_revoke(key_id: int, request: Request):
    _local_only(request)
    try:
        data = await request.json()
    except Exception:
        data = {}
    return keys.revoke(key_id, (data or {}).get("reason"))


@app.post("/api/keys/revoke-person")
async def api_keys_revoke_person(request: Request):
    _local_only(request)
    data = await request.json()
    return keys.revoke_person(data.get("person", ""), data.get("reason"))




@app.get("/p/{pid}", response_class=HTMLResponse)
def podbor_page(pid: str):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sites", "p", f"{pid}.html")
    if not os.path.exists(path):
        raise HTTPException(404, "нет такой подборки")
    return HTMLResponse(open(path, encoding="utf-8").read())


AUTH_PAGE = """<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Вход в TravelHub63</title>
<style>
:root{--sea:#0d4653;--sun:#ffc83d}
body{font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:#f6f4ef;
     display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;color:#1d2b2f}
.b{background:#fff;padding:30px 26px;border-radius:16px;box-shadow:0 14px 40px rgba(13,70,83,.13);max-width:380px;width:92%}
h1{color:var(--sea);font-size:19px;margin:0 0 6px}
p{color:#7d7263;font-size:13px;margin:8px 0}
.code{font:700 34px/1 ui-monospace,Menlo,monospace;letter-spacing:6px;color:var(--sea);
      background:#f1efea;border-radius:12px;padding:16px;text-align:center;margin:14px 0}
a.big{display:block;text-align:center;background:var(--sea);color:#fff;text-decoration:none;
      border-radius:11px;padding:13px;font-weight:700;margin-top:6px}
.st{margin-top:14px;font-size:13px;color:#7d7263;text-align:center}
.ok{color:#0a7a44;font-weight:700}
.err{color:#c0392b;font-weight:700}
</style>
<div class="b">
  <h1>Вход в TravelHub63</h1>
  <p>Подтвердите личность в Telegram — ключ выдаётся только после этого.</p>
  <div class="code">@CODE@</div>
  <a class="big" href="https://t.me/IzzI_travelhub_bot?text=@LINK@">Открыть Telegram и отправить код</a>
  <div class="st" id="st">Жду подтверждения…</div>
</div>
<script>
const TOKEN = "@TOKEN@";
async function tick(){
  try{
    const r = await fetch('/api/auth/poll?token=' + encodeURIComponent(TOKEN), {credentials:'same-origin'});
    const d = await r.json();
    if(d.status === 'ok'){
      const e = await fetch('/api/auth/enter', {method:'POST', headers:{'Content-Type':'application/json'},
        credentials:'same-origin', body: JSON.stringify({key: d.key})});
      const ed = await e.json();
      if(ed.ok){ document.getElementById('st').innerHTML = '<span class="ok">Готово. Входим…</span>';
        location.href = '/cabinet'; return; }
      document.getElementById('st').innerHTML = '<span class="err">Ключ не принят</span>'; return;
    }
    if(d.status === 'expired'){
      document.getElementById('st').innerHTML = '<span class="err">Код просрочен. Обновите страницу.</span>'; return;
    }
  }catch(e){}
  setTimeout(tick, 2000);
}
setTimeout(tick, 1500);
</script>"""


@app.get("/auth", response_class=HTMLResponse)
def auth_page():
    """Vhod po Telegram: stranitsa s kodom i ozhidaniye podtverzhdeniya."""
    _ops_path()
    import access_auth
    import urllib.parse as up
    r = access_auth.new_request()
    body = (AUTH_PAGE.replace("@CODE@", r["code"])
            .replace("@TOKEN@", r["token"])
            .replace("@LINK@", up.quote("вход " + r["code"])))
    return HTMLResponse(body)


@app.get("/api/auth/poll")
def auth_poll(token: str):
    _ops_path()
    import access_auth
    return JSONResponse(access_auth.poll(token))


@app.post("/api/auth/enter")
async def auth_enter(request: Request):
    """Klyuch posle Telegram-podtverzhdeniya - v korotkuyu cookie."""
    data = await request.json()
    key = (data.get("key") or "").strip()
    info = keys.check(key)
    if not info.get("ok"):
        return JSONResponse({"ok": False, "reason": info.get("reason")}, status_code=401)
    resp = JSONResponse({"ok": True, "person": info.get("person"), "role": info.get("role")})
    resp.set_cookie(COOKIE_CAB, key, max_age=COOKIE_KEY_TTL, httponly=True,
                    samesite="lax", secure=True, path="/")
    return resp


COOKIE_CAB = "tb_cab"
COOKIE_DAY = "tb_day"          # сессия по паролю дня: живёт до закрытия браузера и не дольше суток
COOKIE_KEY_TTL = 12 * 3600     # персональный ключ: вход на 12 часов, а не на 30 дней


def _ops_path():
    """ops/ лежит рядом с platform/, импортируем точечно, не трогая sys.path глобально."""
    import sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ops = os.path.join(root, "ops")
    if ops not in sys.path:
        sys.path.insert(0, ops)
    return ops


def _daypass():
    _ops_path()
    import access_password  # noqa: WPS433
    return access_password


def _cookie_secret() -> bytes:
    """Секрет подписи cookie: файл 600 рядом с базой, создаётся один раз."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cookie_secret")
    try:
        return open(path, "rb").read().strip()
    except OSError:
        import secrets
        val = secrets.token_bytes(32)
        with open(path, "wb") as f:
            f.write(val)
        os.chmod(path, 0o600)
        return val


def _day_sig(day: str, phash: str) -> str:
    import hashlib
    import hmac
    return hmac.new(_cookie_secret(), f"{day}:{phash}".encode(), hashlib.sha256).hexdigest()[:32]


def day_cookie_ok(request) -> bool:
    """Сессия по паролю дня: подпись от сегодняшнего пароля. Сменился день — вход закрыт."""
    val = (request.cookies.get(COOKIE_DAY) or "").strip()
    if not val or ":" not in val:
        return False
    day, sig = val.split(":", 1)
    try:
        d = _daypass().current()
    except Exception:  # noqa: BLE001
        return False
    if not d or day != d["day"]:
        return False
    import hmac
    return hmac.compare_digest(sig, _day_sig(d["day"], d["phash"]))


def _cabinet_login(hint="", status=200):
    """Форма входа в кабинет: ключ один раз, дальше — cookie (ключ не гуляет в ссылках и логах)."""
    from fastapi.responses import HTMLResponse as HR
    body = (
        '<!doctype html><meta charset="utf-8"><title>Кабинет подборок</title>'
        '<style>body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:#f6f4ef;'
        'display:flex;align-items:center;justify-content:center;height:100vh;margin:0}'
        '.b{background:#fff;padding:32px 28px;border-radius:14px;box-shadow:0 10px 30px rgba(13,70,83,.12);max-width:360px}'
        'h1{color:#0d4653;font-size:20px;margin:0 0 14px}input{width:100%;box-sizing:border-box;padding:11px 13px;'
        'border:1px solid #d8d2c6;border-radius:9px;font-size:15px}button{margin-top:12px;width:100%;padding:12px;'
        'border:0;border-radius:9px;background:#0d4653;color:#fff;font-size:15px;cursor:pointer}'
        'p{color:#8d8577;font-size:13px;margin:12px 0 0}</style>'
        '<form class="b" method="post" action="/cabinet"><h1>Кабинет подборок</h1>'
        f'<input name="key" placeholder="ключ доступа" autofocus>'
        '<button>Войти</button><p>' + (hint or "Ключ выдаёт IzzI. Без ключа кабинет закрыт.") + '</p></form>')
    return HR(body, status_code=status)


@app.post("/cabinet")
def cabinet_login(key: str = Form("")):
    """Вход: персональный ключ или общий пароль дня. Сессия короткая, старые входы гаснут."""
    from fastapi.responses import RedirectResponse
    key = (key or "").strip()
    info = keys.check(key)
    if info.get("ok"):
        resp = RedirectResponse("/cabinet", status_code=303)
        resp.set_cookie(COOKIE_CAB, key, max_age=COOKIE_KEY_TTL, httponly=True,
                        samesite="lax", secure=True, path="/")
        return resp
    # не ключ — пробуем пароль дня (общий доступ для менеджеров и выше)
    try:
        dp = _daypass()
        if dp.check(key):
            d = dp.current()
            resp = RedirectResponse("/cabinet", status_code=303)
            # без max_age: закрыл браузер — закрылся вход; плюс подпись привязана к дате
            resp.set_cookie(COOKIE_DAY, f"{d['day']}:{_day_sig(d['day'], d['phash'])}",
                            httponly=True, samesite="lax", secure=True, path="/")
            resp.delete_cookie(COOKIE_CAB, path="/")
            return resp
    except Exception:  # noqa: BLE001
        pass
    return _cabinet_login("Пароль не подошёл или уже сменился. Пароль дня выдаёт IzzI в личку.",
                          status=401)


@app.get("/cabinet/key", response_class=HTMLResponse)
def cabinet_key_form(legacy: int = 1):
    """Запасной вход по коду дня — на случай, если Telegram недоступен."""
    return _cabinet_login()


@app.get("/cabinet/logout")
def cabinet_logout():
    """Выход из кабинета: стираем cookie с ключом."""
    from fastapi.responses import RedirectResponse
    resp = RedirectResponse("/cabinet", status_code=303)
    resp.delete_cookie(COOKIE_CAB, path="/")
    return resp


@app.get("/cabinet", response_class=HTMLResponse)
def cabinet_page(request: Request, key: str = "", q: str = "", author: str = "",
                 archived: int = 0, archive: str = "", to: int = 1):
    """Кабинет подборок: журнал по менеджерам и клиентам, вход по ключу доступа."""
    import cabinet
    import podbory
    key = (key or "").strip()
    if not keys.check(key).get("ok"):
        key = (request.cookies.get(COOKIE_CAB) or "").strip()  # ключ из cookie: ссылки без ?key=
    info = keys.check(key)
    if not info.get("ok") and day_cookie_ok(request):
        info = {"ok": True, "person": "пароль дня", "role": "manager"}
    if not info.get("ok"):
        from fastapi.responses import RedirectResponse
        # приказ владельца: сначала Telegram, потом ключ. Без личности — на страницу входа.
        return RedirectResponse("/auth", status_code=303)
    if archive:
        podbory.archive(archive, bool(to))
        from fastapi.responses import RedirectResponse
        back = f"/cabinet?key={key}&archived={archived}"
        if author:
            back += f"&author={author}"
        if q:
            back += f"&q={q}"
        return RedirectResponse(back, status_code=303)
    return HTMLResponse(cabinet.page(key, q=q, author=author, archived=archived))


@app.post("/api/campaign")
async def api_campaign(request: Request):
    """Лендинг кампании из JSON: страна, даты, оффер, 4-6 отелей, бренд, стиль -> /l/<id>."""
    import landing
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(400, "нужен JSON кампании")
    try:
        return {"ok": True, **landing.build(data)}
    except landing.CampaignError as exc:
        return JSONResponse({"ok": False, "problems": exc.problems}, status_code=400)


@app.get("/l/{lid}", response_class=HTMLResponse)
def campaign_page(lid: str):
    import landing
    if not lid.isalnum():
        raise HTTPException(404, "нет такой страницы")
    path = os.path.join(landing.OUT_DIR, f"{lid}.html")
    if not os.path.exists(path):
        raise HTTPException(404, "нет такой страницы")
    return HTMLResponse(open(path, encoding="utf-8").read())


@app.get("/api/campaign/{lid}")
def campaign_json(lid: str):
    """Снимок JSON, из которого собрана страница (для пересборки и проверки)."""
    import landing
    if not lid.isalnum():
        raise HTTPException(404, "нет такой кампании")
    path = os.path.join(landing.OUT_DIR, f"{lid}.json")
    if not os.path.exists(path):
        raise HTTPException(404, "нет такой кампании")
    return {"ok": True, "id": lid, "campaign": json.load(open(path, encoding="utf-8"))}


@app.get("/{tenant}/", response_class=HTMLResponse)
def site(tenant: str):
    try:
        t = core.tenant(tenant)
    except KeyError:
        raise HTTPException(404, "нет такого бренда")
    return guide.page_home(t)


# ---------- витрина: курорт → отели с ценой «от» → карточка отеля ----------

@app.get("/{tenant}/k/{region_slug}", response_class=HTMLResponse)
def site_region(tenant: str, region_slug: str, request: Request):
    try:
        t = core.tenant(tenant)
    except KeyError:
        raise HTTPException(404, "нет такого бренда")
    out = guide.page_region(t, region_slug, dict(request.query_params))
    if out is None:
        raise HTTPException(404, "нет такого курорта")
    return out


@app.get("/{tenant}/hotel/{slug}", response_class=HTMLResponse)
def site_hotel(tenant: str, slug: str):
    try:
        t = core.tenant(tenant)
    except KeyError:
        raise HTTPException(404, "нет такого бренда")
    out = guide.page_hotel(t, slug)
    if out is None:
        raise HTTPException(404, "нет такого отеля")
    return out


@app.get("/{tenant}/o/{slug}", response_class=HTMLResponse)
def site_hotel_v2(tenant: str, slug: str):
    """Новый дизайн карточки отеля: карусель, разделы, удобства, свой осмотр."""
    try:
        t = core.tenant(tenant)
    except KeyError:
        raise HTTPException(404, "нет такого бренда")
    out = card3.page(t, slug)
    if out is None:
        raise HTTPException(404, "нет такого отеля")
    return out


@app.get("/{tenant}/lead", response_class=HTMLResponse)
def lead_form(tenant: str, hotel: str = ""):
    try:
        t = core.tenant(tenant)
    except KeyError:
        raise HTTPException(404, "нет такого бренда")
    return HTMLResponse(f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Заявка — {t['name']}</title>
<style>body{{font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:#f7f9fb;padding:24px}}
.wrap{{max-width:420px;margin:0 auto;background:#fff;border-radius:18px;padding:22px;box-shadow:0 12px 30px rgba(0,0,0,.08)}}
h1{{font-size:22px;margin-bottom:14px}}input,textarea{{width:100%;padding:12px;border:1px solid #dbe4ec;border-radius:12px;margin-bottom:10px;font-size:15px}}
button{{width:100%;padding:14px;border:0;border-radius:12px;background:{t.get('colors',{}).get('accent','#ff5a3c')};color:#fff;font-weight:800;font-size:15px}}
.ok{{display:none;color:#0f8a5f;font-weight:700;margin-top:10px}}</style></head><body>
<div class="wrap"><h1>Заявка на тур</h1>
<input id="n" placeholder="Как вас зовут"><input id="p" placeholder="Телефон или Telegram">
<input id="d" placeholder="Даты (примерно)"><textarea id="c" rows="3" placeholder="Пожелания"></textarea>
<input type="hidden" id="h" value="{hotel}">
<button onclick="send()">Отправить</button><div class="ok" id="ok">Готово, свяжемся с вами.</div></div>
<script>
async function send(){{
  const body={{tenant:"{tenant}",name:n.value.trim(),phone:p.value.trim(),dates:d.value.trim(),
              comment:c.value.trim(),hotel:h.value,source:"site"}};
  const r=await fetch("/api/lead",{{method:"POST",headers:{{"Content-Type":"application/json"}},body:JSON.stringify(body)}});
  if(r.ok){{document.getElementById('ok').style.display='block';}} else {{
    const e=await r.json(); alert(e.detail||"Не получилось отправить");}}
}}
</script></body></html>""")


@app.post("/api/live-price")
async def api_live_price(request: Request):
    """Кнопка «уточнить цену»: спрашиваем операторов на даты туриста, а не берём из кеша."""
    data = await request.json()
    tid = data.get("tenant") or "travelhub63"
    slug = (data.get("hotel") or "").strip()
    date_from = (data.get("date") or "").strip()
    try:
        nights = int(data.get("nights") or 7)
        adults = int(data.get("adults") or 2)
    except (TypeError, ValueError):
        return {"ok": False, "answer": "Не понял число ночей или взрослых."}
    if nights not in (5, 6, 7, 10, 11, 12, 13, 14):
        nights = 7
    adults = min(max(adults, 1), 6)
    try:
        t = core.tenant(tid)
    except KeyError:
        raise HTTPException(404, "нет такого бренда")
    if not date_from:
        return {"ok": False, "answer": "Выберите дату заезда — цену считаем на конкретный день вылета."}
    h = guide.get_hotel(tid, slug) if slug else None
    if not h or not (h.get("sletat_hotel_id") or h.get("tv_hotel_id")):
        return {"ok": False, "answer": "Этот отель пока не связан с оператором — цену уточнить не могу."}
    # Основной источник — шлюз Слетата (цены ниже и покрытие шире), Турвизор — резерв.
    res = {}
    source = ""
    if h.get("sletat_hotel_id"):
        res = await asyncio.to_thread(sletat.quote, slug, h.get("country"), date_from, nights, adults)
        source = "sletat"
    if (res.get("error") or not res.get("price")) and h.get("tv_hotel_id"):
        alt = await asyncio.to_thread(live.quote, h["tv_hotel_id"], h.get("country"), date_from, nights, adults)
        if alt.get("price"):
            res, source = alt, "tourvisor"
    if res.get("error") or not res.get("price"):
        return {"ok": False, "answer": res.get("error") or "На эти даты предложений нет — попробуйте соседнюю дату."}
    price = core.apply_markup(res["price"], t.get("markup_pct", 0))
    return {"ok": True, "price": price, "raw_price": res["price"], "source": source,
            "operator": res.get("operator") or "", "nights": nights, "adults": adults,
            "meal": res.get("meal") or "", "stars": res.get("stars") or "",
            "date": res.get("date"), "checked_at": res.get("checked_at"),
            "offers": res.get("offers") or 1}


@app.post("/api/chat")
async def api_chat(request: Request):
    """Окно «Спроси IzzI» на витрине: курорт или название отеля — с ценой «от» из кеша."""
    data = await request.json()
    tid = data.get("tenant", "travelhub63")
    q = (data.get("text") or "").strip()
    try:
        t = core.tenant(tid)
    except KeyError:
        raise HTTPException(404, "нет такого бренда")
    if len(q) < 2:
        return {"answer": "Напишите курорт или название отеля — подберу с ценой.", "hotels": []}
    res = guide.smart_search(tid, q)
    hotels = res.get("hotels") or []
    if not hotels:
        return {"answer": "По этому запросу с ценой сейчас ничего нет. Скажите курорт — Хургада, Шарм-эль-Шейх — или другое название отеля.", "hotels": []}
    markup = t.get("markup_pct", 0)
    out = []
    for h in hotels:
        off = h.get("offer") or {}
        out.append({
            "name": h["name"],
            "price": core.apply_markup(off["price"], markup) if off.get("price") else None,
            "nights": off.get("nights"),
            "meal": render.meal_ru(off.get("meal")),
            "url": f"/{tid}/hotel/{h['slug']}",
        })
    if res.get("region"):
        total = res.get("total") or len(out)
        answer = f"{res['region']}: {total} отелей с ценой. Дешевле всего —"
    else:
        answer = "Нашёл с ценой —"
    return {"answer": answer, "hotels": out}


# одноразовая форма приёма токена бота (страница /p/tok/<токен>)


# одноразовая форма приёма логина и пароля Библио-Глобус (/p/bg/<токен>)


# одноразовая форма приёма root-доступа к серверу Марии (/p/ssh/<токен>)


# одноразовая форма приёма доступа к панели серверов (/p/pan/<токен>)


# одноразовая форма приёма доступа к кабинету reg.ru (/p/rg/<токен>)


# одноразовая форма приёма токена GitHub с правом записи кода (/p/gh/<токен>)


# одноразовая форма приёма API-ключа Anthropic (/p/ak/<токен>)

