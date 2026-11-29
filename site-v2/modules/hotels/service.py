# Данные и расчёты модуля «Отели». Роуты сюда не лезут, шаблоны отсюда не зовутся.
# Отели читаются из dataset.json один раз и индексируются в памяти (6824 записи, меняются редко).
# Цены по датам читаются из SQLite (таблица offers) только на чтение и кэшируются на 120 секунд.
import ast
import json
import logging
import math
import re
import sqlite3
import threading
import time
from collections import Counter
from contextlib import closing
from datetime import date, timedelta

import config
from core.templating import pax_human
from core.service import b2b_math  # расчёт B2B один, живёт в core/service.py

log = logging.getLogger(__name__)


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
    # Описание в источнике обрезано и часто рвётся на полуслове
    # («...итальянскую и морские деликатесы, а также»). Доводим до целого предложения, иначе — до слова и «…».
    desc = (h.get('desc') or '').strip()
    if desc and desc[-1] not in '.!?…»':
        dot = max(desc.rfind('. '), desc.rfind('! '), desc.rfind('? '))
        desc = desc[:dot + 1] if dot > 120 else desc.rsplit(' ', 1)[0].rstrip(',;:—') + '…'
    h['desc'] = desc
    return h


# ── Теги (из passB). Единый набор: slug -> title/rule/test. Строковый нормализатор здесь _nz, потому что _norm занят приведением типов отеля.
SEA_BEACH = 500         # м до моря: «Пляж и море»
SEA_FAMILY = 300        # м до моря: «Для семьи»
FIRST_STARS = 4
FIRST_RATING = 4.2      # ДОПУЩЕНИЕ: оценка по пятибалльной шкале
FIRST_REVIEWS = 50
RATING_TXT = str(FIRST_RATING).replace(chr(46), chr(44))
CHEAP_MIN_ROWS = 20     # на меньшем числе цен «дёшево» не считаем
PER_PAGE = 24
SORTS = ('popular', 'price', 'price_desc', 'rating')

# Как пишут по-русски -> как отель назван в выгрузке
ALIASES = {'амваж': 'amwaj beach club'}


def _num(v):
    # Число больше нуля или None: ноль и пустое значение — это «нет данных»
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if n > 0 and math.isfinite(n) else None


def _nz(s) -> str:
    s = str(s or '').lower().replace('ё', 'е')
    return ' '.join(re.sub(r'[^0-9a-zа-я]+', ' ', s).split())


def _alias(needle: str) -> str:
    return ' '.join(ALIASES.get(tok, tok) for tok in needle.split())


def pax_parts(pax) -> tuple[int, int]:
    # Состав группы -> (взрослых, детей): «2AD+CHD», «2AD+2CHD», «2a+1k», «2»
    s = str(pax or '').strip().lower().replace(' ', '+')
    if not s:
        return 0, 0
    if s.isdigit():
        return int(s), 0
    adults = kids = 0
    for tok in s.split('+'):
        m = re.fullmatch(r'(\d*)(adl|ad|a|chd|ch|inf|k)', tok)
        if not m:
            continue
        n = int(m.group(1) or 1)
        if m.group(2) in ('adl', 'ad', 'a'):
            adults += n
        else:
            kids += n
    return adults, kids


def _per_person_night(h):
    price, nights = _num(h.get('price')), _num(h.get('nights'))
    people = sum(pax_parts(h.get('pax')))
    if not price or not nights or not people:
        return None
    return price / nights / people


def _is_beach(h, ctx):
    sea = _num(h.get('sea'))
    return sea is not None and sea <= SEA_BEACH


def _is_all_inclusive(h, ctx):
    return str(h.get('meal') or '').strip().upper() in ('AI', 'UAI')


def _is_family(h, ctx):
    sea = _num(h.get('sea'))
    return sea is not None and sea <= SEA_FAMILY and pax_parts(h.get('pax'))[1] > 0


def _is_cheap(h, ctx):
    limit, value = ctx.get('cheap_max'), _per_person_night(h)
    return limit is not None and value is not None and value <= limit


def _is_first_trip(h, ctx):
    return (_is_all_inclusive(h, ctx) and _is_beach(h, ctx)
            and (_num(h.get('stars')) or 0) >= FIRST_STARS
            and (_num(h.get('rating')) or 0) >= FIRST_RATING
            and (_num(h.get('reviews')) or 0) >= FIRST_REVIEWS)


TAGS = {
    'beach': {'title': 'Пляж и море', 'rule': f'до моря не дальше {SEA_BEACH} м по данным выгрузки', 'test': _is_beach},
    'all-inclusive': {'title': 'Всё включено', 'rule': 'питание в туре — «всё включено»', 'test': _is_all_inclusive},
    'family': {'title': 'Для семьи', 'rule': f'до моря не дальше {SEA_FAMILY} м, цена в выгрузке посчитана на состав с ребёнком', 'test': _is_family},
    'cheap': {'title': 'Дёшево', 'rule': 'цена за человека за ночь — в нижней четверти каталога', 'test': _is_cheap},
    'first-trip': {
        'title': 'Первый раз за границу',
        'rule': (f'всё включено, море не дальше {SEA_BEACH} м, от {FIRST_STARS} звёзд, '
                 f'оценка от {RATING_TXT} по {FIRST_REVIEWS}+ отзывам'),
        'test': _is_first_trip,
    },
}


def tags_for(h: dict, ctx: dict | None = None) -> list[dict]:
    # Теги отеля: [{'slug', 'title'}]. Нет поля — нет тега, ничего не додумываем.
    if ctx is None:
        ctx = {'cheap_max': _catalog()['cheap_max']}
    return [{'slug': slug, 'title': t['title']} for slug, t in TAGS.items() if t['test'](h, ctx)]


def tags(h: dict) -> list[dict]:
    # Для карточки: готовые теги из каталога, иначе считаем на лету
    return h.get('tags') or tags_for(h)


def tag_keys(h: dict) -> list[str]:
    return [t['slug'] for t in tags(h)]


def tag_label(slug: str) -> str | None:
    t = TAGS.get(slug)
    return t['title'] if t else None


def filter_by_tag(rows: list[dict], tag: str) -> list[dict]:
    # Неизвестный тег не фильтрует
    if tag not in TAGS:
        return rows
    return [h for h in rows if tag in h['_tagset']]


# ── Каталог в памяти: читается из data/dataset.json, перечитывается по mtime, выборки кэшируются 60 с.
_lock = threading.Lock()
_state = {'mtime': None, 'rows': [], 'by_slug': {}, 'meta': {}, 'cheap_max': None,
          'facets': {}, 'tag_counts': {}, 'countries': []}
_results: dict[tuple, tuple[float, list]] = {}
CACHE_TTL = 60
CACHE_MAX = 512


def _read_dataset():
    # (rows, meta) или None, если файл не прочитался: тогда каталог остаётся прежним
    try:
        raw = json.loads((config.BASE_DIR / 'data' / 'dataset.json').read_text('utf-8'))
    except FileNotFoundError:
        return [], {}
    except (OSError, ValueError):
        log.exception('dataset.json не прочитан, каталог остаётся прежним')
        return None
    meta = {}
    if isinstance(raw, dict):
        meta = {'generated_at': raw.get('generated_at', ''), 'cities': raw.get('cities', [])}
        raw = raw.get('hotels') or raw.get('items') or []
    return ([dict(r) for r in raw if isinstance(r, dict) and r.get('slug')], meta)


def _build(rows: list[dict], meta: dict, mtime) -> dict:
    rows = [_norm(h) for h in rows]
    per_night = sorted(v for v in map(_per_person_night, rows) if v)
    ctx = {'cheap_max': per_night[len(per_night) // 4] if len(per_night) >= CHEAP_MIN_ROWS else None}
    facets: dict[str, set] = {}
    by_country: dict[str, int] = {}
    tag_counts = dict.fromkeys(TAGS, 0)
    for h in rows:
        h['tags'] = tags_for(h, ctx)
        h['_tagset'] = frozenset(t['slug'] for t in h['tags'])
        h['_name'] = _nz(h.get('name'))
        h['_hay'] = ' '.join(filter(None, (h['_name'], _nz(h.get('country')), _nz(h.get('region')),
                                           _nz(h.get('city')), _nz(str(h.get('slug') or '').replace('-', ' ')))))
        h['_country'] = _nz(h.get('country'))
        h['_region'] = _nz(h.get('region'))
        for slug in h['_tagset']:
            tag_counts[slug] += 1
        if h.get('country'):
            by_country[h['country']] = by_country.get(h['country'], 0) + 1
            regions = facets.setdefault(h['country'], set())
            if h.get('region'):
                regions.add(h['region'])
    return {
        'mtime': mtime, 'rows': rows, 'meta': meta,
        'by_slug': {str(h['slug']).lower(): h for h in rows},
        'cheap_max': ctx['cheap_max'],
        'facets': {c: sorted(facets[c]) for c in sorted(facets)},
        'tag_counts': tag_counts,
        'countries': sorted(by_country.items(), key=lambda kv: (-kv[1], kv[0])),
        'by_id': None, 'highlights': None,
    }


def _catalog() -> dict:
    global _state
    try:
        mtime = (config.BASE_DIR / 'data' / 'dataset.json').stat().st_mtime_ns
    except OSError:
        mtime = 0
    if mtime != _state['mtime']:
        with _lock:
            if mtime != _state['mtime']:
                got = _read_dataset()
                if got is None:
                    _state = {**_state, 'mtime': mtime}   # битый файл не перечитываем на каждый запрос
                else:
                    _state = _build(got[0], got[1], mtime)
                    _results.clear()
    return _state


def load() -> list[dict]:
    # Совместимость со старым кодом ядра: список отелей
    return _catalog()['rows']


def meta() -> dict:
    return _catalog()['meta']


def get(slug: str):
    return _catalog()['by_slug'].get(str(slug or '').strip().lower())


def total() -> int:
    return len(_catalog()['rows'])


def facets() -> dict[str, list[str]]:
    # страна -> её курорты
    return _catalog()['facets']


def top_countries(n: int = 6) -> list[dict]:
    return [{'name': name, 'count': count} for name, count in _catalog()['countries'][:n]]


def home_tags() -> list[dict]:
    # Подборки для главной: только те, где сейчас есть хотя бы один отель
    counts = _catalog()['tag_counts']
    return [{'slug': slug, 'title': t['title'], 'count': counts[slug]}
            for slug, t in TAGS.items() if counts.get(slug)]


def _sorted(rows: list[dict], sort: str) -> list[dict]:
    if sort == 'price':
        return sorted(rows, key=lambda h: (_num(h.get('price')) is None, _num(h.get('price')) or 0))
    if sort == 'price_desc':
        return sorted(rows, key=lambda h: -(_num(h.get('price')) or 0))
    if sort == 'rating':
        return sorted(rows, key=lambda h: (-(_num(h.get('rating')) or 0), -(_num(h.get('reviews')) or 0)))
    if sort == 'stars':
        return sorted(rows, key=lambda h: (-(_num(h.get('stars')) or 0), -(_num(h.get('reviews')) or 0)))
    # popular: у кого больше отзывов, при равенстве — выше оценка
    return sorted(rows, key=lambda h: (-(_num(h.get('reviews')) or 0), -(_num(h.get('rating')) or 0)))


def search(country='', region='', stars_min=0, price_max=0, q='', city='', sort='popular',
           page=1, tag='', stars=0, sea_max=0, per_page=PER_PAGE) -> dict:
    # Одна точка поиска для каталога, вкладок поиска и старых вызовов.
    # Принимает и старые (stars_min, city), и новые (stars, sea_max, per_page) параметры.
    cat = _catalog()
    sort = sort if sort in SORTS else 'popular'
    tag = tag if tag in TAGS else ''
    stars = max(int(stars or 0), int(stars_min or 0))
    needle = _alias(_nz(q))
    city = (city or '').strip()
    key = (needle, _nz(country), _nz(region), stars, int(price_max or 0),
           int(sea_max or 0), tag, sort, city)

    now = time.monotonic()
    hit = _results.get(key)
    if hit and now - hit[0] < CACHE_TTL:
        rows = hit[1]
    else:
        rows = cat['rows']
        if key[1]:
            rows = [h for h in rows if h['_country'] == key[1]]
        if key[2]:
            rows = [h for h in rows if h['_region'] == key[2]]
        if key[3]:
            rows = [h for h in rows if (_num(h.get('stars')) or 0) >= key[3]]
        if key[4]:
            # отели без цены не подходят: мы не знаем, укладываются ли они
            rows = [h for h in rows if (_num(h.get('price')) or math.inf) <= key[4]]
        if key[5]:
            rows = [h for h in rows if (_num(h.get('sea')) or math.inf) <= key[5]]
        if city:
            # как в прежнем коде: город вылета сужает выдачу, но отели без города не выбрасывает
            rows = [h for h in rows if not h.get('city') or h['city'] == city]
        rows = filter_by_tag(rows, tag)
        if needle:
            tokens = needle.split()
            rows = [h for h in rows if all(t in h['_hay'] for t in tokens)]
        rows = _sorted(rows, sort)
        if len(_results) >= CACHE_MAX:
            _results.clear()
        _results[key] = (now, rows)

    per_page = max(1, int(per_page or PER_PAGE))
    count = len(rows)
    pages = max(1, math.ceil(count / per_page))
    page = min(max(1, int(page or 1)), pages)
    start = (page - 1) * per_page
    return {
        'total': count,
        'items': rows[start:start + per_page],
        'page': page,
        'pages': pages,
        'per_page': per_page,
        'tag': {'slug': tag, 'title': TAGS[tag]['title'], 'rule': TAGS[tag]['rule']} if tag else None,
    }


def resolve(q: str, country: str = ''):
    # Для /go: отель, если запрос указывает ровно на один. Иначе None — покажем подборку.
    q = str(q or '').strip()
    if not q:
        return None
    cat = _catalog()
    hit = cat['by_slug'].get(q.lower())
    if hit:
        return hit
    needle = _alias(_nz(q))
    if not needle:
        return None
    rows = cat['rows']
    if country:
        rows = [h for h in rows if h['_country'] == _nz(country)]
    exact = [h for h in rows if h['_name'] == needle]
    if exact:
        return exact[0] if len(exact) == 1 else None
    tokens = needle.split()
    part = [h for h in rows if all(t in h['_name'] for t in tokens)]
    return max(part, key=lambda h: (_num(h.get('reviews')) or 0, _num(h.get('rating')) or 0)) if part else None  # несколько совпадений: самый обсуждаемый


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
    if _state.get('highlights'):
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
        # Обложка направления — фото отеля у моря, а не первого из выгрузки.
        # Курортные слова в названии поднимаем выше: иначе на обложке Таиланда
        # оказывался номер в Бангкоке, а на Мальдивах — шкаф с сейфом.
        name = (h['name'] or '').lower()
        coastal = 1 if any(w in name for w in ('beach', 'resort', 'bay', 'island', 'lagoon', 'spa ')) else 0
        sea = h['sea']
        sea_score = 2 if (sea is not None and sea <= 400) else (1 if sea is None else 0)
        score = (coastal * 4 + sea_score) * 100000 + (h['rating'] or 0) * 1000 + (h['reviews'] or 0)
        if h['photo'] and score > g['best']:
            g['best'], g['photo'] = score, h['photo']
    # Обложки, выбранные глазами (data/covers.json): у части отелей первое фото — шкаф
    # или санузел, и никакой рейтинг этого не исправит. Файл необязательный.
    try:
        curated = json.loads((config.BASE_DIR / 'data' / 'covers.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        curated = {}
    for g in groups.values():
        if curated.get(g['name']):
            g['photo'] = curated[g['name']]

    countries = sorted(groups.values(), key=lambda g: -g['count'])
    for g in countries:
        # Регион, совпадающий с названием страны («Мальдивы · Мальдивы»), не повторяем
        regions = sorted(r for r in g['regions'] if r != g['name'])
        g['regions'] = regions
        g['region_line'] = ', '.join(regions[:2]) + (f' и ещё {len(regions) - 2}' if len(regions) > 2 else '')

    # Топ отелей: только страны, которые реально продаём (те, что выше в «Направлениях»),
    # и только с внятной оценкой — иначе в подборку лезли отели из Джакарты с 5,0 при 12 отзывах.
    sold = {g['name'] for g in countries[:12]}
    stop = ('motel', 'hostel', 'guest house', 'guesthouse', 'apartment', 'apartments', 'inn ')
    ranked = [h for h in hotels if h['photo'] and h['country'] in sold
              and (h['rating'] or 0) >= 4.4 and (h['reviews'] or 0) >= 200
              and (h['stars'] or 0) >= 4
              and not any(w in (h['name'] or '').lower() for w in stop)
              and (h['sea'] is None or h['sea'] <= 500)]
    # Курортные отели — вперёд: у городских на первом фото часто номер или ресепшн
    def rank_key(h):
        name = (h['name'] or '').lower()
        coastal = 1 if (any(w in name for w in ('beach', 'resort', 'bay', 'island', 'lagoon', 'palm'))
                        or (h['sea'] is not None and h['sea'] <= 200)) else 0
        return (-coastal, -(h['rating'] or 0), -(h['reviews'] or 0))
    ranked.sort(key=rank_key)
    # По одному отелю на страну: иначе в подборке оказывались три отеля из Дубая подряд
    first, seen = [], set()
    for h in ranked:
        if h['country'] in seen:
            continue
        seen.add(h['country'])
        first.append(h)
    chosen = first[:6]
    # Обложка карточки тоже глазами, если выбрана (data/covers.json -> hotels по slug)
    for h in chosen:
        pick = (curated.get('hotels') or {}).get(h['slug'])
        if pick:
            h['photo'] = pick
    _state['highlights'] = {'countries': countries, 'top': chosen}
    return _state['highlights']


# ═══ Цены по датам: таблица offers ═══════════════════════════════════════
# Допущение: offers.price — цена продажи туристу. Закупка, маржа и оператор отсюда
# не читаются вовсе, поэтому попасть в HTML или JSON туриста не могут.

OFFERS_DB = getattr(config, 'OFFERS_DB', '/opt/hermes-izzi/platform/platform.db')
PRICE_TTL = 120

MONTHS_GEN = ('января', 'февраля', 'марта', 'апреля', 'мая', 'июня',
              'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря')
MEALS = {'AI': 'всё включено (AI)', 'UAI': 'ультра всё включено (UAI)', 'FB': 'полный пансион (FB)',
         'HB': 'полупансион (HB)', 'BB': 'завтраки (BB)', 'RO': 'без питания (RO)'}
ROOM_STUB = 'номер подтвердит менеджер'
MEAL_STUB = 'питание подтвердит менеджер'

# Имена колонок сверяются с реальной схемой при первом запросе: если обязательной
# колонки нет, блок цены честно показывает «цена по запросу», а страница не падает.
_COL_NAMES = {
    'hotel': ('hotel_id', 'hotel'),
    'city': ('city', 'city_from', 'departure'),
    'pax': ('pax',),
    'nights': ('nights',),
    'date': ('date_from', 'date', 'fly_date'),
    'price': ('price',),
    'room': ('room',),
    'meal': ('meal',),
    'airline': ('airline',),
}
_COL_REQUIRED = ('hotel', 'city', 'pax', 'nights', 'date', 'price')
_offer_cols: dict[str, str | None] = {}
_price_cache: dict[tuple, tuple[float, object]] = {}
_DB_ERRORS = (sqlite3.Error, OSError, LookupError, ValueError, TypeError)


def plural(n: int, one: str, few: str, many: str) -> str:
    a, b = abs(n) % 10, abs(n) % 100
    if a == 1 and b != 11:
        return one
    if 2 <= a <= 4 and not 12 <= b <= 14:
        return few
    return many


def nights_human(n: int) -> str:
    return f"{n} {plural(n, 'ночь', 'ночи', 'ночей')}"


def day_human(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f'{d.day} {MONTHS_GEN[d.month - 1]}'


def pax_people(pax: str) -> int:
    # '2AD+CHD' -> 3: число перед кодом, без числа — один человек
    total = 0
    for part in pax.split('+'):
        m = re.match(r'\s*(\d+)', part)
        total += int(m.group(1)) if m else (1 if part.strip() else 0)
    return total


_ROOM_KIND = (  # от частного к общему: «junior suite» раньше «suite»
    (r'junior\s*suite|джуниор', 'Джуниор сьют'),
    (r'family|семейн', 'Семейный'),
    (r'suite|сьют|люкс', 'Сьют'),
    (r'de\s?luxe|делюкс|\bdlx\b', 'Делюкс'),
    (r'superior|улучшен', 'Улучшенный'),
    (r'studio|студи', 'Студия'),
    (r'apart|апарт', 'Апартаменты'),
    (r'villa|вилл', 'Вилла'),
    (r'bungalow|бунгало', 'Бунгало'),
    (r'chalet|шале', 'Шале'),
    (r'econom|promo|эконом|промо', 'Эконом'),
    (r'standar[dt]|стандарт|\bstd\b', 'Стандартный'),
    (r'twin|double|\bdbl\b|двухмест', 'Двухместный'),
    (r'triple|\btrpl\b|тр[её]хмест', 'Трёхместный'),
    (r'single|\bsgl\b|одномест', 'Одноместный'),
)
_ROOM_VIEW = (
    (r'side\s*sea(\s*view)?', 'боковой вид на море'),
    (r'sea\s*view|\bsv\b', 'вид на море'),
    (r'pool', 'вид на бассейн'),
    (r'garden', 'вид на сад'),
    (r'city', 'вид на город'),
    (r'mountain', 'вид на горы'),
    (r'land\s*view', 'вид на территорию'),
)
_ROOM_BEDS = (
    (r'(one|1)[\s-]*bed\s*room', ' с одной спальней'),
    (r'(two|2)[\s-]*bed\s*room', ' с двумя спальнями'),
    (r'(three|3)[\s-]*bed\s*room', ' с тремя спальнями'),
)


def room_human(raw: str) -> str:
    # Названия номеров приходят сырыми («STANDARD POOL VIEW ROOM NOEXB AI»).
    # Русские названия уже читаемы — их не трогаем; латиницу сводим к «тип, вид».
    text = ' '.join((raw or '').split())
    if not text:
        return ROOM_STUB
    if not re.search(r'[A-Za-z]', text):
        return text[0].upper() + text[1:]
    low = text.lower()
    beds = next((label for rx, label in _ROOM_BEDS if re.search(rx, low)), '')
    kind = next((label for rx, label in _ROOM_KIND if re.search(rx, low)), '')
    views = []
    for rx, label in _ROOM_VIEW:
        if re.search(rx, low):
            views.append(label)
            low = re.sub(rx, ' ', low)   # «side sea view» не должен совпасть ещё и с «sea view»
    if not kind and not views and not beds:
        # Ничего не узнали — показываем как есть, только без капса
        return text.capitalize() if text.isupper() else text
    name = (kind or 'Номер') + beds
    return f"{name}, {' или '.join(views)}" if views else name


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(f'file:{OFFERS_DB}?mode=ro', uri=True, timeout=2)
    con.row_factory = sqlite3.Row
    return con


def _cols() -> dict:
    if not _offer_cols:
        with closing(_db()) as con:
            have = {r[1] for r in con.execute('PRAGMA table_info(offers)')}
        found = {key: next((n for n in names if n in have), None) for key, names in _COL_NAMES.items()}
        missing = [k for k in _COL_REQUIRED if not found[k]]
        if missing:
            raise LookupError(f'в offers нет колонок: {missing}')
        _offer_cols.update(found)
    return _offer_cols


def _cached(key: tuple, build):
    now = time.monotonic()
    hit = _price_cache.get(key)
    if hit and now - hit[0] < PRICE_TTL:
        return hit[1]
    value = build()
    if len(_price_cache) > 5000:   # защита от разрастания при переборе параметров
        _price_cache.clear()
    _price_cache[key] = (now, value)
    return value


def _by_id() -> dict:
    if not _state.get('by_id'):
        _state['by_id'] = {str(h['id']): h for h in load()}
    return _state['by_id']


def _summary(hotel: dict) -> list[tuple]:
    # Все реальные сочетания (город, состав, ночи) с числом предложений — из них строятся переключатели
    c = _cols()

    def build():
        sql = (f"SELECT {c['city']}, {c['pax']}, {c['nights']}, COUNT(*) FROM offers "
               f"WHERE {c['hotel']} = ? AND substr({c['date']}, 1, 10) >= ? AND {c['price']} > 0 "
               f"AND COALESCE({c['pax']}, '') <> '' AND COALESCE({c['city']}, '') <> '' "
               f"GROUP BY 1, 2, 3")
        with closing(_db()) as con:
            return [(r[0], r[1], int(r[2]), r[3])
                    for r in con.execute(sql, (hotel['id'], date.today().isoformat()))]
    return _cached((hotel['id'], None, None, None), build)


def _cheaper(con, c: dict, hotel: dict, where: str, args: tuple, mins: dict) -> dict:
    # Самый дешёвый другой отель того же курорта на ту же дату, состав и срок — только если он дешевле нашего
    index = _by_id()
    sql = (f"SELECT substr({c['date']}, 1, 10) AS day, {c['hotel']} AS hid, MIN({c['price']}) AS price "
           f"FROM offers WHERE {where} AND {c['hotel']} <> ? GROUP BY 1, 2")
    best: dict[str, dict] = {}
    for r in con.execute(sql, (*args, hotel['id'])):
        floor, other = mins.get(r['day']), index.get(str(r['hid']))
        if floor is None or other is None:
            continue
        if (other['country'], other['region']) != (hotel['country'], hotel['region']):
            continue
        price = int(round(float(r['price'])))
        if price < floor and (r['day'] not in best or price < best[r['day']]['price']):
            best[r['day']] = {'name': other['name'], 'slug': other['slug'], 'price': price}
    return best


def _days(hotel: dict, city: str, pax: str, nights: int) -> dict:
    # Все даты одной группы: варианты «номер + питание» с минимальной ценой каждого
    c = _cols()

    def build():
        day = f"substr({c['date']}, 1, 10)"
        opt = {k: (c[k] or "''") for k in ('room', 'meal', 'airline')}
        where = (f"{c['city']} = ? AND {c['pax']} = ? AND {c['nights']} = ? "
                 f"AND {day} >= ? AND {c['price']} > 0")
        args = (city, pax, nights, date.today().isoformat())
        sql = (f"SELECT {day} AS day, {opt['room']} AS room, {opt['meal']} AS meal, {opt['airline']} AS air, "
               f"MIN({c['price']}) AS price FROM offers WHERE {c['hotel']} = ? AND {where} "
               f"GROUP BY 1, 2, 3, 4 ORDER BY 1, 5")
        found: dict[str, dict] = {}
        with closing(_db()) as con:
            for r in con.execute(sql, (hotel['id'], *args)):
                try:
                    date.fromisoformat(r['day'])
                except (TypeError, ValueError):
                    continue
                code = (r['meal'] or '').strip()
                item = {'room': room_human(r['room'] or ''),
                        'meal': MEALS.get(code.upper(), code) or MEAL_STUB,
                        'price': int(round(float(r['price'])))}
                if (r['air'] or '').strip():
                    item['air'] = r['air'].strip()
                # строки идут по возрастанию цены: первый вариант «номер + питание» и есть самый дешёвый
                found.setdefault(r['day'], {}).setdefault((item['room'].lower(), item['meal']), item)
            d = {k: list(v.values()) for k, v in found.items()}
            chart = [[k, v[0]['price']] for k, v in d.items()]
            try:
                cheaper = _cheaper(con, c, hotel, where, args, dict(chart))
            except sqlite3.Error:
                cheaper = {}
        return {'dates': {k: day_human(k) for k in d}, 'chart': chart, 'd': d, 'cheaper': cheaper}
    return _cached((hotel['id'], city, pax, nights), build)


def _pick(counts: Counter, wanted, default):
    if wanted in counts:
        return wanted
    if default in counts:
        return default
    return counts.most_common(1)[0][0] if counts else None


def offer_calendar(slug: str, city: str | None = None, pax: str | None = None,
                   nights: int | None = None) -> dict | None:
    # Переключатели (только то, что реально есть в offers отеля) и цены по датам для выбранной группы.
    # Чего в данных нет — подменяется ближайшим существующим: рекламная ссылка не должна вести в пустоту.
    hotel = get(slug)
    if not hotel:
        return None
    try:
        rows = _summary(hotel)
        if not rows:
            return None
        by_city = Counter()
        for r in rows:
            by_city[r[0]] += r[3]
        city = _pick(by_city, city, hotel.get('city'))
        by_pax = Counter()
        for r in rows:
            if r[0] == city:
                by_pax[r[1]] += r[3]
        pax = _pick(by_pax, pax, '2AD')
        by_nights = Counter()
        for r in rows:
            if r[0] == city and r[1] == pax:
                by_nights[r[2]] += r[3]
        nights = _pick(by_nights, nights, 7)
        days = _days(hotel, city, pax, nights)
    except _DB_ERRORS as e:
        log.warning('offers недоступны для %s: %s', slug, e)
        return None
    return {
        'city': city, 'pax': pax, 'nights': nights,
        'cities': [{'value': v, 'label': v} for v in sorted(by_city)],
        'groups': [{'value': v, 'label': pax_human(v)}
                   for v in sorted(by_pax, key=lambda v: (pax_people(v), v))],
        'lengths': [{'value': v, 'label': nights_human(v)} for v in sorted(by_nights)],
        'dates': days['dates'], 'chart': days['chart'],
    }


def price_block(slug: str, city: str | None = None, pax: str | None = None,
                nights: int | None = None, date: str | None = None) -> dict | None:
    # Объект PRICE для шаблона и /api/price. None = цены в данных нет, показываем «цена по запросу».
    cal = offer_calendar(slug, city, pax, nights)
    if not cal or not cal['chart']:
        return None
    hotel = get(slug)
    try:
        days = _days(hotel, cal['city'], cal['pax'], cal['nights'])
    except _DB_ERRORS as e:
        log.warning('offers недоступны для %s: %s', slug, e)
        return None
    # Дата по умолчанию — самая дешёвая: это та цена, что стоит в рекламе и каталоге
    day = date if date in days['dates'] else min(days['chart'], key=lambda x: x[1])[0]
    return {
        'city': cal['city'], 'pax': cal['pax'], 'nights': cal['nights'], 'date': day,
        'dates': days['dates'], 'chart': days['chart'], 'd': days['d'],
        'ins': int(round(config.INSURANCE_EUR * config.EUR_RUB * pax_people(cal['pax']))),
        'from_note': f"тур на {pax_human(cal['pax'])} · {nights_human(cal['nights'])}",
        'cheaper': days['cheaper'],
    }
