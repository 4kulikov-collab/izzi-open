#!/usr/bin/env python3
"""Страница подборки в современном виде: крупное фото, белая плашка, ясная цена.

Зачем отдельный модуль: прежняя витрина (render.page) собирала одинаковые карточки
в сетке — на телефоне и на большом экране выглядело как список. Здесь раскладка
журнальная: главный отель занимает большое фото, рядом компактные варианты,
остальные — плитками. Тексты и цены берутся те же, что и раньше, поэтому выкладка
не ломает данные: меняется только представление.
"""
import datetime as dt
import html
import json
import os

import core

BASE = os.path.dirname(os.path.abspath(__file__))

FONT = ("-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Helvetica Neue',"
        "Arial,'Noto Sans',sans-serif")

CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{background:#f6f4f0;color:#16202a;font-family:@FONT@;-webkit-font-smoothing:antialiased}
img{display:block;width:100%;height:100%;object-fit:cover}
a{color:inherit;text-decoration:none}
.btn, .f-name a{color:inherit}
.wrap{max-width:1220px;margin:0 auto;padding:0 24px 40px}
.top{display:flex;align-items:center;gap:10px;padding:26px 0 6px;flex-wrap:wrap}
.logo{font-weight:800;font-size:23px;letter-spacing:-.03em}
.logo i{display:inline-block;width:7px;height:7px;border-radius:50%;background:#c9c3ba;margin:0 8px 4px}
.crumbs{color:#8b847b;font-size:15px}
.lead{padding:2px 0 22px;color:#6b655d;font-size:16px;max-width:720px}
.lead b{color:#141414;font-weight:600}
/* Профиль менеджера вместо поиска (владелец 25.11.2026: «это туристам не нужно»).
   Фото круглое, имя крупно, контакт — справа кнопкой. */
.who{display:flex;align-items:center;gap:14px;background:#fff;border:1px solid #ebe5dd;
  border-radius:20px;padding:12px 18px 12px 12px;max-width:520px;margin:0 0 26px;
  box-shadow:0 10px 30px rgba(20,20,20,.06)}
.who .ava{width:60px;height:60px;border-radius:50%;overflow:hidden;flex:0 0 60px;background:#0d4653;
  display:flex;align-items:center;justify-content:center;color:#fff;font-weight:800;font-size:24px}
.who .ava img{width:100%;height:100%;object-fit:cover}
.who .who-t{min-width:0}
.who .who-t b{display:block;font-size:17px;font-weight:700;color:#16202a;letter-spacing:-.01em}
.who .who-t span{display:block;color:#8b847b;font-size:13.5px;margin-top:3px;white-space:nowrap;
  overflow:hidden;text-overflow:ellipsis}
.who .write{margin-left:auto;flex:0 0 auto;border:1px solid #e2dbd2;border-radius:12px;padding:10px 16px;
  font-weight:600;font-size:14px;color:#0d4653;background:#fdfcfa;transition:border-color .15s ease,transform .15s ease}
.who .write:hover{border-color:#ff8a55;transform:translateY(-1px)}
.who .tel-short{display:none}
.who .who-t span.your{display:inline}
@media(max-width:620px){.who{max-width:none;padding:10px 12px}.who .ava{width:52px;height:52px;flex-basis:52px;
  font-size:21px}.who .write{padding:9px 13px;font-size:13px}
  .who .tel-full{display:none}.who .tel-short{display:inline}}
@media(max-width:380px){.who .who-t span.your{display:none}}
.board{display:grid;grid-template-columns:1.6fr 1fr;gap:20px;align-items:start}
.feature{border-radius:26px;overflow:hidden;background:#fff;display:flex;flex-direction:column;
  box-shadow:0 24px 60px rgba(20,20,20,.14)}
.feature .ph{position:relative;aspect-ratio:16/10;background:#ded9d2;flex:0 0 auto;overflow:hidden}
.feature .ph .blur{position:absolute;inset:0;background-size:cover;background-position:center;
  filter:blur(30px) saturate(1.05) brightness(.9);transform:scale(1.1)}
.feature .ph img{position:relative;object-fit:cover;object-position:center 70%}
.feature .ph.soft img{object-fit:contain}
.sheet{background:#fff;padding:24px 28px 26px;display:flex;flex-direction:column;flex:1 1 auto}
.f-name{font-size:38px;line-height:1.04;font-weight:800;letter-spacing:-.025em;color:#0d4653}
.f-name a:hover{text-decoration:underline}
.f-sub{color:#5f5a53;font-size:15px;margin-top:8px}
.spec{display:grid;grid-template-columns:1fr 1fr;gap:0 26px;margin:16px 0 2px;
  border-top:1px solid #ece7e0;padding-top:6px}
.spec div{display:flex;gap:12px;font-size:14.5px;border-bottom:1px solid #f1ede7;padding:9px 0}
.spec span{color:#8b847b;min-width:74px}
.spec b{font-weight:600;color:#141414}
.buy{display:flex;align-items:center;justify-content:space-between;gap:18px;margin-top:16px;flex-wrap:wrap}
.f-price{font-size:40px;font-weight:800;letter-spacing:-.03em;line-height:1;color:#0d4653}
.f-price s{display:block;font-size:12.5px;font-weight:500;color:#8b847b;letter-spacing:0;
  margin-top:8px;text-decoration:none;opacity:.85}
.btn{background:linear-gradient(90deg,#ff5a3c,#ff9f1c);color:#fff;border:0;white-space:nowrap;
  border-radius:12px;padding:16px 30px;font-weight:700;font-size:16px;
  display:inline-flex;align-items:center;justify-content:center;transition:transform .15s ease,box-shadow .15s ease;
  box-shadow:0 10px 22px rgba(255,95,50,.26)}
.btn:hover{transform:translateY(-1px);box-shadow:0 14px 28px rgba(255,95,50,.32)}
.side{display:grid;gap:20px;align-content:start}
.wide{display:grid;grid-template-columns:44% 1fr;background:#fff;border-radius:22px;overflow:hidden;
  min-height:206px;box-shadow:0 14px 34px rgba(20,20,20,.07)}
.wide .ph{position:relative;background:#e8e3dc}
.wide .txt{padding:16px 18px;display:flex;flex-direction:column;gap:6px;min-width:0}
.wide h3{font-size:19px;font-weight:800;letter-spacing:-.02em;line-height:1.18;color:#16202a;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.tiles{display:grid;grid-template-columns:1fr 1fr;gap:20px}
.tile{background:#fff;border-radius:22px;overflow:hidden;display:flex;flex-direction:column;
  box-shadow:0 14px 34px rgba(20,20,20,.07);min-width:0}
.tile .ph{position:relative;height:150px;background:linear-gradient(135deg,#dbe6f0,#eef2f6)}
.tile .ph img,.wide .ph img{object-position:center 62%}
.tile .bd{padding:14px 16px 16px;display:flex;flex-direction:column;gap:6px;flex:1;min-width:0}
/* Перетаскивание карточек (владелец 25.11.2026): тащу отель на место главного —
   он становится большим, а тот встаёт на его место. */
.board article,.grid article{cursor:grab;transition:transform .16s ease,box-shadow .16s ease}
.board article:active,.grid article:active{cursor:grabbing}
article.izzi-drag{opacity:.35}
article.izzi-over{outline:3px solid #ff8a55;outline-offset:-3px;border-radius:22px}
body.izzi-dragging .top,body.izzi-dragging .lead{user-select:none}
.tile h3{font-size:16.5px;font-weight:800;letter-spacing:-.015em;line-height:1.2;color:#16202a;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.meta{color:#8b847b;font-size:12.5px}
.row-meta{color:#5f5a53;font-size:13.5px;display:flex;gap:8px;flex-wrap:wrap}
.pill{background:#efece5;border-radius:999px;padding:4px 10px;font-size:12px;color:#0d4653;font-weight:600}
.price{font-size:19px;font-weight:800;letter-spacing:-.02em;margin-top:auto;padding-top:6px;white-space:nowrap;color:#0d4653}
.price small{display:block;font-size:12px;font-weight:500;color:#8b847b;letter-spacing:0}
.btn.sm{padding:9px 14px;font-size:13px;border-radius:10px;box-shadow:none;white-space:nowrap}
.buyrow{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;
  margin-top:auto;padding-top:10px}
.buyrow .btn{width:auto;flex:0 0 auto}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:20px;margin-top:20px}
.desc{color:#6b655d;font-size:12.5px;line-height:1.42;margin-top:2px;
  display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.flt{color:#5a544c;font-size:12.5px;line-height:1.5;margin-top:6px;white-space:pre-line}
.flt b{font-weight:600;color:#141414}
.sec{display:flex;align-items:baseline;justify-content:space-between;gap:16px;margin:34px 0 0}
.sec h2{font-size:26px;font-weight:800;letter-spacing:-.02em;color:#0d4653}
.sec span{color:#8b847b;font-size:13px}
.foot{border-top:1px solid #e8e2da;margin-top:44px;padding:22px 0 60px;color:#8b847b;font-size:13px;
  display:flex;gap:12px;justify-content:space-between;flex-wrap:wrap}
.note{background:#fff3e3;border:1px solid #f2dfc2;border-radius:14px;padding:12px 16px;color:#8a5a17;
  font-size:13.5px;margin:16px 0}
.find{display:flex;align-items:center;gap:12px;margin:0 0 18px}
.find input{flex:1;max-width:420px;background:#fff;border:1px solid #e6e0d8;border-radius:14px;
  padding:13px 16px;font-size:15px;font-family:inherit;outline:none;color:#141414}
.find input:focus{border-color:#0d4653;box-shadow:0 0 0 4px rgba(13,70,83,.12)}
.find span{color:#8b847b;font-size:13px}
article[hidden]{display:none!important}
.ph.blank{display:flex;align-items:center;justify-content:center;
  background:linear-gradient(135deg,#d5e3f1,#eef3f8)}
.ph.blank{flex-direction:column;gap:6px}
.ph.blank span{font-size:40px;font-weight:800;color:rgba(13,70,83,.28);letter-spacing:-.03em}
.ph.blank em{font-style:normal;font-size:11.5px;color:rgba(13,70,83,.55);letter-spacing:.02em}
.badge{position:absolute;top:14px;left:14px;background:rgba(255,255,255,.94);border-radius:999px;
  padding:6px 12px;font-size:11.5px;font-weight:700;letter-spacing:.02em;color:#141414}
@media(max-width:1040px){
  .board{grid-template-columns:1fr}
  .feature .ph{aspect-ratio:16/9}
  .f-name{font-size:30px}
}
@media(max-width:640px){
  .wrap{padding:0 14px 30px}
  .top{padding:18px 0 2px}
  .logo{font-size:19px}
  .lead{font-size:13.5px;padding-bottom:14px}
  .board{gap:14px}
  .feature{border-radius:20px}
  .feature .ph{aspect-ratio:4/3}
  .sheet{padding:14px 16px 16px}
  .f-name{font-size:20px;line-height:1.12}
  .f-sub{font-size:12.5px;margin-top:4px}
  .spec{grid-template-columns:1fr;margin:8px 0 0;gap:0}
  .spec div{font-size:12.5px;padding:5px 0;gap:8px}
  .spec span{min-width:62px}
  .f-price{font-size:26px}
  .f-price s{font-size:11.5px;margin-top:5px}
  .buy{margin-top:10px;gap:10px;flex-wrap:nowrap}
  .buy .btn{padding:12px 16px;font-size:14px;width:auto;flex:0 0 auto}
  .btn{padding:13px 20px;font-size:15px;width:100%}
  .btn.sm{padding:9px 12px;font-size:12.5px;border-radius:10px;width:auto;flex:0 0 auto}
  .buy .btn.sm{width:auto}
  .buyrow{gap:8px;flex-wrap:nowrap;justify-content:space-between}
  .price{font-size:18px}
  .tile .ph{height:170px}
  .wide{grid-template-columns:1fr}
  .wide .ph{min-height:170px}
  .tiles{grid-template-columns:1fr}
  .tile .ph{height:200px}
  .sec h2{font-size:21px}
  .grid{grid-template-columns:1fr}
  .spec-on-phone{display:none}
}
"""


def money(v):
    try:
        return f"{int(round(float(v))):,}".replace(",", " ") + " ₽"
    except (TypeError, ValueError):
        return "—"


def _meal(m):
    return {
        "RO": "Без питания", "BB": "Завтраки", "HB": "Завтрак и ужин",
        "FB": "Завтрак, обед и ужин", "AI": "Всё включено", "UAI": "Всё включено (ультра)",
    }.get(str(m or "").upper(), str(m or ""))


def _img(h):
    media = h.get("media")
    if not media:
        return ""
    try:
        arr = json.loads(media) if isinstance(media, str) else media
    except (ValueError, TypeError):
        arr = []
    if isinstance(arr, list) and arr:
        return str(arr[0] or "")
    if isinstance(media, str) and media.startswith("http"):
        return media
    return ""


def _dates(h):
    """«10–17 июня · 7 ночей» — из того, что дал оператор. Нет дат — только ночи."""
    off = h.get("offer") or {}
    nights = off.get("nights") or 0
    raw = str(h.get("date_from") or h.get("dep_time") or "")
    tail = f"{int(nights)} ночей" if nights else ""
    months = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
              "августа", "сентября", "октября", "ноября", "декабря"]
    day = None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y"):
        try:
            day = dt.datetime.strptime(raw[:10] if fmt == "%Y-%m-%d" else raw[:8], fmt)
            break
        except (ValueError, TypeError):
            continue
    if day:
        end = day + dt.timedelta(days=int(nights)) if nights else None
        if end:
            span = f"{day.day}–{end.day} {months[end.month - 1]}"
        else:
            span = f"{day.day} {months[day.month - 1]}"
        return " · ".join(x for x in [span, tail] if x)
    return tail


def _photo_block(h, cls=""):
    img = _img(h)
    name = html.escape(str(h.get("name") or ""))
    if not img:
        letter = (str(h.get("name") or "?").strip()[:1] or "?").upper()
        return (f'<div class="ph blank{(" " + cls) if cls else ""}">'
                f'<span>{html.escape(letter)}</span><em>фото нет</em></div>')
    return (f'<div class="ph{(" " + cls) if cls else ""}">'
            f'<i class="blur" style="background-image:url({html.escape(img)})"></i>'
            f'<img src="{html.escape(img)}" alt="{name}" loading="lazy"></div>')


def _spec(h):
    """Строки «Номер / Питание / Перелёт» — только те, что реально известны."""
    off = h.get("offer") or {}
    rows = []
    room = str(h.get("packet_name") or "").strip()
    if room:
        rows.append(("Номер", room[:48]))
    if off.get("meal"):
        rows.append(("Питание", _meal(off["meal"])))
    if h.get("stars"):
        rows.append(("Категория", f"{int(h['stars'])}★"))
    flights = h.get("flight") or []
    if isinstance(flights, list):
        for line in flights[:2]:
            text = str(line or "").strip()
            text = text.replace("✈ ", "").replace("↩ ", "")
            if text:
                rows.append(("Перелёт", text[:96]))
    return rows


def _price(h, t):
    off = h.get("offer") or {}
    price = off.get("price")
    if not price:
        return '<div class="f-price">по запросу</div>'
    markup = t.get("markup_pct", 0)
    value = core.apply_markup(price, markup) if markup else price
    tail = f"<s>у оператора {money(price)}</s>" if markup else "<s>за двоих, перелёт и отель</s>"
    return f'<div class="f-price">{money(value)}{tail}</div>'


def _name(h):
    try:
        import podbory
        link, _src = podbory.name_link(h)
    except Exception:
        link = ""
    if link:
        return (f'<a href="{html.escape(link)}" target="_blank" rel="noopener noreferrer" '
                f'title="Посмотреть отель">{html.escape(str(h.get("name") or ""))}</a>')
    return html.escape(str(h.get("name") or ""))


def _cta(h, t):
    q = f'hotel={html.escape(str(h.get("slug") or ""))}'
    if t.get("pid"):
        q += f'&amp;p={html.escape(str(t["pid"]))}'
    return (f'<a class="btn" href="/{t["id"]}/lead?{q}">Хочу сюда</a>')


def _cta_sm(h, t):
    return _cta(h, t).replace('class="btn"', 'class="btn sm"')


def feature(h, t):
    """Главный отель подборки: фото на весь блок, снизу белая плашка с ценой."""
    where = " · ".join(x for x in [h.get("region") or "", h.get("country") or ""] if x)
    dates = _dates(h)
    sub = " · ".join(x for x in [where, dates] if x)
    rows = _spec(h)
    spec = "".join(f"<div><span>{html.escape(k)}</span><b>{html.escape(v)}</b></div>" for k, v in rows)
    spec_html = f'<div class="spec">{spec}</div>' if spec else ""
    return (
        '<article class="feature">'
        f'{_photo_block(h)}'
        '<div class="sheet">'
        f'<h1 class="f-name">{_name(h)}</h1>'
        f'<div class="f-sub">{html.escape(sub)}</div>'
        f'{spec_html}'
        '<div class="buy">'
        f'{_price(h, t)}'
        f'{_cta(h, t)}'
        '</div></div></article>'
    )


def wide_card(h, t):
    """Компактная карточка: фото слева, текст справа."""
    off = h.get("offer") or {}
    where = " · ".join(x for x in [h.get("region") or "", h.get("country") or ""] if x)
    dates = _dates(h)
    meta = " · ".join(x for x in [where, dates] if x)
    facts = [x for x in [str(h.get("packet_name") or "").strip()[:34], _meal(off.get("meal")) if off.get("meal") else ""] if x]
    pills = "".join(f'<span class="pill">{html.escape(x)}</span>' for x in facts)
    price = off.get("price")
    value = core.apply_markup(price, t.get("markup_pct", 0)) if price and t.get("markup_pct", 0) else price
    return (
        '<article class="wide">'
        f'{_photo_block(h)}'
        '<div class="txt">'
        f'<h3>{_name(h)}</h3>'
        f'<div class="meta">{html.escape(meta)}</div>'
        f'<div class="row-meta">{pills}</div>'
        f'<div class="buyrow"><div class="price">{money(value) if value else "по запросу"}</div>'
        f'{_cta_sm(h, t)}</div>'
        '</div></article>'
    )


def tile(h, t):
    """Плитка: фото сверху, текст снизу."""
    off = h.get("offer") or {}
    where = " · ".join(x for x in [h.get("region") or "", h.get("country") or ""] if x)
    dates = _dates(h)
    meta = " · ".join(x for x in [where, dates] if x)
    facts = [x for x in [str(h.get("packet_name") or "").strip()[:28], _meal(off.get("meal")) if off.get("meal") else ""] if x]
    pills = "".join(f'<span class="pill">{html.escape(x)}</span>' for x in facts)
    price = off.get("price")
    value = core.apply_markup(price, t.get("markup_pct", 0)) if price and t.get("markup_pct", 0) else price
    desc = str(h.get("desc") or "").strip()
    return (
        '<article class="tile">'
        f'{_photo_block(h)}'
        '<div class="bd">'
        f'<h3>{_name(h)}</h3>'
        f'<div class="meta">{html.escape(meta)}</div>'
        f'<div class="row-meta">{pills}</div>'
        + (f'<div class="desc">{html.escape(desc[:150])}</div>' if desc else "")
        + f'<div class="buyrow"><div class="price">{money(value) if value else "по запросу"}</div>'
        f'{_cta_sm(h, t)}</div>'
        '</div></article>'
    )


def rest_card(h, t):
    """Остальные отели — та же плитка, но с составом пакета, если он есть."""
    return tile(h, t)


def _mark(html_str, idx):
    """Ставит на карточку её номер в подборке и разрешает перетаскивание."""
    return html_str.replace('<article class="',
                            f'<article data-i="{int(idx)}" draggable="true" class="', 1)


def _card_pool(cards, t, pid):
    """Каждый отель в трёх видах — большой, широкий, плитка.

    Перетаскивание в браузере не пересобирает разметку: оно берёт готовый вид из этого
    склада. Так карточки не разъезжаются и не расходятся с серверной вёрсткой.
    """
    out = [f'<div id="cardpool" hidden data-count="{len(cards)}" '
           f'data-pid="{html.escape(str(pid or ""))}">']
    for i, h in enumerate(cards):
        out.append(f'<template data-i="{i}" data-kind="feature">{feature(h, t)}</template>')
        out.append(f'<template data-i="{i}" data-kind="wide">{wide_card(h, t)}</template>')
        out.append(f'<template data-i="{i}" data-kind="tile">{tile(h, t)}</template>')
    out.append('</div>')
    return "".join(out)


def _drag_script():
    """Перестановка карточек перетаскиванием + запоминание порядка в браузере."""
    return """<script>(function(){
var pool=document.getElementById('cardpool'); if(!pool) return;
var live=document.getElementById('board-live'); if(!live) return;
var n=parseInt(pool.getAttribute('data-count'),10)||0; if(n<2) return;
var tpl={};[].forEach.call(pool.querySelectorAll('template'),function(t){
  tpl[t.getAttribute('data-kind')+':'+t.getAttribute('data-i')]=t;});
var key='izziOrder:'+(pool.getAttribute('data-pid')||location.pathname);
var order=[];try{order=JSON.parse(localStorage.getItem(key)||'null')||[];}catch(e){order=[];}
var ok=Array.isArray(order)&&order.length===n;
if(ok){var seen={};order.forEach(function(v){if(!(v>=0&&v<n)||seen[v])ok=false;seen[v]=1;});}
if(!ok){order=[];for(var i=0;i<n;i++)order.push(i);}
function clone(kind,idx){var t=tpl[kind+':'+idx];if(!t)return null;
  var f=document.importNode(t.content,true);var el=f.querySelector('article');
  if(el){el.setAttribute('draggable','true');el.setAttribute('data-i',String(idx));}return f;}
function build(){
  live.innerHTML='';
  var board=document.createElement('div');board.className='board';
  board.appendChild(clone('feature',order[0]));
  var side=document.createElement('div');side.className='side';
  if(n>1)side.appendChild(clone('wide',order[1]));
  var t2=[];if(n>2)t2.push(order[2]);if(n>3)t2.push(order[3]);
  if(t2.length){var tl=document.createElement('div');tl.className='tiles';
    t2.forEach(function(i){var c=clone('tile',i);if(c)tl.appendChild(c);});side.appendChild(tl);}
  board.appendChild(side);live.appendChild(board);
  var rest=order.slice(4);
  if(rest.length){
    var sec=document.createElement('div');sec.className='sec';
    sec.innerHTML='<h2>Ещё варианты</h2><span>всего '+n+'</span>';live.appendChild(sec);
    var g=document.createElement('div');g.className='grid';
    rest.forEach(function(i){var c=clone('tile',i);if(c)g.appendChild(c);});live.appendChild(g);}
  bind();
}
var from=-1;
function bind(){
  [].forEach.call(live.querySelectorAll('article[data-i]'),function(a){
    a.addEventListener('dragstart',function(e){from=parseInt(a.getAttribute('data-i'),10);
      a.classList.add('izzi-drag');document.body.classList.add('izzi-dragging');
      try{e.dataTransfer.setData('text/plain',String(from));e.dataTransfer.effectAllowed='move';}catch(x){}});
    a.addEventListener('dragend',function(){a.classList.remove('izzi-drag');
      document.body.classList.remove('izzi-dragging');
      [].forEach.call(live.querySelectorAll('.izzi-over'),function(x){x.classList.remove('izzi-over');});});
    a.addEventListener('dragover',function(e){e.preventDefault();a.classList.add('izzi-over');});
    a.addEventListener('dragleave',function(){a.classList.remove('izzi-over');});
    a.addEventListener('drop',function(e){
      e.preventDefault();a.classList.remove('izzi-over');
      var to=parseInt(a.getAttribute('data-i'),10);
      if(isNaN(to)||from<0||to===from)return;
      var p1=order.indexOf(from),p2=order.indexOf(to);
      if(p1<0||p2<0)return;
      order[p1]=to;order[p2]=from;from=-1;
      try{localStorage.setItem(key,JSON.stringify(order));}catch(x){}
      build();
    });
  });
}
build();
})();</script>"""


def manager_card(manager, photo=None, role=None, phone=None, tg=None):
    """Кто собрал подборку: фото, имя, роль и способ связи.

    Владелец 25.11.2026: «убери найти отель — это туристам не нужно — сюда размести
    профайл менеджера с фото». Нет фото — монограмма из первой буквы имени, чтобы
    блок не разъезжался и не подставлялось чужое лицо.
    """
    name = str(manager or "").strip()
    if not name:
        return ""
    parts = name.split()
    short = " ".join([parts[0]] + [p[0] + "." for p in parts[1:2]])
    initial = (parts[0][0] if parts and parts[0] else "I").upper()
    src = str(photo or "").strip()
    if src and not (src.startswith("https://") or src.startswith("data:image/")):
        src = ""
    ava = (f'<img src="{html.escape(src, quote=True)}" alt="{html.escape(short)}" '
           'onerror="this.remove()">') if src else html.escape(initial)
    # «менеджер» второй раз не пишем: получалось «ваш менеджер · менеджер».
    role_txt = str(role or "").strip()
    if role_txt.lower() in ("менеджер", "manager"):
        role_txt = ""
    sub = " · ".join(x for x in ("ваш менеджер", role_txt) if x)
    contact = ""
    tel = "".join(ch for ch in str(phone or "") if ch.isdigit() or ch == "+")
    if tg:
        nick = str(tg).strip().lstrip("@")
        if nick:
            contact = f'<a class="write" href="https://t.me/{html.escape(nick, quote=True)}" target="_blank" rel="noopener">Написать</a>'
    if not contact and tel:
        shown = str(phone).strip()
        # На узком экране номер выдавливает имя — там кнопка говорит «Позвонить».
        contact = (f'<a class="write" href="tel:{html.escape(tel, quote=True)}">'
                   f'<span class="tel-full">{html.escape(shown)}</span>'
                   '<span class="tel-short">Позвонить</span></a>')
    # На узком телефоне «ваш менеджер» не помещается и обрезалось многоточием —
    # там остаётся просто «менеджер».
    sub_html = ('<span class="your">ваш </span>менеджер' if sub == "ваш менеджер"
                else html.escape(sub))
    return (f'<div class="who"><div class="ava">{ava}</div>'
            f'<div class="who-t"><b>{html.escape(short)}</b>'
            f'<span>{sub_html}</span></div>{contact}</div>')


def page(t, hotels, title=None, carousel=False, client=None, manager=None,
         manager_photo=None, manager_role=None, manager_phone=None, manager_tg=None,
         hidden_banner=False, expired=False, created=None):
    """Собирает страницу. Первый отель — крупно, два следующих — справа, остальные — плитками."""
    stamp = dt.datetime.now().strftime("%d.%m.%Y %H:%M")
    head = html.escape(str(title or t.get("top") or "Подборка"))
    cards = list(hotels or [])
    brand = "Izzi"
    where = ""
    for h in cards:
        where = str(h.get("country") or h.get("region") or "")
        if where:
            break
    crumbs = "".join(f'<i></i>{html.escape(x)}' for x in
                     ["Подборка путешествий", where] if x)
    lead_bits = []
    if client:
        lead_bits.append(f"<b>клиент {html.escape(client)}</b>")
    # Имя менеджера теперь в карточке под заголовком (фото, роль, контакт) —
    # второй раз в строке не пишем, чтобы не дублировать.
    if not lead_bits:
        lead_bits.append("цены и наличие — на момент сборки")
    lead = " · ".join(lead_bits)
    # Поиск по отелям туристам не нужен (владелец 25.11.2026) — наверху профиль менеджера.
    who = manager_card(manager, manager_photo, manager_role, manager_phone, manager_tg)

    first, second, third = (cards + [None, None, None])[:3]
    rest = cards[3:]

    body = []
    if first:
        body.append('<div id="board-live">')
        body.append('<div class="board">')
        body.append(_mark(feature(first, t), 0))
        body.append('<div class="side">')
        if second:
            body.append(_mark(wide_card(second, t), 1))
        pair = [c for c in (third,) if c]
        # Четвёртый отель уходит в пару к третьему: справа две плитки в ряд.
        if len(cards) > 3:
            pair.append(cards[3])
            rest = cards[4:]
        else:
            rest = []
        if pair:
            body.append('<div class="tiles">'
                        + "".join(_mark(tile(h, t), i) for i, h in enumerate(pair, start=2)) + '</div>')
        body.append('</div></div>')
    if rest:
        body.append(f'<div class="sec"><h2>Ещё варианты</h2>'
                    f'<span>всего {len(cards)}</span></div>')
        body.append('<div class="grid">'
                    + "".join(_mark(rest_card(h, t), 4 + i) for i, h in enumerate(rest)) + '</div>')
    if first:
        body.append('</div>')
        body.append(_card_pool(cards, t, t.get("pid")))
        body.append(_drag_script())

    note = ""
    if hidden_banner:
        note = ('<div class="note">Подборка помечена как скрытая: по ссылке её видите только вы. '
                'Турист увидит её после того, как менеджер откроет доступ.</div>')
    if expired:
        day = html.escape(str(created or ""))[:10]
        note += (f'<div class="note">Подборка собрана {day} — цены и наличие могли измениться. '
                 'Менеджер обновит её, когда вы попросите.</div>')

    return (
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{head} — {brand}</title>'
        f'<style>{CSS.replace("@FONT@", FONT)}</style></head><body><div class="wrap">'
        f'<div class="top"><div class="logo">{brand}{crumbs}</div></div>'
        f'<div class="lead">{lead}</div>'
        f'{who}'
        f'{note}'
        + "".join(body) +
        f'<div class="foot"><span>{html.escape(str(t.get("phone") or ""))}</span>'
        f'<span>Цены обновлены {stamp}</span></div>'
        '</div>'
        '</body></html>'
    )
