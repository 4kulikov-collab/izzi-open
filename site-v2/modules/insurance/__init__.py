# Модуль «Страховка» — пример расширения без правки ядра.
# Вся услуга лежит в этой папке: объявление (этот файл), маршруты (routes.py), шаблон (templates/).
# Удалите папку — страховка исчезнет с сайта, остальное продолжит работать.
#
# Что читает ядро:
#   router   — маршруты модуля (app.include_router)
#   order    — место среди модулей
#   sitemap  — список страниц для sitemap.xml
#   search   — данные для вкладки на /search
#   SERVICES — запись в каталоге услуг: по ней POST /lead принимает source=service-insurance,
#              а страховка попадает в списки «Другие услуги» и в форму личного кабинета
# title, nav и tabs — объявление для навигации и полосы вкладок поиска. Их имена нужно сверить
# с core/registry.py и core/search.py: если реестр ждёт другие имена, переименуйте здесь, ядро не трогайте.
import config

from .routes import router

order = 60
title = 'Страховка'
nav = {'title': 'Страховка', 'href': '/insurance', 'order': 60}
tabs = [{'key': 'insurance', 'title': 'Страховка', 'status': 'live', 'order': 60}]

SERVICES = {
    'insurance': {
        'title': 'Страховка',
        'order': 60,
        'short': 'Медицинская страховка для поездки и страховка от невыезда.',
        'href': '/insurance',   # у услуги своя страница, /service/insurance перенаправит сюда
    },
}


def sitemap():
    return [(config.SITE_URL + '/insurance', '')]


def search(key, params):
    # Онлайн-поиска полисов нет, и мы этого не скрываем: вкладка ведёт на страницу с заявкой.
    return {
        'insurance': {
            'title': 'Страховка',
            'note': 'Полисы подбираем вручную. Онлайн-цены появятся после подключения страховой компании.',
            'href': '/insurance',
        },
    }
