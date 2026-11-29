# Сборка Jinja2: общие шаблоны из templates/ плюс шаблоны каждого модуля под префиксом его ключа.
# Модуль hotels кладёт catalog.html в modules/hotels/templates/, а вызывается он как 'hotels/catalog.html'.
from jinja2 import ChoiceLoader, Environment, FileSystemLoader, PrefixLoader, select_autoescape
from fastapi.templating import Jinja2Templates

import config


def rub(value) -> str:
    # Цена в рублях с пробелами между разрядами: 69427 -> 69 427 ₽
    try:
        return f'{int(round(float(value))):,}'.replace(',', '\u00a0') + '\u00a0₽'
    except (TypeError, ValueError):
        return ''


MEALS = {'RO': 'без питания', 'BB': 'завтраки', 'HB': 'полупансион', 'FB': 'полный пансион',
         'AI': 'всё включено', 'UAI': 'ультра всё включено', 'FBT': 'полный пансион'}


def meal(code) -> str:
    # Код питания из выгрузки — человеку словами: RO -> без питания. Незнакомый код показываем как есть.
    if not code:
        return ''
    return MEALS.get(str(code).strip().upper(), str(code))


def dt(value) -> str:
    # Дата из выгрузки (2026-11-22) — человеку: 22.11.2026. Не разобрали — отдаём как есть, но не выдумываем.
    text = str(value or '').strip()
    if len(text) >= 10 and text[4] == '-' and text[7] == '-':
        return f'{text[8:10]}.{text[5:7]}.{text[0:4]}'
    return text


def num(value) -> str:
    # Метры и километры из выгрузки приходят float (50.0) — туристу пишем 50, а не 50.0.
    try:
        f = float(value)
    except (TypeError, ValueError):
        return '' if value is None else str(value)
    return f'{f:g}'


def build(modules) -> Jinja2Templates:
    # modules: список core.registry.Module, шаблоны берём у тех, у кого задан templates_dir
    prefixes = {m.key: FileSystemLoader(str(m.templates_dir)) for m in modules if m.templates_dir}
    loader = ChoiceLoader([
        FileSystemLoader(str(config.BASE_DIR / 'templates')),
        PrefixLoader(prefixes),
    ])
    env = Environment(loader=loader, autoescape=select_autoescape(['html']))
    env.filters['rub'] = rub
    env.filters['meal'] = meal
    env.filters['dt'] = dt
    env.filters['num'] = num
    env.globals['site_name'] = config.SITE_NAME
    env.globals['site_url'] = config.SITE_URL
    env.globals['config'] = config
    env.globals['modules'] = modules
    return Jinja2Templates(env=env)
