# Данные и расчёты модуля «Отели». Роуты сюда не лезут, шаблоны отсюда не зовутся.
# Отели читаются из dataset.json один раз и индексируются в памяти (6824 записи, меняются редко).
import ast
import json
import math
from datetime import date, timedelta

import config

_state = {'hotels': [], 'by_slug': {}, 'meta': {}}


_NUM = {'stars': int, 'nights': int, 'reviews': int, 'rooms': int, 'offers': int,
        'rating': float, 'price': float, 'sea': float, 'airport_km': float}


def _norm(h: dict) -> dict:
    # Выгрузка отдаёт числа строками, а kroshki — JSON-строкой. Приводим к типам один раз при загрузке.
    for key, cast in _NUM.items():
        v = h.get(key)
        if isinstance(v, str) and v.strip():
            try:
                h[key] = int(float(v)) if cast is int else float(v)
            except ValueError:
                h[key] = None
        elif v is None:
            h[key] = None
    kr = h.get('kroshki')
    if isinstance(kr, str):
        try:
            h['kroshki'] = ast.literal_eval(kr) if kr.strip() else []
        except (ValueError, SyntaxError):
            h['kroshki'] = []
    elif not isinstance(kr, list):
        h['kroshki'] = []
    return h


def load() -> list[dict]:
    # Идемпотентная загрузка: повторный вызов ничего не перечитывает
    if not _state['hotels']:
        with open(config.DATA_FILE, encoding='utf-8') as f:
            data = json.load(f)
        _state['hotels'] = [_norm(h) for h in data['hotels']]
        _state['by_slug'] = {h['slug']: h for h in _state['hotels']}
        _state['meta'] = {'generated_at': data.get('generated_at', ''), 'cities': data.get('cities', [])}
    return _state['hotels']


def get(slug: str) -> dict | None:
    load()
    return _state['by_slug'].get(slug)


def meta() -> dict:
    load()
    return _state['meta']


def facets() -> dict:
    # Значения для фильтров: страна -> список регионов
    tree: dict[str, set] = {}
    for h in load():
        if h['country']:
            tree.setdefault(h['country'], set())
            if h['region']:
                tree[h['country']].add(h['region'])
    return {c: sorted(r) for c, r in sorted(tree.items())}


def search(country='', region='', stars_min=0, price_max=0, q='', city='', sort='price', page=1) -> dict:
    # Единая точка поиска: каталог, умная ссылка и SEO-страницы фильтруют одним и тем же кодом
    q_words = [w for w in q.strip().lower().replace('-', ' ').split() if w]
    items = []
    for h in load():
        if country and h['country'] != country:
            continue
        if region and h['region'] != region:
            continue
        if stars_min and (h['stars'] or 0) < stars_min:
            continue
        if price_max and (h['price'] or 0) > price_max:
            continue
        if city and h['city'] and h['city'] != city:
            continue
        if q_words:
            # Ищем по всему, что человек видит на карточке: страна, курорт, город вылета, название.
            # Слова должны найтись все — «турция анталия» сужает выдачу, а не расширяет.
            hay = ' '.join((h['name'] or '', h['country'] or '', h['region'] or '',
                            h['city'] or '', h['slug'].replace('-', ' '))).lower()
            if not all(w in hay for w in q_words):
                continue
        items.append(h)
    keys = {
        'price': lambda h: h['price'] or 10**9,
        'rating': lambda h: -(h['rating'] or 0),
        'stars': lambda h: -(h['stars'] or 0),
    }
    items.sort(key=keys.get(sort, keys['price']))
    total = len(items)
    pages = max(1, math.ceil(total / config.PAGE_SIZE))
    page = min(max(page, 1), pages)
    start = (page - 1) * config.PAGE_SIZE
    return {'items': items[start:start + config.PAGE_SIZE], 'total': total, 'page': page, 'pages': pages}


def alternatives(hotel: dict, limit: int = 6) -> list[dict]:
    # Тот же регион, звёзды +-1, ближайшие по цене
    pool = [h for h in load() if h['id'] != hotel['id'] and h['country'] == hotel['country']
            and h['region'] == hotel['region'] and abs((h['stars'] or 0) - (hotel['stars'] or 0)) <= 1]
    base = hotel['price'] or 0
    pool.sort(key=lambda h: abs((h['price'] or 0) - base))
    return pool[:limit]


TOPIC_LABELS = {'room': 'Номер', 'beach': 'Пляж и море', 'rest': 'Питание',
                'kids': 'Детям', 'pool': 'Бассейны', 'serv': 'Сервис'}
TOPIC_ORDER = ['room', 'beach', 'rest', 'pool', 'kids', 'serv']


def photo_base(hotel: dict) -> str:
    # Все фото отеля лежат одним набором: .../59991_1.jpg, .../59991_2.jpg и дальше.
    # Отдаём «корень» без номера — сколько файлов реально есть, решает браузер (битые он скрывает).
    url = (hotel.get('photo') or '').strip()
    if not url:
        return ''
    head, _, tail = url.rpartition('/')
    name = tail.rsplit('.', 1)[0]
    if '_' in name and name.rsplit('_', 1)[1].isdigit():
        name = name.rsplit('_', 1)[0]
    return f'{head}/{name}'


def gallery(hotel: dict, limit: int = 12) -> list[str]:
    base = photo_base(hotel)
    return [f'{base}_{i}.jpg' for i in range(1, limit + 1)] if base else []


_reviews_state = {'data': None}


def reviews(hotel: dict) -> dict | None:
    # Сводка отзывов с ТопХотелс, посчитанная один раз по выгрузке (2292 отеля из 6824).
    # Нет отзывов — нет блока: пустых звёзд и придуманных оценок не показываем.
    if _reviews_state['data'] is None:
        path = config.BASE_DIR / 'data' / 'hotel_reviews.json'
        try:
            with open(path, encoding='utf-8') as f:
                _reviews_state['data'] = json.load(f)
        except (OSError, ValueError):
            _reviews_state['data'] = {}
    item = _reviews_state['data'].get(hotel.get('slug') or '')
    if item:
        # Сводка бывает давнишней: у части отелей последний отзыв 2022 года. Врать «свежие отзывы» нельзя.
        item = dict(item)
        try:
            last = date(*reversed([int(x) for x in item['last'].split('.')]))
            item['stale'] = (date.today() - last).days > 365
            item['last_year'] = last.year
        except (KeyError, ValueError, TypeError):
            item['stale'] = False
    return item


def guest_notes(hotel: dict, per_topic: int = 2) -> list[dict]:
    # Крошки гостей по темам: подпись темы + до двух цитат. Пустые темы не показываем.
    by_topic = kroshki_by_topic(hotel)
    out = []
    for key in TOPIC_ORDER:
        items = by_topic.get(key) or []
        if items:
            out.append({'key': key, 'label': TOPIC_LABELS.get(key, key), 'items': items[:per_topic]})
    return out


def kroshki_by_topic(hotel: dict) -> dict[str, list[dict]]:
    # Крошки гостей без дублей, сгруппированные по теме
    seen, out = set(), {}
    for k in hotel.get('kroshki') or []:
        key = (k.get('topic'), k.get('text'))
        if key in seen:
            continue
        seen.add(key)
        out.setdefault(k.get('topic') or 'rest', []).append(k)
    return out


def add_business_days(start: date, days: int) -> date:
    cur = start
    while days > 0:
        cur += timedelta(days=1)
        if cur.weekday() < 5:
            days -= 1
    return cur


def price_breakdown(hotel: dict, people: int = 2, today: date | None = None) -> dict:
    # Что турист видит всегда: тур, страховка, график платежей. Виза показана отдельной строкой «если нужна».
    today = today or date.today()
    tour = float(hotel['price'] or 0)
    insurance = config.INSURANCE_EUR * config.EUR_RUB * people
    total = tour + insurance
    full_deadline = None
    if hotel.get('date_from'):
        try:
            full_deadline = date.fromisoformat(hotel['date_from'][:10]) - timedelta(days=config.FULLPAY_DAYS)
        except ValueError:
            full_deadline = None
    return {
        'tour': tour,
        'insurance': insurance,
        'visa': 0,       # визовый сбор зависит от направления и гражданства: цифру не выдумываем,
                         # называем до брони, когда знаем страну и срок
        'visa_unknown': True,
        'people': people,
        'total': total,
        'full': total,   # к сроку полной оплаты должно быть закрыто всё, до копейки
        'prepay': round(total * config.PREPAY_PCT / 100),
        'prepay_deadline': add_business_days(today, config.PREPAY_DAYS),
        'full_deadline': full_deadline,
    }


def highlights() -> dict:
    # Подборки для главной: направления и отели с высоким рейтингом. Считается один раз и лежит в памяти процесса.
    if 'highlights' in _state:
        return _state['highlights']
    hotels = load()
    groups: dict[str, dict] = {}
    for h in hotels:
        country = h['country']
        if not country:
            continue
        g = groups.setdefault(country, {'name': country, 'count': 0, 'price_from': None,
                                        'photo': '', 'regions': set(), 'best': -1.0})
        g['count'] += 1
        if h['region']:
            g['regions'].add(h['region'])
        if h['price'] and (g['price_from'] is None or h['price'] < g['price_from']):
            g['price_from'] = h['price']
        # Обложка направления — фото самого рейтингового отеля страны, а не случайного
        score = (h['rating'] or 0) * 1000 + (h['reviews'] or 0)
        if h['photo'] and score > g['best']:
            g['best'], g['photo'] = score, h['photo']
    countries = sorted(groups.values(), key=lambda g: -g['count'])
    for g in countries:
        regions = sorted(g['regions'])
        g['regions'] = regions
        g['region_line'] = ', '.join(regions[:2]) + (f' и ещё {len(regions) - 2}' if len(regions) > 2 else '')

    # Топ отелей: сначала по одному лучшему из каждой страны, потом добираем остальными
    ranked = [h for h in hotels if h['photo'] and h['rating'] and (h['reviews'] or 0) >= 20]
    ranked.sort(key=lambda h: (-(h['rating'] or 0), -(h['reviews'] or 0)))
    first, rest, seen = [], [], set()
    for h in ranked:
        if h['country'] in seen:
            rest.append(h)
        else:
            seen.add(h['country'])
            first.append(h)
    _state['highlights'] = {'countries': countries, 'top': (first + rest)[:8]}
    return _state['highlights']


def b2b_math(buy_eur: float, commission_pct: float, markup_pct: float) -> dict:
    # Правда-матка: считается только для сотрудников. 950 EUR, 15% -> маржа 142.5 EUR
    margin = round(buy_eur * markup_pct / 100, 2)
    return {
        'buy': buy_eur,
        'markup_pct': markup_pct,
        'commission_pct': commission_pct,
        'commission': round(buy_eur * commission_pct / 100, 2),
        'margin': margin,
        'sale': round(buy_eur + margin, 2),
    }
