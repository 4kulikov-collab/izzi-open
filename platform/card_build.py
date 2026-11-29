#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Рыба карточки отеля по эталону amwaj-v3.

Каркас, стили и скрипты берутся из эталонной страницы
platform/templates/otel-card.html (принята владельцем 25.11.2026).
Меняются только данные отеля и палитра бренда. Разметка — те же классы,
поэтому карточка любого отеля выглядит как эталон, а не «примерно похоже».

    python3 platform/card_build.py --slug <slug> --brand izzi --out outbox/site/gen
    python3 platform/card_build.py --limit 4000 --brand izzi --out outbox/site/gen-all
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sqlite3
import price_blocks
from datetime import datetime
from pathlib import Path

BASE = Path("/opt/hermes-izzi")
DB = BASE / "platform/platform.db"
BRANDS = BASE / "platform/brands.json"
TEMPLATE = BASE / "platform/templates/otel-card.html"

TOPIC_TITLES = [
    ("pool", "Бассейны и аквапарк"),
    ("rest", "Рестораны и питание"),
    ("kids", "Детям"),
    ("beach", "Пляж и море"),
    ("room", "В номере и что платно"),
    ("night", "Вечером и развлечения"),
    ("trips", "Экскурсии и окрестности"),
]
TOPIC_MAP = dict(TOPIC_TITLES)


def esc(s):
    return html.escape(str(s or ""))


def brand(key):
    return json.loads(BRANDS.read_text(encoding="utf-8"))[key]


# ---------------------------------------------------------------- шаблон

def parts():
    src = TEMPLATE.read_text(encoding="utf-8")
    i_head = src.index('<div class="head">')
    i_modal = src.index('<div class="modal hide"')
    return {"top": src[:i_head], "tail": src[i_modal:]}


# ---------------------------------------------------------------- данные

def hotels(conn, slug=None, country=None, limit=None):
    sql = ("SELECT * FROM hotels h WHERE EXISTS(SELECT 1 FROM offers o WHERE o.hotel_id=h.id"
           " AND o.seen_at > datetime('now','-3 day') AND date_from >= date('now'))")
    a = []
    if slug:
        sql += " AND h.slug=?"; a.append(slug)
    if country:
        sql += " AND h.country=?"; a.append(country)
    if limit:
        sql += (" ORDER BY (SELECT MIN(price) FROM offers o3 WHERE o3.hotel_id=h.id"
                " AND o3.seen_at > datetime('now','-3 day') AND date_from >= date('now')) LIMIT ?"); a.append(limit)
    conn.row_factory = sqlite3.Row
    return conn.execute(sql, a).fetchall()


def photos(conn, hid, n=24):
    conn.row_factory = sqlite3.Row
    return [r["url"] for r in conn.execute(
        "SELECT url FROM hotel_photos_ranked WHERE hotel_id=?"
        " ORDER BY is_cover DESC, cover_score DESC LIMIT ?", (hid, n)).fetchall()]


def best(conn, hid):
    conn.row_factory = sqlite3.Row
    return conn.execute(
        "SELECT price,date_from,nights,meal,operator,city,pax FROM offers"
        " WHERE hotel_id=? AND seen_at > datetime('now','-3 day') AND date_from >= date('now')"
        " ORDER BY price ASC LIMIT 1", (hid,)).fetchone()


def offers_rows(conn, hid, n=8):
    conn.row_factory = sqlite3.Row
    return conn.execute(
        "SELECT price,date_from,nights,meal,operator,room,city FROM offers"
        " WHERE hotel_id=? AND seen_at > datetime('now','-3 day') AND date_from >= date('now')"
        " ORDER BY date_from, price LIMIT ?", (hid, n)).fetchall()


def norm_room(name):
    """«STANDARD DBL NOEXB ALL INCLUSIVE» и «Стандартный номер» — один номер."""
    s = str(name or "").lower()
    s = re.sub(r"[^а-яa-z0-9 ]", " ", s)
    s = re.sub(r"\b(all inclusive|все включено|noexb|no exb|dbl|twb|sgl|std|standard|стандартный)\b", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def rooms(conn, hid, n=8):
    conn.row_factory = sqlite3.Row
    raw = conn.execute(
        "SELECT room, MIN(price) p FROM offers WHERE hotel_id=?"
        " AND seen_at > datetime('now','-3 day') AND date_from >= date('now') AND room IS NOT NULL AND room!=''"
        " GROUP BY room ORDER BY p ASC LIMIT 60", (hid,)).fetchall()
    best = {}
    for r in raw:
        k = norm_room(r["room"]) or str(r["room"]).lower()
        if k not in best or r["p"] < best[k]["p"]:
            best[k] = {"room": short_name(str(r["room"]).strip()), "p": r["p"]}
    out = sorted(best.values(), key=lambda x: x["p"])[:n]
    return out


def tags(conn, hid, n=5):
    conn.row_factory = sqlite3.Row
    return [r["label"] for r in conn.execute(
        "SELECT i.label FROM hotel_tags t JOIN tag_info i ON i.tag=t.tag"
        " WHERE t.hotel_id=? ORDER BY t.score DESC LIMIT ?", (hid, n)).fetchall()]


def amenities(conn, hid):
    conn.row_factory = sqlite3.Row
    out = {}
    for r in conn.execute("SELECT category,item FROM hotel_amenities WHERE hotel_id=?"
                          " ORDER BY category LIMIT 48", (hid,)):
        out.setdefault(r["category"], []).append(r["item"])
    return out


def facts(conn, slug):
    try:
        conn.row_factory = sqlite3.Row
        return conn.execute("SELECT kind,text,author,topic,fact_date FROM expert_facts"
                            " WHERE hotel_slug=? ORDER BY kind,id LIMIT 12", (slug,)).fetchall()
    except sqlite3.Error:
        return []


def inspected(conn, hid, slug):
    conn.row_factory = sqlite3.Row
    try:
        r = conn.execute("SELECT famtrip_card FROM hotels WHERE id=?", (hid,)).fetchone()
        if r and str(r["famtrip_card"] or "").strip():
            return True
    except sqlite3.Error:
        pass
    try:
        return slug in json.loads((BASE / "platform/inspected.json").read_text(encoding="utf-8"))
    except Exception:
        return False


SMALL = {"de", "del", "la", "las", "el", "al", "and", "of", "the", "by", "ex"}


def clean_name(raw):
    """Имя из базы приходит КАПСОМ — приводим к виду эталона."""
    s = str(raw or "").strip()
    if not s:
        return ""
    if s.upper() == s:
        parts, out = s.split(), []
        for i, w in enumerate(parts):
            lw = w.lower()
            if lw in SMALL and i:
                out.append(lw); continue
            if len(w) <= 3 and not w.isalpha():
                out.append(w); continue
            if len(w) <= 2:
                out.append(w.upper()); continue
            out.append(w.capitalize())
        s = " ".join(out)
    return s


def short_name(raw):
    """«Amwaj Beach Club Abu Soma (ex. Pickalbatros…)» → «Amwaj Beach Club Abu Soma»."""
    s = clean_name(raw)
    s = re.sub(r"\s*\((?:ex\.?|бывш\.?)[^)]*\)", "", s, flags=re.I)
    s = re.sub(r"\s+[-–—]\s*(?:ex\.?|бывш\.?)[^,;]*$", "", s, flags=re.I)
    return s.strip() or clean_name(raw)


MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]


def mdate(iso, short=False):
    try:
        d = datetime.fromisoformat(str(iso)[:10])
        return f"{d.day:02d}.{d.month:02d}" if short else f"{d.day} {MONTHS[d.month - 1]}"
    except Exception:
        return ""



def pax_label(v):
    s = str(v or "2AD").upper().replace(" ", "")
    m = re.match(r"(\d+)AD(?:\+(\d+)CHD)?", s)
    if not m:
        return str(v)
    ad = int(m.group(1)); ch = int(m.group(2) or 0)
    out = f"{ad} взрослых"
    if ch == 1:
        out += " + 1 ребёнок"
    elif ch > 1:
        out += f" + {ch} " + ("ребёнка" if ch < 5 else "детей")
    return out


CITY_FROM = {"Москва": "Москвы", "Самара": "Самары", "Казань": "Казани",
             "Ульяновск": "Ульяновска", "Екатеринбург": "Екатеринбурга", "Тольятти": "Тольятти",
             "Саратов": "Саратова", "Уфа": "Уфы", "Пермь": "Перми", "Челябинск": "Челябинска",
             "Нижний Новгород": "Нижнего Новгорода", "Санкт-Петербург": "Санкт-Петербурга"}


def city_from(c):
    c = str(c or "Самара").strip()
    return CITY_FROM.get(c, c + "а" if c.endswith(("к", "г", "в", "н", "р", "д", "т", "с")) else c)


def money(v):
    try:
        return f"{int(v):,}".replace(",", " ")
    except Exception:
        return "0"


# ---------------------------------------------------------------- блоки

def block_head(h, ins):
    name = esc(short_name(h["name"]))
    full = esc(clean_name(h["name"]))
    st = "★" * int(h["stars"] or 0)
    area = (h["subregion"] or "").strip() or (h["region"] or "").strip()
    place = ", ".join(x for x in [area, h["country"]] if x)
    m = re.match(r"^(\d{1,4})", str(h["sea_distance"] or "").strip())
    if m:
        place += f" · до моря {m.group(1)} м"
    ins_html = ('<div class="inspect"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" '
                'stroke="currentColor" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round">'
                '<path d="M20 6 9 17l-5-5"/></svg>Проверено лично · ноябрь 2026</div>') if ins else ""
    return f'''<div class="head">
    <div>
      <h1 title="{full}">{name}<span class="stars">{st}</span></h1>
      <div class="place"><svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="#7f9aa4" stroke-width="2"
 style="vertical-align:-1px;margin-right:4px"><path d="M12 21s7-6.1 7-11a7 7 0 1 0-14 0c0 4.9 7 11 7 11z"/><circle cx="12" cy="10" r="2.5"/></svg>
      {esc(place)}</div>
      {ins_html}
    </div>
  </div>

  '''


STAMP = '''<svg class="stamp stamp-top" viewBox="0 0 130 130" role="img" aria-label="Проверено лично, ноябрь 2026">
   <defs><path id="stampArc" d="M16,65 a49,49 0 0 1 98,0" fill="none"/></defs>
   <circle cx="65" cy="65" r="61" fill="rgba(255,255,255,.88)" stroke="#c0392b" stroke-width="3"/>
   <circle cx="65" cy="65" r="54" fill="none" stroke="#c0392b" stroke-width="1.1" opacity=".6"/>
   <text font-size="9.6" font-weight="800" letter-spacing="1.6" fill="#c0392b" font-family="Arial,Helvetica,sans-serif"><textPath href="#stampArc" startOffset="50%" text-anchor="middle">ПРОВЕРЕНО ЛИЧНО</textPath></text>
   <text x="65" y="52" text-anchor="middle" font-size="9" font-weight="700" fill="#c0392b" font-family="Arial,Helvetica,sans-serif">ноябрь</text>
   <text x="65" y="76" text-anchor="middle" font-size="15" font-weight="800" fill="#c0392b" font-family="Arial,Helvetica,sans-serif">2026</text>
</svg>'''


def block_gal(ph, name, ins):
    if not ph:
        inner = ('<div class="cgi" style="display:flex;align-items:center;justify-content:center;'
                 'font-size:13px;color:#8b9aa6">Фото готовим</div>')
        cnt = 1
    else:
        first = (f'<div class="cgi" role="img" aria-label="{esc(name)}" style="background-image:url(\'{esc(ph[0])}\')">'
                 f'{STAMP if ins else ""}</div>')
        rest = "".join(
            f'<div class="cgi" role="img" aria-label="{esc(name)}, фото {i}" '
            f'style="background-image:url(\'{esc(u)}\')"></div>'
            for i, u in enumerate(ph[1:], start=2))
        inner = first + rest
        cnt = len(ph)
    return (f'<div class="cgal" id="cgal"><div class="cg-track" id="cgt">{inner}</div>'
            f'<span class="cg-count"><b id="cgnum">1</b> / {cnt}</span>'
            '<button type="button" class="cg-nav prev" id="cgp" aria-label="Назад">&#8249;</button>'
            '<button type="button" class="cg-nav next" id="cgn" aria-label="Вперёд">&#8250;</button></div>\n')


def block_galb(tg, sd):
    chips = list(tg)
    m = re.match(r"^(\d{1,4})", str(sd or "").strip())
    if m and int(m.group(1)) <= 250:
        chips.insert(0, f'Свой пляж {m.group(1)} м')
    if not chips:
        chips = ["Описание из базы", "Живые цены операторов"]
    return ('<div class="galb">' + "".join(f"<span>{esc(c)}</span>" for c in chips[:5])
            + '</div><div class="clb" id="clb" aria-hidden="true"></div>\n')


def nights_ru(n):
    """5 ночей · 2 ночи · 1 ночь — без «ноч.»."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return ""
    if n <= 0:
        return ""
    if n % 10 == 1 and n % 100 != 11:
        w = "ночь"
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        w = "ночи"
    else:
        w = "ночей"
    return "%d %s" % (n, w)


def block_pin(of):
    if not of:
        return ('<div class="pinstrip" id="pinstrip"><div class="pi"><span>Туры от</span>'
                '<b id="pinp">по запросу</b><em id="pins">свежих дат нет</em></div>'
                '<a class="pibtn" href="#ofr">Смотреть цены</a></div>\n')
    dur = nights_ru(of["nights"])
    tail = ("%s · " % dur if dur else "") + "вылет " + mdate(of["date_from"])
    return (f'<div class="pinstrip" id="pinstrip"><div class="pi"><span>Туры от</span>'
            f'<b id="pinp">{money(of["price"])} ₽</b><em id="pins">за двоих · {tail}</em>'
            f'</div><a class="pibtn" href="#ofr">Смотреть цены</a></div>\n')


def initials(b, n=2):
    if b.get("avatar"):
        return b["avatar"]
    t = (b.get("title") or "IZZI").replace("&", " ").replace("+", " ")
    parts = [x for x in t.split() if x and x[0].isalnum()]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return t[:n].upper()


def block_vcard(h, of, tg, b):
    desc = (h["expert_desc"] or h["short_desc"] or h["description"] or "").strip()
    sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+", desc) if x.strip()]
    take, size = [], 0
    for s in sents:
        if size + len(s) > 380 and take:
            break
        take.append(s); size += len(s)
    quote = " ".join(take).rstrip(" ,;:")
    if quote and not quote.endswith((".", "!", "?", "»")):
        quote += "."
    who = b.get("comment_label") or "Комментарий менеджера IzzI travel"
    labels = set(tg)
    good, bad = [], []
    if "с детьми" in labels:
        good.append("Семьям с детьми")
        bad.append("Тем, кто едет за тишиной без детей")
    if "аквапарк" in labels:
        good.append("Детям — аквапарк на территории")
    if "спа" in labels:
        good.append("Тем, кто едет за спа и восстановлением")
    if "ночная жизнь, тусовки" in labels:
        good.append("Тем, кто гуляет вечером")
        bad.append("Тем, кто ищет покой")
    if "без детей, 16+" in labels:
        good.append("Взрослым без детских криков")
        bad.append("Семьям с детьми")
    good = good or ["Тем, кто ищет море и понятную цену"]
    bad = bad or ["Тем, кто ждёт новый отель и сервис пятёрки"]
    if of:
        foot = (f'<div class="vfoot"><span><b>от {money(of["price"])} ₽</b> · за двоих, '
                f'{of["nights"] or 7} ночей, вылет из {esc(of["city"] or "Самары")}</span>'
                f'<button class="btn" onclick="openSearch(\'{esc(of["city"] or "Самара")}\','
                f'\'{int(of["price"])}\',\'{esc(of["city"] or "Самары")}\')">Хочу туда</button></div>')
    else:
        foot = ""
    if not quote:
        quote = "Разбираем отзывы и пишем честный комментарий — что хорошо, а за что не берём."
    return f'''<div class="vcard">
    <div class="vtop"><div class="vava">{esc(initials(b))}</div>
      <div><b>{esc(who)}</b> · по данным операторов, ноябрь 2026</div></div>
    <div class="vq">«{esc(quote)}»</div>
    <div class="vgrid">
      <div class="vitem vok"><b>Подойдёт</b>{esc("; ".join(good[:3]))}.</div>
      <div class="vitem vno"><b>Не подойдёт</b>{esc("; ".join(bad[:3]))}.</div>
    </div>
    {foot}
  </div>

'''


PAID_CATS = ("Здоровье и красота", "Спорт", "Услуги по чистке одежды", "Бизнес-услуги")


def _tiles(items, kind=""):
    """items: [(заголовок, текст)] -> плитки как в эталоне. kind: '', 'paid', 'wide'."""
    cls = "tile" + (" " + kind if kind else "")
    return "".join(f'<div class="{cls}"><b>{esc(t)}</b><div class="k">{esc(k)}</div></div>'
                   for t, k in items)


def _sec(title, inner):
    return ('<div class="acc"><div class="ac"><button type="button" class="ach">'
            f'{esc(title)}<i></i></button><div class="acb">{inner}</div></div></div>')


def _crumbs(rows):
    """Крошки-цитаты из отзывов — разметка ровно как в эталоне (.crumb/.ct/.cs)."""
    out = ""
    for r in rows or []:
        txt = (r["text"] or "").strip().strip("«»")
        if not txt:
            continue
        who = (r["author"] or "гость отеля").strip()
        try:
            when = (r["fact_date"] or "").strip()
        except (KeyError, IndexError):
            when = ""
        sign = who + (", " + when if when else "")
        out += ('<div class="crumb"><div class="ct">«%s»</div>'
                '<div class="cs">%s</div></div>' % (esc(txt), esc(sign)))
    return out


def intro_text(h, limit=260):
    """Короткое описание отеля — только законченные фразы.

    short_desc у источника обрезан ровно на 300 знаках посреди слова («…аэропорта»),
    поэтому если он не заканчивается точкой — собираем вступление из полного
    description: без markdown-заголовков и списков, до последней целой точки.
    """
    sub = (h["short_desc"] or "").strip()
    if sub and sub[-1:] in ".!?" and len(sub) <= 320:
        return sub
    src = (h["description"] or "").strip()
    if not src:
        return sub
    lines = []
    for ln in src.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#") or ln[:1] in ("•", "-", "*"):
            continue
        # строки-заголовки без точки («Расположение отеля») — не текст
        if len(ln) <= 60 and not re.search(r"[.!?]", ln):
            continue
        lines.append(ln)
    text = re.sub(r"\s+", " ", " ".join(lines)).strip()
    if not text:
        return ""
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    # фразы, вводящие список («Во всех номерах есть:»), обрывают мысль
    sents = [s for s in sents if not s.endswith(":")]
    # начинаем с расположения, а не с рекламной вставки движка
    for i, s in enumerate(sents):
        if re.search(r"расположен|находится|located", s, re.I):
            sents = sents[i:]
            break
    out = ""
    for s in sents:
        if out:
            if len(out) + 1 + len(s) > limit or out.count(". ") >= 3:
                break
            # «Для гостей работает бар. Для гостей работает ресторан.» — второй раз не берём
            if s.startswith("Для гостей работает") and "Для гостей работает" in out:
                continue
        elif len(s) > limit:
            cut = s[:limit]
            cut = cut.rsplit(",", 1)[0] if "," in cut else cut.rsplit(" ", 1)[0]
            return cut.rstrip(" ,;:") + "."
        if not out:
            out = s
        else:
            out += " " + s
    if out and out[-1] not in ".!?":
        out += "."
    return out


def block_ob(h, conn, facts_rows):
    """Шесть разделов ровно как на эталоне: Номера · Бассейны · Рестораны · Детям · Пляж · В номере."""
    out = ['<div class="ob"><div class="obh">Об отеле</div>']
    sub = intro_text(h)
    if sub:
        out.append(f'<div class="obsub">{esc(sub)}</div>')

    am = amenities(conn, h["id"])

    def cat(*names):
        res = []
        for n in names:
            res += list(am.get(n, []))
        return res

    by_topic = {}
    for r in facts_rows:
        k = (r["topic"] or "").strip().lower()
        if k in TOPIC_MAP:
            by_topic.setdefault(k, []).append(r)

    # 1. Номера
    rm = rooms(conn, h["id"])
    if rm:
        rows = "".join(f'<div class="room"><b>{esc(r["room"])}</b>'
                       f'<span>от {money(r["p"])} ₽</span></div>' for r in rm[:10])
        out.append(_sec("Номера", f'<div class="rooms">{rows}</div>'))

    # 2. Бассейны и аквапарк
    it = [(x, "Есть в отеле") for x in cat("Бассейн", "Отдых на воде")][:8]
    if it or by_topic.get("pool"):
        out.append(_sec("Бассейны и аквапарк",
                        f'<div class="tiles">{_tiles(it)}{_crumbs(by_topic.get("pool"))}</div>'))

    # 3. Рестораны и питание
    it = [(x, "Есть в отеле, уточняйте режим работы") for x in cat("Питание")][:8]
    tiles = _tiles(it)
    tiles += _crumbs(by_topic.get("rest"))
    if tiles:
        out.append(_sec("Рестораны и питание", f'<div class="tiles">{tiles}</div>'))

    # 4. Детям
    it = [(x, "Есть в отеле") for x in cat("Услуги для детей")][:8]
    if it or by_topic.get("kids"):
        out.append(_sec("Детям", f'<div class="tiles">{_tiles(it)}{_crumbs(by_topic.get("kids"))}</div>'))

    # 5. Пляж и море
    beach = cat("Пляжная линия", "Тип пляжа", "Пляж")
    tiles = ""
    dist = str(h["sea_distance"] or "").strip()
    head = cat("Пляжная линия")[0] if cat("Пляжная линия") else "Пляж отеля"
    tag = f' <span class="tag">{esc(dist)} м</span>' if dist and dist.isdigit() else ""
    tiles += f'<div class="tile"><b>{esc(head)}{tag}</b><div class="k">{esc(", ".join(cat("Тип пляжа", "Пляж")) or "Пляж отеля, зонты и лежаки")}</div></div>'
    tiles += _crumbs(by_topic.get("beach"))
    out.append(_sec("Пляж и море", f'<div class="tiles">{tiles}</div>'))

    # 6. В номере и что платно
    tiles = ""
    inn = cat("Удобства в номерах")
    if inn:
        tiles += f'<div class="tile"><b>В номере</b><div class="k">{esc(", ".join(inn[:12]))}</div></div>'
    free = cat("Интернет")
    if free:
        tiles += f'<div class="tile"><b>Бесплатно</b><div class="k">{esc(", ".join(free))}</div></div>'
    for n in PAID_CATS:
        items = am.get(n, [])
        if items:
            tiles += ('<div class="tile paid"><b>Обычно платно</b><div class="k">'
                      + esc(n.lower() + ": " + ", ".join(items[:6]))
                      + ' — уточняйте при заселении</div></div>')
    tiles += _crumbs(by_topic.get("room"))
    if tiles:
        out.append(_sec("В номере и что платно", f'<div class="tiles">{tiles}</div>'))

    out.append("</div>\n")
    return "".join(out)


def block_ofr(h, conn, of):
    """Блок цены — три блока (тур / что входит / когда дешевле), см. price_blocks."""
    import os
    if (os.environ.get("IZZI_PB") or "").lower() == "v11":
        try:
            import price_block_v11
            return price_block_v11.build(conn, h)
        except Exception:
            import traceback, sys
            traceback.print_exc(file=sys.stderr)
    try:
        return price_blocks.render(conn, h)
    except Exception:
        import traceback, sys
        traceback.print_exc(file=sys.stderr)
        return block_ofr_legacy(h, conn, of)


def block_ofr_legacy(h, conn, of):
    """Старый блок цен: .oc / .od / .op / .osteps / .olist."""
    css = (BASE / "platform/templates/ofr.css").read_text(encoding="utf-8")
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT price,date_from,nights,meal,operator,city,pax,room,airline,flight,times"
        " FROM offers WHERE hotel_id=? AND seen_at > datetime('now','-3 day') AND date_from >= date('now')"
        " ORDER BY price ASC LIMIT 400", (h["id"],)).fetchall()
    if not rows:
        return ('<div class="ofr" id="ofr"><style>' + css + '</style>'
                '<div class="oh"><b>Предложения</b><span>живых цен сейчас нет</span></div>'
                '<div class="oempty">Свежих дат нет — менеджер подберёт вручную.</div></div>\n')

    city = (of["city"] or "Самара") if of else "Самара"
    by_date = {}
    for r in rows:
        by_date.setdefault(str(r["date_from"])[:10], []).append(r)
    dates = sorted(by_date)[:14]

    od = ""
    for d, items in ((d, by_date[d]) for d in dates):
        cheap = min(items, key=lambda x: x["price"])
        od += (f'<button type="button" data-date="{d}"><b>{mdate(d, True)}</b>'
               f'<i>от {money(cheap["price"])}</i></button>')

    panels = ""
    for d in dates:
        items = sorted(by_date[d], key=lambda x: x["price"])
        top = items[0]
        meal, nights = top["meal"] or "", top["nights"] or 7
        flight = ""
        for r in items:
            if r["flight"] and r["airline"]:
                t = f' · {r["flight"]}'
                if r["times"]:
                    t += f' {r["times"]}'
                flight = f'Прямой перелёт{t}'
                break
        rooms = {}
        for r in items:
            if r["room"] and r["room"] not in rooms:
                rooms[r["room"]] = r["price"]
        room_rows = ""
        for i, (nm, pr) in enumerate(list(rooms.items())[:4]):
            delta = pr - top["price"]
            room_rows += (f'<div class="os{" pick" if i == 0 else ""}"><span title="{esc(nm)}">{esc(nm)}</span>'
                          f'<em>{money(pr)} ₽</em><i>{"в цене" if delta <= 0 else "+" + money(delta) + " ₽"}</i></div>')
        if not room_rows:
            room_rows = '<div class="os pick"><span>Номер по запросу</span><i>в цене</i></div>'
        lis = ""
        for r in items[:6]:
            lis += (f'<li><a href="#zayavka"><b>{money(r["price"])} ₽</b>'
                    f'<span>{esc(r["operator"] or "")} · {r["nights"] or 7} ноч. · '
                    f'{esc(r["meal"] or "")}{" · " + esc(r["room"]) if r["room"] else ""} · {esc(r["city"] or city)}</span>'
                    f'<u>подробнее →</u></a></li>')
        panels += f'''<div class="op" data-date="{d}" data-nights="{nights}">
<div class="obig"><i class="ofrom">от</i><b>{money(top["price"])} ₽</b><em>{pax_label(top["pax"])} · {nights} ноч. · вылет {mdate(d)}</em></div>
<div class="osteps">
<div class="ost"><b>Перелёт</b><div class="os pick"><span>{esc(flight or "Прямой перелёт из " + city_from(city))}</span><i>в цене</i></div></div>
<div class="ost"><b>Номер</b>{room_rows}</div>
<div class="ost"><b>Питание</b><div class="os pick"><span>{esc(meal or "по программе отеля")}</span><i>в цене</i></div></div>
</div>
<div class="onote">цена за {pax_label(top["pax"]).lower() if False else pax_label(top["pax"]).lower()}, с перелётом и трансфером · вариантов на дату: {len(items)}</div>
<ul class="olist" hidden>{lis}</ul>
<div class="opay"><b>Оплата</b><span>Предоплата от 30 %, остаток — не позднее 14 дней до вылета.</span><a href="#zayavka">Оставить заявку →</a></div>
<div class="obook"><a class="obtn" href="#" onclick="openLeadPicked('{esc(city)}','{int(top["price"])}','{esc(city)}');return false;">Забронировать</a><em>заявка без оплаты · подтверждение менеджера</em></div>
</div>
'''
    return f'''<div class="ofr" id="ofr" data-center="{dates[0]}"><style>{css}</style>
<div class="oh"><b>Предложения</b><span>живые цены операторов · прямые рейсы · проверено {datetime.now():%d.%m.%Y}</span></div>
<div class="oc"><button type="button" data-city="{esc(city)}">{esc(city)}</button></div>
<div class="opx"><button type="button" data-pax="2AD">2 взрослых</button></div>
<div class="oc-city" data-city="{esc(city)}" data-pax="2AD">
<div class="od">{od}</div>
{panels}
</div>
</div>
'''


def block_bottom(h, conn, facts_rows, of, b):
    """Хвост эталона: Где отель → Что ещё стоит знать → цитата → полоса с ценой."""
    out = []
    addr = (h["address"] or "").strip()
    geo = ", ".join(x for x in [(h["subregion"] or "").strip(), h["country"]] if x)
    if addr or geo:
        q = esc(addr or geo)
        mtext = esc(addr) if addr else esc(short_name(h["name"]) + ", " + geo)
        maphtml = (f'<iframe src="https://yandex.ru/map-widget/v1/?text={mtext}&z=13&lang=ru_RU"'
                   ' loading="lazy" title="Отель на карте"></iframe>')
        rows = ""
        if addr:
            rows += f'<div class="row">{q}</div>'
        if str(h["airport_km"] or "").strip():
            rows += f'<div class="row">До аэропорта — около {esc(h["airport_km"])} км, трансфер включён</div>'
        if geo:
            rows += f'<div class="row">{esc(geo)}</div>'
        if addr:
            rows += (f'<div class="row" style="padding-top:8px"><a class="morelink" '
                     f'href="https://yandex.ru/maps/?text={q}" target="_blank">Открыть в Яндекс.Картах</a></div>')
        out.append(f'<h2>Где отель</h2><div class="map">{maphtml}'
                   f'<div class="side"><b>{esc(short_name(h["name"]))}</b>{rows}</div></div>\n')

    adv = [r for r in facts_rows if (r["topic"] or "") in ("", "other") or r["topic"] is None]
    if adv:
        ps = "".join(f'<p>{esc(r["text"])}</p>' for r in adv[:3])
        out.append(f'<div class="mgr"><div class="who"><div class="ava">{esc(initials(b))}</div><div>'
                   '<b>Что ещё стоит знать до брони</b><div class="sub">Из разговоров с туристами '
                   'и с инспекции, ноябрь 2026 г.</div></div></div>' + ps + '</div>\n')

    gq = [r for r in facts_rows if r["kind"] == "guest" and r["text"]]
    if gq:
        r = gq[0]
        when = ""
        try:
            when = (r["fact_date"] or "").strip()
        except (KeyError, IndexError):
            pass
        out.append(f'<div class="quote">«{esc(r["text"]).strip("«»")}»'
                   f'<div class="sub" style="margin-top:8px;font-size:13px">'
                   f'{esc((r["author"] or "гость отеля") + (", " + when if when else ""))}</div></div>\n')

    if of:
        labs = set(tags(conn, h["id"], 8))
        who = []
        if "с детьми" in labs:
            who.append("семьям с детьми")
        if "спа" in labs:
            who.append("тем, кто едет за спа")
        if "ночная жизнь, тусовки" in labs:
            who.append("тем, кто гуляет вечером")
        if not who:
            who.append("тем, кто едет за морем и понятной ценой")
        out.append(f'''<div class="cta">
    <div>
      <div style="font-size:16px;font-weight:700">Подойдёт {esc(" и ".join(who))}</div>
      <div class="sub">Свободные даты — уточните у менеджера</div>
    </div>
    <div style="margin-left:auto;text-align:right">
      <div class="price">от {money(of["price"])} ₽</div>
      <button class="btn" onclick="openSearch('{esc(of["city"] or "Самара")}','{int(of["price"])}','{esc(city_from(of["city"] or "Самара"))}')">Хочу туда</button>
    </div>
  </div>
''')
    return "".join(out)


def block_footer(b):
    """Подвал бренда: телефон, почта, мессенджер, сайт. Меняется целиком от лейбла."""
    phone = (b.get("phone") or "").strip()
    email = (b.get("email") or "").strip()
    site = (b.get("site") or "").strip()
    ms = b.get("messengers") or {}
    parts = []
    if phone:
        parts.append(f'<a href="tel:{phone}" style="color:inherit;text-decoration:none">{esc(phone)}</a>')
    if email:
        parts.append(f'<a href="mailto:{email}" style="color:inherit;text-decoration:none">{esc(email)}</a>')
    if ms.get("telegram"):
        parts.append(f'<a href="{esc(ms["telegram"])}" target="_blank" style="color:inherit;text-decoration:none">Telegram</a>')
    if ms.get("whatsapp"):
        parts.append(f'<a href="{esc(ms["whatsapp"])}" target="_blank" style="color:inherit;text-decoration:none">WhatsApp</a>')
    if ms.get("max"):
        parts.append(f'<a href="{esc(ms["max"])}" target="_blank" style="color:inherit;text-decoration:none">MAX</a>')
    if site:
        parts.append(f'<a href="https://{esc(site)}" target="_blank" style="color:inherit;text-decoration:none">{esc(site)}</a>')
    line = ' · '.join(parts) if parts else "Контакты бренда не заданы"
    return ('<div class="blfoot"><div><b>' + esc(b.get("title") or "") + '</b>'
            + (' · ' + esc(b.get("legal")) if b.get("legal") else '') + '</div>'
            '<div class="row" style="margin-top:6px;font-size:13px">' + line + '</div>'
            '<div class="row" style="margin-top:4px;font-size:12px;opacity:.7">Данные и цены — по информации '
            'операторов на ' + "25.11.2026" + '. Бронирование подтверждает менеджер.</div></div>\n')


def block_tail(tail, h, of):
    t = tail
    d1 = mdate(of["date_from"]) if of else ""
    d2 = f'{of["nights"] or 7} ночей, вылет {d1}' if of else ""
    t = re.sub(r"window\.CARD_DATE='[^']*'", f"window.CARD_DATE='{d1}'", t)
    t = re.sub(r"window\.CARD_DATES='[^']*'", f"window.CARD_DATES='{d2}'", t)
    t = t.replace("Amwaj Beach Club · 2 взрослых, 7 ночей",
                  f'{esc(h["name"])[:40]} · 2 взрослых')
    return t


def recolor(top, b):
    c = b["colors"]
    root = ":root{" + ";".join(f"--{k}:{v}" for k, v in c.items()) + "}"
    top = re.sub(r":root\{[^}]*\}", root, top, count=1)
    top = top.replace('<div class="brand">IzzI travel</div>',
                      f'<div class="brand">{esc(b["title"])}</div>')
    return top


def build(conn, h, b, brand_key):
    p = parts()
    ins = inspected(conn, h["id"], h["slug"])
    of = price_blocks.default_offer(conn, h["id"]) or best(conn, h["id"])
    f = facts(conn, h["slug"])
    tg = tags(conn, h["id"])
    ph = photos(conn, h["id"])

    top = recolor(p["top"], b)
    geo = ", ".join(x for x in [h["region"], h["country"]] if x)
    loc = ", ".join(x for x in [(h["subregion"] or "").strip(), h["country"]] if x) or geo
    top = re.sub(r"<title>[^<]*</title>", f'<title>{esc(clean_name(h["name"]))} — {esc(loc)}</title>', top, count=1)

    body = (block_head(h, ins) + block_gal(ph, short_name(h["name"]), ins) + block_galb(tg, h["sea_distance"])
            + block_pin(of) + block_vcard(h, of, tg, b) + block_ob(h, conn, f)
            + block_ofr(h, conn, of) + block_bottom(h, conn, f, of, b))
    return top + body + "  </div>\n" + block_footer(b) + block_tail(p["tail"], h, of)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug")
    ap.add_argument("--country")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--brand", default="izzi")
    ap.add_argument("--out", default="outbox/site/gen")
    a = ap.parse_args()
    b = brand(a.brand)
    conn = sqlite3.connect(DB)
    rows = hotels(conn, a.slug, a.country, a.limit)
    if not rows:
        print("нет отелей по условию")
        return
    out = BASE / a.out
    made, seen = 0, set()
    for h in rows:
        if h["slug"] in seen:
            continue
        seen.add(h["slug"])
        page = build(conn, h, b, a.brand)
        d = out / f"{h['slug']}-{a.brand}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(page, encoding="utf-8")
        made += 1
    print(f"собрано: {made} · бренд {a.brand} · папка {out}")


if __name__ == "__main__":
    main()
