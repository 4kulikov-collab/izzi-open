"""Генератор лендингов кампании: JSON -> статика -> /l/<id>.

Правила (задача T011):
  * лендинг собирается из JSON целиком, вёрстку править не нужно;
  * два визуала: premium («редакционный», образец static/viz-editorial.html)
    и soft3d («мягкий объём», образец static/viz-soft3d.html);
  * бренд (имя, домен, телефон, адрес, цвета) берётся ТОЛЬКО из tenants.json —
    в JSON кампании эти поля запрещены, бренды не смешиваются;
  * отели либо явные (цена уже клиентская), либо ссылкой на slug из кеша
    этого же бренда (цена = оператор + наценка). Цену не выдумываем:
    нет цены — кампания не собирается, в ошибке указано, чего не хватает;
  * страница мобильная: одна колонка до 680px, ничего шире экрана.

Поля JSON кампании:
  tenant   (обязательно) id бренда из tenants.json
  country  (обязательно) страна подборки
  dates    (обязательно) {"from":"YYYY-MM-DD","to":"YYYY-MM-DD"} или
                          {"from":"YYYY-MM-DD","nights":N}
  offer    (обязательно) {"title": "...", "lead": "...", "eyebrow": "...",
                          "chips": ["..."], "price_note": "за двоих"}
  hotels   (обязательно) 4..6 записей:
             {"slug": "ajman-saray"}                     — из кеша бренда
             {"name":"...", "price":289400, "region":"...", "stars":5,
              "meal":"Всё включено", "nights":10, "image":"/static/img/...",
              "famtrip":true, "pros":["..."],
              "shorts":"video_d9ff45571618"}             — явно; shorts — имя
                          ролика из индекса шортсов, если привязку по отелю
                          в индексе не заполнили
  style    premium | soft3d | auto (auto: медиана цены >= 200000 -> premium)
  cta      текст кнопки (по умолчанию «Забронировать»)
  price_note  подпись к цене («за двоих»); можно задать в offer

В тексте заголовка [[вот так]] выделяется акцентная часть.
"""
import datetime as dt
import html
import json
import os
import re
import uuid

import core
import shorts

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE, "sites", "l")

STYLES = ("premium", "soft3d")
PREMIUM_FROM = 200000
MIN_HOTELS, MAX_HOTELS = 4, 6

MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня",
              "июля", "августа", "сентября", "октября", "ноября", "декабря"]

# поля бренда, которые нельзя переопределять из кампании
BRAND_ONLY = ("name", "domain", "phone", "address", "colors", "id", "logo")


class CampaignError(ValueError):
    """Кампания не собирается: список причин в .problems."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


def money(v):
    try:
        return f"{int(round(float(v))):,}".replace(",", " ") + " ₽"
    except (TypeError, ValueError):
        return "—"


def esc(s):
    return html.escape(str(s), quote=True)


def accent(text):
    """[[...]] -> акцентная часть, остальное экранируется."""
    parts = re.split(r"(\[\[.*?\]\])", str(text or ""))
    out = []
    for p in parts:
        if p.startswith("[[") and p.endswith("]]"):
            out.append(f'<em class="acc">{esc(p[2:-2])}</em>')
        else:
            out.append(esc(p))
    return "".join(out)


def _parse_date(s, field, problems):
    try:
        return dt.date.fromisoformat(str(s))
    except (TypeError, ValueError):
        problems.append(f"dates.{field}: нужна дата в формате YYYY-MM-DD, получено {s!r}")
        return None


def _norm_dates(d, problems):
    if not isinstance(d, dict):
        problems.append("dates: нужен объект {\"from\":\"YYYY-MM-DD\",\"to\":\"YYYY-MM-DD\"} или с nights")
        return None
    d_from = _parse_date(d.get("from"), "from", problems)
    d_to = _parse_date(d.get("to"), "to", problems) if d.get("to") else None
    nights = d.get("nights")
    if d_from is None:
        return None
    if d_to is None and nights is None:
        problems.append("dates: нужен либо \"to\", либо \"nights\"")
        return None
    if d_to is None:
        try:
            nights = int(nights)
        except (TypeError, ValueError):
            problems.append(f"dates.nights: нужно целое число, получено {nights!r}")
            return None
        if nights <= 0:
            problems.append("dates.nights: должно быть больше нуля")
            return None
        d_to = d_from + dt.timedelta(days=nights)
    if d_to < d_from:
        problems.append("dates: дата окончания раньше начала")
        return None
    nights = (d_to - d_from).days
    return {"from": d_from, "to": d_to, "nights": nights}


def _human_dates(d):
    a, b = d["from"], d["to"]
    if a.month == b.month and a.year == b.year:
        return f"{a.day}–{b.day} {MONTHS_GEN[b.month - 1]} {b.year}"
    if a.year == b.year:
        return (f"{a.day} {MONTHS_GEN[a.month - 1]} — "
                f"{b.day} {MONTHS_GEN[b.month - 1]} {b.year}")
    return (f"{a.day} {MONTHS_GEN[a.month - 1]} {a.year} — "
            f"{b.day} {MONTHS_GEN[b.month - 1]} {b.year}")


def _first_media(media):
    if not media:
        return ""
    try:
        arr = json.loads(media) if isinstance(media, str) else media
        return (arr[0] if arr else "") or ""
    except (ValueError, TypeError, IndexError):
        return ""


def _cache_hotel(tid, slug, problems):
    con = core.connect()
    row = con.execute("SELECT * FROM hotels WHERE tenant_id=? AND slug=?", (tid, slug)).fetchone()
    con.close()
    if not row:
        problems.append(f"hotels[{slug}]: в кеше бренда {tid} нет такого отеля")
        return None
    h = dict(row)
    off = core.current_offer(tid, h["id"]) or {}
    if not off.get("price"):
        problems.append(f"hotels[{slug}]: в кеше нет цены — цену не выдумываем, укажите price явно")
        return None
    return {
        "slug": h["slug"],
        "name": h["name"],
        "country": h.get("country") or "",
        "region": h.get("region") or "",
        "stars": h.get("stars"),
        "meal": off.get("meal") or "",
        "nights": off.get("nights"),
        "price_operator": off["price"],
        "seen_at": off.get("seen_at") or "",
        "stale": bool(off.get("stale")),
        "image": _first_media(h.get("media")),
        "famtrip": bool(h.get("famtrip_card")),
        "pros": [],
    }


def _explicit_hotel(raw, idx, problems):
    name = (raw.get("name") or "").strip()
    if not name:
        problems.append(f"hotels[{idx}]: нужен name (и slug для ссылки, если отель есть в кеше)")
        return None
    price = raw.get("price")
    if price in (None, ""):
        problems.append(f"hotels[{idx}] «{name}»: нет price — цену не выдумываем")
        return None
    try:
        price = int(price)
    except (TypeError, ValueError):
        problems.append(f"hotels[{idx}] «{name}»: price должно быть целым числом")
        return None
    if price <= 0:
        problems.append(f"hotels[{idx}] «{name}»: price должно быть больше нуля")
        return None
    stars = raw.get("stars")
    if stars not in (None, ""):
        try:
            stars = int(stars)
        except (TypeError, ValueError):
            problems.append(f"hotels[{idx}] «{name}»: stars должно быть числом")
            stars = None
    nights = raw.get("nights")
    if nights not in (None, ""):
        try:
            nights = int(nights)
        except (TypeError, ValueError):
            problems.append(f"hotels[{idx}] «{name}»: nights должно быть числом")
            nights = None
    return {
        "slug": (raw.get("slug") or "").strip() or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40],
        "name": name,
        "country": (raw.get("country") or "").strip(),
        "region": (raw.get("region") or "").strip(),
        "stars": stars,
        "meal": (raw.get("meal") or "").strip(),
        "nights": nights,
        "price": price,
        "price_operator": None,
        "seen_at": "",
        "stale": False,
        "image": (raw.get("image") or "").strip(),
        "famtrip": bool(raw.get("famtrip")),
        "shorts": (raw.get("shorts") or raw.get("video") or "").strip(),
        "pros": [str(p).strip() for p in (raw.get("pros") or []) if str(p).strip()][:4],
    }


def validate(campaign):
    """Проверяет JSON кампании. Возвращает нормализованный dict или бросает CampaignError."""
    problems = []
    if not isinstance(campaign, dict):
        raise CampaignError(["кампания: нужен JSON-объект"])

    extra = [k for k in campaign if k in BRAND_ONLY]
    if extra:
        problems.append("кампания не задаёт бренд: поля " + ", ".join(extra) +
                        " берутся только из tenants.json")

    tid = (campaign.get("tenant") or "").strip()
    if not tid:
        problems.append("tenant: обязателен (id бренда из tenants.json)")
        brand = None
    else:
        try:
            brand = core.tenant(tid)
        except KeyError:
            problems.append(f"tenant: нет бренда {tid!r} в tenants.json")
            brand = None

    country = (campaign.get("country") or "").strip()
    if not country:
        problems.append("country: обязательна страна подборки")

    dates = _norm_dates(campaign.get("dates"), problems)

    offer = campaign.get("offer")
    if not isinstance(offer, dict):
        problems.append("offer: нужен объект с title и lead")
        offer = {}
    if not (offer.get("title") or "").strip():
        problems.append("offer.title: обязателен")

    raw_hotels = campaign.get("hotels")
    if not isinstance(raw_hotels, list):
        problems.append("hotels: нужен список отелей")
        raw_hotels = []
    if raw_hotels and not (MIN_HOTELS <= len(raw_hotels) <= MAX_HOTELS):
        problems.append(f"hotels: нужно от {MIN_HOTELS} до {MAX_HOTELS} отелей, пришло {len(raw_hotels)}")

    hotels = []
    if brand is not None:
        markup = campaign.get("markup_pct")
        if markup is None:
            markup = brand.get("markup_pct", 0)
        try:
            markup = float(markup)
        except (TypeError, ValueError):
            problems.append("markup_pct: нужно число")
            markup = 0.0
        for idx, raw in enumerate(raw_hotels):
            if not isinstance(raw, dict):
                problems.append(f"hotels[{idx}]: нужен объект")
                continue
            slug = (raw.get("slug") or "").strip()
            is_cache_only = slug and not raw.get("name")
            if is_cache_only:
                h = _cache_hotel(tid, slug, problems)
                if h:
                    # ролик можно привязать прямо в кампании, если индекс не заполнен
                    h["shorts"] = (raw.get("shorts") or raw.get("video") or "").strip()
                    h["price"] = core.apply_markup(h.pop("price_operator"), markup)
                    hotels.append(h)
            else:
                h = _explicit_hotel(raw, idx, problems)
                if h:
                    hotels.append(h)

    # страна кампании и страна отеля не должны расходиться
    if country:
        for h in hotels:
            hc = (h.get("country") or "").strip()
            if hc and hc.lower() != country.lower():
                problems.append(f"hotels[{h['slug']}]: отель в стране «{hc}», а кампания про «{country}»")

    style = (campaign.get("style") or "auto").strip().lower()
    if style not in STYLES + ("auto",):
        problems.append(f"style: допустимо premium, soft3d или auto, получено {style!r}")
        style = "auto"
    if style == "auto":
        prices = sorted(h["price"] for h in hotels)
        median = prices[len(prices) // 2] if prices else 0
        style = "premium" if median >= PREMIUM_FROM else "soft3d"

    cta = (campaign.get("cta") or "Забронировать").strip() or "Забронировать"
    price_note = (campaign.get("price_note") or offer.get("price_note") or "").strip()

    if problems:
        raise CampaignError(problems)

    return {
        "tenant": tid,
        "brand": brand,
        "style": style,
        "country": country,
        "dates": dates,
        "dates_human": _human_dates(dates),
        "offer": {
            "title": offer.get("title", "").strip(),
            "lead": (offer.get("lead") or "").strip(),
            "eyebrow": (offer.get("eyebrow") or "").strip(),
            "chips": [str(c).strip() for c in (offer.get("chips") or []) if str(c).strip()][:4],
        },
        "hotels": hotels,
        "cta": cta,
        "price_note": price_note,
        "markup_pct": markup,
    }


# ---------------- вёрстка ----------------

BASE_CSS = """
*{box-sizing:border-box;margin:0;padding:0}
html,body{max-width:100%;overflow-x:hidden}
img{display:block;max-width:100%}
a{color:inherit;text-decoration:none}
.wrap{width:100%;max-width:100%;margin:0 auto;padding:0 18px}
.card,.body,h1,h2,p,.meta,.price{min-width:0;overflow-wrap:anywhere}
.chip,.pill,.cta,.foot,.eyebrow,.pros li,.link{min-width:0;max-width:100%;overflow-wrap:anywhere}
em.acc{font-style:normal}
"""

PREMIUM_CSS = """
body{background:#fbfbfc;color:#101418;font:16px/1.55 -apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased}
.wrap{max-width:760px}
header{display:flex;flex-wrap:wrap;gap:8px;justify-content:space-between;align-items:center;padding:20px 0;border-bottom:1px solid #e7eaee}
.logo{font-weight:700;letter-spacing:-.01em;font-size:16px}
header .dom{color:#6c7681;font-size:12px}
.hero{padding:32px 0 22px}
.eyebrow{font-size:11px;letter-spacing:.18em;text-transform:uppercase;color:#6c7681;margin-bottom:14px}
h1{font-size:clamp(28px,6vw,44px);line-height:1.08;letter-spacing:-.03em;font-weight:700;margin-bottom:14px}
h1 em.acc{font-style:italic;font-weight:400}
.lead{color:#3d4855;font-size:16.5px;max-width:52ch}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:18px}
.chip{border:1px solid #e7eaee;border-radius:999px;padding:7px 13px;font-size:12.5px;color:#3d4855;background:#fff}
.grid{display:grid;grid-template-columns:1fr;gap:30px;padding:18px 0 46px}
.card{border-top:1px solid #e7eaee;padding-top:16px}
.cover{aspect-ratio:4/3;overflow:hidden;border-radius:2px;background:#eef1f4;margin-bottom:14px}
.cover img{width:100%;height:100%;object-fit:cover}
.cover.empty{display:flex;align-items:center;justify-content:center;color:#9aa4ae;font-size:12px;letter-spacing:.06em;text-transform:uppercase}
h2{font-size:19px;letter-spacing:-.01em;font-weight:650;line-height:1.25}
.meta{color:#6c7681;font-size:13px;margin-top:4px}
.pros{list-style:none;margin-top:10px;color:#3d4855;font-size:13px}
.pros li{padding-left:12px;position:relative}
.pros li:before{content:"—";position:absolute;left:0;color:#9aa4ae}
.price{font-size:17px;margin-top:12px;font-weight:600}
.price span{color:#6c7681;font-weight:400;font-size:13px}
.link{display:inline-block;margin-top:10px;color:@ACCENT@;font-size:14px;border-bottom:1px solid currentColor}
.foot{border-top:1px solid #e7eaee;padding:22px 0 44px;color:#6c7681;font-size:12.5px;line-height:1.7}
@media(min-width:680px){.grid{grid-template-columns:1fr 1fr;gap:34px}}
"""

SOFT3D_CSS = """
body{background:linear-gradient(180deg,#f4f8fb 0%,#eef3f8 100%);color:@TEXT@;font:16px/1.5 -apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased}
.wrap{max-width:820px}
header{padding:18px 0;display:flex;flex-wrap:wrap;gap:8px;justify-content:space-between;align-items:center}
.logo{font-weight:800;letter-spacing:-.02em;font-size:17px}
.logo b{color:@ACCENT@}
.pill{background:#fff;border-radius:999px;padding:8px 14px;font-size:12px;color:#77879a;box-shadow:0 6px 18px rgba(18,32,43,.08)}
.hero{padding:24px 0 4px}
h1{font-size:clamp(28px,6.5vw,44px);line-height:1.05;letter-spacing:-.035em;font-weight:800;margin-bottom:12px}
h1 em.acc{font-style:normal;color:@ACCENT@}
.lead{color:#4d5f70;font-size:16px;max-width:50ch;margin-bottom:18px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:18px}
.chip{background:#fff;border-radius:999px;padding:8px 14px;font-size:12.5px;color:#41566a;box-shadow:0 6px 16px rgba(18,32,43,.07)}
.grid{display:grid;grid-template-columns:1fr;gap:20px;padding:8px 0 40px}
.card{background:#fff;border-radius:26px;overflow:hidden;box-shadow:0 22px 48px rgba(18,32,43,.12),0 2px 0 rgba(255,255,255,.6) inset}
.cover{aspect-ratio:16/11;overflow:hidden;background:#eef3f8}
.cover img{width:100%;height:100%;object-fit:cover}
.cover.empty{display:flex;align-items:center;justify-content:center;color:#9aa8b6;font-size:12px;letter-spacing:.06em;text-transform:uppercase}
.body{padding:16px 18px 18px}
h2{font-size:18.5px;letter-spacing:-.01em;font-weight:750;line-height:1.25}
.meta{color:#77879a;font-size:12.5px;margin-top:4px}
.pros{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px;list-style:none}
.pros li{background:#f1f6fb;color:#2b3d4f;font-size:11px;font-weight:600;padding:5px 9px;border-radius:999px}
.price{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px;margin-top:14px}
.price b{font-size:22px;letter-spacing:-.02em}
.price span{color:#77879a;font-size:12px}
.cta{display:block;text-align:center;margin-top:14px;background:linear-gradient(92deg,@ACCENT@,@ACCENT2@);color:#fff;padding:14px;border-radius:16px;font-weight:800;font-size:14.5px;box-shadow:0 12px 26px rgba(255,122,69,.28)}
.foot{padding:6px 0 42px;color:#8a99a8;font-size:12px;text-align:center;line-height:1.7}
@media(min-width:680px){.grid{grid-template-columns:1fr 1fr}}
"""


def _css(campaign, has_video=False):
    colors = campaign["brand"].get("colors") or {}
    accent1 = colors.get("accent", "#ff5a3c")
    accent2 = colors.get("accent2", "#ff9f1c")
    text = colors.get("text", "#12202b")
    style_css = PREMIUM_CSS if campaign["style"] == "premium" else SOFT3D_CSS
    out = (BASE_CSS + style_css).replace("@ACCENT2@", accent2).replace("@ACCENT@", accent1).replace("@TEXT@", text)
    # стили блока видео добавляются только на страницы, где видео есть:
    # вес страницы без видео не растёт
    return out + (shorts.BLOCK_CSS if has_video else "")


def _meta_line(h, campaign):
    bits = [x for x in [h.get("region"), (f"{h['stars']}*" if h.get("stars") else "")] if x]
    nights = h.get("nights") or campaign["dates"]["nights"]
    if nights:
        bits.append(f"{nights} ночей")
    if h.get("meal"):
        bits.append(h["meal"])
    return " · ".join([campaign["country"]] + bits)


def _cover(h, premium):
    img = h.get("image") or ""
    if img:
        # если внешнее фото не отдалось, честно показываем «фото нет», а не пустой блок
        fallback = ("onerror=\"this.style.display='none';"
                    "this.parentNode.classList.add('empty');"
                    "this.parentNode.textContent='фото нет'\"")
        return (f'<div class="cover"><img src="{esc(img)}" alt="{esc(h["name"])}" '
                f'loading="lazy" decoding="async" {fallback}></div>')
    return '<div class="cover empty">фото нет</div>'


def _price_html(h, campaign, premium):
    note = campaign["price_note"]
    if premium:
        return f'<div class="price">{money(h["price"])}{(" <span>" + esc(note) + "</span>") if note else ""}</div>'
    return (f'<div class="price"><b>{money(h["price"])}</b>'
            f'{("<span>" + esc(note) + "</span>") if note else ""}</div>')


def _lead_url(h, campaign):
    slug = h.get("slug") or ""
    return f'/{campaign["tenant"]}/lead' + (f'?hotel={esc(slug)}' if slug else "")


def _card(h, campaign, premium, vblock=""):
    pros = ""
    if h.get("pros"):
        pros = '<ul class="pros">' + "".join(f"<li>{esc(p)}</li>" for p in h["pros"]) + "</ul>"
    famtrip = " · были лично" if h.get("famtrip") else ""
    if premium:
        inner = (f'{_cover(h, True)}<h2>{esc(h["name"])}</h2>'
                 f'<div class="meta">{esc(_meta_line(h, campaign))}{esc(famtrip)}</div>'
                 f'{pros}{vblock}{_price_html(h, campaign, True)}'
                 f'<a class="link" href="{_lead_url(h, campaign)}">{esc(campaign["cta"])}</a>')
        return f'<article class="card">{inner}</article>'
    inner = (f'{_cover(h, False)}<div class="body"><h2>{esc(h["name"])}</h2>'
             f'<div class="meta">{esc(_meta_line(h, campaign))}{esc(famtrip)}</div>'
             f'{pros}{vblock}{_price_html(h, campaign, False)}'
             f'<a class="cta" href="{_lead_url(h, campaign)}">{esc(campaign["cta"])}</a></div>')
    return f'<article class="card">{inner}</article>'


def _chips(campaign):
    out = [f'{campaign["country"]}', campaign["dates_human"]]
    if campaign["dates"]["nights"]:
        out.append(f'{campaign["dates"]["nights"]} ночей')
    out += campaign["offer"]["chips"]
    seen, uniq = set(), []
    for c in out:
        if c and c not in seen:
            uniq.append(c)
            seen.add(c)
    return "".join(f'<div class="chip">{esc(c)}</div>' for c in uniq)


def render(campaign):
    """Собирает HTML лендинга из уже проверенной кампании (dict из validate)."""
    t = campaign["brand"]
    premium = campaign["style"] == "premium"
    domain = (t.get("domain") or "").strip()
    logo = esc(t.get("name", ""))
    if not premium:
        # «мягкий объём»: контрастная цифра в логотипе, как в образце
        m = re.match(r"^(.*?)(63)$", t.get("name", ""))
        if m:
            logo = f"{esc(m.group(1))}<b>{esc(m.group(2))}</b>"
    stamp = dt.date.today()
    eyebrow = campaign["offer"]["eyebrow"] or f'{campaign["country"]} · {campaign["dates_human"]}'
    # индекс шортсов читаем один раз на страницу; нет индекса — карточки без видео
    index = shorts.load()
    blocks = {id(h): shorts.block(h, campaign["style"], index) for h in campaign["hotels"]}
    has_video = any(blocks.values())
    cards = "".join(_card(h, campaign, premium, blocks[id(h)]) for h in campaign["hotels"])
    foot_bits = [t.get("name", ""), t.get("phone", ""), t.get("address", ""), domain]
    foot = " · ".join(esc(x) for x in foot_bits if x)
    head_right = (f'<div class="dom">{esc(domain)}</div>' if domain and premium
                  else f'<div class="pill">Подборка на {stamp.day} {MONTHS_GEN[stamp.month - 1]}</div>')
    return (
        '<!DOCTYPE html>\n<html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="format-detection" content="telephone=no">'
        f'<title>{esc(campaign["offer"]["title"].replace("[[", "").replace("]]", ""))} — {esc(t.get("name", ""))}</title>'
        '<meta name="description" content="' + esc(campaign["offer"]["lead"] or campaign["offer"]["title"]) + '">'
        f'<style>{_css(campaign, has_video)}</style></head><body>'
        '<div class="wrap">'
        f'<header><div class="logo">{logo}</div>{head_right}</header>'
        '<section class="hero">'
        f'<div class="eyebrow">{esc(eyebrow)}</div>'
        f'<h1>{accent(campaign["offer"]["title"])}</h1>'
        + (f'<p class="lead">{esc(campaign["offer"]["lead"])}</p>' if campaign["offer"]["lead"] else "")
        + f'<div class="chips">{_chips(campaign)}</div>'
        '</section>'
        f'<div class="grid">{cards}</div>'
        f'<footer class="foot">{foot}</footer>'
        '</div>' + (shorts.PLAY_JS if has_video else "") + '</body></html>'
    )


def build(campaign, out_dir=None):
    """Проверяет кампанию, пишет статику и снимок JSON. Возвращает {id,url,path,style,hotels}."""
    c = validate(campaign)
    page = render(c)
    out_dir = out_dir or OUT_DIR
    os.makedirs(out_dir, exist_ok=True)
    lid = uuid.uuid4().hex[:10]
    path = os.path.join(out_dir, f"{lid}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    # снимок входа: подборка воспроизводима даже если кеш изменится
    snap = {k: v for k, v in campaign.items() if k != "brand"}
    with open(os.path.join(out_dir, f"{lid}.json"), "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=2)
    return {"id": lid, "url": f"/l/{lid}", "path": path,
            "style": c["style"], "hotels": len(c["hotels"]), "markup_pct": c["markup_pct"]}


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("usage: python3 landing.py campaign.json")
        sys.exit(2)
    try:
        print(json.dumps(build(load(sys.argv[1])), ensure_ascii=False))
    except CampaignError as exc:
        for p in exc.problems:
            print("НЕ ХВАТАЕТ:", p)
        sys.exit(1)
