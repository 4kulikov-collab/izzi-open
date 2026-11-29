# SQLite для динамики: новости, пользователи, заявки, B2B-условия, кабинеты, журнал действий, клики.
# Отели лежат в dataset.json и в БД не дублируются.
import sqlite3
from contextlib import contextmanager

import config

SCHEMA = '''
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'manager',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS news (
  id INTEGER PRIMARY KEY,
  slug TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  lead TEXT NOT NULL DEFAULT '',
  body_html TEXT NOT NULL DEFAULT '',
  tags TEXT NOT NULL DEFAULT '',
  published_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_news_pub ON news(published_at);
CREATE TABLE IF NOT EXISTS leads (
  id INTEGER PRIMARY KEY,
  module TEXT NOT NULL,
  ref TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL,
  phone TEXT NOT NULL,
  comment TEXT NOT NULL DEFAULT '',
  payload TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'new',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status, created_at);
CREATE INDEX IF NOT EXISTS idx_leads_module ON leads(module, created_at);
CREATE TABLE IF NOT EXISTS b2b_terms (
  module TEXT NOT NULL,
  ref TEXT NOT NULL,
  buy_eur REAL NOT NULL,
  agent_commission_pct REAL NOT NULL DEFAULT 7,
  markup_pct REAL NOT NULL DEFAULT 15,
  note TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (module, ref)
);

-- Проход C. Всё ниже — новые таблицы, существующие не меняются, поэтому ALTER не нужен.

-- Личная ссылка туриста. Одна строка на заявку; несколько заявок одного человека делят один токен.
-- Токен: 32 hex (128 бит случайности), по нему открывается /my/<token>.
CREATE TABLE IF NOT EXISTS lead_tokens (
  lead_id INTEGER PRIMARY KEY REFERENCES leads(id) ON DELETE CASCADE,
  token TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_lead_tokens_token ON lead_tokens(token);

-- Переписка по заявке. kind: client — написал турист, reply — ответ менеджера (турист видит),
-- note — внутренняя заметка менеджера (турист НЕ видит, в /my не выбирается).
CREATE TABLE IF NOT EXISTS lead_messages (
  id INTEGER PRIMARY KEY,
  lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK (kind IN ('client', 'reply', 'note')),
  author TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_lead_messages_lead ON lead_messages(lead_id, id);

-- Журнал действий сотрудников: кто, что, когда. Строки только добавляются.
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY,
  user_id INTEGER,
  username TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL,
  target TEXT NOT NULL DEFAULT '',
  detail TEXT NOT NULL DEFAULT '',
  ip TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit(created_at);

-- Клики по рекламным ссылкам /go. IP не храним: для статистики он не нужен.
CREATE TABLE IF NOT EXISTS clicks (
  id INTEGER PRIMARY KEY,
  path TEXT NOT NULL,
  query TEXT NOT NULL DEFAULT '',
  target TEXT NOT NULL DEFAULT '',
  referer TEXT NOT NULL DEFAULT '',
  ua TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_clicks_created ON clicks(created_at);
'''


@contextmanager
def connect():
    # Новое соединение на запрос: SQLite дешёвый, а потоки uvicorn не делят соединения
    con = sqlite3.connect(config.DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    con.execute('PRAGMA journal_mode=WAL')
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init_db():
    # Идемпотентно: можно звать при каждом старте. Новые таблицы создаются здесь же.
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as con:
        con.executescript(SCHEMA)


def audit(con, user: dict | None, action: str, target: str = '', detail: str = '', ip: str = '') -> None:
    # Запись в журнал действий. Вызывается в той же транзакции, что и само действие:
    # либо записано и действие, и строка журнала, либо ничего.
    # Пароли, закупочные секреты поставщиков и тексты писем сюда не кладём — только факт и короткое описание.
    con.execute(
        'INSERT INTO audit (user_id, username, action, target, detail, ip) VALUES (?,?,?,?,?,?)',
        (user['id'] if user else None, (user['username'] if user else '')[:80],
         action[:60], target[:120], detail[:500], ip[:60]),
    )


def log_click(path: str, query: str, target: str, referer: str, ua: str) -> None:
    # Один клик по /go. Длины обрезаем: заголовки приходят от клиента и могут быть любыми.
    with connect() as con:
        con.execute(
            'INSERT INTO clicks (path, query, target, referer, ua) VALUES (?,?,?,?,?)',
            (path[:200], query[:300], target[:500], referer[:300], ua[:200]),
        )
