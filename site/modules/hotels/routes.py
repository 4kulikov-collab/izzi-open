# Роуты модуля «Отели»: каталог /hotels, карточка /hotel/{slug}, умная ссылка /go.
# Одна ссылка подстраивается под запрос: /go?q=...&country=...&stars=4 даёт отель, список или подборку без заранее созданных страниц.
import re
from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from core import db
from . import service

router = APIRouter()


def _int(value, default=0) -> int:
    # Безопасное число из query-строки: мусор превращается в значение по умолчанию
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def parse_pax(raw: str) -> dict:
    # '2a+1k' (в URL плюс приходит пробелом) -> 2 взрослых, 1 ребёнок, 0 младенцев
    res = {'adults': 0, 'kids': 0, 'infants': 0}
    for cnt, unit in re.findall(r'(\d+)\s*([a-zа-я]+)', (raw or '').lower()):
        if unit.startswith(('a', 'в')):
            res['adults'] += int(cnt)
        elif unit.startswith(('k', 'р', 'д')):
            res['kids'] += int(cnt)
        elif unit.startswith(('i', 'м')):
            res['infants'] += int(cnt)
    if not sum(res.values()):
        res['adults'] = 2
    return res


def _b2b_for(request: Request, hotel: dict) -> dict | None:
    # Правда-матка читается из БД только для сотрудников. Турист не получает эти данные даже в HTML.
    if not request.state.is_staff:
        return None
    with db.connect() as con:
        row = con.execute('SELECT * FROM b2b_terms WHERE module=? AND ref=?', ('hotels', str(hotel['id']))).fetchone()
    if not row:
        return {'missing': True}
    return service.b2b_math(row['buy_eur'], row['agent_commission_pct'], row['markup_pct'])


def _detail(request: Request, hotel: dict, pax_raw: str = '', nights: int = 0, city: str = '', date_from: str = '', noindex: bool = False):
    pax = parse_pax(pax_raw)
    people = pax['adults'] + pax['kids'] + pax['infants']
    response = request.state.jinja.TemplateResponse(request, 'hotels/detail.html', {
        'hotel': hotel,
        'kroshki': service.kroshki_by_topic(hotel),
        'notes': service.guest_notes(hotel),
        'photos': service.gallery(hotel),
        'rev': service.reviews(hotel),
        'alternatives': service.alternatives(hotel),
        'price': service.price_breakdown(hotel, people),
        'pax': pax,
        'nights': nights or hotel.get('nights') or 7,
        'city': city or hotel.get('city') or '',
        'date_from': date_from or (hotel.get('date_from') or '')[:10],
        'b2b': _b2b_for(request, hotel),
        'noindex': noindex,
        'user': request.state.user,
    })
    if noindex:
        response.headers['X-Robots-Tag'] = 'noindex, follow'
    return response


def _listing(request: Request, params: dict, noindex: bool):
    result = service.search(
        country=params.get('country', ''), region=params.get('region', ''),
        stars_min=_int(params.get('stars')), price_max=_int(params.get('price_max')),
        q=params.get('q', ''), city=params.get('city', ''),
        sort=params.get('sort', 'price'), page=_int(params.get('page'), 1),
    )
    # Параметры без page, чтобы ссылки пагинации собирались в шаблоне
    keep = {k: v for k, v in params.items() if v and k != 'page'}
    response = request.state.jinja.TemplateResponse(request, 'hotels/catalog.html', {
        'result': result, 'facets': service.facets(), 'params': params, 'keep': keep,
        'noindex': noindex, 'user': request.state.user, 'base_path': request.url.path,
    })
    if noindex:
        response.headers['X-Robots-Tag'] = 'noindex, follow'
    return response


@router.get('/hotels', response_class=HTMLResponse)
async def catalog(request: Request):
    # Страница каталога индексируется только без фильтров, остальные комбинации закрыты от поиска
    params = dict(request.query_params)
    return _listing(request, params, noindex=bool(set(params) - {'page'}))


@router.get('/hotel/{slug}', response_class=HTMLResponse)
async def hotel_page(slug: str, request: Request):
    hotel = service.get(slug)
    if not hotel:
        return request.state.jinja.TemplateResponse(request, '404.html', {'user': request.state.user}, status_code=404)
    qp = request.query_params
    return _detail(request, hotel, qp.get('pax', ''), _int(qp.get('nights')), qp.get('city', ''), qp.get('date_from', ''),
                   noindex=bool(qp))


@router.get('/go', response_class=HTMLResponse)
async def smart_link(request: Request):
    # Единая ссылка: если запрос указывает ровно на один отель, показываем карточку с нужным составом и датой,
    # иначе подборку по тем же параметрам. Ничего заранее не генерируется.
    params = dict(request.query_params)
    hotel = service.get(params.get('q', '').strip()) if params.get('q') else None
    if not hotel and params.get('q'):
        found = service.search(q=params['q'], country=params.get('country', ''))
        if found['total'] == 1:
            hotel = found['items'][0]
    if hotel:
        return _detail(request, hotel, params.get('pax', ''), _int(params.get('nights')), params.get('city', ''),
                       params.get('date_from', ''), noindex=True)
    return _listing(request, params, noindex=True)
