# Маршруты модуля «Отели»: главная, каталог, карточка, рекламная ссылка, JSON цены.
# Данные и расчёты — в service.py, здесь только разбор параметров и сборка контекста.
#
# ШВЫ, которые надо сверить с прежним routes.py (в задании его текста не было):
#   · объект шаблонов — core.templating.templates, вызов TemplateResponse(request, имя, контекст);
#   · имена шаблонов главной и каталога — TPL_HOME / TPL_LIST и их контекст;
#   · как узнаём сотрудника и откуда берём закупку — функция _b2b;
#   · куда пишется клик по /go — функция _log_click (сейчас: data/go_clicks.jsonl).
import json
import logging
from datetime import datetime
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

import config
from core.templating import templates

from . import service

log = logging.getLogger(__name__)
router = APIRouter()

TPL_HOME = 'index.html'
TPL_LIST = 'list.html'
TPL_DETAIL = 'detail.html'

NOINDEX = {'X-Robots-Tag': 'noindex, follow'}


def _int(value, default=0) -> int:
    # Параметры приходят из рекламных ссылок: мусор не должен давать 422
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _sel(city: str, pax: str, nights: str, day: str) -> dict:
    return {
        'city': city.strip() or None,
        # «+» в адресе без кодирования превращается в пробел: 2AD+CHD -> «2AD CHD»
        'pax': pax.strip().upper().replace(' ', '+') or None,
        'nights': _int(nights) or None,
        'date': day.strip()[:10] or None,
    }


def _utm(request: Request) -> dict:
    return {k: v for k, v in request.query_params.items() if k.startswith('utm_') and v}


def _b2b(request: Request, hotel: dict) -> dict | None:
    # Закупка и маржа считаются только для сотрудника и только на сервере
    user = getattr(request.state, 'user', None)
    if not (user and getattr(user, 'is_staff', False)):
        return None
    buy = hotel.get('buy_eur')
    if not buy:
        return {'missing': True}
    out = service.b2b_math(float(buy), getattr(config, 'COMMISSION_PCT', 0), getattr(config, 'MARKUP_PCT', 0))
    out['operator'] = hotel.get('operator') or ''
    return out


def _log_click(request: Request, target: str, utm: dict) -> None:
    qp = request.query_params
    source = utm.get('utm_source') or ('yandex_direct' if qp.get('yclid') else '') or 'unknown'
    row = {'ts': datetime.now().isoformat(timespec='seconds'), 'source': source, 'target': target,
           'q': qp.get('q', ''), 'city': qp.get('city', ''), 'utm': utm,
           'referer': request.headers.get('referer', '')}
    try:
        with open(config.BASE_DIR / 'data' / 'go_clicks.jsonl', 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    except OSError as e:
        # учёт кликов не должен ломать переход по рекламе
        log.warning('клик /go не записан: %s', e)


@router.get('/', response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse(request, TPL_HOME, {
        'highlights': service.highlights(),
        'facets': service.facets(),
        'meta': service.meta(),
    })


@router.get('/hotels', response_class=HTMLResponse)
def hotels(request: Request, country: str = '', region: str = '', stars_min: str = '', price_max: str = '',
           q: str = '', city: str = '', sort: str = 'popular', page: str = '1', tag: str = ''):
    tag = tag.strip().lower()
    result = service.search(country=country, region=region, stars_min=_int(stars_min),
                            price_max=_int(price_max), q=q, city=city, sort=sort,
                            page=_int(page, 1), tag=tag)
    tag_active = None
    if tag:
        # Тег без фильтра тоже показываем плашкой: человек видит, с чем пришёл, и может снять
        keep = [(k, v) for k, v in request.query_params.multi_items() if k not in ('tag', 'page')]
        tag_active = {'key': tag, 'label': service.tag_label(tag) or tag,
                      'known': service.tag_label(tag) is not None,
                      'clear_url': '/hotels' + ('?' + urlencode(keep) if keep else '')}
    utm = _utm(request)
    noindex = bool(tag or q or utm)
    return templates.TemplateResponse(request, TPL_LIST, {
        'result': result, **result,
        'facets': service.facets(),
        'meta': service.meta(),
        'filters': {'country': country, 'region': region, 'stars_min': _int(stars_min),
                    'price_max': _int(price_max), 'q': q, 'city': city, 'sort': sort, 'tag': tag},
        'tag_active': tag_active,
        'utm': utm,
        'noindex': noindex,
    }, headers=NOINDEX if noindex else None)


@router.get('/hotel/{slug}', response_class=HTMLResponse)
def hotel_page(request: Request, slug: str, city: str = '', pax: str = '', nights: str = '', date: str = ''):
    hotel = service.get(slug)
    if not hotel:
        raise HTTPException(status_code=404, detail='Отель не найден')
    sel = _sel(city, pax, nights, date)
    price = service.price_block(slug, **sel)
    calendar = service.offer_calendar(slug, sel['city'], sel['pax'], sel['nights']) if price else None
    # Страница с параметрами — тот же отель: в индекс идёт только чистый адрес
    noindex = bool(request.query_params)
    return templates.TemplateResponse(request, TPL_DETAIL, {
        'hotel': hotel,
        'photos': service.gallery(hotel),
        'tags': service.tags(hotel),
        'price_data': price,
        'calendar': calendar,
        'rev': service.reviews(hotel),
        'notes': service.guest_notes(hotel),
        'alternatives': service.alternatives(hotel),
        'utm': _utm(request),
        'b2b': _b2b(request, hotel),
        'noindex': noindex,
    }, headers=NOINDEX if noindex else None)


@router.get('/api/price/{slug}')
def api_price(slug: str, city: str = '', pax: str = '', nights: str = '', date: str = ''):
    if not service.get(slug):
        return JSONResponse({'error': 'not_found'}, status_code=404, headers=NOINDEX)
    sel = _sel(city, pax, nights, date)
    price = service.price_block(slug, **sel)
    calendar = service.offer_calendar(slug, sel['city'], sel['pax'], sel['nights']) if price else None
    return JSONResponse({'price': price, 'calendar': calendar},
                        headers={**NOINDEX, 'Cache-Control': 'private, max-age=60'})


@router.get('/go')
def go(request: Request, q: str = '', city: str = '', pax: str = '', nights: str = '', date_from: str = ''):
    # Единая рекламная ссылка: один отель — сразу его карточка с параметрами, иначе подборка.
    utm = _utm(request)
    q = q.strip()
    hotel = service.get(q) if q else None
    if not hotel and q:
        # Город вылета здесь не фильтр: отель из выгрузки «Москва» может лететь и из Самары
        found = service.search(q=q)
        if found['total'] == 1:
            hotel = found['items'][0]
    if hotel:
        sel = _sel(city, pax, nights, date_from)
        params = {k: v for k, v in sel.items() if v}
        target = f"/hotel/{hotel['slug']}"
    else:
        params = {k: v for k, v in (('q', q), ('city', city.strip())) if v}
        target = '/hotels'
    params.update(utm)
    _log_click(request, target, utm)
    url = target + ('?' + urlencode(params) if params else '')
    return RedirectResponse(url, status_code=302, headers=NOINDEX)
