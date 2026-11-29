# Точка входа FastAPI. Запуск: uvicorn app:app --host 0.0.0.0 --port 8000
# Названия модулей здесь не упоминаются: всё, что лежит в modules/, подключается автоматически.
import csv
import hmac
import importlib
import io
import json
import math
import pkgutil
import re
import secrets
from contextlib import asynccontextmanager
from datetime import date, datetime
from urllib.parse import urlencode
from xml.sax.saxutils import escape

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

import config
from core import auth, db, registry, service, templating
from core import search as search_tabs

mods = registry.discover()          # найденные модули, отсортированные по order
templates = templating.build(mods)  # Jinja с шаблонами ядра и модулей

# Статусы заявки: ключ хранится в БД, подпись показывается людям
STATUSES = {
    'new': 'Новая',
    'work': 'В работе',
    'confirmed': 'Подтверждена',
    'cancelled': 'Отменена',
    'done': 'Завершена',
}

LEAD_HOTEL = 'hotels'     # module для заявки на отель
LEAD_GENERAL = 'general'  # module для общей заявки «подберите мне тур»

TOKEN_RE = re.compile(r'[0-9a-f]{32}')
KEY_RE = re.compile(r'[a-z0-9][a-z0-9_-]{0,39}')
SLUG_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,119}')
PHONE_RE = re.compile(r'\+?[\d\s()\-]{5,30}')

STAFF_TABS = ('leads', 'terms', 'clicks', 'audit')
LIST_LIMIT = 200          # сколько строк показываем в таблицах кабинета сотрудника
MSG_PER_HOUR = 10         # сколько сообщений турист может написать по одной заявке за час

STAFF_ERRORS = {
    'csrf': 'Форма устарела. Обновите страницу и повторите действие.',
    'status': 'Неизвестный статус заявки.',
    'lead': 'Заявка не найдена.',
    'terms': 'Условия не сохранены: проверьте модуль, объект и числа (закупка больше нуля, проценты от 0 до 100, наценка до 1000).',
}
MY_ERRORS = {
    'empty': 'Сообщение пустое — напишите хотя бы пару слов.',
    'limit': 'Слишком много сообщений за час. Менеджер уже видит вашу переписку — дождитесь ответа.',
}

# Согласие принимаем разными значениями из форм: 1, on, true, yes, checked
CONSENT_TRUE = {'1', 'on', 'true', 'yes', 'checked'}


def _collect_services() -> dict:
    # Каталог услуг собирается из пакетов modules/*: услуга — это запись в словаре SERVICES модуля.
    # Почему не через registry: формат объектов реестра ядру кабинетов не известен, а словарь в пакете
    # читается одинаково при любом реестре. Это единственное расширение: новая услуга = новая папка
    # в modules/ со словарём SERVICES, ядро при этом не правится.
    found = {}
    for info in pkgutil.iter_modules([str(config.BASE_DIR / 'modules')]):
        if not info.ispkg:
            continue
        pkg = importlib.import_module(f'modules.{info.name}')
        for key, svc in (getattr(pkg, 'SERVICES', None) or {}).items():
            if KEY_RE.fullmatch(str(key)) and isinstance(svc, dict) and svc.get('title'):
                found[key] = {**svc, 'key': key}
    return dict(sorted(found.items(), key=lambda kv: (kv[1].get('order', 100), kv[0])))


SERVICES = _collect_services()


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()   # таблицы создаются при каждом старте, повторный вызов безопасен
    yield


app = FastAPI(title=config.SITE_NAME, lifespan=lifespan, docs_url=None, redoc_url=None)
app.mount('/theme', StaticFiles(directory=config.BASE_DIR / 'theme'), name='theme')
(config.BASE_DIR / 'static').mkdir(exist_ok=True)
app.mount('/static', StaticFiles(directory=config.BASE_DIR / 'static'), name='static')

for m in mods:
    app.include_router(m.router)    # маршруты модуль объявляет сам, ядро их не знает


@app.middleware('http')
async def attach_context(request: Request, call_next):
    # Каждому запросу: движок шаблонов и пользователь (None = турист)
    request.state.jinja = templates
    request.state.user = auth.current_user(request)
    request.state.is_staff = auth.is_staff(request.state.user)
    response = await call_next(request)
    if request.state.is_staff:
        # Страницы для сотрудников с закупкой и маржой нельзя кэшировать прокси
        response.headers['Cache-Control'] = 'private, no-store'
    path = request.url.path
    if request.method == 'GET' and (path == '/go' or path.startswith('/go/')) and 300 <= response.status_code < 400:
        # Журнал кликов по рекламным ссылкам. Пишем здесь, чтобы не править модуль с /go.
        # Сбой журнала не должен ломать переход человека по ссылке.
        try:
            db.log_click(path, request.url.query, response.headers.get('location', ''),
                         request.headers.get('referer', ''), request.headers.get('user-agent', ''))
        except Exception:
            pass
    return response


# ---------- Общие помощники ----------

def _ip(request: Request) -> str:
    return request.client.host if request.client else ''


def _private(response):
    # Личные страницы: не кэшировать, не индексировать, не отдавать адрес (с токеном) в Referer
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['X-Robots-Tag'] = 'noindex, nofollow'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


def _local_path(value) -> str:
    # Только путь внутри сайта; адрес личного кабинета с токеном в заявку не попадает
    if not isinstance(value, str) or not value.startswith('/') or value.startswith('//') or '\\' in value:
        return '/'
    if len(value) > 200 or value == '/lead':
        return '/'
    if value == '/my' or value.startswith('/my/'):
        return '/my'
    return value


def _payload(raw) -> dict:
    try:
        data = json.loads(raw or '{}')
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _fmt_dt(value, with_time: bool = True) -> str:
    # В БД время в UTC (CURRENT_TIMESTAMP). Сотруднику показываем с временем, туристу — только дату.
    try:
        d = datetime.strptime(value, '%Y-%m-%d %H:%M:%S')
    except (TypeError, ValueError):
        return value or ''
    return d.strftime('%d.%m.%Y %H:%M' if with_time else '%d.%m.%Y')


def _iso_date(value: str) -> str:
    # '' если даты нет или она записана неверно
    try:
        return date.fromisoformat((value or '').strip()).isoformat()
    except ValueError:
        return ''


def _fmt_date(value) -> str:
    try:
        return date.fromisoformat(value).strftime('%d.%m.%Y')
    except (TypeError, ValueError):
        return ''


def _module_label(module: str) -> str:
    if module in SERVICES:
        return SERVICES[module]['title']
    if module == LEAD_HOTEL:
        return 'Отель'
    if module == LEAD_GENERAL:
        return 'Подбор тура'
    return module


def _messages(con, lead_ids: list, public: bool) -> dict:
    # Переписка по заявкам одним запросом. public=True — для туриста: внутренние заметки не выбираются вовсе.
    if not lead_ids:
        return {}
    kinds = ('client', 'reply') if public else ('client', 'reply', 'note')
    rows = con.execute(
        'SELECT lead_id, kind, author, body, created_at FROM lead_messages '
        f'WHERE lead_id IN ({",".join("?" * len(lead_ids))}) AND kind IN ({",".join("?" * len(kinds))}) '
        'ORDER BY id', (*lead_ids, *kinds)).fetchall()
    out: dict = {}
    for r in rows:
        if public:
            who = 'Вы' if r['kind'] == 'client' else 'Менеджер'   # логин сотрудника туристу не показываем
        elif r['kind'] == 'client':
            who = 'Клиент'
        else:
            who = r['author'] or 'Менеджер'
        out.setdefault(r['lead_id'], []).append({
            'kind': r['kind'], 'who': who, 'body': r['body'], 'when': _fmt_dt(r['created_at']),
        })
    return out


def _lead_view(row, messages: list, public: bool) -> dict:
    # Заявка для шаблона. Для туриста (public=True) отдаём только его собственные данные.
    p = _payload(row['payload'])
    price = p.get('price')
    price = price if isinstance(price, int) and price > 0 else 0
    page = _local_path(p.get('page', ''))
    view = {
        'id': row['id'],
        'title': _module_label(row['module']),
        'status': row['status'],
        'status_label': STATUSES.get(row['status'], row['status']),
        'created': _fmt_dt(row['created_at'], with_time=not public),
        'date_from': _fmt_date(p.get('date_from')),
        'date_to': _fmt_date(p.get('date_to')),
        'dates': p.get('dates', ''),
        'comment': row['comment'],
        'price': f'{price:,}'.replace(',', ' ') if price else '',
        'page': page if page not in ('/', '/my') else '',
        'messages': messages,
    }
    if not public:
        view.update({
            'module': row['module'], 'ref': row['ref'], 'name': row['name'], 'phone': row['phone'],
            'phone_href': re.sub(r'[^\d+]', '', row['phone'])[:20],
        })
    return view


def _cabinet_rows(con, token: str) -> list:
    # Заявки личного кабинета по токену. Неверный формат и неизвестный токен дают одинаково пустой список.
    if not TOKEN_RE.fullmatch(token or ''):
        return []
    rows = con.execute(
        'SELECT l.id, l.module, l.ref, l.name, l.phone, l.comment, l.payload, l.status, l.created_at, t.token '
        'FROM lead_tokens t JOIN leads l ON l.id = t.lead_id WHERE t.token = ? ORDER BY l.id DESC LIMIT 100',
        (token,)).fetchall()
    # Сравнение за постоянное время: по скорости ответа нельзя подбирать токен по частям
    return [r for r in rows if hmac.compare_digest(r['token'].encode(), token.encode())]


# ---------- Публичные страницы ----------

@app.get('/', response_class=HTMLResponse)
async def home(request: Request):
    # Блоки главной собирают сами модули: ядро передаёт шаблону список (ключ, данные) и не знает, что внутри.
    # Сломанный модуль не должен ронять главную — его блок просто не показываем и пишем в лог.
    blocks = []
    for m in mods:
        make = getattr(m, 'home', None)
        if not make:
            continue
        try:
            data = make()
        except Exception:
            logging.getLogger('site').exception('Блок главной модуля %s не собрался', m.key)
            continue
        if data:
            blocks.append({'key': m.key, 'data': data})
    return templates.TemplateResponse(request, 'index.html', {'user': request.state.user,
                                                             'tabs': search_tabs.tabs(mods),
                                                             'home_blocks': blocks})


@app.get('/search', response_class=HTMLResponse)
async def search_page(request: Request):
    # Общий поиск: один экран, вкладки по типам продуктов.
    # Вкладки объявляют модули, ещё не подключённые типы лежат в data/tabs.json — ядро только собирает полосу.
    params = dict(request.query_params)
    all_tabs = search_tabs.tabs(mods)
    tab = search_tabs.pick(all_tabs, params.get('tab', ''))
    ctx = {'tabs': all_tabs, 'tab': tab, 'params': params, 'user': request.state.user}
    if tab and tab.get('status') == 'live' and tab.get('module') and getattr(tab['module'], 'search', None):
        ctx.update(tab['module'].search(tab['key'], params) or {})
    response = templates.TemplateResponse(request, 'search.html', ctx)
    response.headers['X-Robots-Tag'] = 'noindex, follow'   # выдача не индексируется: индексируются карточки
    return response


@app.get('/service/{key}', response_class=HTMLResponse)
async def service_page(request: Request, key: str):
    # Страница услуги: честное описание и форма заявки. Список услуг приходит из модулей.
    svc = SERVICES.get(key)
    if not svc:
        raise HTTPException(status_code=404)
    href = svc.get('href', '')
    if href and href != request.url.path and _local_path(href) == href:
        return RedirectResponse(href, status_code=307)   # у услуги своя страница в модуле
    return templates.TemplateResponse(request, 'service.html', {
        'user': request.state.user, 'svc': svc, 'today': date.today().isoformat(),
        'others': [s for s in SERVICES.values() if s['key'] != key],
    })


@app.post('/lead', response_class=HTMLResponse)
async def lead_submit(request: Request):
    # Заявка с любой формы сайта: подвал (обычная форма), карточка отеля (JSON через fetch), услуга.
    # Согласие — agree/consent (значения 1/on/true/yes/checked). hotel — слаг отеля, source=service-<key> — услуга.
    ctype = (request.headers.get('content-type') or '').lower()
    if 'application/json' in ctype:
        try:
            body = await request.json()
        except Exception:
            body = {}
        raw = body if isinstance(body, dict) else {}
    else:
        raw = dict(await request.form())

    def get(*keys):
        for k in keys:
            v = raw.get(k)
            if v is not None and str(v).strip() != '':
                return str(v).strip()
        return ''

    name = get('name')[:80]
    phone = get('phone')[:60]
    comment = get('comment')[:1000]
    hotel = get('hotel')
    source = get('source')
    page = _local_path(get('page') or '/')
    price = get('price')
    dates = get('dates')              # сводная строка с карточки («вылет 3 декабря · 7 ночей …»)
    date_from = get('date_from')
    date_to = get('date_to')
    token = get('token').lower()
    agree = str(raw.get('agree') or '').strip().lower() in CONSENT_TRUE
    consent = str(raw.get('consent') or '').strip().lower() in CONSENT_TRUE
    consent_ok = agree or consent
    utm = raw.get('utm')
    if isinstance(utm, dict):
        utm = {str(k)[:40]: str(v)[:120] for k, v in utm.items() if v}
    else:
        utm = {}

    with db.connect() as con:
        own = _cabinet_rows(con, token)
    if own:
        # Из кабинета имя и телефон заново не спрашиваем — берём из последней заявки этого же человека
        name = name or own[0]['name']
        phone = phone or own[0]['phone']
    else:
        token = ''

    svc_key = source[len('service-'):] if source.startswith('service-') else ''
    if svc_key in SERVICES:
        module, ref = svc_key, ''
    elif hotel and SLUG_RE.fullmatch(hotel):
        module, ref, svc_key = LEAD_HOTEL, hotel, ''
    else:
        module, ref, svc_key = LEAD_GENERAL, '', ''

    d_from, d_to = _iso_date(date_from), _iso_date(date_to)
    error = ''
    if len(name) < 2:
        error = 'Укажите имя — как к вам обращаться.'
    elif sum(ch.isdigit() for ch in phone) < 7:
        error = 'Проверьте телефон: в нём слишком мало цифр.'
    elif (date_from and not d_from) or (date_to and not d_to):
        error = 'Проверьте даты: выберите их в календаре.'
    elif d_from and d_to and d_to < d_from:
        error = 'Дата окончания раньше даты начала.'
    elif not consent_ok:
        error = 'Нужно согласие на обработку персональных данных — без него мы не можем принять заявку.'
    if error:
        return _private(templates.TemplateResponse(request, 'lead_done.html', {
            'ok': False, 'error': error, 'user': request.state.user,
            'form': {'name': name, 'phone': phone, 'comment': comment},
            'hotel': ref if module == LEAD_HOTEL else '', 'price': price if price.isdigit() else '',
            'back': page, 'own_form': bool(svc_key) or page == '/my',
            'back_href': f'/my/{token}' if token else page,
        }, status_code=400))

    payload = {'page': page, 'agree': True}
    if svc_key:
        payload['source'] = f'service-{svc_key}'
    if module == LEAD_HOTEL and price.isdigit() and 0 < int(price) < 100_000_000:
        payload['price'] = int(price)   # цена с публичной карточки, закупки здесь нет и быть не может
    if dates:
        payload['dates'] = dates[:200]
    if d_from:
        payload['date_from'] = d_from
    if d_to:
        payload['date_to'] = d_to
    if utm:
        payload['utm'] = utm

    token = token or secrets.token_hex(16)   # 32 hex, 128 бит случайности
    with db.connect() as con:
        cur = con.execute('INSERT INTO leads (module, ref, name, phone, comment, payload) VALUES (?,?,?,?,?,?)',
                          (module, ref, name, phone, comment, json.dumps(payload, ensure_ascii=False)))
        lead_id = cur.lastrowid
        con.execute('INSERT INTO lead_tokens (lead_id, token) VALUES (?,?)', (lead_id, token))

    # Адрес собираем из config.SITE_URL, а не из заголовка Host: его может подменить отправитель запроса
    return _private(templates.TemplateResponse(request, 'lead_done.html', {
        'ok': True, 'error': '', 'user': request.state.user, 'lead_id': lead_id,
        'title': _module_label(module), 'my_path': f'/my/{token}',
        'my_url': f'{config.SITE_URL.rstrip("/")}/my/{token}', 'back': page,
    }))


# ---------- Кабинет туриста (B2C) ----------

@app.get('/my/{token}', response_class=HTMLResponse)
async def my_cabinet(request: Request, token: str, err: str = '', sent: str = ''):
    # Ссылка = ключ. Неверный или чужой токен — обычная 404, без подсказок.
    with db.connect() as con:
        rows = _cabinet_rows(con, token)
        if not rows:
            raise HTTPException(status_code=404)
        msgs = _messages(con, [r['id'] for r in rows], public=True)
    return _private(templates.TemplateResponse(request, 'my.html', {
        'user': request.state.user, 'token': token,
        'my_url': f'{config.SITE_URL.rstrip("/")}/my/{token}',
        'leads': [_lead_view(r, msgs.get(r['id'], []), public=True) for r in rows],
        'services': list(SERVICES.values()), 'today': date.today().isoformat(),
        'error': MY_ERRORS.get(err, ''), 'sent': sent == '1',
    }))


@app.post('/my/{token}/message')
async def my_message(request: Request, token: str, lead_id: int = Form(...), body: str = Form('')):
    # «Написать менеджеру»: сообщение добавляется к своей заявке. Чужую заявку по номеру не достать:
    # номер проверяется по списку заявок этого токена.
    body = body.strip()[:1000]
    with db.connect() as con:
        rows = _cabinet_rows(con, token)
        if not rows or lead_id not in [r['id'] for r in rows]:
            raise HTTPException(status_code=404)
        if not body:
            return _private(RedirectResponse(f'/my/{token}?err=empty#lead-{lead_id}', status_code=303))
        recent = con.execute(
            "SELECT COUNT(*) FROM lead_messages WHERE lead_id=? AND kind='client' "
            "AND created_at > datetime('now', '-1 hour')", (lead_id,)).fetchone()[0]
        if recent >= MSG_PER_HOUR:
            return _private(RedirectResponse(f'/my/{token}?err=limit#lead-{lead_id}', status_code=303))
        con.execute("INSERT INTO lead_messages (lead_id, kind, author, body) VALUES (?, 'client', '', ?)",
                    (lead_id, body))
    return _private(RedirectResponse(f'/my/{token}?sent=1#lead-{lead_id}', status_code=303))


# ---------- Кабинет сотрудника (B2B) ----------

def _staff_gate(request: Request):
    # Только manager/admin. Гость уходит на вход, вошедший с другой ролью получает 403.
    if request.state.is_staff:
        return None
    if request.state.user:
        raise HTTPException(status_code=403)
    return RedirectResponse('/login', status_code=303)


def _staff_url(tab: str, anchor: str = '', **params) -> str:
    query = urlencode({'tab': tab, **{k: v for k, v in params.items() if v}})
    return f'/staff?{query}' + (f'#{anchor}' if anchor else '')


def _lead_filter(status: str, module: str):
    # Общий фильтр для таблицы и для экспорта: значения идут в запрос только параметрами
    where, args = [], []
    if status in STATUSES:
        where.append('status = ?')
        args.append(status)
    else:
        status = ''
    if module and KEY_RE.fullmatch(module):
        where.append('module = ?')
        args.append(module)
    else:
        module = ''
    return (' WHERE ' + ' AND '.join(where)) if where else '', args, status, module


def _num(value: str, low: float, high: float):
    # Число из формы: запятая или точка. None, если не число или вне границ.
    try:
        v = float((value or '').replace(',', '.').replace(' ', ''))
    except ValueError:
        return None
    return v if math.isfinite(v) and low <= v <= high else None


@app.get('/staff', response_class=HTMLResponse)
async def staff_page(request: Request, tab: str = 'leads', status: str = '', module: str = '',
                     ok: str = '', err: str = ''):
    gate = _staff_gate(request)
    if gate:
        return gate
    tab = tab if tab in STAFF_TABS else 'leads'
    ctx = {
        'user': request.state.user, 'tab': tab, 'csrf': auth.csrf_token(request),
        'statuses': STATUSES, 'limit': LIST_LIMIT,
        'ok': ok == '1', 'error': STAFF_ERRORS.get(err, ''),
    }
    with db.connect() as con:
        if tab == 'leads':
            where, args, status, module = _lead_filter(status, module)
            total = con.execute(f'SELECT COUNT(*) FROM leads{where}', args).fetchone()[0]
            rows = con.execute(f'SELECT * FROM leads{where} ORDER BY id DESC LIMIT ?', (*args, LIST_LIMIT)).fetchall()
            msgs = _messages(con, [r['id'] for r in rows], public=False)
            known = [r['module'] for r in con.execute('SELECT DISTINCT module FROM leads ORDER BY module')]
            ctx.update({
                'leads': [_lead_view(r, msgs.get(r['id'], []), public=False) for r in rows],
                'total': total, 'f_status': status, 'f_module': module,
                'modules': [{'key': k, 'label': _module_label(k)} for k in known],
                'export_url': '/staff/export.csv?' + urlencode({'status': status, 'module': module}),
            })
        elif tab == 'terms':
            rows = con.execute('SELECT * FROM b2b_terms ORDER BY module, ref LIMIT ?', (LIST_LIMIT,)).fetchall()
            ctx['terms'] = [{
                'n': i, 'module': r['module'], 'ref': r['ref'], 'buy_eur': r['buy_eur'],
                'agent_commission_pct': r['agent_commission_pct'], 'markup_pct': r['markup_pct'],
                'note': r['note'], 'updated': _fmt_dt(r['updated_at']),
                # Маржа и цена продажи считаются только на сервере и только для этой страницы
                'calc': service.b2b_math(r['buy_eur'], r['agent_commission_pct'], r['markup_pct']),
            } for i, r in enumerate(rows, 1)]
        elif tab == 'clicks':
            rows = con.execute('SELECT * FROM clicks ORDER BY id DESC LIMIT ?', (LIST_LIMIT,)).fetchall()
            ctx['clicks'] = [{'when': _fmt_dt(r['created_at']), 'path': r['path'], 'query': r['query'],
                              'target': r['target'], 'referer': r['referer']} for r in rows]
            ctx['clicks_30d'] = con.execute(
                "SELECT COUNT(*) FROM clicks WHERE created_at > datetime('now', '-30 days')").fetchone()[0]
        else:
            rows = con.execute('SELECT * FROM audit ORDER BY id DESC LIMIT ?', (LIST_LIMIT,)).fetchall()
            ctx['audit'] = [{'when': _fmt_dt(r['created_at']), 'username': r['username'], 'action': r['action'],
                             'target': r['target'], 'detail': r['detail'], 'ip': r['ip']} for r in rows]
    return _private(templates.TemplateResponse(request, 'staff.html', ctx))


@app.post('/staff/lead/{lead_id}/status')
async def staff_lead_status(request: Request, lead_id: int, status: str = Form(''), comment: str = Form(''),
                            visible: str = Form(''), csrf: str = Form(''),
                            f_status: str = Form(''), f_module: str = Form('')):
    # Смена статуса и/или комментарий менеджера. visible=1 — комментарий увидит турист в своём кабинете,
    # иначе это внутренняя заметка. Всё пишется в журнал действий.
    gate = _staff_gate(request)
    if gate:
        return gate
    _, _, f_status, f_module = _lead_filter(f_status, f_module)
    back = dict(status=f_status, module=f_module)
    if not auth.csrf_ok(request, csrf):
        return RedirectResponse(_staff_url('leads', err='csrf', **back), status_code=303)
    if status not in STATUSES:
        return RedirectResponse(_staff_url('leads', err='status', **back), status_code=303)
    comment = comment.strip()[:1000]
    user, ip = request.state.user, _ip(request)
    with db.connect() as con:
        row = con.execute('SELECT status FROM leads WHERE id=?', (lead_id,)).fetchone()
        if not row:
            return RedirectResponse(_staff_url('leads', err='lead', **back), status_code=303)
        if row['status'] != status:
            con.execute('UPDATE leads SET status=? WHERE id=?', (status, lead_id))
            db.audit(con, user, 'lead.status', f'lead:{lead_id}',
                     f'{STATUSES.get(row["status"], row["status"])} → {STATUSES[status]}', ip)
        if comment:
            kind = 'reply' if visible == '1' else 'note'
            con.execute('INSERT INTO lead_messages (lead_id, kind, author, body) VALUES (?,?,?,?)',
                        (lead_id, kind, user['username'], comment))
            db.audit(con, user, 'lead.reply' if kind == 'reply' else 'lead.note', f'lead:{lead_id}',
                     f'{len(comment)} симв.', ip)
    return RedirectResponse(_staff_url('leads', anchor=f'lead-{lead_id}', ok='1', **back), status_code=303)


@app.post('/staff/terms')
async def staff_terms(request: Request, module: str = Form(''), ref: str = Form(''), buy_eur: str = Form(''),
                      agent_commission_pct: str = Form(''), markup_pct: str = Form(''), note: str = Form(''),
                      csrf: str = Form('')):
    # «Правда-матка»: закупка, комиссия агента, наценка. Создание и правка одной формой (ключ: модуль + объект).
    gate = _staff_gate(request)
    if gate:
        return gate
    if not auth.csrf_ok(request, csrf):
        return RedirectResponse(_staff_url('terms', err='csrf'), status_code=303)
    module, ref, note = module.strip().lower(), ref.strip(), note.strip()[:300]
    buy = _num(buy_eur, 0.01, 10_000_000)
    commission = _num(agent_commission_pct, 0, 100)
    markup = _num(markup_pct, 0, 1000)
    if not KEY_RE.fullmatch(module) or not SLUG_RE.fullmatch(ref) or None in (buy, commission, markup):
        return RedirectResponse(_staff_url('terms', err='terms'), status_code=303)
    with db.connect() as con:
        old = con.execute('SELECT buy_eur, agent_commission_pct, markup_pct FROM b2b_terms WHERE module=? AND ref=?',
                          (module, ref)).fetchone()
        con.execute(
            'INSERT INTO b2b_terms (module, ref, buy_eur, agent_commission_pct, markup_pct, note) VALUES (?,?,?,?,?,?) '
            'ON CONFLICT(module, ref) DO UPDATE SET buy_eur=excluded.buy_eur, '
            'agent_commission_pct=excluded.agent_commission_pct, markup_pct=excluded.markup_pct, '
            'note=excluded.note, updated_at=CURRENT_TIMESTAMP',
            (module, ref, buy, commission, markup, note))
        new_text = f'закупка {buy:g} EUR, комиссия {commission:g}%, наценка {markup:g}%'
        if old:
            old_text = (f'закупка {old["buy_eur"]:g} EUR, комиссия {old["agent_commission_pct"]:g}%, '
                        f'наценка {old["markup_pct"]:g}%')
            db.audit(con, request.state.user, 'terms.update', f'{module}:{ref}', f'{old_text} → {new_text}',
                     _ip(request))
        else:
            db.audit(con, request.state.user, 'terms.create', f'{module}:{ref}', new_text, _ip(request))
    return RedirectResponse(_staff_url('terms', ok='1'), status_code=303)


def _csv_cell(value) -> str:
    # Защита от формул в Excel: ячейку, начинающуюся с = + - @, Excel выполнит как формулу.
    # Обычный телефон вида «+7 900 000-00-00» оставляем как есть.
    s = '' if value is None else str(value)
    if s[:1] in ('=', '+', '-', '@', '\t', '\r') and not PHONE_RE.fullmatch(s):
        s = "'" + s
    return s


@app.get('/staff/export.csv')
async def staff_export(request: Request, status: str = '', module: str = ''):
    # Экспорт заявок для Excel: разделитель «;», в начале файла BOM, иначе кириллица откроется кракозябрами.
    # Закупки и маржи в выгрузке нет: файл уходит из системы, и следить за ним дальше нельзя.
    gate = _staff_gate(request)
    if gate:
        return gate
    where, args, status, module = _lead_filter(status, module)
    with db.connect() as con:
        count = con.execute(f'SELECT COUNT(*) FROM leads{where}', args).fetchone()[0]
        db.audit(con, request.state.user, 'leads.export', 'leads',
                 f'строк: {count}; статус: {STATUSES.get(status, "все")}; модуль: {module or "все"}', _ip(request))

    async def rows():
        # Асинхронный генератор: все шаги идут в одном потоке, а соединение SQLite нельзя носить между потоками
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=';', lineterminator='\r\n')

        def line(cells) -> str:
            writer.writerow([_csv_cell(c) for c in cells])
            text = buf.getvalue()
            buf.seek(0)
            buf.truncate(0)
            return text

        yield '\ufeff' + line(['№', 'Создана (UTC)', 'Раздел', 'Объект', 'Статус', 'Имя', 'Телефон',
                               'Дата с', 'Дата по', 'Комментарий', 'Страница'])
        with db.connect() as con:
            cur = con.execute(f'SELECT * FROM leads{where} ORDER BY id DESC', args)
            while True:
                chunk = cur.fetchmany(500)
                if not chunk:
                    break
                out = []
                for r in chunk:
                    p = _payload(r['payload'])
                    out.append(line([r['id'], _fmt_dt(r['created_at']), _module_label(r['module']), r['ref'],
                                     STATUSES.get(r['status'], r['status']), r['name'], r['phone'],
                                     _fmt_date(p.get('date_from')), _fmt_date(p.get('date_to')),
                                     r['comment'], _local_path(p.get('page', ''))]))
                yield ''.join(out)

    return StreamingResponse(rows(), media_type='text/csv; charset=utf-8', headers={
        'Content-Disposition': f'attachment; filename="leads-{date.today():%Y%m%d}.csv"',
        'Cache-Control': 'private, no-store',
    })


# ---------- Вход и выход ----------

@app.get('/login', response_class=HTMLResponse)
async def login_form(request: Request):
    if request.state.is_staff:
        return RedirectResponse('/staff', status_code=303)
    return templates.TemplateResponse(request, 'login.html', {'error': ''})


@app.post('/login')
async def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    username = username.strip()[:80]
    if auth.login_blocked(username):
        return templates.TemplateResponse(request, 'login.html', {
            'error': 'Слишком много неудачных попыток. Повторите через 15 минут.', 'username': username,
        }, status_code=429)
    user = auth.authenticate(username, password)
    if not user:
        auth.login_failed(username)
        with db.connect() as con:   # пароль в журнал не пишется — только логин, с которым пытались войти
            db.audit(con, None, 'login.fail', f'user:{username}', '', _ip(request))
        return templates.TemplateResponse(request, 'login.html', {
            'error': 'Неверный логин или пароль', 'username': username}, status_code=401)
    auth.login_succeeded(username)
    with db.connect() as con:
        db.audit(con, user, 'login.ok', f'user:{user["username"]}', '', _ip(request))
    response = RedirectResponse('/staff' if auth.is_staff(user) else '/', status_code=303)
    auth.set_session_cookie(response, user['id'])
    return response


@app.get('/logout')
async def logout(request: Request):
    if request.state.user:
        with db.connect() as con:
            db.audit(con, request.state.user, 'logout', f'user:{request.state.user["username"]}', '', _ip(request))
    response = RedirectResponse('/', status_code=303)
    auth.clear_session_cookie(response)
    return response


# ---------- Служебное ----------

@app.get('/privacy', response_class=HTMLResponse)
async def privacy(request: Request):
    # Страница про персональные данные: на неё ведёт ссылка из согласия в форме заявки.
    return templates.TemplateResponse(request, 'privacy.html', {'user': request.state.user})


@app.get('/robots.txt', response_class=PlainTextResponse)
async def robots():
    # Умные ссылки /go и кабинеты не индексируем: индексируются только страницы из sitemap
    return ('User-agent: *\nDisallow: /go\nDisallow: /login\nDisallow: /my\nDisallow: /staff\nDisallow: /lead\n'
            f'Sitemap: {config.SITE_URL}/sitemap.xml\n')


@app.get('/sitemap.xml')
async def sitemap():
    # Каждый модуль отдаёт свой список страниц, ядро только склеивает
    urls = [(config.SITE_URL + '/', '')]
    for m in mods:
        if m.sitemap:
            urls.extend(m.sitemap())
    # Страницы услуг без собственного адреса в модуле живут на /service/<key>
    urls.extend((f'{config.SITE_URL}/service/{s["key"]}', '') for s in SERVICES.values() if not s.get('href'))
    body = ''.join(
        f'<url><loc>{escape(u)}</loc>' + (f'<lastmod>{d}</lastmod>' if d else '') + '</url>'
        for u, d in urls
    )
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + body + '</urlset>')
    return Response(xml, media_type='application/xml')
