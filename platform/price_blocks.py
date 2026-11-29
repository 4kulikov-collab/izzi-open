"""Блок цены отеля — три блока: тур, что входит, когда дешевле.

Данные — таблица offers (живые цены операторов). Цвета — только переменные темы,
поэтому светлая/сумеречная/ночная темы получаются сами.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, date

MON = ["января", "февраля", "марта", "апреля", "мая", "июня",
       "июля", "августа", "сентября", "октября", "ноября", "декабря"]
WD = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]


def money(v) -> str:
    try:
        return f"{int(round(float(v))):,}".replace(",", "\u202f")
    except (TypeError, ValueError):
        return "—"


def dlabel(iso: str, wd: bool = False) -> str:
    try:
        d = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return str(iso)
    s = f"{d.day} {MON[d.month - 1]}"
    if wd:
        s += ", " + WD[d.weekday()]
    return s


AIR_RU = {
    "aeroflot russian airlines": "Аэрофлот",
    "rossiya airlines": "Россия",
    "russia": "Россия",
    "s7 airlines": "S7",
    "azur air": "Azur Air",
    "utair": "Utair",
    "ural airlines": "Уральские авиалинии",
    "nordwind": "Nordwind",
    "nordwind airlines": "Nordwind",
    "pegas fly": "Pegas Fly",
    "royal flight": "Royal Flight",
    "i fly": "I Fly",
    "ifly": "I Fly",
    "red wings": "Red Wings",
    "yakutia": "Якутия",
    "nordstar": "NordStar",
    "aigle azur": "Aigle Azur",
    "flynas": "Flynas",
    "almasria universal airlines": "Almasria",
    "egyptair": "EgyptAir",
    "nesma airlines": "Nesma Airlines",
}


def air_name(a: str) -> str:
    """Авиакомпания по-русски, если знаем; иначе как в базе."""
    a = (a or "").strip()
    if not a:
        return ""
    head = a.split("(")[0].strip()
    return AIR_RU.get(head.lower(), a)


def _sea(v) -> str:
    """Расстояние до моря человеческим языком: 120 → «120 м»."""
    s = str(v or "").strip()
    if not s:
        return ""
    if s.replace(",", ".").replace(".", "", 1).isdigit():
        return f"{s} м"
    return s


def pax_label(p) -> str:
    p = (p or "2AD").upper()
    if p.endswith("AD"):
        n = p[:-2] or "2"
        try:
            n = int(n)
        except ValueError:
            n = 2
        return "2 взрослых" if n == 2 else f"{n} взрослых"
    return "2 взрослых"


MEALS = {"RO": "без питания", "BB": "завтраки", "HB": "полупансион",
         "FB": "полный пансион", "AI": "всё включено", "UAI": "ультра всё включено"}


def meal_words(m: str) -> str:
    m = (m or "").strip()
    if not m:
        return "по программе отеля"
    up = m.upper()
    if up in MEALS:
        return f"{MEALS[up]} ({up})"
    low = m.lower()
    return low


def room_words(name: str) -> str:
    n = (name or "").strip()
    if not n:
        return n
    low = n.lower()
    m = {"standard room": "Стандартный номер", "standard": "Стандартный номер",
         "standard with pool view": "Стандартный с видом на бассейн",
         "standard sea view": "Стандартный с видом на море",
         "superior": "Улучшенный номер", "family room": "Семейный номер",
         "deluxe": "Делюкс", "suite": "Люкс", "bungalow": "Бунгало"}
    for k, v in m.items():
        if low == k:
            return v
    return n[0].upper() + n[1:]


def city_from(c: str) -> str:
    return {"Самара": "Самары", "Москва": "Москвы", "Казань": "Казани"}.get(c or "", c or "")


def collect(conn: sqlite3.Connection, hotel_id: int):
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT price,date_from,nights,meal,operator,city,pax,room,airline,flight,times"
        " FROM offers WHERE hotel_id=? AND seen_at > datetime('now','-3 day')"
        " AND date_from >= date('now') AND price > 0 ORDER BY date_from, price",
        (hotel_id,)).fetchall()
    series = {}          # (city,pax,nights) -> date -> {"min":p,"n":k}
    items = {}           # (city,pax,nights,date) -> [rows]
    cities, paxes, nights = set(), set(), set()
    for r in rows:
        city = (r["city"] or "Москва").strip().title()
        pax = (r["pax"] or "2AD").upper()
        nt = int(r["nights"] or 7)
        d = str(r["date_from"])[:10]
        k = (city, pax, nt)
        cities.add(city)
        paxes.add(pax)
        nights.add(nt)
        cell = series.setdefault(k, {}).setdefault(d, {"min": r["price"], "n": 0})
        cell["n"] += 1
        if r["price"] < cell["min"]:
            cell["min"] = r["price"]
        it = dict(r)
        it["room"] = room_words(it.get("room"))
        it["meal"] = meal_words(it.get("meal"))
        items.setdefault(k + (d,), []).append(it)
    return series, items, sorted(cities), sorted(paxes), sorted(nights)


def pick_default(series, items, cities, paxes, nights):
    if not series:
        return None
    # pax с наибольшим покрытием, затем город с минимальной ценой
    cov = {}
    for (c, p, n), dmap in series.items():
        cov[(c, p)] = cov.get((c, p), 0) + len(dmap)
    city, pax = max(cov, key=lambda k: cov[k])
    # ночи: 7, если на них есть данные, иначе те, где больше дат
    have = [n for (c, p, n) in series if (c, p) == (city, pax)]
    pref = 7 if 7 in have else max(have, key=lambda n: len(series[(city, pax, n)]))
    best = min(v["min"] for d, v in series[(city, pax, pref)].items())
    for (c, p, n), dmap in series.items():
        if (c, p) == (city, pax) and min(v["min"] for v in dmap.values()) == best:
            nights_sel, date_sel = n, min(dmap, key=lambda d: dmap[d]["min"])
            break
    else:
        nights_sel, date_sel = nights[0], sorted(series[(city, pax, nights[0])])[0]
    return {"city": city, "pax": pax, "nights": nights_sel, "date": date_sel}


def default_offer(conn: sqlite3.Connection, hotel_id: int):
    """Самый дешёвый тур на дефолтных параметрах — для полосы «туры от» и CTA."""
    series, items, cities, paxes, nights = collect(conn, hotel_id)
    if not series:
        return None
    sel = pick_default(series, items, cities, paxes, nights)
    pack = (items.get((sel["city"], sel["pax"], sel["nights"], sel["date"])) or [None])[0]
    if not pack:
        return None
    d = dict(pack)
    d["date_from"] = sel["date"]
    d["nights"] = sel["nights"]
    d["city"] = sel["city"]
    d["pax"] = sel["pax"]
    return d


def block_what(pack: dict) -> str:
    """Второй блок — состав пакета и опции."""
    meal = (pack.get("meal") or "").strip()
    room = (pack.get("room") or "").strip()
    air = (pack.get("airline") or "").strip()
    fl = (pack.get("flight") or "").strip()
    tm = (pack.get("times") or "").strip()
    city = pack.get("city") or "Москва"
    nights = int(pack.get("nights") or 7)
    pax = pack.get("pax") or "2AD"

    air_line = "Авиакомпания уточняется"
    if air:
        air_line = air
        if fl:
            air_line += f", рейс {fl}"
        if tm:
            air_line += f" ({tm})"
    elif fl:
        air_line = f"рейс {fl}"

    rows = [
        ("Перелёт", air_line, "air"),
        ("Отель", f"{nights} ночей" + (f", {room}" if room else ""), "otel"),
        ("Питание", meal or "по программе отеля", "meal"),
        ("Трансфер", "групповой, аэропорт — отель — аэропорт", ""),
        ("Медстраховка", "включена в пакет по 132-ФЗ", ""),
    ]
    dl = "".join(
        f'<div class="pb-wrow"><span>{k}</span><b{" data-w-" + t if t else ""}>{v}</b></div>'
        for k, v, t in rows)

    ru = 85
    per = 25 * ru
    n = 2 if "2" in str(pax) else 1
    try:
        n = int(str(pax).split("AD")[0] or 2)
    except ValueError:
        n = 2
    return f'''<section class="pb pb-what" id="pb-what">
<div class="pb-head"><i class="pb-num">2</i><div>
  <h2>Что входит в цену</h2>
  <div class="pb-sub">Что входит в пакет и что можно добавить отдельно.</div></div></div>
<div class="pb-card">
  <div class="pb-what-list">{dl}</div>
  <div class="pb-opt-title">Опции — в цену не входят, подключаются отдельно</div>
  <div class="pb-opt">
    <b>Страховка от невыезда <span class="pb-tag">по желанию</span></b>
    <div class="pb-opt-price">{money(per * n)} ₽ {'за двоих' if n == 2 else 'за человека'}</div>
    <div class="pb-opt-note">25 у.е. на человека при покрытии 1 000 у.е., курс 85 ₽. Страховка не привязана к оператору — страховать можно любого, но и заказать её можно не всегда: если оператор не даёт такую опцию, оформим отдельно.</div>
  </div>
  <div class="pb-opt">
    <b>Индивидуальный трансфер <span class="pb-tag pb-tag-line">по запросу</span></b>
    <div class="pb-opt-note">Машина на вашу семью, без ожидания группы. Цену считаем по заявке — в деньги тура она не входит.</div>
  </div>
</div>
</section>'''


CSS = r"""
.pb{max-width:1100px;margin:26px auto 0;padding:0 14px;scroll-margin-top:150px}
.pb-card{background:var(--card2);border:1px solid var(--line);border-radius:16px;padding:16px 18px}
.pb-head{display:flex;gap:12px;align-items:flex-start;margin:0 0 12px}
.pb-num{flex:0 0 auto;width:26px;height:26px;border-radius:50%;background:var(--brand2);color:#fff;
  font-style:normal;font-weight:700;font-size:14px;display:flex;align-items:center;justify-content:center;margin-top:2px}
.pb-head h2{font-size:19px;font-weight:700;color:var(--ink);margin:0}
.pb-sub{color:var(--muted);font-size:12.5px;margin-top:3px}
.pb-meta{color:var(--text2);font-size:13.5px;margin:0 0 2px}
.pb-big{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin:2px 0 14px}
.pb-big b{font-size:34px;line-height:1.05;font-weight:700;color:var(--ink);letter-spacing:-.5px}
.pb-big span{color:var(--muted);font-size:13px}
.pb-rooms{border-top:1px solid var(--line);margin:0 0 14px;padding-top:10px}
.pb-rooms-t{color:var(--muted);font-size:12.5px;margin:0 0 6px}
.pb-room{display:flex;align-items:baseline;gap:10px;padding:6px 0;border-bottom:1px solid var(--line)}
.pb-room:last-child{border-bottom:0}
.pb-room span{flex:1 1 auto;color:var(--ink);font-size:13.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pb-room em{flex:0 0 auto;color:var(--ink);font-style:normal;font-weight:700;font-size:13.5px}
.pb-room i{flex:0 0 auto;width:86px;text-align:right;color:var(--brand2);font-style:normal;font-size:12.5px}
.pb-room.pick i{color:var(--ok-txt)}
.pb-more{background:none;border:0;color:var(--brand2);font:inherit;font-size:12.5px;padding:8px 0 0;cursor:pointer}
.pb-btns{display:flex;gap:10px;flex-wrap:wrap}
.pb-btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;height:44px;padding:0 20px;
  border-radius:12px;border:1px solid transparent;font:inherit;font-size:14.5px;font-weight:700;cursor:pointer}
.pb-btn-main{background:var(--solid);color:#fff}
.pb-btn-main:hover{background:var(--solid2)}
.pb-btn-alt{background:transparent;color:var(--brand2);border-color:var(--brand2);font-weight:600;white-space:nowrap}
.pb-btn-alt:hover{background:var(--chip)}
.pb-btn-alt b{color:var(--brand2);font-weight:700}
.pb-btn[hidden]{display:none}
.pb-what-list{display:grid;grid-template-columns:1fr;gap:0}
.pb-wrow{display:flex;gap:12px;padding:8px 0;border-bottom:1px solid var(--line);font-size:13.5px}
.pb-wrow:last-child{border-bottom:0}
.pb-wrow span{flex:0 0 130px;color:var(--muted)}
.pb-wrow b{flex:1 1 auto;color:var(--ink);font-weight:600}
.pb-opt-title{color:var(--muted);font-size:12.5px;margin:14px 0 8px}
.pb-opt{border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin-bottom:10px;background:var(--card)}
.pb-opt b{font-size:14px;color:var(--ink)}
.pb-opt-price{color:var(--ink);font-weight:700;font-size:15px;margin:4px 0 2px}
.pb-opt-note{color:var(--muted);font-size:12.5px;line-height:1.5;margin-top:3px}
.pb-tag{display:inline-block;margin-left:6px;padding:1px 8px;border-radius:20px;background:var(--sand);
  color:var(--accent);font-size:11px;font-weight:600;vertical-align:1px}
.pb-tag-line{background:var(--chip);color:var(--chip-txt)}
.pb-chips{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:0 0 10px}
.pb-chips em{color:var(--muted);font-style:normal;font-size:12.5px;margin-right:2px}
.pb-chip{height:32px;padding:0 14px;border-radius:10px;border:1px solid var(--line);background:var(--card);
  color:var(--text2);font:inherit;font-size:13px;cursor:pointer}
.pb-chip.on{background:var(--solid);border-color:var(--solid);color:#fff;font-weight:600}
.pb-bars{display:flex;gap:6px;align-items:flex-end;overflow-x:auto;padding:6px 2px 4px;scrollbar-width:thin}
.pb-bar{flex:0 0 auto;width:30px;background:none;border:0;padding:0;cursor:pointer;display:flex;
  flex-direction:column;align-items:center;gap:4px}
.pb-bar i{display:block;width:26px;border-radius:5px 5px 0 0;background:#c8dcdd;height:40px}
.pb-bar.min i{background:#8fbfc4}
.pb-bar.on i{background:var(--brand2)}
.pb-bar u{color:var(--muted);font-size:9.5px;text-decoration:none;letter-spacing:-.2px}
.pb-bar.on u{color:var(--brand2);font-weight:700}
.pb-legend{color:var(--muted);font-size:11.5px;margin:6px 0 0;line-height:1.5}
.pb-shift{margin-top:14px;border-top:1px solid var(--line);padding-top:10px}
.pb-shift-t{color:var(--muted);font-size:12.5px;margin:0 0 4px}
.pb-srow{display:flex;gap:10px;align-items:baseline;font-size:13px;padding:3px 0}
.pb-srow span{flex:0 0 62px;color:var(--muted);font-size:12px}
.pb-srow b{flex:1 1 auto;color:var(--ink);font-weight:600}
.pb-srow em{color:var(--brand2);font-style:normal;font-size:12.5px}
.pb-otel{margin:0 0 4px}
.pb-otel-name{font-size:16.5px;font-weight:700;color:var(--ink);line-height:1.3}
.pb-otel-sub{color:var(--muted);font-size:12.5px;margin-top:2px}
.pb-alt-inline{margin:0 0 12px;height:38px;padding:0 14px;font-size:13px}
.pb-btns{margin-top:14px}
.pb-btn-main{width:100%;height:50px;font-size:15px}
.pb-sect{border-top:1px solid var(--line);margin-top:12px;padding-top:12px}
.pb-sect-t{font-size:14px;font-weight:700;color:var(--ink);margin:0 0 8px}
.pb-fl{display:grid;grid-template-columns:1fr;gap:6px;margin:0 0 10px}
.pb-flrow{display:flex;gap:10px;align-items:baseline;font-size:13.5px}
.pb-flrow>span{flex:0 0 74px;color:var(--muted);font-size:12.5px}
.pb-flrow em{display:block;color:var(--muted);font-size:12.5px;font-style:normal;margin-top:2px}
.pb-flrow b{color:var(--ink);font-weight:600}
.pb-flvar-t{color:var(--muted);font-size:12.5px;margin:0 0 6px}
.pb-flvars{margin:0 0 8px}
.pb-flvars .pb-chip{height:34px;font-size:12.5px;display:inline-flex;align-items:center;gap:6px}
.pb-flvars .pb-chip i{font-style:normal;opacity:.85}
.pb-ins{display:flex;justify-content:space-between;gap:10px;padding:9px 12px;border:1px solid var(--line);
  border-radius:12px;background:var(--card);margin:10px 0 0;font-size:13.5px}
.pb-ins b{color:var(--ink)}
.pb-inc{display:grid;grid-template-columns:1fr;gap:0}
.pb-incrow{display:flex;gap:10px;align-items:baseline;padding:7px 0;border-bottom:1px solid var(--line);font-size:13.5px}
.pb-incrow:last-child{border-bottom:0}
.pb-incrow i{flex:0 0 auto;color:var(--ok-txt);font-style:normal;font-weight:700;font-size:12.5px}
.pb-incrow span{flex:0 0 110px;color:var(--muted)}
.pb-incrow b{flex:1 1 auto;color:var(--ink);font-weight:600}
.pb-opts{margin:10px 0 0}
.pb-optline{display:flex;gap:8px;align-items:baseline;padding:8px 0;cursor:pointer;font-size:13.5px;color:var(--ink)}
.pb-optline input{flex:0 0 auto;margin:0;width:16px;height:16px;accent-color:var(--brand2)}
.pb-optline b{font-weight:600}
.pb-optline span{color:var(--muted);font-size:12.5px}
.pb-note{color:var(--muted);font-size:11.5px;line-height:1.5;margin-top:6px}
.pb-total{margin-top:12px;padding:10px 12px;border-radius:12px;background:var(--chip);color:var(--chip-txt);
  font-size:13.5px;display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}
.pb-total b{font-weight:700;color:var(--ink)}
@media(max-width:640px){
  .pb{padding:0 10px;margin-top:18px}
  .pb-incrow span{flex:0 0 84px}
  .pb-flrow>span{flex:0 0 62px}
  .pb-card{padding:14px 14px;border-radius:14px}
  .pb-big b{font-size:28px}
  .pb-btns{flex-direction:column}
  .pb-btn{width:100%;white-space:normal}
  .pb-btn-alt b{white-space:nowrap}
  .pb-wrow{flex-direction:column;gap:2px}
  .pb-wrow span{flex:0 0 auto}
  .pb-room i{width:74px}
  .pb-room span{white-space:normal}
  .pb-room{flex-wrap:wrap}
}
"""

JS = r"""
(function(){
  var D = window.__PB; if(!D) return;
  var root = document.querySelector('[data-pb="tour"]'); if(!root) return;
  function money(v){ return String(Math.round(v)).replace(/\B(?=(\d{3})+$)/g,'\u202f'); }
  var MON=['января','февраля','марта','апреля','мая','июня','июля','августа','сентября','октября','ноября','декабря'];
  var WD=['вс','пн','вт','ср','чт','пт','сб'];
  var SHORT=['янв','фев','мар','апр','мая','июн','июл','авг','сен','окт','ноя','дек'];
  function dl(iso,wd){ var d=new Date(iso+'T00:00:00');
    var narrow = window.innerWidth < 430 && wd;
    var s=d.getDate()+' '+(narrow?SHORT[d.getMonth()]:MON[d.getMonth()]);
    return wd ? s+', '+WD[d.getDay()] : s; }
  function dls(iso){ var d=new Date(iso+'T00:00:00'); return d.getDate()+' '+SHORT[d.getMonth()]; }
  function cf(c){ return {'Самара':'Самары','Москва':'Москвы','Казань':'Казани','Ульяновск':'Ульяновска'}[c]||c; }
  function ser(city,pax,n){ return D.s[city+'|'+pax+'|'+n] || null; }
  function price(city,pax,n,d){ var m=ser(city,pax,n); return m ? m[d] : null; }
  function datesOf(city,pax,n){ var m=ser(city,pax,n); return m ? Object.keys(m).sort() : []; }
  function cheapest(city,pax,n){
    var ds=datesOf(city,pax,n); if(!ds.length) return null; var best=null;
    ds.forEach(function(d){ var v=price(city,pax,n,d); if(!best||v<best.p) best={d:d,p:v}; });
    return best;
  }
  function rowsOf(city,pax,n,d){
    var raw = (D.i[city+'|'+pax+'|'+n+'|'+d]) || [];
    return raw.map(function(r){ return {room:D.q[r[0]]||'', price:r[1], meal:D.m[r[2]]||'',
      airline:D.a[r[3]]||'', flight:D.f[r[4]]||'', times:D.t[r[5]]||''}; });
  }
  function paxN(p){ var n=parseInt(String(p||'2').split('AD')[0],10); return (isNaN(n)||n<1)?2:n; }
  function airBase(a){ return String(a||'').replace(/\s*\(.*\)\s*$/,'').trim(); }
  function airNote(a){ var m=String(a||'').match(/\(([^)]+)\)/); return m?m[1]:''; }
  function addDays(iso,k){ var d=new Date(iso+'T00:00:00'); d.setDate(d.getDate()+k); return d.toISOString().slice(0,10); }

  function airList(city,pax,n,d){
    var rows=rowsOf(city,pax,n,d), seen={}, out=[];
    rows.forEach(function(r){ if(!r.airline) return;
      if(seen[r.airline]){ if(r.price<seen[r.airline].min) seen[r.airline].min=r.price; return; }
      var o={air:r.airline, min:r.price}; seen[r.airline]=o; out.push(o); });
    out.sort(function(a,b){return a.min-b.min});
    return out;
  }
  function curRows(){
    var s=D.sel, rows=rowsOf(s.city,s.pax,s.nights,s.date);
    if(D.air){ var f=rows.filter(function(r){return r.airline===D.air}); if(f.length) return f; D.air=null; }
    return rows;
  }
  function curPack(){ var r=curRows(); if(!r.length) return null;
    return r.slice().sort(function(a,b){return a.price-b.price})[0]; }
  function curPrice(){ var p=curPack(); if(p) return p.price; var s=D.sel; return price(s.city,s.pax,s.nights,s.date); }

  function roomsHTML(){
    var rows=curRows(), seen={}, out=[], base=curPrice();
    rows.forEach(function(r){ if(!r.room||seen[r.room]) return; seen[r.room]=1; out.push(r); });
    if(out.length<2) return '';
    out.sort(function(a,b){return a.price-b.price});
    var LIMIT=4, html='<div class="pb-sect"><div class="pb-sect-t">Номер и доплаты</div>';
    out.forEach(function(r,i){
      var dd=r.price-base, hide=(i>=LIMIT)?' data-hide="1" style="display:none"':'';
      html+='<div class="pb-room'+(i===0?' pick':'')+'"'+hide+'><span title="'+r.room.replace(/"/g,'')+'">'+r.room+'</span>'+
        '<em>'+money(r.price)+' ₽</em><i>'+(dd<=0?'в цене':'+'+money(dd)+' ₽')+'</i></div>';
    });
    var rest = out.length-LIMIT;
    if(rest>0) html+='<button type="button" class="pb-more" data-more>ещё '+rest+' '+(rest===1?'вариант':(rest<5?'варианта':'вариантов'))+'</button>';
    return html+'</div>';
  }

  function renderFlights(){
    var s=D.sel, rows=curRows(), pk=curPack();
    var air=pk?pk.airline:'', base=airBase(air), note=airNote(air);
    var o1=root.querySelector('[data-fl-out]'), o2=root.querySelector('[data-fl-out2]');
    var b1=root.querySelector('[data-fl-back]'), b2=root.querySelector('[data-fl-back2]');
    if(o1) o1.textContent=dl(s.date,true)+' · '+(base||'авиакомпания уточняется');
    if(o2) o2.textContent=(note?note+' · ':'')+((pk&&pk.flight)?('рейс '+pk.flight+(pk.times?' ('+pk.times+')':'')):'');
    if(b1) b1.textContent=dl(addDays(s.date,s.nights),true)+' · '+(base||'тем же рейсом обратно');
    if(b2) b2.textContent=note?note:'';
    var box=root.querySelector('[data-flvars]');
    var al=airList(s.city,s.pax,s.nights,s.date);
    if(box){
      if(al.length>1){
        box.innerHTML=al.map(function(x){
          return '<button type="button" class="pb-chip'+(x.air===D.air?' on':'')+'" data-air="'+x.air.replace(/"/g,'')+'">'+
            airBase(x.air)+' <i>'+money(x.min)+' ₽</i></button>';
        }).join('');
        box.parentNode.style.display='';
      } else { box.innerHTML=''; box.parentNode.style.display='none'; }
    }
    var fn=root.querySelector('[data-flnote]');
    if(fn){
      if(pk&&pk.flight&&pk.times) fn.textContent='Вылет '+(note?'со стыковкой, ':'')+'номер и время подтверждаем при бронировании: у оператора рейсы меняются.';
      else fn.textContent='Номер и время рейса оператор подтверждает при бронировании — у него рейсы меняются, поэтому рейс и выбираем здесь.';
    }
  }

  function renderInc(){
    var s=D.sel, pk=curPack();
    var air=root.querySelector('[data-inc-air]'), ot=root.querySelector('[data-inc-otel]'),
        ml=root.querySelector('[data-inc-meal]');
    if(air) air.textContent=pk&&pk.airline?airBase(pk.airline)+(airNote(pk.airline)?', '+airNote(pk.airline):''):'включён, авиакомпания уточняется';
    if(ot) ot.textContent=s.nights+' ночей'+(pk&&pk.room?', '+pk.room:'');
    if(ml) ml.textContent=(pk&&pk.meal)?pk.meal:'по программе отеля';
    var ins=root.querySelector('[data-ins-note]');
    if(ins) ins.textContent=money(D.ins*paxN(s.pax))+' ₽ '+(paxN(s.pax)===2?'за двоих':'за человека')+', не входит в цену';
  }

  function renderTotal(){
    var s=D.sel, p=curPrice(), extra=0, parts=[];
    var ci=root.querySelector('[data-opt-ins]'), ct=root.querySelector('[data-opt-transfer]');
    if(ci&&ci.checked){ var iv=D.ins*paxN(s.pax); extra+=iv; parts.push('страховка от невыезда '+money(iv)+' ₽'); }
    if(ct&&ct.checked){ parts.push('индивидуальный трансфер — посчитаем в заявке'); }
    var box=root.querySelector('[data-total]'); if(!box) return;
    if(!parts.length){ box.hidden=true; box.innerHTML=''; return; }
    box.hidden=false;
    box.innerHTML='<span>'+parts.join(' · ')+'</span><b>Итого '+
      (p!==null?money(p+extra)+' ₽':'по запросу')+'</b>';
    var nt=root.querySelector('[data-optnote]');
    if(nt) nt.textContent='Страховка от невыезда не привязана к оператору — страховать можно любого человека, но заказать её можно не всегда: если у оператора такой опции нет, оформим отдельно.';
  }

  function renderTour(){
    var s=D.sel, al=airList(s.city,s.pax,s.nights,s.date);
    if(al.length){ if(!D.air || !al.some(function(x){return x.air===D.air;})) D.air=al[0].air; }
    var p=curPrice();
    if(p===null){ var ds=datesOf(s.city,s.pax,s.nights); if(!ds.length) return;
      s.date=ds[0]; al=airList(s.city,s.pax,s.nights,s.date);
      if(al.length) D.air=al[0].air; p=curPrice(); }
    var ch=cheapest(s.city,s.pax,s.nights);
    var hn=root.querySelector('[data-hotel]'), hp=root.querySelector('[data-place]');
    if(hn) hn.textContent=D.hotel&&D.hotel.name?D.hotel.name:'';
    if(hp){ var bits=[];
      if(D.hotel&&D.hotel.place) bits.push(D.hotel.place);
      if(D.hotel&&D.hotel.stars) bits.push(D.hotel.stars+'★');
      if(D.hotel&&D.hotel.seaLbl) bits.push('до моря '+D.hotel.seaLbl);
      hp.textContent=bits.join(' · '); }
    root.querySelector('[data-meta]').textContent = dl(s.date,true)+' · '+s.nights+' ночей · '+paxN(s.pax)+' взрослых · вылет из '+cf(s.city);
    root.querySelector('[data-price]').textContent = (p===null?'—':money(p)+' ₽');
    root.querySelector('[data-rooms]').innerHTML = roomsHTML();
    var pk=curPack(), mEl=root.querySelector('[data-meal]');
    if(mEl) mEl.textContent='за двоих'+(pk&&pk.meal?', '+pk.meal:'');
    var alt=root.querySelector('[data-alt]');
    if(ch && p!==null && ch.p < p-1 && ch.d!==s.date){
      alt.hidden=false;
      alt.innerHTML='Есть дешевле — '+(window.innerWidth<430?dls(ch.d):dl(ch.d))+', <b>−'+money(p-ch.p)+'&nbsp;₽</b>';
      alt.setAttribute('data-target',ch.d);
    } else { alt.hidden=true; }
    renderFlights(); renderInc(); renderTotal(); renderBars(); renderShift();
  }

  function renderBars(){
    var s=D.sel, ds=datesOf(s.city,s.pax,s.nights), box=document.querySelector('[data-bars]');
    if(!box) return;
    if(!ds.length){ box.innerHTML='<div class="pb-legend">На этих параметрах живых дат нет.</div>'; return; }
    var mx=0,mn=1e12,mxD=null,minD=null;
    ds.forEach(function(d){ var v=price(s.city,s.pax,s.nights,d);
      if(v>mx){mx=v;mxD=d;} if(v<mn){mn=v;minD=d;} });
    var scale=64/Math.max(1,(mx-mn)), html='';
    ds.forEach(function(d){
      var v=price(s.city,s.pax,s.nights,d), h=20+Math.round((v-mn)*scale);
      var cls='pb-bar'+(d===s.date?' on':(d===minD?' min':''));
      html+='<button type="button" class="'+cls+'" data-d="'+d+'" title="'+dl(d)+' — '+money(v)+' ₽"><i style="height:'+h+'px"></i><u>'+d.slice(8,10)+'.'+d.slice(5,7)+'</u></button>';
    });
    box.innerHTML=html;
    var lg=document.querySelector('[data-legend]');
    if(lg){
      var mid=(minD===s.date)?'Этот тур и есть самый дешёвый на этих параметрах.'
        :'Светлый — самая дешёвая дата '+dl(minD)+', '+money(mn)+' ₽.';
      lg.innerHTML='Бирюзовый — выбранный тур '+dl(s.date)+', '+money(price(s.city,s.pax,s.nights,s.date))+' ₽. '+mid+' Максимум '+dl(mxD)+', '+money(mx)+' ₽.';
    }
  }

  function renderShift(){
    var s=D.sel, box=document.querySelector('[data-shift]'); if(!box) return;
    var ds=datesOf(s.city,s.pax,s.nights), i=ds.indexOf(s.date);
    if(i<0){ box.innerHTML=''; return; }
    var cur=price(s.city,s.pax,s.nights,s.date), html='';
    [-2,-1,1,2].forEach(function(k){
      var j=i+k; if(j<0||j>=ds.length) return;
      var d=ds[j], v=price(s.city,s.pax,s.nights,d), diff=v-cur;
      var lab=(k>0?'+'+k:k)+' '+(Math.abs(k)===1?'день':'дня');
      html+='<div class="pb-srow"><span>'+lab+'</span><b>'+dl(d)+'</b><em>'+money(v)+' ₽'+(diff>0?' (+'+money(diff)+' ₽)':(diff<0?' (−'+money(-diff)+' ₽)':''))+'</em></div>';
    });
    box.innerHTML=html;
  }

  document.addEventListener('click', function(e){
    var b=e.target.closest('.pb-bar');
    if(b){ D.sel.date=b.getAttribute('data-d'); renderTour(); return; }
    var a=e.target.closest('[data-alt]');
    if(a && !a.hidden){ D.sel.date=a.getAttribute('data-target'); renderTour();
      var blk=document.getElementById('pb-when'); if(blk) blk.scrollIntoView({behavior:'smooth',block:'start'}); return; }
    var av=e.target.closest('[data-air]');
    if(av){ D.air=av.getAttribute('data-air'); renderTour(); return; }
    var ch=e.target.closest('.pb-chip');
    if(ch && ch.getAttribute('data-t')){ var t=ch.getAttribute('data-t');
      if(t==='n') D.sel.nights=+ch.getAttribute('data-v');
      if(t==='c'){ D.sel.city=ch.getAttribute('data-v'); D.air=null; }
      var ds=datesOf(D.sel.city,D.sel.pax,D.sel.nights);
      if(ds.indexOf(D.sel.date)<0) D.sel.date=ds[0]||D.sel.date;
      document.querySelectorAll('.pb-chip').forEach(function(x){ if(x.getAttribute('data-t')===t) x.classList.toggle('on',x===ch); });
      renderTour(); return; }
    var m=e.target.closest('[data-more]');
    if(m){ root.querySelectorAll('.pb-room[data-hide]').forEach(function(x){x.style.display='';}); m.remove(); }
  });

  document.addEventListener('change', function(e){
    if(e.target.matches('[data-opt-ins]')||e.target.matches('[data-opt-transfer]')){
      var tr=root.querySelector('[data-opt-transfer]');
      var tb=root.querySelector('[data-inc-tr]');
      if(tb) tb.textContent=tr&&tr.checked?'индивидуальный — по запросу':'групповой, аэропорт — отель — аэропорт';
      renderTotal();
    }
  });

  var bk=root.querySelector('[data-book]');
  if(bk) bk.addEventListener('click', function(ev){
    ev.preventDefault();
    var s=D.sel, p=curPrice();
    if(window.openLeadPicked){ openLeadPicked(s.city, p?String(p):'', s.city); }
    else { var z=document.getElementById('zayavka'); if(z) z.scrollIntoView({behavior:'smooth'}); }
  });

  renderTour();
})();
"""

def render(conn: sqlite3.Connection, hotel) -> str:
    hotel = dict(hotel) if not isinstance(hotel, dict) else hotel
    series, items, cities, paxes, nights = collect(conn, hotel["id"])
    if not series:
        return ('<section class="pb" id="ofr" data-pb="tour"><style>' + CSS + '</style>'
                '<div class="pb-card"><div class="pb-head"><i class="pb-num">1</i><div>'
                '<h2>Тур, который продаём</h2><div class="pb-sub">Живых цен сейчас нет — '
                'менеджер подберёт вручную.</div></div></div></div></section>')

    sel = pick_default(series, items, cities, paxes, nights)
    # в диаграмму — не больше пяти вариантов ночей вокруг выбранного
    keep = [n for n in nights if abs(n - sel["nights"]) <= 2] or [sel["nights"]]

    rooms, meals, airs, fls, tms = [], [], [], [], []
    ri, mi, ai, fi, ti = {}, {}, {}, {}, {}

    def idx(pool, seen, val):
        if not val:
            return -1
        if val not in seen:
            seen[val] = len(pool)
            pool.append(val)
        return seen[val]

    s_out, i_out = {}, {}
    for (c, p, n), dmap in series.items():
        key = f"{c}|{p}|{n}"
        s_out[key] = {d: v["min"] for d, v in dmap.items()}
        if n not in keep:
            continue
        for d in dmap:
            rows = items.get((c, p, n, d)) or []
            pack = []
            for r in rows:
                pack.append([idx(rooms, ri, r.get("room")), r.get("price"),
                             idx(meals, mi, r.get("meal")), idx(airs, ai, air_name(r.get("airline"))),
                             idx(fls, fi, r.get("flight")), idx(tms, ti, r.get("times"))])
            i_out[f"{c}|{p}|{n}|{d}"] = pack

    data = {"q": rooms, "m": meals, "a": airs, "f": fls, "t": tms,
            "s": s_out, "i": i_out, "sel": sel, "nights": keep, "cities": cities,
            "hotel": {"name": (hotel.get("name") or "").strip(),
                      "seaLbl": _sea(hotel.get("sea_distance")),
                      "stars": hotel.get("stars") or 0,
                      "place": (hotel.get("region") or hotel.get("subregion") or "").strip(),
                      "sea": hotel.get("sea_distance") or ""},
            "ins": 2125}

    pack = (items.get((sel["city"], sel["pax"], sel["nights"], sel["date"])) or [{}])[0]

    chips_n = "".join(
        f'<button type="button" class="pb-chip{" on" if n == sel["nights"] else ""}" data-t="n" data-v="{n}">{n}</button>'
        for n in keep)
    chips_c = "".join(
        f'<button type="button" class="pb-chip{" on" if c == sel["city"] else ""}" data-t="c" data-v="{c}">{c}</button>'
        for c in cities)

    return f'''<section class="pb" id="ofr" data-pb="tour"><style>{CSS}</style>
<div class="pb-head"><i class="pb-num">1</i><div>
  <h2>Тур, который продаём</h2>
  <div class="pb-sub">Отель, цена и перелёт — можно бронировать сразу.</div></div></div>
<div class="pb-card">
  <div class="pb-otel">
    <div class="pb-otel-name" data-hotel></div>
    <div class="pb-otel-sub" data-place></div>
  </div>
  <div class="pb-meta" data-meta></div>
  <div class="pb-big"><b data-price>—</b><span data-meal>за двоих</span></div>
  <button type="button" class="pb-btn pb-btn-alt pb-alt-inline" data-alt hidden></button>

  <div class="pb-sect">
    <div class="pb-sect-t">Перелёт <span class="pb-tag pb-tag-line">включён в тур</span></div>
    <div class="pb-fl">
      <div class="pb-flrow"><span>Туда</span><div><b data-fl-out>—</b><em data-fl-out2></em></div></div>
      <div class="pb-flrow"><span>Обратно</span><div><b data-fl-back>—</b><em data-fl-back2></em></div></div>
    </div>
    <div class="pb-flvar-t">Рейс можно выбрать — у оператора они меняются:</div>
    <div class="pb-chips pb-flvars" data-flvars></div>
    <div class="pb-note" data-flnote></div>
  </div>

  <div class="pb-sect">
    <div class="pb-sect-t">Включено в тур</div>
    <div class="pb-inc">
      <div class="pb-incrow"><i>✓</i><span>Перелёт</span><b data-inc-air>—</b></div>
      <div class="pb-incrow"><i>✓</i><span>Отель</span><b data-inc-otel>—</b></div>
      <div class="pb-incrow"><i>✓</i><span>Питание</span><b data-inc-meal>—</b></div>
      <div class="pb-incrow"><i>✓</i><span>Трансфер</span><b data-inc-tr>групповой, аэропорт — отель — аэропорт</b></div>
    </div>
    <div class="pb-opts">
      <label class="pb-optline"><input type="checkbox" data-opt-transfer> <b>Индивидуальный трансфер</b>
        <span data-tr-note>по запросу</span></label>
      <label class="pb-optline"><input type="checkbox" data-opt-ins> <b>Страховка от невыезда</b>
        <span data-ins-note></span></label>
    </div>
    <div class="pb-note" data-optnote></div>
  </div>

  <div data-rooms></div>
  <div class="pb-total" data-total hidden></div>
  <div class="pb-btns">
    <button type="button" class="pb-btn pb-btn-main" data-book>Забронировать</button>
  </div>
</div>
</section>

<section class="pb" id="pb-when">
<div class="pb-head"><i class="pb-num">2</i><div>
  <h2>Когда дешевле</h2>
  <div class="pb-sub">Цены на ближайшие даты — видно, когда тот же тур дешевле.</div></div></div>
<div class="pb-card">
  <div class="pb-chips"><em>Ночей</em>{chips_n}</div>
  <div class="pb-chips"><em>Город</em>{chips_c}</div>
  <div class="pb-bars" data-bars></div>
  <div class="pb-legend" data-legend></div>
  <div class="pb-shift"><div class="pb-shift-t">Сдвиг по дням</div><div data-shift></div></div>
</div>
</section>
<script>window.__PB = {json.dumps(data, ensure_ascii=False, separators=(",", ":"))};</script>
<script>{JS}</script>
'''
