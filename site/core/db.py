# SQLite для динамики: новости, пользователи, заявки, B2B-условия.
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
'''


@contextmanager
def connect():
    # Новое соединение на запрос: SQLite дешёвый, а потоки uvicorn не делят соединения
    con = sqlite3.connect(config.DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    con.execute('PRAGMA journal_mode=WAL')
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init_db():
    # Идемпотентно: можно звать при каждом старте
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as con:
        con.executescript(SCHEMA)
