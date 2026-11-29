# Модуль «Отели»: регистрируется в ядре одним объектом module, ядро о нём ничего не знает.
# Модуль сам объявляет свои вкладки на общей странице поиска и умеет искать по ним.
from pathlib import Path

import config
from core.registry import Module
from . import service
from .routes import router


def sitemap() -> list[tuple[str, str]]:
    # SEO-страницы: отели с описанием и либо рейтингом, либо отзывами гостей (пустые карточки в индекс не отдаём)
    day = (service.meta().get('generated_at') or '')[:10]
    return [(f"{config.SITE_URL}/hotel/{h['slug']}", day) for h in service.load()
            if h.get('desc') and (h.get('rating') or h.get('kroshki'))]


def _int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def search(tab: str, params: dict) -> dict:
    # Выдача вкладки: туры с перелётом и каталог отелей ищут по одним данным отелей,
    # различаются только подачей и подписью цены (за номер цены пока нет — ждём Островок).
    if tab not in ('tours', 'hotel-only'):
        return {}
    tag = params.get('tag', '')
    result = service.search(
        country=params.get('country', ''), region=params.get('region', ''),
        stars=_int(params.get('stars')), price_max=_int(params.get('price_max')),
        sea_max=_int(params.get('sea_max')), q=params.get('q', ''), city=params.get('city', ''),
        tag=tag if tag in service.TAGS else '',
        sort=params.get('sort') or 'popular', page=_int(params.get('page'), 1),
    )
    # Всё, кроме page, переносим в ссылки пагинации и сортировки
    keep = {k: v for k, v in params.items() if v and k != 'page'}
    return {'result': result, 'facets': service.facets(), 'keep': keep}


def home() -> dict:
    # Блок модуля на главной: направления, подборка отелей, теги. Шаблон — hotels/home.html.
    data = dict(service.highlights())
    data['tags'] = service.home_tags()
    data['hotels_total'] = service.total()
    data['top_countries'] = service.top_countries()
    return data


module = Module(
    key='hotels',
    title='Отели',
    description='Отели с ценой тура, отзывами гостей и понятными условиями оплаты',
    icon='🏨',
    router=router,
    nav_url='/hotels',
    order=10,
    templates_dir=Path(__file__).parent / 'templates',
    sitemap=sitemap,
    search=search,
    home=home,
    search_tabs=[
        {
            'key': 'tours',
            'title': 'Туры с перелётом',
            'icon': '🌴',
            'order': 10,
            'status': 'live',
            'source': 'выгрузка туроператоров',
            'note': 'Пакетный тур: перелёт, отель, трансфер и страховка в одной цене.',
            'template': 'hotels/results_tours.html',
        },
        {
            'key': 'hotel-only',
            'title': 'Отели',
            'order': 20,
            'status': 'live',
            'source': 'Островок, «Мой Агент»',
            'note': 'Каталог отелей: фото, рейтинги, что в цене. Цена за номер без перелёта появится с подключением Островка.',
            'template': 'hotels/results_hotel_only.html',
        },
    ],
)
