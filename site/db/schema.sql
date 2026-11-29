-- Схема БД для динамических данных витрины
-- Статические данные отелей (6824) — в dataset.json

-- Заявки туристов (сделка)
CREATE TABLE IF NOT EXISTS deals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    tourist_name TEXT NOT NULL,
    tourist_phone TEXT NOT NULL,
    tourist_email TEXT,
    
    -- Параметры тура
    hotel_id INTEGER,  -- ссылка на отель из dataset.json
    country TEXT,
    city_from TEXT,
    adults INTEGER DEFAULT 2,
    children INTEGER DEFAULT 0,
    nights INTEGER,
    date_from TEXT,
    
    -- Цена туристу
    price_total REAL,
    currency TEXT DEFAULT 'RUB',
    
    -- B2B правда-матка (скрыта от туриста)
    price_purchase REAL,      -- закупка у ТО
    price_commission REAL,    -- комиссия агента
    price_markup REAL,        -- накрутка
    margin REAL,              -- маржа
    operator TEXT,            -- туроператор
    
    -- Статус
    status TEXT DEFAULT 'new',  -- new, confirmed, paid, cancelled
    
    -- Автор операции (сотрудник)
    created_by TEXT,
    
    -- Финансовые условия (всегда видны туристу)
    prepay_percent INTEGER DEFAULT 20,
    prepay_days INTEGER DEFAULT 3,
    full_payment_days INTEGER DEFAULT 14,
    
    -- Штрафы (пп.8 ПП РФ №1852, ст.32 ЗоЗПП)
    cancellation_terms TEXT  -- JSON: [{days_before: 30, penalty_percent: 10}, ...]
);

-- Новости (SEO-трафик)
CREATE TABLE IF NOT EXISTS news (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    published_at TIMESTAMP,
    slug TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    lead TEXT,
    body TEXT NOT NULL,
    cover_url TEXT,
    
    -- SEO
    meta_title TEXT,
    meta_description TEXT,
    
    -- Категория (страна/тема)
    category TEXT,
    tags TEXT,  -- JSON массив
    
    -- Автор
    author TEXT,
    
    -- Статус
    is_published INTEGER DEFAULT 0
);

-- Пользователи B2B (сотрудники)
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    
    -- Роль
    role TEXT DEFAULT 'agent',  -- agent, manager, admin
    
    -- Доступ к правде-матке
    b2b_access INTEGER DEFAULT 1,
    
    -- Контакты
    full_name TEXT,
    email TEXT,
    phone TEXT,
    
    is_active INTEGER DEFAULT 1
);

-- Индексы для поиска
CREATE INDEX IF NOT EXISTS idx_deals_created_at ON deals(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_deals_status ON deals(status);
CREATE INDEX IF NOT EXISTS idx_deals_hotel_id ON deals(hotel_id);
CREATE INDEX IF NOT EXISTS idx_news_published_at ON news(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_news_slug ON news(slug);
CREATE INDEX IF NOT EXISTS idx_news_category ON news(category);
