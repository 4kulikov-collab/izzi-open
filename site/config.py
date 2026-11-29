# Конфигурация движка. Имя бренда, контакты и цвета берутся из тенанта (data/tenants/<ключ>.json),
# движок один — хозяев много: новый арендатор = новый файл тенанта, код не правим.
import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / 'data' / 'dataset.json'          # каталог отелей, источник истины
DB_PATH = Path(os.environ.get('TH_DB', BASE_DIR / 'data' / 'platform.sqlite'))  # динамика
SECRET_FILE = BASE_DIR / 'data' / '.secret'             # ключ подписи сессий, создаётся при первом запуске

# --- Тенант (вайт-лейбл) ---
TENANT_KEY = os.environ.get("TH_TENANT", "site")
TENANTS_DIR = BASE_DIR / 'data' / 'tenants'

_TENANT_DEFAULT = {
    'brand': 'Турагентство',            # короткое имя в шапке и title
    'brand_legal': '',                  # юрлицо для подвала и договора
    'domain': 'localhost',
    'city': 'Самара',                   # город вылета по умолчанию
    'phone': '',
    'email': '',
    'accent': '#0f766e',                # основной цвет бренда
    'markup_pct': 0,                    # наценка арендатора, % (0 = считается в b2b_terms)
}


def _load_tenant() -> dict:
    # Файла нет — работаем на пустом каркасе, но с явным «Турагентство», а не с чужим брендом
    path = TENANTS_DIR / f'{TENANT_KEY}.json'
    data = {}
    if path.exists():
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    return {**_TENANT_DEFAULT, **data}


TENANT = _load_tenant()
SITE_NAME = TENANT['brand']
SITE_URL = os.environ.get('TH_SITE_URL', 'https://' + TENANT['domain'])

# Цены в датасете хранятся в рублях (поле price за весь тур), поэтому валюта витрины - RUB
CURRENCY = 'RUB'

# Условия, которые турист видит всегда (ПП РФ №1852 п.8, ст.32 ЗоЗПП)
PREPAY_PCT = 20          # предоплата, % от стоимости
PREPAY_DAYS = 3          # срок внесения предоплаты, рабочих дней
FULLPAY_DAYS = 14        # полная оплата не позднее, чем за N дней до вылета
EUR_RUB = float(os.environ.get('TH_EUR_RUB', 95))   # курс для пересчёта евро-услуг в рубли, задаётся при запуске
INSURANCE_EUR = 20       # страховка, евро на человека
VISA_EUR = 100           # виза, евро

PAGE_SIZE = 24           # карточек на страницу каталога
SESSION_TTL = 60 * 60 * 12   # жизнь сессии менеджера, секунд
