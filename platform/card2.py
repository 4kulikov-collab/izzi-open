"""Карточка отеля v2 — дизайн-макет для согласования.

Данные: platform.db (цена «от») + data/hotelinfo/<sletat_id>.json (описание,
удобства, факты) + platform/static/hotels/<sletat_id>/*.jpg (галерея).

Маршрут: /{tenant}/o/{slug}
"""
import datetime as dt
import html
import json
import os
import re

import core
import guide
import render

ROOT = os.path.dirname(os.path.abspath(__file__))
INFO = os.path.join(ROOT, "..", "data/hotelinfo")
IMG = os.path.join(ROOT, "static/hotels")

CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f6f4f0;color:#17262b;
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;
  -webkit-font-smoothing:antialiased}
a{color:inherit;text-decoration:none}
.wrap{max-width:1180px;margin:0 auto;padding:0 20px}
.top{display:flex;justify-content:space-between;align-items:center;padding:14px 0}
.brand{font-family:"Cormorant Garamond",Georgia,serif;font-size:23px;letter-spacing:.06em;
  text-transform:uppercase;color:#0d4653;font-weight:600}
.top a.nav{font-size:14px;color:#5b7079}

.hero{position:relative;height:min(64vh,560px);min-height:380px;overflow:hidden;background:#0d4653}
.hero .slide{position:absolute;inset:0;background-size:cover;background-position:center;
  opacity:0;transition:opacity .7s ease;transform:scale(1.02)}
.hero .slide.on{opacity:1}
.hero .veil{position:absolute;inset:0;background:
  linear-gradient(180deg,rgba(9,30,36,.42) 0%,rgba(9,30,36,.06) 32%,rgba(9,30,36,.82) 100%)}
.hero .inner{position:absolute;left:0;right:0;bottom:0;padding:34px 0 30px;color:#fff}
.tagline{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
.tag{background:rgba(255,255,255,.16);backdrop-filter:blur(6px);border:1px solid rgba(255,255,255,.22);
  padding:6px 13px;border-radius:100px;font-size:13px;letter-spacing:.02em}
.tag.star{background:#ffb703;border-color:#ffb703;color:#2b1d00;font-weight:700}
h1{font-family:"Cormorant Garamond",Georgia,serif;font-weight:600;font-size:clamp(30px,4.6vw,56px);
  line-height:1.04;margin:0 0 10px;letter-spacing:.01em;text-shadow:0 2px 24px rgba(0,0,0,.35)}
.hero .sub{font-size:15px;opacity:.92;display:flex;gap:16px;flex-wrap:wrap}
.dots{position:absolute;right:22px;bottom:22px;display:flex;gap:8px}
.dots i{width:7px;height:7px;border-radius:50%;background:rgba(255,255,255,.45);cursor:pointer;transition:.3s}
.dots i.on{background:#fff;transform:scale(1.35)}
.arrows{position:absolute;top:50%;transform:translateY(-50%);width:100%;display:flex;
  justify-content:space-between;padding:0 16px;pointer-events:none}
.arrows b{pointer-events:auto;width:44px;height:44px;border-radius:50%;background:rgba(255,255,255,.2);
  backdrop-filter:blur(8px);border:1px solid rgba(255,255,255,.3);color:#fff;display:flex;
  align-items:center;justify-content:center;font-size:20px;cursor:pointer;user-select:none}
.arrows b:hover{background:rgba(255,255,255,.34)}

.facts{display:grid;grid-template-columns:repeat(5,1fr);gap:1px;background:#e3ded6;
  border-radius:16px;overflow:hidden;margin:-46px 0 0;position:relative;z-index:3;
  box-shadow:0 18px 40px rgba(13,70,83,.13)}
.facts div{background:#fff;padding:18px 16px}
.facts .k{font-size:11px;text-transform:uppercase;letter-spacing:.13em;color:#8a9aa1;margin-bottom:6px}
.facts .v{font-size:17px;font-weight:600;color:#0d4653;line-height:1.25}

.main{display:grid;grid-template-columns:1fr 356px;gap:34px;align-items:start;margin:40px 0 10px}
h2{font-family:"Cormorant Garamond",Georgia,serif;font-size:clamp(24px,2.6vw,33px);font-weight:600;
  color:#0d4653;margin:0 0 14px;letter-spacing:.01em}
.lead{font-size:17px;line-height:1.62;color:#2a3d44;margin:0 0 26px}
.sec{background:#fff;border-radius:18px;padding:22px 26px;margin-bottom:14px;
  box-shadow:0 1px 2px rgba(16,44,52,.05)}
.sec h3{font-size:13px;text-transform:uppercase;letter-spacing:.11em;color:#0f8a5f;margin:0 0 10px}
.sec p,.sec li{font-size:15.5px;line-height:1.66;color:#31464d;margin:0 0 8px}
.sec ul{margin:0;padding-left:20px}
.sec li{margin-bottom:5px}

.price{position:sticky;top:18px;background:#fff;border-radius:20px;padding:22px;
  box-shadow:0 12px 34px rgba(13,70,83,.12);border:1px solid #eae4db}
.price .lab{font-size:12px;text-transform:uppercase;letter-spacing:.13em;color:#8a9aa1}
.price .sum{font-family:"Cormorant Garamond",Georgia,serif;font-size:40px;font-weight:700;color:#0d4653;margin:2px 0}
.price .meta{font-size:13.5px;color:#5b7079;line-height:1.5;margin-bottom:16px}
.qbox{border-top:1px solid #eee9e2;padding-top:16px;margin-top:6px}
.qlab{font-size:12px;text-transform:uppercase;letter-spacing:.12em;color:#8a9aa1;margin-bottom:10px}
.qrow{display:flex;gap:8px;margin-bottom:10px}
.qrow label{flex:1;font-size:11px;color:#8a9aa1;display:block}
.qrow input,.qrow select{width:100%;padding:9px 10px;border:1px solid #dfd8ce;border-radius:10px;
  font-size:14px;color:#17262b;background:#fff;margin-top:4px}
.qbtn,.cta{display:block;width:100%;padding:14px;border:0;border-radius:12px;font-size:15px;
  font-weight:600;cursor:pointer;text-align:center}
.qbtn{background:#0f8a5f;color:#fff;margin-top:6px}
.qbtn:hover{background:#0c7a54}
.cta{background:linear-gradient(135deg,#ff5a3c,#ff9f1c);color:#fff;margin-top:12px;
  box-shadow:0 8px 20px rgba(255,90,60,.3)}
.qres{margin-top:10px;font-size:14px;line-height:1.5;color:#0d4653}
.qres b{font-size:19px}

.gal{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:8px 0 30px}
.gal a{display:block;position:relative;padding-top:72%;border-radius:12px;overflow:hidden;background:#e8e3da}
.gal img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;transition:.5s}
.gal a:hover img{transform:scale(1.06)}
.gal a.big{grid-column:span 2;grid-row:span 2;padding-top:0}
.gal a.big img{position:absolute}

.amen{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:14px}
.amen .grp{background:#fff;border-radius:14px;padding:16px 18px;border:1px solid #eee9e2}
.amen .grp b{display:block;font-size:12px;text-transform:uppercase;letter-spacing:.1em;
  color:#0d4653;margin-bottom:9px;font-weight:700}
.amen .grp span{display:inline-block;font-size:13.5px;color:#31464d;background:#f2ede6;
  border:1px solid #e7e0d6;border-radius:8px;padding:4px 9px;margin:0 4px 4px 0}

.own{background:#0d4653;color:#fff;border-radius:20px;padding:26px 28px;margin:6px 0 26px}
.own h3{color:#ffd166;font-size:13px;letter-spacing:.14em;text-transform:uppercase;margin:0 0 12px}
.own p{color:#dbe8ec;font-size:15.5px;line-height:1.66;margin:0}
.foot{border-top:1px solid #e3ded6;margin-top:20px;padding:22px 0 40px;font-size:13.5px;color:#7b8f96;
  display:flex;justify-content:space-between;flex-wrap:wrap;gap:10px}
.btn-say{position:fixed;right:20px;bottom:20px;background:#0d4653;color:#fff;border:0;border-radius:100px;
  padding:14px 22px;font-size:15px;font-weight:600;cursor:pointer;box-shadow:0 10px 26px rgba(13,70,83,.34);z-index:20}
@media(max-width:900px){
  .main{grid-template-columns:1fr}
  .price{position:static;order:-1}
  .facts{grid-template-columns:repeat(2,1fr);margin-top:-24px}
  .facts div:last-child{grid-column:span 2}
  .btn-say{display:none}
  .gal{grid-template-columns:repeat(2,1fr)}
  .gal a.big{grid-column:span 2;grid-row:auto;padding-top:72%}
  .hero{height:56vh;min-height:340px}
}
"""

JS = """
(function(){
  var slides=[].slice.call(document.querySelectorAll('.hero .slide'));
  var dots=[].slice.call(document.querySelectorAll('.dots i'));
  var i=0,timer=null;
  function show(n){
    i=(n+slides.length)%slides.length;
    slides.forEach(function(s,k){s.classList.toggle('on',k===i)});
    dots.forEach(function(d,k){d.classList.toggle('on',k===i)});
  }
  function auto(){clearInterval(timer);if(slides.length>1)timer=setInterval(function(){show(i+1)},5200)}
  if(slides.length>1){
    auto();
    var hv=document.querySelector('.hero');
    hv.addEventListener('mouseenter',function(){clearInterval(timer)});
    hv.addEventListener('mouseleave',auto);
    dots.forEach(function(d,k){d.addEventListener('click',function(){show(k);auto()})});
    document.getElementById('prev').addEventListener('click',function(){show(i-1);auto()});
    document.getElementById('next').addEventListener('click',function(){show(i+1);auto()});
  }
  var q=document.getElementById('qgo');
  if(q) q.addEventListener('click',function(){
    var d=document.getElementById('qdate').value,
        n=document.getElementById('qnights').value,
        r=document.getElementById('qres');
    if(!d){r.textContent='Выберите дату заезда.';return}
    r.textContent='Считаю у операторов…';
    fetch('/api/live-price',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({tenant:TENANT,hotel:HOTEL,date:d,nights:+n,adults:2})})
      .then(function(x){return x.json()})
      .then(function(j){
        if(j.ok&&j.price_text){r.innerHTML='<b>'+j.price_text+'</b><br>'+j.answer}
        else {r.textContent=j.answer||'На эти даты цены нет — попробуйте соседнюю.'}
      })
      .catch(function(){r.textContent='Не получилось посчитать, попробуйте ещё раз.'});
  });
})();
"""


def plain(s, limit=None):
    """HTML описания → текст с переносами и маркерами."""
    if not s:
        return ""
    s = re.sub(r"<(h2|h3|h4)[^>]*>", "\n## ", s)
    s = re.sub(r"</?(ul|ol)[^>]*>", "\n", s)
    s = re.sub(r"<li[^>]*>", "• ", s)
    s = re.sub(r"</(p|div|li|h2|h3|h4|tr)>", "\n", s)
    s = re.sub(r"<br\s*/?>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.split("\n")]
    out = []
    for ln in lines:
        if ln or (out and out[-1]):
            out.append(ln)
    txt = re.sub(r"\n{3,}", "\n\n", "\n".join(out).strip())
    return txt[:limit] if limit else txt


def _info(h):
    sid = h.get("sletat_hotel_id")
    if not sid:
        return {}
    p = os.path.join(INFO, "%s.json" % sid)
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _gallery(sid):
    d = os.path.join(IMG, str(sid or ""))
    if not sid or not os.path.isdir(d):
        return []
    return ["/static/hotels/%s/%s" % (sid, x)
            for x in sorted(os.listdir(d)) if x.endswith(".jpg")]


def _sections(text):
    out, cur, buf = [], "Отель", []
    for ln in (text or "").split("\n"):
        ln = ln.strip()
        if ln.startswith("## "):
            if buf:
                out.append((cur, buf))
            cur, buf = ln[3:].strip(), []
        elif ln:
            buf.append(ln)
    if buf:
        out.append((cur, buf))
    return out


def page(t, slug):
    h = guide.get_hotel(t["id"], slug)
    if not h:
        return None
    info = _info(h)
    pics = _gallery(h.get("sletat_hotel_id")) or guide.photos_of(h)
    off = h.get("offer") or {}
    markup = t.get("markup_pct", 0)
    price = core.apply_markup(off.get("price"), markup) if off.get("price") else None

    name = info.get("Name") or h["name"]
    stars = info.get("StarName") or (f"{int(h['stars'])}*" if h.get("stars") else "")
    where = " · ".join(x for x in [h.get("subregion") or h.get("region"), h.get("country")] if x)

    slides = "".join('<div class="slide%s" style="background-image:url(%s)"></div>'
                     % (" on" if i == 0 else "", html.escape(p))
                     for i, p in enumerate(pics[:5])) or '<div class="slide on"></div>'
    dots = "".join('<i class="%s"></i>' % ("on" if i == 0 else "")
                   for i in range(min(5, len(pics))))
    arrows = '<div class="arrows"><b id="prev">‹</b><b id="next">›</b></div>' if len(pics) > 1 else ""

    sub = []
    if info.get("HotelAirportDistance"):
        sub.append("аэропорт %s км" % info["HotelAirportDistance"])
    if h.get("sea_distance"):
        sub.append("море %s м" % h["sea_distance"])
    if info.get("HotelRate"):
        sub.append("оценка гостей %.1f" % float(info["HotelRate"]))

    facts = []
    if info.get("HotelRoomsCount"):
        facts.append(("Номеров", "%s" % info["HotelRoomsCount"]))
    if info.get("HotelAirportDistance"):
        facts.append(("До аэропорта", "%s км" % info["HotelAirportDistance"]))
    if h.get("sea_distance"):
        facts.append(("До моря", "%s м" % h["sea_distance"]))
    if off.get("meal"):
        facts.append(("Питание", render.meal_ru(off["meal"])))
    facts.append(("Заезд / выезд", "%s / %s" % (info.get("CheckInTime") or "14:00",
                                               info.get("CheckOutTime") or "12:00")))
    facts_html = "".join('<div><div class="k">%s</div><div class="v">%s</div></div>'
                         % (html.escape(k), html.escape(str(v))) for k, v in facts[:5])

    lead = info.get("ShortDescription") or h.get("desc") or ""
    if len(lead) > 330:
        cut = lead[:330]
        dot = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        lead = (cut[:dot + 1] if dot > 180 else cut.rsplit(" ", 1)[0].rstrip(".,;:") + "…")
    sec_html = ""
    for title, lines in _sections(plain(info.get("Description"))):
        items = [ln[2:].strip().rstrip(";.,") for ln in lines if ln.startswith("• ")]
        paras = [ln for ln in lines if not ln.startswith("• ")]
        if items and not paras:
            title = title if not title.lower().startswith("номер") else title
        body = "".join("<p>%s</p>" % html.escape(p) for p in paras)
        if items:
            body += "<ul>%s</ul>" % "".join("<li>%s</li>" % html.escape(x) for x in items)
        if body:
            sec_html += '<div class="sec"><h3>%s</h3>%s</div>' % (html.escape(title), body)

    amen = ""
    for cat in info.get("HotelFacilities") or []:
        items = [f.get("Name") for f in (cat.get("Facilities") or []) if f.get("Name")]
        if items:
            amen += ('<div class="grp"><b>%s</b>%s</div>'
                     % (html.escape(cat.get("Name") or ""),
                        "".join("<span>%s</span>" % html.escape(x) for x in items)))

    gal = ""
    if len(pics) > 1:
        inner = "".join(
            '<a class="%s" href="%s" target="_blank" rel="noopener"><img src="%s" alt="%s" loading="lazy"></a>'
            % ("big" if i == 0 else "", html.escape(p), html.escape(p), html.escape(name))
            for i, p in enumerate(pics[1:13]))
        gal = '<h2>Фотографии отеля</h2><div class="gal">%s</div>' % inner

    own = ""
    if h.get("famtrip_card"):
        try:
            card = h["famtrip_card"]
            card = json.loads(card) if isinstance(card, str) else card
            txt = card.get("text") or card.get("note") or ""
            if txt:
                own = '<div class="own"><h3>Наш осмотр</h3><p>%s</p></div>' % html.escape(txt)
        except Exception:
            own = ""

    try:
        d0d = dt.date.fromisoformat((off.get("date_from") or "")[:10])
    except Exception:
        d0d = dt.date.today()
    if d0d <= dt.date.today():
        d0d = dt.date.today() + dt.timedelta(days=7)
    nopts = "".join('<option value="%s"%s>%s</option>'
                    % (n, " selected" if n == 7 else "", n) for n in (5, 7, 10, 14))
    meta = ["минимум по ближайшим датам"]
    if off.get("date_from"):
        meta.append("например %s" % guide.ru_dates(off["date_from"], off.get("date_to") or off["date_from"]))
    if off.get("nights"):
        meta.append("%s ночей" % off["nights"])
    if off.get("meal"):
        meta.append(render.meal_ru(off["meal"]))

    body = """
<div class="hero">
  {slides}<div class="veil"></div>{arrows}
  <div class="inner"><div class="wrap">
    <div class="tagline">{star_tag}<span class="tag">{where}</span></div>
    <h1>{name}</h1>
    <div class="sub">{sub}</div>
  </div></div>
  <div class="dots">{dots}</div>
</div>
<div class="wrap">
  <div class="facts">{facts}</div>
  <div class="main">
    <div>
      <h2>Об отеле</h2>
      <p class="lead">{lead}</p>
      {own}
      {secs}
    </div>
    <div class="price">
      <div class="lab">Цена от</div>
      <div class="sum">{price}</div>
      <div class="meta">{meta}</div>
      <div class="qbox">
        <div class="qlab">Ваши даты</div>
        <div class="qrow">
          <label>Заезд<input type="date" id="qdate" value="{d0}"></label>
          <label>Ночей<select id="qnights">{nopts}</select></label>
        </div>
        <button class="qbtn" id="qgo">Уточнить цену</button>
        <div class="qres" id="qres"></div>
      </div>
      <a class="cta" href="/{tid}/lead?hotel={slug}">Забронировать</a>
    </div>
  </div>
  {gal}
  <h2>Что есть в отеле</h2>
  <div class="amen">{amen}</div>
  <div class="foot">
    <span>{tname} · {phone}</span>
    <span>Цены обновляются каждые сутки, наличие уточняем у оператора</span>
  </div>
</div>
<button class="btn-say" onclick="location.href='/{tid}/lead?hotel={slug}'">Спросить IzzI про этот отель</button>
""".format(
        slides=slides,
        arrows=arrows,
        star_tag=('<span class="tag star">%s</span>' % html.escape(stars)) if stars else "",
        where=html.escape(where),
        name=html.escape(name),
        sub=" · ".join(sub),
        dots=dots,
        facts=facts_html,
        lead=html.escape(lead),
        own=own,
        secs=sec_html,
        price=html.escape(render.money(price) if price else "уточним"),
        meta=html.escape(" · ".join(meta)) or "уточним на ваши даты",
        d0=d0d.isoformat(),
        nopts=nopts,
        gal=gal,
        amen=amen,
        tname=html.escape(t["name"]),
        phone=html.escape(t.get("phone") or ""),
        tid=t["id"],
        slug=html.escape(h["slug"]),
    )

    return (
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>%s — %s</title>'
        '<link rel="preconnect" href="https://fonts.googleapis.com">'
        '<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@400;600;700&display=swap" rel="stylesheet">'
        '<style>%s</style></head><body>'
        '<div class="wrap top"><a class="brand" href="/%s/">%s</a>'
        '<a class="nav" href="/%s/k/%s">← Все отели курорта</a></div>'
        '%s<script>var HOTEL=%s,TENANT=%s;%s</script></body></html>'
    ) % (html.escape(name), html.escape(where), CSS, t["id"], html.escape(t["name"]),
         t["id"], guide.slug_region(h.get("region") or "") or "hurgada", body,
         json.dumps(h["slug"]), json.dumps(t["id"]), JS)
