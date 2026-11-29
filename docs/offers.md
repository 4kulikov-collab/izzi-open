# Схема кеша цен: таблица offers

## Где лежит

База: /opt/hermes-izzi/platform/platform.db, файл SQLite.
Таблица `offers` — наблюдения цен по отелям. На 29.11.2026: 457 909 строк, 7 790 отелей с ценами.

## Колонки

id, tenant_id, hotel_id, operator, date_from, date_to, nights, meal, room, price, currency, source, seen_at, city, pax, airline, flight, room_class, times, tour.

Ключевые для карточки: hotel_id, city (город вылета), pax (состав, «2AD»), nights (6–14), meal (AI), date_from, price, source, seen_at.

## Источники и объём

- sletat-live — 290 312 строк, свежие каждые 20 минут до 07:50
- sletat — 160 542 строки, до 07:41
- tourvisor-api — 4 973 строки
- tourvisor — 2 070 строк

## Чем и как часто наполняется

- `ops/sletat_fill.py` — источник sletat. Крон: 40 */3 (Хургада, city 1592) и 50 */3 (Шарм, city 1642), по 3 окна за прогон. Пишет в offers и price_history минимальную цену.
- `ops/fs_warm.sh` → `ops/fs_broad.py` — источник sletat-live. Крон: 23 1,7,13,19 — то есть четыре раза в сутки, все города и длительности. Это и есть основной объём.
- `ops/tv_scan.py` — источник tourvisor / tourvisor-api. Не в кроне, запускается по требованию. Ограничение API: окно запроса больше ~27 дней не принимает (HTTP 400), поэтому бьётся на окна по 20 дней.
- `ops/price_center.py` — крон 5,11,17,23: снапшоты и алерты по подпискам (не наполнение offers).
- `ops/night_prices.sh` — 30 2, ночной прогон.

## Как это превращается в каталог для сайта

- `site-v2/data/dataset.json` — 7,2 МБ, 6 824 отеля, города Казань/Москва/Самара.
- Внутри: `generated_at` = 2026-11-28T20:48, `source` = «platform.db: offers (sletat, tourvisor) + крошки ТопХотелс 28.11.2026», список `hotels`.
- Поля отеля: id, slug, name, country, region, stars, rating, photo, desc, sea, reviews, rooms, airport_km, price, nights, meal, date_from, city, operator, source, offers, seen_at, kroshki, pax.
- Скрипта, который собирает этот файл, на сервере нет. Файл от 29.11 01:07, владелец root, происхождение не закреплено. Пересборку надо написать и поставить в крон.

## Цены в карточке (стенд Amwaj)

Выборка: hotel_id 401, city «Самара», pax 2AD, nights 6–14, meal AI; на пару (дата, длительность) берётся минимум. Продажи открыты до 21.04.2027; 9 окон из 16 пустые — сезон дальше не открыт операторами.
