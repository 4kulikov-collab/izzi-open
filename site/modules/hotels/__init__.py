# Модуль «Отели»: регистрируется в ядре одним объектом module, ядро о нём ничего не знает.
# Модуль сам объявляет свои вкладки на общей странице поиска и умеет искать по ним.
from pathlib import Path

import config
from core.registry import Module
from . import service
from .routes import router


def sitemap() -> list[tuple[str, str]]:
    # SEO-страницы: отели с описанием и либо рейтингом, либо отзывами гостей (пустые карточки в индекс не отдаём)
    day = service.meta()['generated_at'][:10]
    return [(f"{config.SITE_URL}/hotel/{h['slug']}", day) for h in service.load()
            if h.get('desc') and (h.get('rating') or h.get('kroshki'))]


def _int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def search(tab: str, params: dict) -> dict:
    # Выдача вкладки. Живая пока одна — туры с перелётом; «только отель» ждёт источник цен за номер.
    if tab != 'tours':
        return {}
    result = service.search(
        country=params.get('country', ''), region=params.get('region', ''),
        stars_min=_int(params.get('stars')), price_max=_int(params.get('price_max')),
        q=params.get('q', ''), city=params.get('city', ''),
        sort=params.get('sort', 'price'), page=_int(params.get('page'), 1),
    )
    # Всё, кроме page, переносим в ссылки пагинации и сортировки
    keep = {k: v for k, v in params.items() if v and k != 'page'}
    return {'result': result, 'facets': service.facets(), 'keep': keep}


def home() -> dict:
    # Блок модуля на главной: направления и подборка отелей. Шаблон — hotels/home.html.
    return service.highlights()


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
            'icon': '🏨',
            'order': 20,
            'status': 'soon',
            'source': 'Островок, «Мой Агент»',
            'note': '6824 отеля с фото и рейтингами — каталог уже открыт. Цена за номер без перелёта появится с подключением Островка.',
            'href': '/hotels',
            'badge': 'каталог',
            'template': 'hotels/results_hotel_only.html',
        },
    ],
)
