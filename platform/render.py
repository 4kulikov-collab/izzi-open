"""Генератор страниц: один движок — разные бренды и стили.

Вход: tenant (бренд) + данные кеша. Выход: HTML. Без внешних зависимостей.
Стиль задаётся в бренде: premium (дорогие отели, лаконично) или bright (дешёвые, «купи»).
"""
import datetime as dt
import html
import json
import os

import core
import shorts

BASE = os.path.dirname(os.path.abspath(__file__))

COMMON_CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:@TEXT@;-webkit-font-smoothing:antialiased}
img{display:block;width:100%;height:100%;object-fit:cover}
a{color:inherit;text-decoration:none}
.wrap{max-width:1080px;margin:0 auto;padding:0 16px}
.desc{color:#5f6b76;font-size:13px;line-height:1.45;margin:6px 0 2px}
.hname{color:inherit;text-decoration:none}
.hname:hover{text-decoration:underline}
.hero{position:relative;border-radius:18px;overflow:hidden;margin:20px 0 8px;background:#dfe4e8}
.hero .slides{display:flex;overflow-x:auto;scroll-snap-type:x mandatory;scrollbar-width:none;-ms-overflow-style:none}
.hero .slides::-webkit-scrollbar{display:none}
.hero .slide{flex:0 0 100%;position:relative;height:350px;background:#0d4653;overflow:hidden;scroll-snap-align:start}
/* Фото из справочника оператора бывает 400 px по ширине: на обложке оно мылится.
   Показываем его целиком по центру, а поля закрываем размытой копией — без «серых полос». */
.hero .bg{position:absolute;inset:-24px;background-size:cover;background-position:center;
  filter:blur(26px) saturate(1.1) brightness(.72);transform:scale(1.08)}
.hero .slide img{position:relative;width:100%;height:100%;object-fit:contain;display:block}
.hero .slide img.sharp{object-fit:cover}
.hero .slide img.sharp + .cap,.hero .slide img.sharp ~ .bg{opacity:0}
.hero .cap{position:absolute;left:0;right:0;bottom:0;padding:44px 20px 18px;color:#fff;
  background:linear-gradient(180deg,rgba(0,0,0,0),rgba(0,0,0,.72))}
.hero .cap b{font-size:20px;font-weight:700;display:block;line-height:1.2}
.hero .cap span{font-size:12.5px;opacity:.92}
.hero .nav{position:absolute;top:50%;transform:translateY(-50%);width:38px;height:38px;border-radius:50%;
  border:0;background:rgba(255,255,255,.88);font-size:16px;cursor:pointer;display:grid;place-items:center;color:#16202a}
.hero .prev{left:12px}.hero .next{right:12px}
.hero .dots{position:absolute;left:0;right:0;bottom:9px;display:flex;justify-content:center;gap:6px}
.hero .dots i{width:7px;height:7px;border-radius:50%;background:rgba(255,255,255,.6);display:block;cursor:pointer}
.hero .dots i.on{background:#fff}
@media(max-width:640px){
  body{padding-bottom:84px}.hero .slide{height:235px}.hero .cap b{font-size:16px}}
"""

HERO_JS = """
<script>
(function(){
  var box=document.querySelector('.hero'); if(!box) return;
  var strip=box.querySelector('.slides'), slides=box.querySelectorAll('.slide'),
      dots=box.querySelectorAll('.dots i'), i=0, timer=null;
  function go(n){
    // Двигаем прокруткой, а не transform: при скруглении и карусели Chromium
    // показывает справа полосу соседнего слайда, а прокрутка режет строго по краю.
    i=(n+slides.length)%slides.length;
    strip.scrollTo({left: i*strip.clientWidth, behavior:'auto'});
    for(var k=0;k<dots.length;k++) dots[k].className=(k===i?'on':'');
  }
  // Крупное фото не нуждается в размытой подложке — оно само закрывает слайд.
  for(var q=0;q<slides.length;q++)(function(q){
    var im=slides[q].querySelector('img');
    function fit(){ if(im && im.naturalWidth>=700) im.classList.add('sharp'); }
    if(im){ if(im.complete) fit(); else im.addEventListener('load',fit); }
  })(q);
  strip.addEventListener('scroll',function(){
    var n=Math.round(strip.scrollLeft/Math.max(1,strip.clientWidth));
    if(n!==i && n>=0 && n<slides.length){
      i=n; for(var k=0;k<dots.length;k++) dots[k].className=(k===i?'on':'');
    }
  },{passive:true});
  function play(){ stop(); if(slides.length>1) timer=setInterval(function(){go(i+1)},5000); }
  function stop(){ if(timer){clearInterval(timer);timer=null;} }
  var prev=box.querySelector('.prev'), next=box.querySelector('.next');
  if(prev) prev.addEventListener('click',function(){go(i-1);play();});
  if(next) next.addEventListener('click',function(){go(i+1);play();});
  for(var k=0;k<dots.length;k++) (function(k){dots[k].addEventListener('click',function(){go(k);play();});})(k);
  box.addEventListener('mouseenter',stop); box.addEventListener('mouseleave',play);
  var x0=null;
  box.addEventListener('touchstart',function(e){x0=e.touches[0].clientX;stop();},{passive:true});
  box.addEventListener('touchend',function(e){
    if(x0===null) return;
    var dx=e.changedTouches[0].clientX-x0;
    if(Math.abs(dx)>40) go(i+(dx<0?1:-1));
    x0=null; play();
  },{passive:true});
  play();
})();
</script>
"""

PREMIUM_CSS = """
body{background:#faf8f5}
header{padding:44px 0 28px;border-bottom:1px solid #ece7e0}
.brand{letter-spacing:.3em;text-transform:uppercase;font-size:10px;color:#8a7f72}
h1{font-family:Georgia,serif;font-weight:400;font-size:38px;line-height:1.15;margin:10px 0 8px}
.sub{color:#6f6862;font-size:15px;max-width:640px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:22px;padding:30px 0 60px}
.card{background:#fff;border:1px solid #ece7e0}
.ph{height:230px;background:#eee}
.body{padding:18px 20px 22px}
h2{font-family:Georgia,serif;font-weight:400;font-size:20px;margin-bottom:6px}
.price{font-size:19px;margin:8px 0}
.price small{display:block;font-size:11px;color:#8a7f72;letter-spacing:.06em}
.facts{color:#4c4741;font-size:13px;display:flex;gap:14px;flex-wrap:wrap;margin:10px 0}
.flt{color:#5a5348;font-size:12px;line-height:1.45;margin:8px 0 2px}
.mgr{color:#7a7166;font-size:13px;margin:6px 0 0;font-weight:600}
.cta{display:block;text-align:center;background:#1c1c1c;color:#fff;padding:13px;font-size:12px;
     letter-spacing:.12em;text-transform:uppercase;margin-top:14px}
.foot{border-top:1px solid #ece7e0;padding:22px 0 50px;color:#8a7f72;font-size:12px;line-height:1.6}
"""

BRIGHT_CSS = """
body{background:linear-gradient(165deg,#fff6ef 0%,#eef9ff 55%,#f6fff4 100%)}
header{padding:36px 0 22px}
.brand{font-weight:800;font-size:12px;letter-spacing:.2em;text-transform:uppercase;color:@ACCENT@}
h1{font-size:34px;font-weight:800;line-height:1.1;margin:10px 0 8px}
.sub{color:#4a5b6b;font-size:15px;max-width:640px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:18px;padding:24px 0 50px}
.card{background:#fff;border-radius:22px;box-shadow:0 16px 36px rgba(21,32,43,.12);overflow:hidden}
.ph{height:200px;background:#eee;position:relative}
.badge{position:absolute;top:12px;left:12px;background:@ACCENT@;color:#fff;font-size:10px;font-weight:800;
       letter-spacing:.06em;padding:6px 10px;border-radius:999px;text-transform:uppercase}
.body{padding:16px 18px 18px}
h2{font-size:19px;font-weight:800;margin-bottom:4px}
.price{font-size:22px;font-weight:800;color:#0f8a5f;margin:6px 0}
.price small{display:block;font-size:11px;color:#7d8b99;font-weight:600}
.facts{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0}
.facts span{background:#f1f6fb;color:#2b3d4f;font-size:11px;font-weight:600;padding:5px 9px;border-radius:999px}
.flt{color:#56707f;font-size:12px;line-height:1.45;margin:8px 0 2px}
.mgr{color:#5c7686;font-size:13px;margin:6px 0 0;font-weight:600}
.cta{display:block;text-align:center;background:linear-gradient(92deg,@ACCENT@,@ACCENT2@);color:#fff;
     padding:14px;border-radius:14px;font-weight:800;font-size:14px;margin-top:12px}
.chat{position:fixed;right:16px;bottom:16px;z-index:40;background:@ACCENT@;color:#fff;border:0;border-radius:999px;
      padding:14px 18px;font-weight:800;box-shadow:0 10px 26px rgba(0,0,0,.2)}
.foot{padding:26px 0 90px;color:#6b7c8c;font-size:12px;line-height:1.6;text-align:center}
"""


def money(v):
    try:
        return f"{int(round(float(v))):,}".replace(",", " ") + " ₽"
    except Exception:
        return "—"


def css(style, colors, has_video=False):
    accent = colors.get("accent", "#ff5a3c")
    accent2 = colors.get("accent2", "#ff9f1c")
    text = colors.get("text", "#15202b")
    body = PREMIUM_CSS if style == "premium" else BRIGHT_CSS
    out = COMMON_CSS + body
    out = out.replace("@ACCENT2@", accent2).replace("@ACCENT@", accent).replace("@TEXT@", text)
    # стили видео — только на страницах, где видео есть: вес без видео не растёт
    return out + (shorts.BLOCK_CSS if has_video else "")


def _photo(h):
    media = h.get("media")
    if not media:
        return ""
    try:
        if isinstance(media, str):
            m = media.strip()
            if m.startswith(("http://", "https://", "/")):
                return m
            media = json.loads(m)
        arr = media if isinstance(media, list) else []
        return arr[0] if arr else ""
    except Exception:
        return ""


# Питание из API приходит кодами: туристу нужны слова, а не «AI» и «HB».
MEALS = {
    "RO": "Без питания", "BB": "Завтраки", "HB": "Полупансион", "FB": "Полный пансион",
    "AI": "Всё включено", "UAI": "Ultra all inclusive", "OB": "Завтраки",
}


def meal_ru(value):
    """Код питания из выдачи оператора — по-русски (незнакомый код оставляем как есть)."""
    v = str(value or "").strip()
    if not v:
        return ""
    key = v.upper().replace(" ", "")
    return MEALS.get(key, v)

def flight_lines(h):
    """Строки рейса для карточки: туда и обратно.

    Данные приходят из расширения — оно читает «состав пакета» в кабинете оператора.
    Нет состава — показываем хотя бы дату, время вылета и название пакета, чтобы клиент
    не гадал, чем и когда летит.
    """
    def day(iso):
        parts = str(iso or "").split("-")
        return "%s.%s.%s" % (parts[2], parts[1], parts[0]) if len(parts) == 3 else ""

    def arrow(s):
        return str(s or "").replace("->", "→").strip()

    f = h.get("flight") or {}
    out = []
    if f.get("out"):
        head = ", ".join(x for x in [day(h.get("date_from")), h.get("dep_time")] if x)
        tail = " · ".join(x for x in [h.get("nights_text"), arrow(f.get("out"))] if x)
        out.append("✈ " + ((head + " · ") if head else "") + tail)
    elif h.get("dep_time") or h.get("packet_name"):
        head = ", ".join(x for x in [day(h.get("date_from")), h.get("dep_time")] if x)
        out.append("✈ " + " · ".join(x for x in [head, arrow(h.get("packet_name"))] if x))
    if f.get("back"):
        out.append("↩ " + " · ".join(x for x in [str(f.get("back_date") or ""), arrow(f.get("back"))] if x))
    return out


def card(h, t, style, index=None, num=None):
    off = h.get("offer") or {}
    price_op = off.get("price")
    price = core.apply_markup(price_op, t.get("markup_pct", 0)) if price_op else None
    stale = off.get("stale", True)
    tag = "Наш менеджер был лично" if h.get("famtrip_card") else ""
    if h.get("price_change_pct") and h["price_change_pct"] < 0:
        tag = f"Подешевел на {abs(h['price_change_pct'])}%"
    facts = [h.get("region") or h.get("country") or ""]
    if off.get("nights"):
        facts.append(f"{off['nights']} ночей")
    if off.get("meal"):
        facts.append(meal_ru(off["meal"]))
    if h.get("stars"):
        facts.append(f"{int(h['stars'])}★")
    facts = [f for f in facts if f][:4]
    if style == "bright":
        fs = "".join(f"<span>{html.escape(str(x))}</span>" for x in facts)
    else:
        fs = "".join(f"<div>{html.escape(str(x))}</div>" for x in facts)
    img = _photo(h)
    if img:
        photo = f'<div class="ph"><img src="{html.escape(img)}" alt="{html.escape(h["name"])}" loading="lazy"></div>'
    else:
        photo = '<div class="ph"></div>'
    badge = f'<div class="badge">{html.escape(tag)}</div>' if (tag and style == "bright") else ""
    price_html = money(price) if price else "—"
    # Цена старше суток — не выдаём за сегодняшнюю (правило владельца 26.11.2026).
    # До 72 часов показываем число с датой проверки, после — только «уточним при заявке».
    if price and stale:
        age = off.get("age_hours")
        try:
            age = float(age)
        except (TypeError, ValueError):
            age = 999.0
        seen = str(off.get("seen_at") or "")
        when = f"{seen[8:10]}.{seen[5:7]}" if len(seen) >= 10 else ""
        if age > 72:
            price_html = "цену уточним при заявке"
        else:
            tail = f"цена на {when}, подтвердим при заявке" if when else "цена по последней проверке"
            price_html += f'<div style="font-size:12px;opacity:.75;margin-top:4px">{html.escape(tail)}</div>'
    cta = f'/{t["id"]}/lead?hotel={html.escape(h["slug"])}'
    # Название ведёт туда, где отель можно посмотреть: Booking, а если его там нет — поиск Яндекса.
    try:
        import podbory
        link, link_src = podbory.name_link(h)
    except Exception:
        link, link_src = "", "none"
    desc = str(h.get("desc") or "").strip()
    if not desc:
        bits = []
        stars = h.get("stars")
        where = h.get("region") or h.get("country") or ""
        country = h.get("country") or ""
        place = ", ".join(x for x in [where, country] if x)
        if stars and place:
            bits.append(f"Отель {int(stars)}★ · {place}")
        elif place:
            bits.append(f"Отель · {place}")
        if off.get("meal"):
            bits.append(meal_ru(off["meal"]))
        if off.get("nights"):
            bits.append(f"{off['nights']} ночей")
        if h.get("sea_distance"):
            bits.append(f"до моря {h['sea_distance']} м")
        desc = " · ".join(bits)
    desc_html = f'<div class="desc">{html.escape(desc)}</div>' if desc else ""
    anchor = f' id="h-{num if num is not None else h.get("slug", "")}"'
    name_html = (f'<a class="hname" href="{html.escape(link)}" target="_blank" rel="noopener noreferrer"'
                 f' title="Посмотреть на {"Booking" if link_src == "booking" else "Яндексе"}">'
                 f'{html.escape(h["name"])}</a>') if link else html.escape(h["name"])
    vblock = shorts.block(h, style, index)
    flt = flight_lines(h)
    flt_html = ('<div class="flt">' + "<br>".join(html.escape(x) for x in flt) + "</div>") if flt else ""
    return (
        f'<article class="card"{anchor}>'
        f'<div style="position:relative">{photo}{badge}</div>'
        '<div class="body">'
        f'<h2>{name_html}</h2>'
        f'{desc_html}'
        f'<div class="price">{price_html}</div>'
        f'<div class="facts">{fs}</div>'
        f'{flt_html}'
        f'{vblock}'
        f'<a class="cta" href="{cta}">Забронировать</a>'
        '</div></article>'
    )


def hero(hotels, t, style=None):
    """Обложка подборки: карусель фото отелей с названием и ценой. Пустой список — без блока."""
    slides = []
    for n, h in enumerate(hotels):
        img = _photo(h)
        if not img:
            continue
        off = h.get("offer") or {}
        price = core.apply_markup(off.get("price"), t.get("markup_pct", 0)) if off.get("price") else None
        where = " · ".join(x for x in [h.get("region") or "", h.get("country") or ""] if x)
        cap_bits = [where]
        if off.get("nights"):
            cap_bits.append(f"{off['nights']} ночей")
        if price:
            cap_bits.append(money(price))
        slides.append(
            f'<div class="slide"><i class="bg" style="background-image:url({html.escape(img)})"></i>'
            f'<img src="{html.escape(img)}" alt="{html.escape(h["name"])}"'
            f'{" loading=eager" if n == 0 else " loading=lazy"}>'
            f'<a class="cap" href="#h-{n}"><b>{html.escape(h["name"])}</b>'
            f'<span>{html.escape(" · ".join(cap_bits))}</span></a></div>')
    if not slides:
        return ""
    dots = "".join(f'<i class="{"on" if i == 0 else ""}"></i>' for i in range(len(slides)))
    nav = ('<button class="nav prev" aria-label="Предыдущий отель">‹</button>'
           '<button class="nav next" aria-label="Следующий отель">›</button>') if len(slides) > 1 else ""
    return (f'<div class="hero"><div class="slides">{"".join(slides)}</div>{nav}'
            f'<div class="dots">{dots}</div></div>')


def page(t, hotels, title=None, carousel=False, client=None, manager=None):
    style = t.get("style", "bright")
    index = shorts.load()
    has_video = any(shorts.pick(h, style, index) for h in hotels)
    cards = "".join(card(h, t, style, index, n) for n, h in enumerate(hotels))
    chat = '<button class="chat">Спросить IzzI</button>' if style != "premium" else ""
    stamp = dt.datetime.now().strftime("%d.%m.%Y %H:%M")
    head = html.escape(title or t.get("top", ""))
    cover = hero(hotels, t, style) if carousel else ""
    hero_js = HERO_JS if cover else ""
    sub = html.escape(t.get("sub", ""))
    if client:
        sub = f"Подборка для {html.escape(client)} · " + sub
    # Менеджер в шапке: клиент сразу видит, кто собрал подборку и к кому идти с вопросами.
    mgr = ('<p class="mgr">Ваш менеджер — ' + html.escape(str(manager).strip()) + '</p>'
           if manager and str(manager).strip() else "")
    return (
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{head} — {html.escape(t["name"])}</title>'
        f'<style>{css(style, t.get("colors", {}), has_video)}</style></head><body><div class="wrap">'
        f'<header><div class="brand">{html.escape(t["name"])}</div>'
        f'<h1>{head}</h1><p class="sub">{sub}</p>{mgr}</header>'
        f'{cover}'
        f'<div class="grid">{cards}</div>'
        f'<div class="foot">{html.escape(t.get("phone", ""))}</div>'
        f'</div>{chat}{hero_js}' + (shorts.PLAY_JS if has_video else "") + '</body></html>'
    )


def write_site(tid, out_dir=None):
    t = core.tenant(tid)
    hotels = core.hotels_with_price(tid, limit=24)
    out_dir = out_dir or os.path.join(BASE, "sites", tid)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "index.html")
    open(path, "w", encoding="utf-8").write(page(t, hotels))
    return path
