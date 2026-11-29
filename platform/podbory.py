"""Подборки менеджеров: хранение, подтяжка данных отеля, ссылки на букинг и Яндекс.

Зачем отдельный модуль: страница подборки раньше была одноразовым HTML-файлом без записи
в базу — кто собрал, для какого клиента и когда, не знал никто, а фото и описания отелей
приходили только со страницы оператора (и почти всегда пустыми). Здесь:

* `save()` — журнал подборок: автор (по ключу), клиент и телефон, время, ссылка, архив;
* `lookup_hotel()` — находит отель в нашем справочнике (28 800 шт.) и отдаёт фото, описание,
  звёзды, курорт, рейтинг и расстояние до моря;
* `booking_url()` / `search_url()` — куда ведёт клик по названию отеля.

Правило ссылок (владелец, 23.11.2026): название отеля ведёт на Booking.com; если отеля там
нет — на поиск Яндекса. Наличие на Booking хранится в `hotels.booking_ok`
(1 — есть, 0 — нет, NULL — не проверяли; до проверки ведём на Booking).
"""
import json
import os
import re
import sqlite3
import time

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("PLATFORM_DB", os.path.join(BASE, "platform.db"))
SITE = os.environ.get("IZZI_SITE", "https://izzitravel.ru")

SCHEMA = """
CREATE TABLE IF NOT EXISTS podbory (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pid TEXT NOT NULL UNIQUE,
  tenant_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  author TEXT,
  client_name TEXT,
  client_phone TEXT,
  title TEXT,
  hotels_count INTEGER DEFAULT 0,
  total_price INTEGER DEFAULT 0,
  markup INTEGER DEFAULT 0,
  style TEXT,
  url TEXT,
  archived INTEGER DEFAULT 0,
  manager_name TEXT,
  manager_photo TEXT,
  manager_role TEXT,
  manager_phone TEXT,
  manager_tg TEXT
);
CREATE INDEX IF NOT EXISTS idx_podbory_author ON podbory(author);
CREATE INDEX IF NOT EXISTS idx_podbory_client ON podbory(client_name);
"""


def connect():
    con = sqlite3.connect(DB_PATH, timeout=20)
    con.row_factory = sqlite3.Row
    return con


def init():
    con = connect()
    with con:
        con.executescript(SCHEMA)
        cols = [r[1] for r in con.execute("PRAGMA table_info(hotels)")]
        if "booking_ok" not in cols:
            con.execute("ALTER TABLE hotels ADD COLUMN booking_ok INTEGER")
        # Профиль менеджера на странице подборки (владелец 25.11.2026):
        # фото, роль и контакт храним рядом с подборкой, чтобы страницу можно было пересобрать.
        have = [r[1] for r in con.execute("PRAGMA table_info(podbory)")]
        for col in ("manager_name", "manager_photo", "manager_role", "manager_phone", "manager_tg"):
            if col not in have:
                con.execute(f"ALTER TABLE podbory ADD COLUMN {col} TEXT")
    con.close()


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ─── журнал подборок ────────────────────────────────────────────────────────

def save(pid, tenant_id, author, client_name, client_phone, title, hotels_count,
         total_price, markup, style, manager=None, manager_photo=None,
         manager_role=None, manager_phone=None, manager_tg=None):
    """Пишет подборку в журнал. Повторный вызов с тем же pid — обновляет запись."""
    init()
    con = connect()
    with con:
        con.execute(
            "INSERT INTO podbory(pid, tenant_id, created_at, author, client_name, client_phone,"
            " title, hotels_count, total_price, markup, style, url,"
            " manager_name, manager_photo, manager_role, manager_phone, manager_tg)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(pid) DO UPDATE SET client_name=excluded.client_name,"
            " client_phone=excluded.client_phone, title=excluded.title,"
            " hotels_count=excluded.hotels_count, total_price=excluded.total_price,"
            " markup=excluded.markup, style=excluded.style,"
            " manager_name=excluded.manager_name, manager_photo=excluded.manager_photo,"
            " manager_role=excluded.manager_role, manager_phone=excluded.manager_phone,"
            " manager_tg=excluded.manager_tg",
            (pid, tenant_id, now(), (author or "").strip(), (client_name or "").strip(),
             normalize_phone(client_phone), (title or "").strip(), int(hotels_count or 0),
             int(total_price or 0), int(markup or 0), style, f"/p/{pid}",
             (manager or "").strip() or None, (manager_photo or "").strip() or None,
             (manager_role or "").strip() or None, (manager_phone or "").strip() or None,
             (manager_tg or "").strip() or None),
        )
    con.close()
    return get(pid)


def get(pid):
    init()
    con = connect()
    row = con.execute("SELECT * FROM podbory WHERE pid=?", (pid,)).fetchone()
    con.close()
    return dict(row) if row else None


def listing(author=None, q=None, archived=0, limit=200):
    """Список подборок: по автору (если задан), поиском по клиенту/телефону/названию."""
    init()
    sql = "SELECT * FROM podbory WHERE archived=?"
    args = [1 if archived else 0]
    if author:
        sql += " AND lower(author)=lower(?)"
        args.append(author.strip())
    if q:
        sql += (" AND (lower(coalesce(client_name,'')) LIKE ? OR coalesce(client_phone,'') LIKE ?"
                " OR lower(coalesce(title,'')) LIKE ?)")
        like = f"%{q.strip().lower()}%"
        args += [like, f"%{re.sub(r'[^0-9+]', '', q)}%", like]
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    con = connect()
    rows = [dict(r) for r in con.execute(sql, args)]
    con.close()
    return rows


def archive(pid, flag=True):
    init()
    con = connect()
    with con:
        con.execute("UPDATE podbory SET archived=? WHERE pid=?", (1 if flag else 0, pid))
    con.close()
    return get(pid)


def authors():
    init()
    con = connect()
    rows = [dict(r) for r in con.execute(
        "SELECT author, count(*) n, max(created_at) last FROM podbory"
        " WHERE coalesce(author,'')<>'' GROUP BY author ORDER BY n DESC")]
    con.close()
    return rows


def normalize_phone(v):
    """Телефон в один вид для поиска: +7XXXXXXXXXX, иначе как есть."""
    s = re.sub(r"[^\d+]", "", str(v or ""))
    if len(re.sub(r"\D", "", s)) == 11 and s.startswith(("8", "7")):
        return "+7" + re.sub(r"\D", "", s)[1:]
    if len(re.sub(r"\D", "", s)) == 10:
        return "+7" + re.sub(r"\D", "", s)
    return s


# ─── поиск отеля в справочнике ──────────────────────────────────────────────

_STOP = {"hotel", "hotels", "отель", "отеля", "resort", "spa", "the", "and", "by", "club",
         "beach", "aqua", "aquapark", "park", "&", "-", "the"}
_index_cache = {}


def _norm(name):
    s = str(name or "").lower().replace("ё", "е")
    s = re.sub(r"[«»\"'`(),./\\|:;!?*+]", " ", s)
    words = [w for w in s.split() if w and w not in _STOP]
    return " ".join(words)


def _index(tenant_id):
    """Нормализованный индекс названий — один раз на процесс (28 800 строк ≈ 4 МБ)."""
    key = tenant_id
    if key in _index_cache:
        return _index_cache[key]
    init()
    con = connect()
    rows = con.execute(
        "SELECT id, tv_hotel_id, slug, name, country, region, subregion, stars, media,"
        " sletat_photos, sletat_hotel_id, sletat_name, description, short_desc, rating,"
        " sea_distance, booking_ok, address, rooms_count, photos_count"
        " FROM hotels WHERE tenant_id=?",
        (tenant_id,))
    idx = {}
    by_id = {}
    # В справочнике есть дубли одного отеля: у одной строки фото нет, у другой 30 кадров.
    # Раньше брали первую попавшуюся — отсюда пустые плитки (жалоба 24.11.2026).
    for r in rows:
        d = dict(r)
        k = _norm(d["name"])
        prev = idx.get(k)
        if prev is None:
            idx[k] = d
        else:
            fast = dict(prev)
            for f in ("media", "sletat_photos", "sletat_hotel_id", "description", "short_desc",
                      "rating", "sea_distance", "subregion", "address", "rooms_count"):
                if not fast.get(f) and d.get(f):
                    fast[f] = d[f]
            if _photo_score(best_photos(prev, 1)[0] if best_photos(prev, 1) else "") < \
                    _photo_score(best_photos(d, 1)[0] if best_photos(d, 1) else ""):
                for f in ("media", "sletat_photos", "sletat_hotel_id"):
                    if d.get(f):
                        fast[f] = d[f]
            idx[k] = fast
        if d.get("tv_hotel_id"):
            by_id[str(d["tv_hotel_id"])] = d
    con.close()
    _index_cache[key] = (idx, by_id)
    return _index_cache[key]


def _photo_score(url):
    """Качество фото по адресу: у «слетата» кадры 1000px, у турвизора в main400 — 400px.

    Раньше брали первое поле media как есть, и в подборку попадало мыло 400×267 —
    владелец сказал «фото отстой» (24.11.2026). Теперь крупный кадр выигрывает.
    """
    u = str(url or "")
    if not u:
        return 0
    if "sletat.ru/i/p/" in u:
        return 3
    if "tourvisor" in u and "main400" in u:
        return 1
    if "tourvisor" in u:
        return 2
    return 2


_RANK_CACHE = {}


def ranked_photos(hotel_id, limit=6):
    """Обложка из таблицы оценённых фото: там отмечено, какой кадр главный.

    Просто «первое фото слетата» часто оказывается небом или пустым пляжем —
    владелец сказал «фото отстой» (24.11.2026). В hotel_photos_ranked лежит
    cover_score и метка is_cover, их и берём.
    """
    if not hotel_id:
        return []
    key = (int(hotel_id), int(limit))
    if key in _RANK_CACHE:
        return _RANK_CACHE[key]
    con = sqlite3.connect(DB_PATH)
    try:
        rows = con.execute(
            "SELECT url FROM hotel_photos_ranked WHERE hotel_id=?"
            " ORDER BY is_cover DESC, cover_score DESC, n ASC LIMIT ?",
            (int(hotel_id), int(limit))).fetchall()
    except sqlite3.Error:
        rows = []
    con.close()
    out = [str(r[0]) for r in rows if str(r[0] or "").startswith("http")]
    _RANK_CACHE[key] = out
    return out


def best_photos(d, limit=3):
    """До `limit` фото отеля: сначала оценённая обложка, потом крупные кадры."""
    urls = list(ranked_photos(d.get("id"), limit))
    ranked = bool(urls)
    for field in ("media", "sletat_photos"):
        raw = d.get(field)
        if not raw:
            continue
        arr = raw
        if isinstance(raw, str):
            txt = raw.strip()
            if txt.startswith(("http://", "https://", "/")):
                arr = [txt]
            else:
                try:
                    arr = json.loads(txt)
                except Exception:
                    arr = []
        if not isinstance(arr, list):
            continue
        for u in arr:
            u = str(u or "").strip()
            if not u.startswith(("http://", "https://", "/")):
                continue
            if u.startswith("/"):
                u = SITE.rstrip("/") + u
            if u not in urls:
                urls.append(u)
    if not ranked:
        urls.sort(key=_photo_score, reverse=True)
    return urls[:limit]


def _media_first(d):
    best = best_photos(d, 1)
    if best:
        return best[0]
    media = d.get("media")
    if not media:
        return ""
    if isinstance(media, str):
        s = media.strip()
        # media бывает и голой ссылкой, и JSON-массивом: без этого фото терялись
        if s.startswith(("http://", "https://", "/")):
            return SITE.rstrip("/") + s if s.startswith("/") else s
        try:
            arr = json.loads(s)
        except Exception:
            return ""
    else:
        arr = media
    if not isinstance(arr, list) or not arr:
        return ""
    url = str(arr[0] or "")
    if url.startswith("/"):
        url = SITE.rstrip("/") + url
    return url


def lookup_hotel(tenant_id, name, region="", slug="", tv_id=None):
    """Отель из справочника по названию. Нет в своём справочнике — смотрим общий.

    У турагентства в справочнике десятки «своих» отелей, а подборку менеджер собирает
    из любого отеля оператора. Без второго прохода по общему справочнику (turmarket)
    половина карточек оставалась без фото и описания.
    """
    d = _lookup_in(tenant_id, name, region, slug, tv_id)
    if d and best_photos(d, 1):
        return d
    if tenant_id != "turmarket":
        alt = _lookup_in("turmarket", name, region, slug, tv_id)
        if alt and (not d or best_photos(alt, 1)):
            return alt
    return d


def _lookup_in(tenant_id, name, region="", slug="", tv_id=None):
    idx, by_id = _index(tenant_id)
    if not idx and not by_id:
        return None
    if tv_id and str(tv_id) in by_id:
        return by_id[str(tv_id)]
    if slug and str(slug).startswith("tv-") and str(slug)[3:] in by_id:
        return by_id[str(slug)[3:]]
    key = _norm(name)
    if key and key in idx:
        hit = idx[key]
        if best_photos(hit, 1):
            return hit
        # запись без фото — возможно, рядом в справочнике есть дубль с кадрами:
        # не возвращаем пустую плитку раньше времени
    # точного совпадения нет — ищем кандидатов, в названии которых есть ВСЕ слова запроса.
    # Иначе «Rixos Premium Belek» находил «Rixos Premium Dubai»: совпадал только префикс.
    if not key:
        return None
    words = set(key.split())
    region_l = str(region or "").lower().strip()
    cands = []
    for k, d in idx.items():
        kw = set(k.split())
        if not words.issubset(kw):
            continue
        cands.append((0 if (region_l and str(d.get("region") or "").lower() == region_l) else 1,
                      len(kw), d))
    if not cands:
        return None
    # Из подходящих записей берём ту, у которой есть фото: в справочнике дубли,
    # и без этого правила плитка оставалась пустой, хотя фото у отеля есть.
    cands.sort(key=lambda x: (x[0], 0 if best_photos(x[2], 1) else 1, x[1]))
    if len(cands) > 1 and cands[0][:2] == cands[1][:2]:
        # два разных отеля с одинаковым набором слов и оба без фото — угадывать нельзя
        return None
    return cands[0][2]


def enrich_item(tenant_id, item):
    """Дополняет строку подборки данными из справочника: фото, описание, звёзды, курорт."""
    d = lookup_hotel(tenant_id, item.get("name"), item.get("region"), item.get("slug"),
                     item.get("tv_hotel_id"))
    if not d:
        return item
    out = dict(item)
    out.setdefault("region", d.get("region") or "")
    if not out.get("region") and d.get("subregion"):
        out["region"] = d.get("subregion")
    if not out.get("country"):
        out["country"] = d.get("country") or ""
    if not out.get("stars"):
        out["stars"] = d.get("stars")
    media = out.get("media")
    empty_media = (not media) or (isinstance(media, str) and media.strip() in ("", "[]", "null"))
    photos = best_photos(d, 3)
    if photos and (empty_media or _photo_score(_media_first(out)) < _photo_score(photos[0])):
        # слабое фото оператора заменяем крупным кадром из справочника
        out["media"] = json.dumps(photos, ensure_ascii=False)
    if not out.get("image"):
        out["image"] = _media_first(d)
    if not out.get("desc"):
        desc = str(d.get("description") or "").strip()
        if desc:
            out["desc"] = clean_text(desc, 190)
    if not out.get("rating") and d.get("rating"):
        out["rating"] = d.get("rating")
    if not out.get("sea") and d.get("sea_distance"):
        out["sea"] = d.get("sea_distance")
    out["hotel_ref"] = d.get("slug") or ""
    out["booking_ok"] = d.get("booking_ok")
    return out


def clean_text(text, limit=190):
    """Описание отеля без markdown-разметки.

    В справочнике описания лежат с разметкой («## Расположение отеля», «**Пляж**»), и витрина
    показывала её клиенту как есть — решётки и звёздочки в тексте (замечание владельца 24.11.2026).
    Заголовки-строки без содержания после чистки не оставляем: остаётся обычный абзац.
    """
    t = str(text or "")
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    # Строку-заголовок убираем целиком: иначе «## Расположение отеля» приклеивалось
    # к первому предложению и карточка начиналась со служебной фразы.
    t = re.sub(r"^\s{0,3}#{1,6}[^\n]*$", "", t, flags=re.M)
    t = re.sub(r"^\s{0,3}[-*+]\s+", "", t, flags=re.M)
    t = re.sub(r"^\s{0,3}>\s*", "", t, flags=re.M)
    t = t.replace("**", "").replace("__", "").replace("`", "")
    t = re.sub(r"(?<!\w)[*_](\S[^*_]*)[*_](?!\w)", r"\1", t)
    t = re.sub(r"\s*\n\s*", " ", t)
    return cut_words(t, limit)


def cut_words(text, limit=190):
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(",.;:—- ") + "…"


# ─── ссылки: букинг, иначе Яндекс ───────────────────────────────────────────

def booking_url(name, region="", country="", checkin="", checkout="", adults=2):
    from urllib.parse import quote
    q = " ".join(x for x in [name, region, country] if x)
    url = f"https://www.booking.com/searchresults.ru.html?ss={quote(q)}&selected_currency=RUB"
    url += f"&group_adults={int(adults or 2)}&no_rooms=1&group_children=0"
    if checkin:
        url += f"&checkin={checkin}"
    if checkout:
        url += f"&checkout={checkout}"
    return url


def search_url(name, region="", country=""):
    from urllib.parse import quote
    q = " ".join(x for x in [name, region, country, "отель"] if x)
    return f"https://yandex.ru/search/?text={quote(q)}"


# Массовые курортные направления: такие отели почти всегда есть на Booking.
BOOKING_COUNTRIES = {"турция", "египет", "оаэ", "таиланд", "шри-ланка", "мальдивы", "кипр",
                     "греция", "испания", "италия", "тунис", "вьетнам", "индонезия", "абхазия"}


def on_booking(item):
    """Есть ли отель на Booking: 1 — да, 0 — нет, None — не знаем.

    Автопроверку делать нечем: страница поиска Booking с сервера не открывается (белый экран /
    бот-стена), автокомплит отдаёт 404. Поэтому правилом: массовый курортный отель от 3★ — Booking,
    мелкий гостевой дом, апартаменты и всё вне курортных стран — поиск Яндекса. Живое значение
    в hotels.booking_ok (1/0) главнее правила: его можно проставить руками, когда менеджер проверил.
    """
    if item.get("booking_ok") in (0, 1):
        return int(item["booking_ok"])
    country = str(item.get("country") or "").strip().lower()
    stars = item.get("stars") or 0
    try:
        stars = int(stars)
    except (TypeError, ValueError):
        stars = 0
    name = str(item.get("name") or "").lower()
    small = any(w in name for w in ("guest house", "guesthouse", "apartment", "apartments", "хостел",
                                    "hostel", "villa ", "bungalow", "resort home"))
    if country in BOOKING_COUNTRIES and stars >= 3 and not small:
        return 1
    if country in BOOKING_COUNTRIES and stars == 0 and not small:
        return 1  # звёзд нет в справочнике, но это отель курортного направления
    return 0


def name_link(item):
    """Ссылка для названия отеля: Booking, если отель там есть; иначе поиск Яндекса."""
    if on_booking(item) == 1:
        return booking_url(item.get("name"), item.get("region"), item.get("country")), "booking"
    return search_url(item.get("name"), item.get("region"), item.get("country")), "yandex"


if __name__ == "__main__":
    import sys
    init()
    if len(sys.argv) > 1 and sys.argv[1] == "list":
        for r in listing(q=sys.argv[2] if len(sys.argv) > 2 else None):
            print(r["created_at"], "|", r["author"], "|", r["client_name"], "|",
                  r["client_phone"], "|", r["hotels_count"], "отелей |", r["pid"])
    elif len(sys.argv) > 1 and sys.argv[1] == "find":
        d = lookup_hotel("turmarket", " ".join(sys.argv[2:]))
        print(json.dumps({k: d[k] for k in ("name", "region", "stars", "media")} if d else None,
                         ensure_ascii=False, indent=1))
    else:
        print(__doc__)
