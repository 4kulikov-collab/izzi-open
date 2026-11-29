import re
"""Витрина курорта и страница отеля.

Каталог курорта строится из кеша: на входе справочник отелей (28 848), на выходе —
только те, по кому есть живая цена «от» за последние сутки. Правило владельца:
на массовом продукте показываем цену «от», «по запросу» — только на сложном.
Поэтому отель без цены в каталог не попадает (но остаётся в базе для страницы отеля).
"""

import datetime as dt
import html
import json
import urllib.parse

import core
import render
from functools import lru_cache

PER_PAGE = 24
CACHE_HOURS = 24

SORTS = {
    "price": "по цене",
    "rating": "по оценке",
    "stars": "по звёздам",
}

MEAL_FILTERS = [
    ("", "любое питание"),
    ("AI", "всё включено"),
    ("UAI", "ultra all inclusive"),
    ("HB", "полупансион"),
    ("BB", "завтраки"),
]




def catalog_of(tid):
    """Чей справочник брать. У сетевых брендов своего каталога пока нет — показываем общий кеш Турмаркета,
    а наценку и оформление берём от бренда."""
    if tid in ("turmarket", "travelhub63"):
        return tid
    return "turmarket"

def _best_sql(region=None, country=None):
    """CTE: лучшая (самая дешёвая) цена на отель за сутки. Звёзды и питание — во внешнем запросе."""
    where = ["o.tenant_id=?", "o.seen_at >= datetime('now', ?)"]
    args = []
    if region:
        where.append("h.region=?")
        args.append(region)
    elif country:
        where.append("h.country=?")
        args.append(country)
    best = (
        "WITH best AS (SELECT o.hotel_id, o.price, o.nights, o.meal, o.seen_at, o.date_from, o.date_to, "
        "ROW_NUMBER() OVER (PARTITION BY o.hotel_id ORDER BY o.price ASC, o.seen_at DESC) rn "
        f"FROM offers o JOIN hotels h ON h.id=o.hotel_id WHERE {' AND '.join(where)}) "
    )
    return best, args


def _row_to_hotel(r):
    """Строка joined-запроса → отель в форме, которую понимает render.card."""
    h = dict(r)
    h["offer"] = {
        "price": h.get("b_price"),
        "nights": h.get("b_nights"),
        "meal": h.get("b_meal"),
        "seen_at": h.get("b_seen"),
        "date_from": h.get("b_date_from"),
        "date_to": h.get("b_date_to"),
        "stale": False,
        "source": "tourvisor-api",
    }
    h["desc"] = " ".join(html.unescape(h.get("description") or "").split())
    return h


def hotels_of_region(tid, region=None, country=None, stars=None, meal=None,
                     sort="price", page=1, per=PER_PAGE):
    """Отели с ценой «от»: фильтры, сортировка, страницы. Возвращает (отели, всего)."""
    cat = catalog_of(tid)
    best, args = _best_sql(region, country)
    args = [cat, f"-{CACHE_HOURS} hours"] + args
    cond = ["h.tenant_id=? AND b.rn=1"]
    cargs = [cat]
    if region:
        cond.append("h.region=?")
        cargs.append(region)
    elif country:
        cond.append("h.country=?")
        cargs.append(country)
    if stars:
        cond.append("h.stars=?")
        cargs.append(int(stars))
    if meal:
        cond.append("upper(replace(coalesce(b.meal,''),' ',''))=?")
        cargs.append(meal.upper().replace(" ", ""))
    where = " AND ".join(cond)
    order = {"price": "b.price ASC", "rating": "coalesce(h.rating,0) DESC, b.price ASC",
             "stars": "coalesce(h.stars,0) DESC, b.price ASC"}.get(sort, "b.price ASC")
    # отели с фото — первыми: витрина не должна начинаться с пустых рамок
    order = "(case when h.sletat_photos like '%http%' then 0 else 1 end), " + order
    sel = ("SELECT h.*, b.price AS b_price, b.nights AS b_nights, b.meal AS b_meal, "
           "b.seen_at AS b_seen, b.date_from AS b_date_from, b.date_to AS b_date_to "
           "FROM hotels h JOIN best b ON b.hotel_id=h.id ")
    con = core.connect()
    try:
        row = con.execute(f"{best}SELECT count(*), min(b.price) FROM hotels h JOIN best b ON b.hotel_id=h.id WHERE {where}",
                          args + cargs).fetchone()
        total, min_price = row[0], row[1]
        rows = [dict(r) for r in con.execute(
            f"{best}{sel}WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
            args + cargs + [per, max(0, (page - 1)) * per])]
    finally:
        con.close()
    return [_row_to_hotel(r) for r in rows], total, min_price


def region_stats(tid, region):
    """Сколько отелей курорта имеет цену и от какой суммы стартует отдых."""
    con = core.connect()
    try:
        row = con.execute(
            """WITH best AS (SELECT o.hotel_id, o.price,
                    ROW_NUMBER() OVER (PARTITION BY o.hotel_id ORDER BY o.price, o.seen_at DESC) rn
                 FROM offers o JOIN hotels h ON h.id=o.hotel_id
                 WHERE o.tenant_id=? AND o.seen_at >= datetime('now', ?) AND h.region=?)
               SELECT count(*), min(price), max(price) FROM best WHERE rn=1""",
            (catalog_of(tid), f"-{CACHE_HOURS} hours", region)).fetchone()
        in_catalog = con.execute(
            "SELECT count(*) FROM hotels WHERE tenant_id=? AND region=?", (catalog_of(tid), region)).fetchone()[0]
    finally:
        con.close()
    return {"with_price": row[0] or 0, "min": row[1], "max": row[2], "in_catalog": in_catalog}


def regions_with_prices(tid, country="Египет"):
    """Курорты страны, где есть живые цены: для навигации по витрине."""
    con = core.connect()
    try:
        rows = con.execute(
            """WITH best AS (SELECT o.hotel_id, o.price,
                    ROW_NUMBER() OVER (PARTITION BY o.hotel_id ORDER BY o.price, o.seen_at DESC) rn
                 FROM offers o JOIN hotels h ON h.id=o.hotel_id
                 WHERE o.tenant_id=? AND o.seen_at >= datetime('now', ?) AND h.country=?)
               SELECT h.region, count(*), min(b.price)
                 FROM best b JOIN hotels h ON h.id=b.hotel_id WHERE b.rn=1
                GROUP BY h.region ORDER BY 2 DESC""",
            (catalog_of(tid), f"-{CACHE_HOURS} hours", country)).fetchall()
    finally:
        con.close()
    return [{"region": r[0], "count": r[1], "min": r[2]} for r in rows if r[0]]


_TR = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z",
       "и": "i", "й": "i", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
       "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sch",
       "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya"}

SLUG_FIXED = {"Хургада": "hurgada", "Шарм-эль-Шейх": "sharm", "Хиккадува": "hikkaduwa",
              "Унаватуна": "unawatuna", "Негомбо": "negombo", "Бентота": "bentota",
              "Паттайя": "pattaya", "Самуи": "samui", "Абу-Даби": "abu-dhabi",
              "Марса-Алам": "marsa-alam", "Марса Алам": "marsa-alam"}

# падежи для курортов, которые встречаются в заголовках; остальные — без падежа
REGION_CASES = {
    "Хургада": ("Хургады", "Хургаде"), "Шарм-эль-Шейх": ("Шарм-эль-Шейха", "Шарм-эль-Шейхе"),
    "Анталья": ("Антальи", "Анталье"), "Кемер": ("Кемера", "Кемере"), "Белек": ("Белека", "Белеке"),
    "Сиде": ("Сиде", "Сиде"), "Аланья": ("Аланьи", "Аланье"), "Бодрум": ("Бодрума", "Бодруме"),
    "Мармарис": ("Мармариса", "Мармарисе"), "Фетхие": ("Фетхие", "Фетхие"),
    "Чешме": ("Чешме", "Чешме"), "Стамбул": ("Стамбула", "Стамбуле"),
    "Каппадокия": ("Каппадокии", "Каппадокии"), "Измир": ("Измира", "Измире"),
    "Пхукет": ("Пхукета", "Пхукете"), "Паттайя": ("Паттайи", "Паттайе"), "Самуи": ("Самуи", "Самуи"),
    "Краби": ("Краби", "Краби"), "Бангкок": ("Бангкока", "Бангкоке"),
    "Дубай": ("Дубая", "Дубае"), "Абу-Даби": ("Абу-Даби", "Абу-Даби"),
    "Мальдивы": ("Мальдив", "Мальдивах"), "Каир": ("Каира", "Каире"),
    "Марса-Алам": ("Марса-Алам", "Марса-Алам"), "Дахаб": ("Дахаба", "Дахабе"),
    "Негомбо": ("Негомбо", "Негомбо"), "Канди": ("Канди", "Канди"),
    "Коггала": ("Коггалы", "Коггале"), "Бентота": ("Бентоты", "Бентоте"),
}


def slug_region(name):
    n = (name or "").strip()
    if not n:
        return ""
    if n in SLUG_FIXED:
        return SLUG_FIXED[n]
    out = "".join(_TR.get(ch, ch) for ch in n.lower())
    return re.sub(r"[^a-z0-9]+", "-", out).strip("-")


@lru_cache(maxsize=512)
def region_by_slug(tid, slug):
    """Слаг из адреса → название курорта из базы."""
    if not slug:
        return ""
    con = core.connect()
    try:
        rows = [r[0] for r in con.execute(
            "SELECT DISTINCT region FROM hotels WHERE (tenant_id=? OR tenant_id=?) AND region IS NOT NULL",
            (tid, catalog_of(tid))).fetchall()]
    finally:
        con.close()
    for name in rows:
        if slug_region(name) == slug:
            return name
    return ""


def region_gen(slug, name):
    return REGION_CASES.get(name, (name, name))[0]


def region_prep(slug, name):
    return REGION_CASES.get(name, (name, name))[1]

REGION_INTRO = {
    "hurgada": ("Хургада", "Красное море рядом с отелем, песчаные бухты и коралловые рифы. "
                           "Сюда летят за тёплым морем круглый год, понырять и не переплатить."),
    "sharm": ("Шарм-эль-Шейх", "Бухты с кристальной водой, лучшие рифы Египта и отели, "
                                "где всё включено в цену. Сюда — за снорклингом и спокойным морем."),
}


def _q(**kw):
    return urllib.parse.urlencode({k: v for k, v in kw.items() if v not in (None, "", 0)})


def _filters_html(t, region_slug, arg):
    """Чипы фильтров: звёзды, питание, сортировка. Ссылки — обычные GET."""
    def chip(label, href, on):
        cls = "chip on" if on else "chip"
        return f'<a class="{cls}" href="{html.escape(href)}">{html.escape(label)}</a>'

    base = f"/{t['id']}/k/{region_slug}"
    out = ['<span class="grp">Звёзды</span>']
    stars_now = str(arg.get("stars") or "")
    out.append(chip("Все звёзды", f"{base}?{_q(meal=arg.get('meal'), sort=arg.get('sort'))}", not stars_now))
    for s in (5, 4, 3):
        out.append(chip(f"{s}★", f"{base}?{_q(stars=s, meal=arg.get('meal'), sort=arg.get('sort'))}",
                        stars_now == str(s)))
    out.append('<span class="grp">Питание</span>')
    meal_now = (arg.get("meal") or "").upper()
    for code, label in MEAL_FILTERS:
        out.append(chip(label, f"{base}?{_q(stars=arg.get('stars'), meal=code, sort=arg.get('sort'))}",
                        meal_now == code))
    sort_now = arg.get("sort") or "price"
    out.append('<span class="grp">Порядок</span>')
    for key, label in SORTS.items():
        out.append(chip(label, f"{base}?{_q(stars=arg.get('stars'), meal=arg.get('meal'), sort=key)}",
                        sort_now == key))
    return '<div class="chips">' + "".join(out) + "</div>"


GUIDE_CSS = """
.seenbox{background:#f2f8f4;border:1px solid #cbe6d8;border-radius:14px;padding:16px 16px 6px;margin:0 0 22px}
.seenhead{font-size:20px;font-weight:700;color:#0f8a5f;margin-bottom:4px}
.seenlead{font-size:13.5px;color:#41564d;margin:0 0 14px}

.wrap{max-width:1120px;margin:0 auto;padding:0 16px}
.top{display:flex;align-items:center;justify-content:space-between;padding:18px 0}
.top .brand{font-weight:800;font-size:19px;letter-spacing:.02em}
.top a{color:#0d4653;text-decoration:none;font-weight:700;font-size:14px}
h1{font-size:34px;line-height:1.15;margin:8px 0 6px;font-weight:800}
.lead{color:#5b6b7a;font-size:15px;line-height:1.55;max-width:640px;margin-bottom:6px}
.count{color:#0f8a5f;font-weight:800;font-size:15px;margin:10px 0 4px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:16px 0 22px}
.chip{background:#fff;border:1px solid #dfe7ee;color:#2b3d4f;text-decoration:none;font-size:13px;
      font-weight:600;padding:8px 14px;border-radius:999px}
.chip.on{background:#0d4653;border-color:#0d4653;color:#fff}
.chips .grp{font-size:11px;letter-spacing:.09em;text-transform:uppercase;color:#93a2b0;
      font-weight:800;align-self:center;margin-left:6px}
.chips .grp:first-child{margin-left:0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:18px}
.grid .card{display:flex;flex-direction:column}
.grid .card .ph img{width:100%;height:100%;object-fit:cover}
.phwrap{height:200px;overflow:hidden;background:#eef3f8}
.phwrap img{width:100%;height:100%;object-fit:cover;display:block;transition:transform .4s}
.card:hover .phwrap img{transform:scale(1.04)}
.phlink{display:block;height:100%}
.body{display:flex;flex-direction:column;flex:1}
.body .hname{font-size:17px;font-weight:800;line-height:1.25;margin-bottom:4px;display:block}
.body .facts{margin:8px 0 6px}
.body .price{font-size:23px;margin:4px 0 0;color:#0f8a5f}
.when{font-size:11px;color:#7d8b99;font-weight:600;margin-bottom:10px}
.acts{margin-top:auto;display:flex;align-items:center;gap:10px}
.acts .cta{flex:1;margin-top:10px}
.ext{font-size:12px;font-weight:700;color:#0d4653;text-decoration:none;white-space:nowrap;margin-top:10px}
.dests{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin:18px 0}
.dest{display:flex;flex-direction:column;gap:4px;background:#fff;border-radius:18px;padding:16px 18px;
      text-decoration:none;color:#15202b;box-shadow:0 10px 24px rgba(21,32,43,.08)}
.dest b{font-size:17px}
.dest span{font-size:13px;color:#0f8a5f;font-weight:700}
.grid .card .cta{margin-top:auto}
.grid .card .cta{margin-top:auto}
.desc{color:#5b6b7a;font-size:13px;line-height:1.5;margin:6px 0 2px;
      display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.hname{color:#15202b;text-decoration:none}
.hname:hover{color:#0f8a5f;text-decoration:underline}
.pager{display:flex;gap:10px;justify-content:center;margin:28px 0 10px}
.pager a,.pager span{background:#fff;border:1px solid #dfe7ee;border-radius:12px;padding:11px 18px;
      color:#0d4653;font-weight:700;text-decoration:none}
.pager .off{opacity:.45}
.foot{margin:34px 0 60px}
.back{display:inline-block;margin:18px 0 0;color:#0d4653;font-weight:700;text-decoration:none}
.hero-photo{position:relative;height:420px;border-radius:20px;overflow:hidden;background:#0b2f38;margin:16px 0 0}
.hero-photo .bg{position:absolute;inset:-24px;background-size:cover;background-position:center;
      filter:blur(26px) saturate(1.15);opacity:.6}
.hero-photo img{position:absolute;inset:0;margin:auto;max-width:100%;max-height:100%;object-fit:contain}
.thumbs{display:flex;gap:8px;margin-top:8px;overflow-x:auto}
.thumbs img{height:86px;border-radius:12px;object-fit:cover}
@media(max-width:640px){.hero-photo{height:260px}}
.hotel-head{display:flex;gap:22px;flex-wrap:wrap;align-items:flex-start;margin-top:8px}
.hotel-head .left{flex:1 1 420px}
.hotel-head .box{flex:0 1 300px;background:#fff;border-radius:20px;padding:20px;
      box-shadow:0 16px 36px rgba(21,32,43,.10)}
.hotel-head .box .price{font-size:28px}
.qbox{margin-top:14px;border-top:1px solid #eef3f8;padding-top:12px}
.qbox .qlab{font-size:11px;font-weight:800;color:#5a6b7a;letter-spacing:.05em;text-transform:uppercase}
.qbox .qrow{display:flex;gap:8px;margin-top:8px;flex-wrap:wrap}
.qbox .qrow label{flex:1 1 84px;font-size:11px;color:#5a6b7a;font-weight:700}
.qbox input,.qbox select{width:100%;border:1px solid #dfe7ee;border-radius:10px;padding:8px 6px;
      font-size:13px;font-family:inherit;background:#fff;color:#15202b;margin-top:3px}
.qbtn{width:100%;margin-top:10px;border:0;border-radius:12px;padding:11px 14px;font-weight:800;
      font-size:14px;cursor:pointer;background:#0f8a5f;color:#fff}
.qbtn[disabled]{opacity:.6;cursor:default}
.qres{margin-top:10px;font-size:13px;line-height:1.5;color:#2b3d4f}
.qres b{font-size:20px;color:#0d4653}
.qres .small{font-size:11px;color:#7b8b98;display:block;margin-top:4px}
.pills{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}
.pills span{background:#f1f6fb;color:#2b3d4f;font-size:12px;font-weight:700;padding:6px 11px;border-radius:999px}
.text{color:#3d4d5c;font-size:15px;line-height:1.65;margin-top:12px}
.modal{position:fixed;inset:0;background:rgba(13,70,83,.55);display:none;align-items:center;
      justify-content:center;padding:16px;z-index:50}
.modal.on{display:flex}
.modal .pad{background:#fff;border-radius:20px;padding:18px;width:min(460px,100%)}
.modal textarea{width:100%;border:1px solid #dfe7ee;border-radius:12px;padding:12px;font-size:15px;
      min-height:88px;font-family:inherit}
.modal .row{display:flex;gap:8px;margin-top:10px}
.modal button{border:0;border-radius:12px;padding:12px 16px;font-weight:800;font-size:14px;cursor:pointer}
.modal .send{background:#0f8a5f;color:#fff;flex:1}
.modal .close{background:#eef3f8;color:#0d4653}
.modal .ans{margin-top:10px;font-size:14px;color:#2b3d4f;line-height:1.6}
.modal .chat-hit{color:#0f8a5f;font-weight:700;text-decoration:none}
@media(max-width:640px){h1{font-size:27px}.gallery{grid-template-columns:1fr}.gallery .big{height:240px}}
"""

QUOTE_JS = """
(function(){
  var b=document.getElementById('qgo'); if(!b) return;
  var res=document.getElementById('qres');
  function esc(s){var d=document.createElement('div');d.textContent=s||'';return d.innerHTML;}
  b.onclick=async function(){
    var d=document.getElementById('qdate').value;
    if(!d){res.textContent='Выберите дату заезда.';return;}
    var old=b.textContent; b.disabled=true; b.textContent='Спрашиваю операторов…';
    res.innerHTML='<span class="small">Запрос ушёл операторам — обычно 5–20 секунд.</span>';
    try{
      var r=await fetch('/api/live-price',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({tenant:TENANT,hotel:HOTEL,date:d,
          nights:+document.getElementById('qnights').value,
          adults:+document.getElementById('qadults').value})});
      var j=await r.json();
      if(j.ok){
        var p=new Date(j.date+'T00:00:00');
        res.innerHTML='<b>'+Math.round(j.price).toLocaleString('ru-RU')+' \u20bd</b>'
          + (j.operator?' · '+esc(j.operator):'')
          + '<span class="small">вылет '+p.toLocaleDateString('ru-RU',{day:'numeric',month:'long'})
          + ', '+j.nights+' ночей, '+j.adults+' взр. · проверили в '+j.checked_at+'</span>';
      } else { res.textContent=j.answer||'Не удалось уточнить на эти даты.'; }
    }catch(e){ res.textContent='Связь пропала — попробуйте ещё раз.'; }
    b.disabled=false; b.textContent=old;
  };
})();
"""

CHAT_JS = """
(function(){
  var m=document.querySelector('.modal'); if(!m) return;
  document.querySelectorAll('.chat').forEach(function(b){b.onclick=function(){m.classList.add('on');m.querySelector('textarea').focus();}});
  m.querySelector('.close').onclick=function(){m.classList.remove('on');};
  m.querySelector('.send').onclick=async function(){
    var q=m.querySelector('textarea').value.trim(); if(!q) return;
    var a=m.querySelector('.ans'); a.textContent='Смотрю…';
    try{
      var r=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({tenant:TENANT,text:q})});
      var d=await r.json();
      a.textContent=d.answer||'Не нашёл.';
      if(d.hotels&&d.hotels.length){
        a.textContent+=' ';
        d.hotels.forEach(function(h){
          var p=h.price?Math.round(h.price).toLocaleString('ru-RU')+' \u20bd':'цена по запросу';
          var el=document.createElement('a');
          el.href=h.url; el.textContent=h.name+' — '+p; el.className='chat-hit';
          a.appendChild(document.createElement('br')); a.appendChild(el);
        });
      }
    }catch(e){a.textContent='Не получилось спросить, попробуйте ещё раз.';}
  };
})();
"""


def _shell(t, title, body, extra=""):
    style = t.get("style", "bright")
    base = render.css(style, t.get("colors", {}))
    return (
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{html.escape(title)} — {html.escape(t["name"])}</title>'
        f'<style>{base}{GUIDE_CSS}</style></head><body>'
        f'<div class="wrap"><div class="top"><a class="brand" href="/{t["id"]}/">{html.escape(t["name"])}</a>'
        f'<a href="/{t["id"]}/">На главную</a></div>'
        f'{body}'
        '<div class="foot"><div class="pills"><span>' + html.escape(t.get("phone", "")) + '</span></div></div></div>'
        '<button class="chat">Спросить IzzI</button>'
        '<div class="modal"><div class="pad"><textarea placeholder="Куда хотите, на какие даты?"></textarea>'
        '<div class="row"><button class="send">Спросить</button><button class="close">Закрыть</button></div>'
        '<div class="ans"></div></div></div>'
        f'<script>var TENANT={json.dumps(t["id"])};{CHAT_JS}</script>{extra}</body></html>'
    )


def page_region(t, region_slug, arg):
    region = region_by_slug(t["id"], region_slug)
    if not region:
        return None
    name, intro = REGION_INTRO.get(region_slug) or (
        region, f"{region}: отели с ценой от туроператора на ближайшие даты. "
                "Показываем только то, что реально есть в продаже сегодня, — без «по запросу».")
    stars = arg.get("stars")
    meal = arg.get("meal")
    sort = arg.get("sort") or "price"
    try:
        page = max(1, int(arg.get("page") or 1))
    except (TypeError, ValueError):
        page = 1
    hotels, total, cheapest_raw = hotels_of_region(t["id"], region=region, stars=stars, meal=meal,
                                                   sort=sort, page=page)
    markup = t.get("markup_pct", 0)
    cheapest = core.apply_markup(cheapest_raw, markup) if cheapest_raw else None
    count_txt = f"{total} отелей с ценой"
    if cheapest:
        count_txt += f" · отдых от {render.money(cheapest)}"
    seen_html = ""
    try:
        seen_all, _, _ = hotels_of_region(t["id"], region=region, per=400)
        picked = [h for h in seen_all if is_seen(h["slug"])]
        if picked:
            picked.sort(key=lambda h: (h.get("offer") or {}).get("price") or 10 ** 9)
            seen_html = ('<div class="seenbox"><div class="seenhead">Осмотрели лично</div>'
                         '<p class="seenlead">Эти отели наши менеджеры видели своими глазами — '
                         'фотографии и разбор написаны после осмотра.</p>'
                         '<div class="grid">'
                         + "".join(card_catalog(h, t, t.get("style", "bright"), f"s{i}")
                                   for i, h in enumerate(picked[:6]))
                         + '</div></div>')
    except Exception:
        seen_html = ""
    cards = "".join(card_catalog(h, t, t.get("style", "bright"), n) for n, h in enumerate(hotels))
    if not cards:
        cards = ('<p class="lead">По этому фильтру отелей с ценой сейчас нет. '
                 'Попробуйте снять фильтры — цены обновляются каждую ночь.</p>')
    pages = ""
    if total > PER_PAGE:
        last = (total + PER_PAGE - 1) // PER_PAGE
        qs = {k: v for k, v in arg.items() if k != "page" and v}
        nxt = f"/{t['id']}/k/{region_slug}?{_q(**qs, page=page + 1)}"
        prv = f"/{t['id']}/k/{region_slug}?{_q(**qs, page=page - 1)}"
        pages = '<div class="pager">'
        pages += (f'<a href="{html.escape(prv)}">‹ Назад</a>' if page > 1
                  else '<span class="off">‹ Назад</span>')
        pages += f'<span>{page} из {last}</span>'
        pages += (f'<a href="{html.escape(nxt)}">Дальше ›</a>' if page < last
                  else '<span class="off">Дальше ›</span>')
        pages += "</div>"
    body = (
        f'<h1>Отдых в {html.escape(region_prep(region_slug, name))}</h1>'
        f'<p class="lead">{html.escape(intro)}</p>'
        f'<div class="count">{html.escape(count_txt)}</div>'
        + _filters_html(t, region_slug, arg)
        + seen_html
        + f'<div class="grid">{cards}</div>{pages}'
        f'<a class="back" href="/{t["id"]}/">← Все курорты</a>'
    )
    return _shell(t, f"Отели {region_gen(region_slug, name)} с ценой", body)


def get_hotel(tid, slug):
    con = core.connect()
    try:
        row = con.execute("SELECT * FROM hotels WHERE tenant_id=? AND slug=?", (tid, slug)).fetchone()
        if not row:
            row = con.execute("SELECT * FROM hotels WHERE tenant_id=? AND slug=?",
                              (catalog_of(tid), slug)).fetchone()
    finally:
        con.close()
    if not row:
        return None
    h = dict(row)
    h["desc"] = " ".join(html.unescape(h.get("description") or "").split())
    h["offer"] = core.current_offer(h["tenant_id"], h["id"], max_age_hours=CACHE_HOURS) or {}
    return h


def photos_of(h):
    media = h.get("media")
    if not media:
        return []
    if isinstance(media, str):
        m = media.strip()
        if m.startswith(("http://", "https://", "/")):
            return [m]
        try:
            media = json.loads(m)
        except Exception:
            return []
    return [x for x in media if isinstance(x, str) and x.startswith(("http", "/"))]


def page_hotel(t, slug):
    h = get_hotel(t["id"], slug)
    if not h:
        return None
    off = h.get("offer") or {}
    markup = t.get("markup_pct", 0)
    price = core.apply_markup(off.get("price"), markup) if off.get("price") else None
    pics = photos_of(h)
    gallery = ""
    if pics:
        # Фото оператора ~400 px: не растягиваем, а кладём по центру на размытую копию.
        gallery = (f'<div class="hero-photo"><i class="bg" style="background-image:url({html.escape(pics[0])})"></i>'
                   f'<img src="{html.escape(pics[0])}" alt="{html.escape(h["name"])}"></div>')
        if len(pics) > 1:
            thumbs = "".join(f'<img src="{html.escape(p)}" alt="">' for p in pics[1:5])
            gallery += f'<div class="thumbs">{thumbs}</div>'
    pills = []
    where = " · ".join(x for x in [h.get("subregion") or h.get("region"), h.get("country")] if x)
    if where:
        pills.append(where)
    if h.get("stars"):
        pills.append(f"{int(h['stars'])}★")
    if h.get("rating"):
        pills.append(f"оценка {h['rating']}")
    if h.get("sea_distance"):
        pills.append(f"до моря {h['sea_distance']} м")
    facts = [f"{off['nights']} ночей"] if off.get("nights") else []
    if off.get("meal"):
        facts.append(render.meal_ru(off["meal"]))
    try:
        import podbory
        link, link_src = podbory.name_link(h)
    except Exception:
        link, link_src = "", "none"
    link_html = (f'<a class="back" href="{html.escape(link)}" target="_blank" rel="noopener noreferrer">'
                 f'Посмотреть на {"Booking" if link_src == "booking" else "Яндексе"} →</a>') if link else ""
    desc = h["desc"] or "Описание этого отеля мы ещё добираем — спросите IzzI, он найдёт детали."
    box = ['<div class="box">']
    box.append(f'<div class="price">{render.money(price) if price else "Цена по запросу"}</div>')
    box.append(f'<div class="desc">{" · ".join(facts) if facts else "цены на даты уточняем"}</div>')
    if h.get("tv_hotel_id"):
        d0 = (off.get("date_from") or "")
        try:
            d0d = dt.date.fromisoformat(d0)
        except Exception:
            d0d = dt.date.today()
        if d0d <= dt.date.today():
            d0d = dt.date.today() + dt.timedelta(days=7)
        nl = off.get("nights") if off.get("nights") in (5, 7, 10, 14) else 7
        nopts = "".join(f'<option value="{n}"{" selected" if n == nl else ""}>{n}</option>'
                        for n in (5, 7, 10, 14))
        aopts = "".join(f'<option value="{a}"{" selected" if a == 2 else ""}>{a}</option>'
                        for a in (1, 2, 3, 4))
        box.append(
            '<div class="qbox"><div class="qlab">Свои даты?</div>'
            '<div class="qrow">'
            f'<label>Заезд<input type="date" id="qdate" value="{d0d.isoformat()}" min="{dt.date.today().isoformat()}"></label>'
            f'<label>Ночей<select id="qnights">{nopts}</select></label>'
            f'<label>Взрослых<select id="qadults">{aopts}</select></label>'
            '</div>'
            '<button class="qbtn" id="qgo">Уточнить цену</button>'
            '<div class="qres" id="qres"></div></div>'
        )
    box.append(f'<a class="cta" href="/{t["id"]}/lead?hotel={html.escape(h["slug"])}">Забронировать</a>')
    box.append(link_html)
    box.append("</div>")
    body = (
        f'<h1>{html.escape(h["name"])}</h1>'
        f'<div class="pills">{"".join(f"<span>{html.escape(p)}</span>" for p in pills)}</div>'
        f'{gallery}'
        '<div class="hotel-head">'
        f'<div class="left"><div class="text">{html.escape(desc)}</div></div>'
        + "".join(box) +
        '</div>'
        f'<a class="back" href="/{t["id"]}/k/{slug_region(h.get("region") or "") or "hurgada"}">← К отелям курорта</a>'
    )
    extra = (f'<script>var HOTEL={json.dumps(h["slug"])};{QUOTE_JS}</script>')
    return _shell(t, h["name"], body, extra)


MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня",
          "июля", "августа", "сентября", "октября", "ноября", "декабря"]


def ru_dates(a, b):
    """Даты выдачи по-русски: «3–16 января 2027», а не «2027-01-03 — 2027-01-16»."""
    def parse(x):
        try:
            y, m, d = str(x)[:10].split("-")
            return int(y), int(m), int(d)
        except Exception:
            return None
    pa, pb = parse(a), parse(b)
    if not pa or not pb:
        return ""
    if pa[0] == pb[0] and pa[1] == pb[1]:
        head = f"{pa[2]}" if pa[2] == pb[2] else f"{pa[2]}–{pb[2]}"
        return f"{head} {MONTHS[pa[1] - 1]} {pa[0]}"
    return f"{pa[2]} {MONTHS[pa[1] - 1]} — {pb[2]} {MONTHS[pb[1] - 1]} {pb[0]}"


_SEEN_CACHE = None


def seen_slugs():
    """Отели, которые наш менеджер осмотрел лично (есть карточка осмотра)."""
    global _SEEN_CACHE
    if _SEEN_CACHE is None:
        import glob as _g
        import os as _o
        root = _o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "..", "knowledge", "famtrip")
        _SEEN_CACHE = set()
        for path in _g.glob(_o.path.join(root, "**", "card.md"), recursive=True):
            _SEEN_CACHE.add(_o.path.basename(_o.path.dirname(path)))
    return _SEEN_CACHE


def is_seen(slug):
    """Осматривал ли наш менеджер этот отель (есть карточка осмотра)."""
    try:
        import card3
        return card3.is_verified(card3.find_card(slug))
    except Exception:
        return (re.sub(r"-\d+$", "", slug) in seen_slugs())


def card_catalog(h, t, style="bright", n=None):
    """Карточка витрины: фото и название ведут на страницу отеля, Booking — отдельной ссылкой."""
    off = h.get("offer") or {}
    markup = t.get("markup_pct", 0)
    price = core.apply_markup(off["price"], markup) if off.get("price") else None
    pics = photos_of(h)
    img = pics[0] if pics else ""
    seen = bool(h.get("famtrip_card")) or is_seen(h["slug"])
    href = f"/{t['id']}/o/{h['slug']}" if seen else f"/{t['id']}/hotel/{h['slug']}"
    badge = ('<span style="position:absolute;left:10px;top:10px;z-index:3;background:#0f8a5f;color:#fff;'
             'font-size:11.5px;font-weight:600;padding:4px 9px;border-radius:999px;'
             'box-shadow:0 2px 8px rgba(0,0,0,.25)">✓ Осмотрен нашим менеджером</span>') if seen else ""
    photo = (f'<a class="phlink" href="{html.escape(href)}">'
             f'<img src="{html.escape(img)}" alt="{html.escape(h["name"])}" loading="lazy"></a>{badge}'
             if img else f'<a class="phlink empty" href="{html.escape(href)}"></a>{badge}')
    facts = []
    if h.get("stars"):
        facts.append(f"{int(h['stars'])}★")
    if off.get("nights"):
        facts.append(f"{off['nights']} ночей")
    if off.get("meal"):
        facts.append(render.meal_ru(off["meal"]))
    if h.get("rating"):
        facts.append(f"оценка {h['rating']}")
    if h.get("sea_distance"):
        facts.append(f"до моря {h['sea_distance']} м")
    fs = "".join(f"<span>{html.escape(str(x))}</span>" for x in facts[:4])
    desc = (h.get("desc") or "").strip()
    desc_html = f'<div class="desc">{html.escape(desc)}</div>' if desc else ""
    dates = ru_dates(off.get("date_from"), off.get("date_to"))
    price_html = (f'<div class="price">{render.money(price)}</div>'
                  f'<div class="when">от · {dates or "на ближайшие даты"}</div>') if price else ""
    try:
        import podbory
        link, link_src = podbory.name_link(h)
    except Exception:
        link, link_src = "", "none"
    ext = (f'<a class="ext" href="{html.escape(link)}" target="_blank" rel="noopener noreferrer">'
           f'{"Booking" if link_src == "booking" else "Яндекс"} →</a>') if link else ""
    return (
        f'<article class="card" id="h-{n if n is not None else h["slug"]}">'
        f'<div class="phwrap" style="position:relative">{photo}</div>'
        '<div class="body">'
        f'<a class="hname" href="{html.escape(href)}">{html.escape(h["name"])}</a>'
        f'{desc_html}'
        f'<div class="facts">{fs}</div>'
        f'{price_html}'
        f'<div class="acts"><a class="cta" href="/{t["id"]}/lead?hotel={html.escape(h["slug"])}">Забронировать</a>{ext}</div>'
        '</div></article>'
    )


def page_home(t):
    """Главная витрина: курорты с ценами и отели «от» — без пустых карточек."""
    markup = t.get("markup_pct", 0)
    egypt = regions_with_prices(t["id"])
    blocks = []
    for item in egypt[:6]:
        slug = slug_region(item["region"])
        name = item["region"]
        price = core.apply_markup(item["min"], markup) if item["min"] else None
        tail = f'<span>{render.money(price)} · {item["count"]} отелей</span>' if price else ""
        href = f'/{t["id"]}/k/{slug}'
        blocks.append(f'<a class="dest" href="{href}"><b>{html.escape(name)}</b>{tail}</a>')
    hotels = []
    total = 0
    top_regions = [x["region"] for x in egypt[:3]] or ["Хургада"]
    for region in top_regions:
        part, cnt, _ = hotels_of_region(t["id"], region=region, sort="price", page=1, per=6)
        hotels.extend(part)
        total += cnt
    if len(hotels) < 12:  # у бренда узкий свой каталог — добираем из общего кеша
        extra, _, _ = hotels_of_region(catalog_of(t["id"]), country="Египет", sort="price", page=1, per=12)
        seen = {h["id"] for h in hotels}
        hotels += [h for h in extra if h["id"] not in seen]
    hotels = hotels[:12]
    cards = "".join(card_catalog(h, t, n=i) for i, h in enumerate(hotels))
    cover = render.hero(hotels[:4], t)
    links = " ".join(f'<a class="back" href="/{t["id"]}/k/{slug_region(x["region"])}">'
                     f'Все отели {html.escape(region_gen(slug_region(x["region"]), x["region"]))} →</a>'
                     for x in egypt[:4])
    body = (
        '<h1>Куда полетим?</h1>'
        '<p class="lead">Цены — от туроператора, без «по запросу»: показываем то, что реально есть в продаже сегодня.</p>'
        f'<div class="dests">{"".join(blocks)}</div>'
        f'{cover}'
        f'<div class="count">{total} отелей с ценой на сегодня</div>'
        f'<div class="grid">{cards}</div>'
        f'{links}'
    )
    return _shell(t, t.get("top") or f"Туры в Египет — {t['name']}", body)

ALIASES = [("хургад", "Хургада"), ("hurghada", "Хургада"), ("шарм", "Шарм-эль-Шейх"),
           ("sharm", "Шарм-эль-Шейх"), ("марса", "Марса Алам"), ("дахаб", "Дахаб")]


def smart_search(tid, q, per=3):
    """Разговор в окне «Спроси IzzI»: по городу/курорту отдаём отели с живой ценой."""
    ql = (q or "").lower()
    region = None
    for alias, name in ALIASES:
        if alias in ql:
            region = name
            break
    if region:
        hotels, total, _ = hotels_of_region(tid, region=region, sort="price", page=1, per=per)
        return {"region": region, "total": total, "hotels": hotels}
    # не курорт — ищем отель по названию среди тех, у кого есть цена
    con = core.connect()
    try:
        rows = [dict(r) for r in con.execute(
            """WITH best AS (SELECT o.hotel_id, o.price, o.nights, o.meal, o.seen_at,
                    o.date_from, o.date_to,
                    ROW_NUMBER() OVER (PARTITION BY o.hotel_id ORDER BY o.price, o.seen_at DESC) rn
                 FROM offers o WHERE o.tenant_id=? AND o.seen_at >= datetime('now', ?))
               SELECT h.*, b.price b_price, b.nights b_nights, b.meal b_meal, b.seen_at b_seen,
                      b.date_from b_date_from, b.date_to b_date_to
                 FROM hotels h JOIN best b ON b.hotel_id=h.id AND b.rn=1
                WHERE h.tenant_id=? AND lower(h.name) LIKE ? ORDER BY b.price LIMIT ?""",
            (catalog_of(tid), f"-{CACHE_HOURS} hours", catalog_of(tid), f"%{ql}%", per))]
    finally:
        con.close()
    return {"region": None, "total": len(rows), "hotels": [_row_to_hotel(r) for r in rows]}

