# Автозагрузка модулей: любая папка modules/<имя>/ с атрибутом module подключается сама.
# Чтобы добавить ЖД, круиз или авиа, достаточно положить папку, app.py и ядро не трогаем.
import importlib
import pkgutil
from dataclasses import dataclass, field
from pathlib import Path

import modules as modules_pkg


@dataclass
class Module:
    key: str                      # короткий ключ: hotels, trains, cruises, flights
    title: str                    # название в меню и на главной
    description: str              # подпись карточки модуля на главной
    icon: str                     # символ в плитке модуля
    router: object                # fastapi.APIRouter модуля
    nav_url: str                  # куда ведёт пункт меню
    order: int = 100              # порядок в меню
    templates_dir: Path | None = None   # папка шаблонов модуля
    sitemap: object = None        # функция () -> список (url, lastmod) для sitemap.xml
    search_tabs: list = field(default_factory=list)  # вкладки на общей странице поиска
    search: object = None         # функция (ключ вкладки, параметры) -> данные для шаблона вкладки
    home: object = None           # функция () -> блок модуля на главной (шаблон <ключ>/home.html)
    extra: dict = field(default_factory=dict)


REGISTRY: dict[str, Module] = {}


def discover():
    # Перебираем пакеты внутри modules/; пакет без атрибута module пропускаем осознанно
    REGISTRY.clear()
    for info in pkgutil.iter_modules(modules_pkg.__path__):
        if not info.ispkg or info.name.startswith('_'):
            continue
        pkg = importlib.import_module(f'modules.{info.name}')
        mod = getattr(pkg, 'module', None)
        if isinstance(mod, Module):
            REGISTRY[mod.key] = mod
    return sorted(REGISTRY.values(), key=lambda m: m.order)
