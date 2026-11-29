#!/usr/bin/env python3
"""Каталог отелей izzitravel.ru: страны → отели с ценами → карточка отеля.

Данные: platform.db (hotels + последняя цена из offers). Вывод: outbox/catalog/.
Стиль: как у лендинга — светлый фон, serif-заголовки, аквамарин #0d4653.
"""
import html
import json
import os
import re
import sqlite3
import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(ROOT, "platform.db")
OUT = os.path.join(os.path.dirname(ROOT), "outbox", "catalog")
TENANT = "turmarket"
BOT = "https://t.me/Travelhub63_bot"
SITE = "https://izzitravel.ru"

COUNTRY_SLUG = {"Египет": "egipet", "ОАЭ": "oae", "Турция": "turciya"}
COUNTRY_TAG = {"Египет": "Красное море", "ОАЭ": "Персидский залив", "Турция": "Средиземное море"}

esc = lambda s: html.escape(str(s or ""), quote=True)
money = lambda v: f"{int(v):,}".replace(",", " ") + " ₽"


def load():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    t = con.execute("SELECT * FROM tenants WHERE id=?", (TENANT,)).fetchone()
    markup = 0
    if t:
        try:
            markup = int(json.loads(t["brand_json"] or "{}").get("markup_pct") or 0)
        except Exception:
            markup = 0
    rows = [dict(r) for r in con.execute("SELECT * FROM hotels WHERE tenant_id=? ORDER BY country, name", (TENANT,))]
    hotels = []
    for h in rows:
        off = con.execute(
            "SELECT * FROM offers WHERE tenant_id=? AND hotel_id=? ORDER BY seen_at DESC, id DESC LIMIT 1",
            (TENANT, h["id"]),
        ).fetchone()
        price_op = off["price"] if off else None
        age_h = 9999
        if off:
            try:
                age_h = (datetime.datetime.now() - datetime.datetime.fromisoformat(off["seen_at"])).total_seconds() / 3600
            except Exception:
                pass
        h["price_operator"] = price_op
        h["price_client"] = int(round(price_op * (1 + markup / 100.0))) if price_op else None
        h["stale"] = age_h > 72
        h["offer_meta"] = (
            {"nights": off["nights"], "meal": (off["meal"] or "").upper(), "operator": off["operator"],
             "date_from": (off["date_from"] or "")[:10], "date_to": (off["date_to"] or "")[:10]}
            if off else {}
        )
        try:
            h["photos"] = [p for p in json.loads(h["media"] or "[]") if p][:10]
        except Exception:
            h["photos"] = []
        h["stars"] = h["stars"] or 0
        hotels.append(h)
    con.close()
    return hotels, markup


def description(h, limit=1400):
    p = h.get("famtrip_card")
    if not p or not os.path.exists(p):
        return ""
    try:
        md = open(p, encoding="utf-8").read()
    except Exception:
        return ""
    md = re.sub(r"^---.*?---", "", md, flags=re.S).strip()
    out, buf = [], []
    for line in md.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            if buf:
                out.append("<p>" + " ".join(buf) + "</p>")
                buf = []
            out.append("<h3>" + esc(s.lstrip("#").strip()) + "</h3>")
        elif s.startswith(("- ", "* ")):
            if buf:
                out.append("<p>" + " ".join(buf) + "</p>")
                buf = []
            out.append("<li>" + esc(s[2:]) + "</li>")
        else:
            buf.append(esc(s))
        if sum(len(x) for x in out) > limit:
            break
    if buf:
        out.append("<p>" + " ".join(buf) + "</p>")
    body = "\n".join(out)
    body = re.sub(r"(<li>.*?</li>\s*)+", lambda m: "<ul>" + m.group(0) + "</ul>", body, flags=re.S)
    return body[:4000]


CSS = """
:root{--ink:#0d4653;--ink2:#1b5f70;--sand:#f2ece1;--line:#d9d0c0;--gold:#a8875a}
*{box-sizing:border-box}
body{margin:0;background:var(--sand);color:#17323a;font-family:"Cormorant Garamond",Georgia,serif;font-size:19px;line-height:1.55}
a{color:inherit;text-decoration:none}
.wrap{max-width:1180px;margin:0 auto;padding:0 22px}
header.top{padding:18px 0;border-bottom:1px solid var(--line)}
header.top .wrap{display:flex;align-items:center;gap:22px;flex-wrap:wrap}
.brand{letter-spacing:.32em;text-transform:uppercase;font-size:14px;color:var(--ink)}
.brand b{font-weight:600}
nav a{font-size:15px;letter-spacing:.06em;color:var(--ink2);opacity:.85;margin-right:16px}
nav a:hover{opacity:1;border-bottom:1px solid var(--gold)}
.hero{padding:46px 0 26px}
.hero h1{font-size:46px;line-height:1.08;margin:0 0 12px;font-weight:500;color:var(--ink)}
.hero p{margin:0;font-size:20px;max-width:720px;opacity:.85}
.crumbs{font-size:14px;letter-spacing:.08em;text-transform:uppercase;color:var(--ink2);opacity:.7;padding:18px 0 0}
.crumbs a:hover{opacity:1}
.grid{display:grid;gap:22px;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));padding:26px 0 60px}
.card{background:#fff;border:1px solid var(--line);border-radius:4px;overflow:hidden;display:flex;flex-direction:column;transition:.25s}
.card:hover{transform:translateY(-3px);box-shadow:0 14px 28px rgba(13,70,83,.12)}
.card .ph{aspect-ratio:4/3;background:#e6dfd2 center/cover no-repeat;position:relative}
.card .ph .stars{position:absolute;left:10px;top:10px;background:rgba(13,70,83,.86);color:#f6efe4;font-size:12px;letter-spacing:.14em;padding:4px 9px;border-radius:2px}
.card .bd{padding:16px 16px 18px;display:flex;flex-direction:column;gap:8px;flex:1}
.card h3{margin:0;font-size:21px;font-weight:600;line-height:1.25;color:var(--ink);font-family:"Cormorant Garamond",Georgia,serif}
.card .meta{font-size:15px;opacity:.72}
.card .price{margin-top:auto;display:flex;align-items:baseline;gap:8px;padding-top:10px;border-top:1px dotted var(--line)}
.card .price b{font-size:24px;color:var(--ink);font-weight:600}
.card .price span{font-size:13px;opacity:.65}
.card .go{font-size:14px;letter-spacing:.08em;text-transform:uppercase;color:var(--gold)}
.chips{display:flex;gap:8px;flex-wrap:wrap;padding:0 0 6px}
.chip{background:#fff;border:1px solid var(--line);border-radius:999px;padding:7px 14px;font-size:15px;color:var(--ink2);cursor:pointer}
.chip.on{background:var(--ink);color:#f6efe4;border-color:var(--ink)}
.country{display:grid;grid-template-columns:1.1fr 1fr;gap:0;background:#fff;border:1px solid var(--line);border-radius:4px;overflow:hidden;margin-bottom:22px}
.country .ph{min-height:260px;background:#e6dfd2 center/cover no-repeat}
.country .bd{padding:28px 30px;display:flex;flex-direction:column;justify-content:center;gap:10px}
.country h2{margin:0;font-size:34px;font-weight:500;color:var(--ink)}
.country .sub{font-size:16px;opacity:.72}
.country .from{font-size:15px;color:var(--gold);letter-spacing:.06em}
.toolbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;padding:10px 0 0}
.toolbar input,.toolbar select{font-family:inherit;font-size:16px;padding:9px 12px;border:1px solid var(--line);background:#fff;color:#17323a;border-radius:3px}
.ask{position:fixed;right:20px;bottom:20px;z-index:20;background:var(--ink);color:#f6efe4;border-radius:999px;padding:13px 20px;font-size:16px;letter-spacing:.04em;box-shadow:0 10px 24px rgba(13,70,83,.28)}
.ask:hover{background:var(--ink2)}
.hotel{display:grid;grid-template-columns:1.35fr 1fr;gap:30px;padding:24px 0 60px}
.gal main{border:1px solid var(--line);border-radius:4px;overflow:hidden;background:#fff}
.gal main img{display:block;width:100%;aspect-ratio:3/2;object-fit:cover}
.gal .thumbs{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
.gal .thumbs img{width:84px;height:60px;object-fit:cover;border:1px solid var(--line);border-radius:2px;cursor:pointer}
.side{background:#fff;border:1px solid var(--line);border-radius:4px;padding:22px;align-self:start;position:sticky;top:18px}
.side h2{margin:0 0 6px;font-size:29px;font-weight:500;color:var(--ink);line-height:1.2}
.side .meta{font-size:16px;opacity:.75;margin-bottom:14px}
.side .big{font-size:34px;color:var(--ink);font-weight:600}
.side .note{font-size:14px;opacity:.65;margin:6px 0 16px}
.btn{display:block;text-align:center;border:1px solid var(--ink);border-radius:3px;padding:12px;font-size:16px;letter-spacing:.06em}
.btn.solid{background:var(--ink);color:#f6efe4}
.btn.solid:hover{background:var(--ink2)}
.btn.ghost{margin-top:10px;color:var(--ink)}
.btn.ghost:hover{background:#f6f1e6}
.desc{padding:0 0 60px;max-width:820px}
.desc h3{font-size:23px;color:var(--ink);margin:24px 0 8px;font-weight:600}
.desc p{margin:0 0 12px}
.desc ul{margin:0 0 14px;padding-left:20px}
.badge-stale{display:inline-block;font-size:13px;background:#f6efe4;border:1px dashed var(--line);color:#8a6a3f;padding:3px 9px;border-radius:2px;margin-top:8px}
footer{padding:30px 0;border-top:1px solid var(--line);font-size:15px;opacity:.7}
@media(max-width:820px){.hero h1{font-size:34px}.country{grid-template-columns:1fr}.hotel{grid-template-columns:1fr}.side{position:static}}
"""


def page(title, body, desc="", css_path="/catalog/catalog.css", ask=True):
    ask_html = f'<a class="ask" href="{BOT}?start=catalog">Спроси IzzI</a>' if ask else ""
    return f"""<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"/>
<meta name="theme-color" content="#f2ece1"/>
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}"/>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@400;500;600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{css_path}"/></head><body>
<header class="top"><div class="wrap"><a class="brand" href="/"><b>турмаркет</b> · самара</a>
<nav><a href="/catalog/">Каталог</a><a href="/catalog/egipet/">Египет</a><a href="/catalog/oae/">ОАЭ</a><a href="/catalog/turciya/">Турция</a><a href="/bereg/">Берег</a></nav></div></header>
{body}
<footer><div class="wrap">Турмаркет · Самара — подбираем туры по цене оператора. Цены обновляются автоматически; итоговую стоимость подтверждает менеджер. <a href="{BOT}">Спроси IzzI →</a></div></footer>
{ask_html}</body></html>"""


def card(h, base):
    ph = h["photos"][0] if h["photos"] else ""
    stars = f'<div class="stars">{"★" * h["stars"]}</div>' if h["stars"] else ""
    price = money(h["price_client"]) if h["price_client"] else "цена по запросу"
    meta = h["region"] + (f" · {h['offer_meta'].get('meal', '')}" if h["offer_meta"].get("meal") else "")
    return f"""<a class="card" href="/catalog/{COUNTRY_SLUG.get(h['country'], 'misc')}/{h['slug']}.html" data-price="{h['price_client'] or 999999999}" data-stars="{h['stars'] or 0}" data-region="{esc(h['region'])}" data-name="{esc(h['name'].lower())}">
<div class="ph" style="background-image:url('{esc(ph)}')">{stars}</div>
<div class="bd"><h3>{esc(h['name'])}</h3><div class="meta">{esc(meta)}</div>
<div class="price"><b>{price}</b><span>за двоих, 7 ночей</span></div><div class="go">Смотреть отель →</div></div></a>"""


JS_FILTER = """
<script>
(function(){const g=document.getElementById('grid'),q=document.getElementById('q'),s=document.getElementById('sort');
let reg='all',st=0;
function apply(){const qq=(q.value||'').toLowerCase();let cards=[...g.children];
cards.forEach(c=>{const okQ=!qq||c.dataset.name.includes(qq);const okR=reg==='all'||c.dataset.region===reg;
const okS=!st||+c.dataset.stars>=st;c.style.display=(okQ&&okR&&okS)?'':'none';});
if(s.value==='asc')cards.sort((a,b)=>+a.dataset.price-+b.dataset.price);else if(s.value==='desc')cards.sort((a,b)=>+b.dataset.price-+a.dataset.price);else cards.sort((a,b)=>a.dataset.name.localeCompare(b.dataset.name));
cards.forEach(c=>g.appendChild(c));}
document.querySelectorAll('.chip').forEach(ch=>ch.addEventListener('click',()=>{document.querySelectorAll('.chip').forEach(x=>x.classList.remove('on'));ch.classList.add('on');reg=ch.dataset.region||'all';st=+ch.dataset.stars||0;apply();}));
q.addEventListener('input',apply);s.addEventListener('change',apply);})();
</script>
"""


def build():
    hotels, markup = load()
    os.makedirs(OUT, exist_ok=True)
    open(os.path.join(OUT, "catalog.css"), "w", encoding="utf-8").write(CSS)

    by_country = {}
    for h in hotels:
        by_country.setdefault(h["country"], []).append(h)

    # --- главная каталога: страны
    blocks = []
    for country, hs in sorted(by_country.items(), key=lambda kv: -len(kv[1])):
        priced = [h for h in hs if h["price_client"]]
        low = min((h["price_client"] for h in priced), default=None)
        cand = [p for h in hs for p in h["photos"]]
        good = [p for p in cand if re.search(r"plyazh|beach|basseyn|basin|pool|more|sea", p, re.I)]
        ph = (good or cand or [""])[0]
        slug = COUNTRY_SLUG.get(country, "misc")
        blocks.append(f"""<a class="country" href="/catalog/{slug}/">
<div class="ph" style="background-image:url('{esc(ph)}')"></div>
<div class="bd"><div class="sub">{esc(COUNTRY_TAG.get(country, ''))}</div><h2>{esc(country)}</h2>
<div class="sub">{len(hs)} отелей в каталоге</div>
<div class="from">от {money(low) if low else '—'} за двоих</div></div></a>""")
    total_low = min((h["price_client"] for h in hotels if h["price_client"]), default=None)
    body = f"""<div class="hero"><div class="wrap"><h1>Каталог отелей</h1>
<p>Отели, в которые мы сами отправляли группы: живые фото, честные впечатления, цена оператора на сегодня. Выберите страну — покажем отели и цены.</p></div></div>
<div class="wrap">{''.join(blocks)}
<div style="padding:8px 0 60px;font-size:17px;opacity:.8">Всего {len(hotels)} отелей · цены от {money(total_low)} за двоих · обновляются автоматически</div></div>"""
    open(os.path.join(OUT, "index.html"), "w", encoding="utf-8").write(
        page("Каталог отелей — Турмаркет", body, "Каталог отелей Египта, ОАЭ и Турции с ценами оператора. Турмаркет, Самара."))

    # --- страницы стран
    for country, hs in by_country.items():
        slug = COUNTRY_SLUG.get(country, "misc")
        d = os.path.join(OUT, slug)
        os.makedirs(d, exist_ok=True)
        regions = sorted({h["region"] for h in hs if h["region"]})
        chips = '<button class="chip on" data-region="all">Все курорты</button>' + "".join(
            f'<button class="chip" data-region="{esc(r)}">{esc(r)}</button>' for r in regions)
        chips += '<button class="chip" data-stars="5">5★</button><button class="chip" data-stars="4">4★ и выше</button>'
        cards = "".join(card(h, "../..") for h in sorted(hs, key=lambda x: x["name"]))
        low = min((h["price_client"] for h in hs if h["price_client"]), default=None)
        body = f"""<div class="wrap"><div class="crumbs"><a href="/catalog/">Каталог</a> · {esc(country)}</div>
<div class="hero"><h1>{esc(country)}</h1><p>{len(hs)} отелей · {esc(COUNTRY_TAG.get(country, ''))} · от {money(low) if low else '—'} за двоих</p></div>
<div class="toolbar"><input id="q" placeholder="Поиск по названию" /><select id="sort"><option value="">По названию</option><option value="asc">Сначала дешевле</option><option value="desc">Сначала дороже</option></select></div>
<div class="chips" style="padding-top:14px">{chips}</div>
<div class="grid" id="grid">{cards}</div></div>{JS_FILTER}"""
        open(os.path.join(d, "index.html"), "w", encoding="utf-8").write(
            page(f"{country} — отели и цены — Турмаркет", body,
                 f"Отели {country}: фото, цены оператора на сегодня, подбор под запрос."))

    # --- карточки отелей
    for country, hs in by_country.items():
        slug = COUNTRY_SLUG.get(country, "misc")
        d = os.path.join(OUT, slug)
        for h in hs:
            photos = h["photos"] or [""]
            thumbs = "".join(
                f'<img src="{esc(p)}" onclick="document.getElementById(\'big\').src=this.src" alt="{esc(h["name"])}"/>'
                for p in photos[:8])
            desc = description(h)
            if not desc:
                desc = (f"<p>{esc(h['name'])} — {esc(h['region'])}, {esc(country)}."
                        f"{' ' + str(h['stars']) + '★.' if h['stars'] else ''} Описание и живые впечатления готовим: отель в нашей базе есть, фотографии — с инспекций.</p>")
            om = h["offer_meta"]
            trip = ""
            if om:
                trip = f"{om.get('nights')} ночей · {om.get('meal') or 'питание по туру'} · вылет {om.get('date_from')}"
            stale = '<div class="badge-stale">цена чуть устарела — подтвердим при заявке</div>' if h["stale"] else ""
            ask_link = f"{BOT}?start=hotel_{h['slug']}"
            body = f"""<div class="wrap"><div class="crumbs"><a href="/catalog/">Каталог</a> · <a href="/catalog/{slug}/">{esc(country)}</a> · {esc(h['name'])}</div>
<div class="hotel"><div class="gal"><main><img id="big" src="{esc(photos[0])}" alt="{esc(h['name'])}"/></main>
<div class="thumbs">{thumbs}</div></div>
<div class="side"><h2>{esc(h['name'])}</h2>
<div class="meta">{esc(h['region'])}, {esc(country)}{' · ' + '★' * h['stars'] if h['stars'] else ''}</div>
{'<div class="big">' + money(h['price_client']) + '</div><div class="note">' + esc(trip) + ' · за двоих</div>' if h['price_client'] else '<div class="note">Цену уточним под ваши даты</div>'}
{stale}
<a class="btn solid" href="{ask_link}">Спроси IzzI об этом отеле</a>
<a class="btn ghost" href="{BOT}?start=lead_{h['slug']}">Оставить заявку</a>
</div></div>
<div class="desc">{desc}</div></div>"""
            open(os.path.join(d, f"{h['slug']}.html"), "w", encoding="utf-8").write(
                page(f"{h['name']} — {h['region']}, {country} — Турмаркет", body,
                     f"{h['name']}, {h['region']}, {country}: фото, цена, отзывы. Подбор тура в этот отель."))
    print(f"готово: {len(hotels)} отелей, {len(by_country)} стран → {OUT}")


if __name__ == "__main__":
    build()
