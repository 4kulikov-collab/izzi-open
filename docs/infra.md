# Что где крутится: домены, порты, службы

Сервер: скрыт. Вход в nginx — 80 и 443, сертификаты Certbot.
Пароли и ключи здесь не приводятся намеренно.

## Службы (порты)

- `toursite.service` — витрина туров и отелей (FastAPI, uvicorn), /srv/new-izzitravel/site, скрыт:8098
- `hermes-platform.service` — платформа (API, кабинеты, /app/, /academy/, /pet, /p/), скрыт:8093
- `hermes-crm.service` — мини-CRM (заявки, звонки), скрыт:8097
- `izzi-panel.service` — панель, скрыт:9121
- `izzi-browser.service` — Chrome с отладкой, скрыт:9223
- `privoxy` — прокси для внешних запросов, скрыт:3128

Отдельно есть один ручной процесс uvicorn, запущенный вне службы: его надо либо оформить службой, либо закрыть.

## Домены и куда уходят

- izzitravel.ru — статика из /srv/izzitravel. Прокси на 8093: /app/, /academy/, /pet, /cabinet, /p/. Карточки отелей — статические каталоги /otel/<slug>/.
- new.izzitravel.ru — движок витрины, корень /srv/new-izzitravel, приложение на 8098. Здесь адреса карточек /hotel/<slug>.
- funsun.izzitravel.ru — статика из /srv/izzitravel/fstravel, на 8093 уходят /auth, /cabinet, /p/.
- academy.izzitravel.ru — статика /srv/academy плюс прокси на 8093.
- demo63.izzitravel.ru — прокси на 8093.
- estate.izzitravel.ru — статика /srv/estate (недвижимость, отдельный контур).
- lk-63.izzitravel.ru — статика /srv/lk63.
- izzisystems.com и izzisystems.ru — статика /srv/izzisystems (en и ru).
- avto.izzisystem.com — статика /srv/izzi-system/avto.

Файлы конфигурации nginx: /etc/nginx/sites-enabled/*.conf (по одному на домен, имена совпадают с доменами).

## Кто пишет код

- Nova пишет витрину и кабинет в /srv/new-izzitravel (site-v2), заходит на прод root'ом.
- Claude Code — со своей копией репозитория, выкладка в прод через один шлюз и слово владельца.
- Иззи (я) — карточки отелей, цены, данные.
