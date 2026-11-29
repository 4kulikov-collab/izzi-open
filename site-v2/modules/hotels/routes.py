# Маршруты модуля «Отели»: каталог /hotels, карточка /hotel/{slug}, цена /api/price, умная ссылка /go.
# Клики по /go пишет middleware в app.py, здесь своей таблицы кликов нет.
import re
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from core import db
from . import service

router = APIRouter()

BASE_PATH = '/hotels'
FILTER_KEYS = ('q', 'country', 'region', 'stars', 'price_max', 'sea_max', 'tag')
# Параметры поездки: каталог по ним не фильтрует, а несёт их до карточки
CARRY_KEYS = ('city', 'pax', 'nights', 'date_from')
UTM_KEYS = ('utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term')
SEA_STEPS = (100, 300, 500, 1000)


def _int(v, default: int = 0) -> int:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return default


def _clip(v, limit: int = 80) -> str:
    return str(v or '').strip()[:limit]


def _pax(v) -> str:
    # «2AD+CHD» в адресе приходит как «2AD CHD»: плюс — это пробел
    s = _clip(v, 20).replace(' ', '+')
    return s if re.fullmatch(r'[0-9A-Za-z+]+', s) else ''


def _date(v) -> str:
    s = _clip(v, 10)
    return s if re.fullmatch(r'\d{4}-\d{2}-\d{2}', s) else ''


def _carry(raw) -> dict:
    nights = _int(raw.get('nights'))
    out = {
        'city': _clip(raw.get('city'), 60),
        'pax': _pax(raw.get('pax')),
        'nights': str(nights) if 1 <= nights <= 60 else '',
        'date_from': _date(raw.get('date_from') or raw.get('date')),
    }
    return {k: v for k, v in out.items() if v}


def _params(raw) -> dict:
    stars = _int(raw.get('stars'))
    country = _clip(raw.get('country'))
    tag = _clip(raw.get('tag'), 40)
    sort = _clip(raw.get('sort'), 20)
    return {
        'q': _clip(raw.get('q')),
        'country': country,
        'region': _clip(raw.get('region')) if country else '',
        'stars': stars if 2 <= stars <= 5 else 0,
        'price_max': max(0, _int(raw.get('price_max'))),
        'sea_max': max(0, _int(raw.get('sea_max'))),
        'tag': tag if tag in service.TAGS else '',
        'sort': sort if sort in service.SORTS else 'popular',
        'page': max(1, _int(raw.get('page'), 1)),
    }


def _url(keep: dict, drop: tuple = (), path: str = BASE_PATH, **extra) -> str:
    pairs = {k: v for k, v in keep.items() if k not in drop and v not in ('', None, 0)}
    if 'country' in drop:
        pairs.pop('region', None)
    pairs.update({k: v for k, v in extra.items() if v not in ('', None, 0)})
    return path + ('?' + urlencode(pairs) if pairs else '')


def _plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _money(n: int) -> str:
    return f'{n:,}'.replace(',', ' ') + ' ₽'


def _count_label(n: int) -> str:
    if not n:
        return 'Нет отелей — измените фильтры'
    return f'Показать {n:,} '.replace(',', ' ') + _plural(n, 'отель', 'отеля', 'отелей')


def _chips(p: dict, keep: dict) -> list[dict]:
    out = []

    def add(key, label):
        out.append({'key': key, 'label': label, 'href': _url(keep, drop=(key,))})

    if p['q']:
        add('q', f'Запрос: {p["q"]}')
    if p['country']:
        add('country', p['country'])
    if p['region']:
        add('region', p['region'])
    if p['tag']:
        add('tag', service.TAGS[p['tag']]['title'])
    if p['price_max']:
        add('price_max', f'до {_money(p["price_max"])}')
    if p['stars']:
        add('stars', 'только 5 звёзд' if p['stars'] == 5 else f'от {p["stars"]} звёзд')
    if p['sea_max']:
        add('sea_max', f'до моря не дальше {p["sea_max"]} м')
    return out


def _find(p: dict, page: int | None = None) -> dict:
    return service.search(q=p['q'], country=p['country'], region=p['region'], stars=p['stars'],
                          price_max=p['price_max'], sea_max=p['sea_max'], tag=p['tag'],
                          sort=p['sort'], page=page or p['page'])


def _listing(request: Request, raw, noindex: bool = False):
    p = _params(raw)
    carry = _carry(raw)
    result = _find(p)
    filters = {k: p[k] for k in FILTER_KEYS if p[k]}
    keep = {**filters, **carry}
    if p['sort'] != 'popular':
        keep['sort'] = p['sort']
    # Каноническим считаем каталог целиком, одну страну или одну подборку
    if not filters:
        canonical = _url({}, page=result['page'] if result['page'] > 1 else '')
    elif set(filters) in ({'country'}, {'tag'}):
        canonical = _url(filters, page=result['page'] if result['page'] > 1 else '')
    else:
        canonical = BASE_PATH
    ctx = {
        'user': request.state.user, 'params': p, 'keep': keep, 'carry': carry, 'filters': filters,
        'chips': _chips(p, keep),
        'reset_href': _url({k: v for k, v in keep.items() if k not in FILTER_KEYS}),
        'result': result, 'facets': service.facets(),
        'tags': [{'slug': s, 'title': t['title'], 'rule': t['rule']} for s, t in service.TAGS.items()],
        'sea_steps': SEA_STEPS, 'hotels_total': service.total(),
        'count_label': _count_label(result['total']),
        'card_qs': ('?' + urlencode(carry)) if carry else '',
        'base_path': BASE_PATH, 'canonical': canonical, 'noindex': noindex,
    }
    return request.state.jinja.TemplateResponse(request, 'hotels/catalog.html', ctx)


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
    calc = service.b2b_math(row['buy_eur'], row['agent_commission_pct'], row['markup_pct'])
    # Имена полей, которые читает detail.html: buy, commission, commission_pct, markup_pct, margin, sale
    return {
        'buy': row['buy_eur'],
        'commission_pct': row['agent_commission_pct'],
        'markup_pct': row['markup_pct'],
        'commission': calc['commission_eur'],
        'margin': calc['margin_eur'],
        'sale': calc['sale_eur'],
    }


def _detail(request: Request, hotel: dict, pax_raw: str = '', nights: int = 0, city: str = '',
            date_from: str = '', noindex: bool = False):
    pax = parse_pax(pax_raw)
    people = pax['adults'] + pax['kids'] + pax['infants']
    sel = {'city': city.strip() or None, 'pax': (pax_raw or '').strip().upper().replace(' ', '+') or None,
           'nights': nights or None, 'date': (date_from or '')[:10] or None}
    price_data = service.price_block(hotel['slug'], **sel)
    calendar = service.offer_calendar(hotel['slug'], sel['city'], sel['pax'], sel['nights']) if price_data else None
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
        'price_data': price_data,
        'calendar': calendar,
        'tags': service.tags(hotel),
        'utm': {k: v for k, v in request.query_params.items() if k.startswith('utm_') and v},
        'noindex': noindex,
        'user': request.state.user,
    })
    if noindex:
        response.headers['X-Robots-Tag'] = 'noindex, follow'
    return response


@router.get('/hotels', response_class=HTMLResponse)
async def catalog(request: Request):
    return _listing(request, request.query_params)


@router.get('/hotels/count')
async def catalog_count(request: Request):
    # Для кнопки «Показать N отелей» в шторке фильтров
    result = _find(_params(request.query_params), page=1)
    return JSONResponse({'total': result['total'], 'label': _count_label(result['total'])},
                        headers={'X-Robots-Tag': 'noindex', 'Cache-Control': 'private, max-age=30'})


@router.get('/hotel/{slug}', response_class=HTMLResponse)
async def hotel_page(request: Request, slug: str):
    hotel = service.get(slug)
    if not hotel:
        return request.state.jinja.TemplateResponse(request, '404.html', {'user': request.state.user},
                                                    status_code=404)
    qp = request.query_params
    # date приходит из ссылок диаграммы и блока цены, date_from — из рекламных ссылок: принимаем оба
    return _detail(request, hotel, _pax(qp.get('pax')), _int(qp.get('nights')), _clip(qp.get('city'), 60),
                   _date(qp.get('date') or qp.get('date_from')), noindex=False)


@router.get('/go')
async def smart_link(request: Request):
    # Страница не рисуется никогда: только 302. Клик пишет middleware в app.py.
    qp = request.query_params
    q = _clip(qp.get('q'))
    country = _clip(qp.get('country'))
    tag = _clip(qp.get('tag'), 40)
    carry = _carry(qp)
    utm = {k: _clip(qp.get(k), 120) for k in UTM_KEYS if qp.get(k)}
    hotel = service.resolve(q, country) if q else None
    if hotel:
        target = _url({**carry, **utm}, path='/hotel/' + quote(str(hotel['slug']), safe=''))
    else:
        filters = {'q': q, 'country': country, 'tag': tag if tag in service.TAGS else ''}
        target = _url({**filters, **carry, **utm})
    return RedirectResponse(target, status_code=302,
                            headers={'X-Robots-Tag': 'noindex', 'Cache-Control': 'no-store'})


@router.get('/api/price/{slug}')
async def api_price(slug: str, city: str = '', pax: str = '', nights: str = '', date: str = ''):
    # JSON для переключателей блока цены: та же логика, что при серверном рендере карточки
    if not service.get(slug):
        return JSONResponse({'error': 'not_found'}, status_code=404)
    sel = {'city': city.strip() or None, 'pax': pax.strip().upper().replace(' ', '+') or None,
           'nights': _int(nights) or None, 'date': date.strip()[:10] or None}
    price = service.price_block(slug, **sel)
    cal = service.offer_calendar(slug, sel['city'], sel['pax'], sel['nights']) if price else None
    return JSONResponse({'price': price, 'calendar': cal},
                        headers={'X-Robots-Tag': 'noindex', 'Cache-Control': 'private, max-age=60'})
