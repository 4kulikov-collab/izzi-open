# Точка входа FastAPI. Запуск: uvicorn app:app --host 0.0.0.0 --port 8000
# Названия модулей здесь не упоминаются: всё, что лежит в modules/, подключается автоматически.
import json
import logging
import re
from contextlib import asynccontextmanager
from xml.sax.saxutils import escape

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

import config
from core import auth, db, registry, templating
from core import search as search_tabs

mods = registry.discover()          # найденные модули, отсортированные по order
templates = templating.build(mods)  # Jinja с шаблонами ядра и модулей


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
    return response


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


@app.post('/lead', response_class=HTMLResponse)
async def lead_submit(request: Request, name: str = Form(''), phone: str = Form(''),
                      comment: str = Form(''), page: str = Form('/'), agree: str = Form('')):
    # Заявка с любой страницы сайта: форма стоит в подвале каждой страницы, поэтому путь приходит полем page.
    name = (name or '').strip()[:80]
    phone = (phone or '').strip()[:60]
    comment = (comment or '').strip()[:1000]
    # Возврат только внутрь своего сайта: чужой адрес в поле page не должен стать открытым редиректом
    back = page if page.startswith('/') and not page.startswith('//') else '/'
    if len(name) < 2 or len(re.sub(r'\D', '', phone)) < 10:
        return templates.TemplateResponse(request, 'lead_done.html', {
            'tag': 'Не отправлено', 'title': 'Проверьте имя и телефон',
            'text': 'Для заявки нужны имя и телефон не короче десяти цифр — иначе нам некуда ответить.',
            'note': '', 'back': back}, status_code=400)
    payload = {'page': back, 'agree': bool(agree),
               'ua': (request.headers.get('user-agent') or '')[:200],
               'ip': (request.headers.get('x-forwarded-for') or request.client.host or '')[:60]}
    with db.connect() as con:
        con.execute('INSERT INTO leads (module, ref, name, phone, comment, payload) VALUES (?,?,?,?,?,?)',
                    ('site', back, name, phone, comment, json.dumps(payload, ensure_ascii=False)))
    return templates.TemplateResponse(request, 'lead_done.html', {
        'tag': 'Заявка принята', 'title': 'Спасибо, заявка у нас',
        'text': 'Мы ответим по указанному телефону в рабочее время. Если нужно срочно — позвоните сами, телефон в подвале сайта.',
        'note': 'Заявку видит менеджер: имя, телефон и ваш комментарий. Больше ничего о вас мы не собираем.',
        'back': back})


@app.get('/login', response_class=HTMLResponse)
async def login_form(request: Request):
    return templates.TemplateResponse(request, 'login.html', {'error': ''})


@app.post('/login')
async def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    user = auth.authenticate(username.strip(), password)
    if not user:
        return templates.TemplateResponse(request, 'login.html', {'error': 'Неверный логин или пароль'}, status_code=401)
    response = RedirectResponse('/', status_code=303)
    response.set_cookie(auth.COOKIE_NAME, auth.make_token(user['id']), max_age=config.SESSION_TTL,
                        httponly=True, samesite='lax', secure=config.SITE_URL.startswith('https'))
    return response


@app.get('/logout')
async def logout():
    response = RedirectResponse('/', status_code=303)
    response.delete_cookie(auth.COOKIE_NAME)
    return response


@app.get('/robots.txt', response_class=PlainTextResponse)
async def robots():
    # Умные ссылки /go и кабинет не индексируем: индексируются только страницы из sitemap
    return f'User-agent: *\nDisallow: /go\nDisallow: /login\nSitemap: {config.SITE_URL}/sitemap.xml\n'


@app.get('/sitemap.xml')
async def sitemap():
    # Каждый модуль отдаёт свой список страниц, ядро только склеивает
    urls = [(config.SITE_URL + '/', '')]
    for m in mods:
        if m.sitemap:
            urls.extend(m.sitemap())
    body = ''.join(
        f'<url><loc>{escape(u)}</loc>' + (f'<lastmod>{d}</lastmod>' if d else '') + '</url>'
        for u, d in urls
    )
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + body + '</urlset>')
    return Response(xml, media_type='application/xml')
