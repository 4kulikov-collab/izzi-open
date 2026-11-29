# Полоса вкладок на странице поиска.
# Живые вкладки объявляет модуль (Module.search_tabs), ещё не подключённые типы продуктов
# лежат данными в data/tabs.json: чтобы включить ЖД или круизы, модуль просто добавит свою
# вкладку с тем же ключом, и запись из файла перестанет использоваться.
# Ядро не знает названий продуктов — оно только склеивает и сортирует по order.
import json

import config

PLANNED_PATH = config.BASE_DIR / 'data' / 'tabs.json'


def planned() -> list[dict]:
    # Типы продуктов без модуля: честно помечены как «скоро» вместе с источником, которого ждём
    if not PLANNED_PATH.exists():
        return []
    try:
        rows = json.loads(PLANNED_PATH.read_text('utf-8'))
    except (ValueError, OSError):
        return []
    out = []
    for row in rows:
        if isinstance(row, dict) and row.get('key') and row.get('title'):
            out.append({'status': 'soon', 'order': 100, **row})
    return out


def tabs(modules) -> list[dict]:
    # Вкладки модулей + ещё не подключённые типы, без дублей по ключу
    out = []
    for m in modules:
        for raw in getattr(m, 'search_tabs', None) or []:
            tab = dict(raw)
            tab['module'] = m
            tab.setdefault('status', 'live')
            tab.setdefault('order', m.order)
            out.append(tab)
    live_keys = {t['key'] for t in out}
    for tab in planned():
        if tab['key'] not in live_keys:
            tab['module'] = None
            out.append(tab)
    return sorted(out, key=lambda t: (t.get('order', 100), t.get('title', '')))


def pick(all_tabs: list[dict], key: str) -> dict | None:
    # Неизвестный ключ вкладки не ломает страницу: показываем первую живую
    for tab in all_tabs:
        if tab['key'] == key:
            return tab
    for tab in all_tabs:
        if tab.get('status') == 'live':
            return tab
    return all_tabs[0] if all_tabs else None
