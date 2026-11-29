#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Блок цены v11 — компоновка макета Grok 4.7, данные наши (offers/живая карточка).

Слева: предложение, селекторы, полоса дат, цена, полоса оплаты, кнопка.
Справа: «Включено в цену» + два раскрывателя.
Ниже: «Раскрыто» — таймлайн перелёта и сетка вариантов плитками.

Правила владельца: только прямые рейсы, страховка от невыезда — опция вне цены,
трансфер «по запросу», есть дешевле — показываем, обратный рейс не выдумываем.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta

import price_blocks as PB

INS_ADULT = 2125            # 25 у.е. на человека, курс 85 ₽
BOOKED_SHARE = 0            # сегодня 0 ₽ — это заявка


def room_ru(name: str) -> str:
    """Английские названия номеров → короткое русское, чтобы плитки читались."""
    low = (name or "").lower()
    if not low.strip():
        return "Номер по запросу"
    if "quadruple" in low or "4 twin" in low:
        base = "Четырёхместный"
    elif "triple" in low:
        base = "Трёхместный"
    elif "family" in low or "bunk" in low:
        base = "Семейный"
    elif "suite" in low:
        base = "Люкс"
    elif "deluxe" in low:
        base = "Делюкс"
    elif "superior" in low:
        base = "Улучшенный"
    elif "double" in low or "twin" in low:
        base = "Двухместный"
    elif "single" in low:
        base = "Одноместный"
    elif "standard" in low:
        base = "Стандартный"
    else:
        base = PB.room_words(name)
    if "side sea" in low:
        base += ", боковой вид на море"
    elif "pool view" in low:
        base += ", вид на бассейн"
    elif "sea view" in low or "sea front" in low:
        base += ", вид на море"
    elif "city view" in low:
        base += ", вид на город"
    elif "aqua park" in low:
        base += ", вид на аквапарк"
    elif "garden" in low:
        base += ", вид на сад"
    return base


def plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def adults(pax: str) -> int:
    try:
        return max(1, int(str(pax or "2").split("AD")[0].strip() or 2))
    except ValueError:
        return 2


def nights_word(n: int) -> str:
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return "ночь"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "ночи"
    return "ночей"


def pax_word(n: int) -> str:
    if n == 1:
        return "1 взрослый"
    return f"{n} взрослых"


def pickup(jan: str) -> str:
    """«2 декабря» — родительный падеж месяца для подписи под ценой."""
    gen = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
           "августа", "сентября", "октября", "ноября", "декабря"]
    try:
        d = date.fromisoformat(str(jan)[:10])
    except ValueError:
        return str(jan)
    return f"{d.day} {gen[d.month - 1]}"


CSS = r"""
.pbx{max-width:1100px;margin:22px auto 0;padding:0 14px;scroll-margin-top:120px;
  --bx-card:var(--card2,#151b23);--bx-line:var(--line,#2a323d);--bx-ink:var(--ink,#eaf0f6);
  --bx-dim:var(--dim,#9aa7b5);--bx-br:var(--brand2,#1f7f8c);--bx-br2:var(--brand,#2e949c);
  --bx-gold:#d0913a;--bx-solid:var(--solid3,#0b3f49);color:var(--bx-ink);
  font-size:15px;line-height:1.45}
.pbx *{box-sizing:border-box}
.pbx-grid{display:grid;grid-template-columns:1.12fr .88fr;gap:16px;align-items:start}
.pbx-grid>*{min-width:0}
.pbx-panes>*{min-width:0}
.pbx-card{min-width:0;background:var(--bx-card);border:1px solid var(--bx-line);border-radius:18px;padding:18px 20px}
.pbx-tag{display:inline-block;font-size:11px;letter-spacing:.12em;text-transform:uppercase;
  color:var(--bx-gold);font-weight:700;margin-bottom:6px}
.pbx-h{font-size:20px;font-weight:700;margin:0 0 3px;line-height:1.25}
.pbx-sub{color:var(--bx-dim);font-size:13.5px;margin-bottom:14px}
.pbx-selrow{display:flex;gap:8px;margin-bottom:12px}
.pbx-sel{flex:1 1 0;min-width:0;display:flex;align-items:center;justify-content:space-between;gap:8px;
  background:rgba(255,255,255,.04);border:1px solid var(--bx-line);border-radius:12px;
  padding:0 12px;min-height:44px;font-size:13.5px;font-weight:600;color:var(--bx-ink);
  text-decoration:none;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pbx-sel svg{flex:0 0 auto;opacity:.6}
.pbx-dates{display:flex;gap:8px;overflow-x:auto;padding:2px 2px 6px;scrollbar-width:none;
  scroll-snap-type:x proximity}
.pbx-dates::-webkit-scrollbar{display:none}
.pbx-date{flex:0 0 auto;scroll-snap-align:start;border:1px solid var(--bx-line);background:transparent;
  color:var(--bx-ink);border-radius:999px;padding:9px 14px;font-size:13.5px;font-weight:600;
  cursor:pointer;white-space:nowrap}
.pbx-date b{font-weight:700}
.pbx-date i{font-style:normal;color:var(--bx-dim);font-weight:500;margin-left:6px;font-size:12.5px}
.pbx-date.on{background:var(--bx-br);border-color:var(--bx-br);color:#fff}
.pbx-date.on i{color:rgba(255,255,255,.85)}
.pbx-price{display:flex;align-items:baseline;gap:10px;margin:14px 0 2px;flex-wrap:wrap}
.pbx-price b{font-size:34px;line-height:1;font-weight:800;letter-spacing:-.5px}
.pbx-price span{color:var(--bx-dim);font-size:13px}
.pbx-pricenote{color:var(--bx-dim);font-size:13px;margin-bottom:16px}
.pbx-pay{border-top:1px dashed var(--bx-line);padding-top:12px;display:flex;gap:14px;
  align-items:center;justify-content:space-between;flex-wrap:wrap}
.pbx-pay-note{font-size:12.5px;color:var(--bx-dim);max-width:46ch}
.pbx-pay-note b{color:var(--bx-ink)}
.pbx-ins{display:flex;gap:7px;align-items:flex-start;font-size:12.5px;color:var(--bx-dim);
  margin:10px 0 0;cursor:pointer;line-height:1.4}
.pbx-ins input{margin:2px 0 0;accent-color:var(--bx-br)}
.pbx-ins b{color:var(--bx-ink);font-weight:600}
.pbx-total{font-size:13px;color:var(--bx-dim);margin-top:8px;min-height:18px}
.pbx-total b{color:var(--bx-ink);font-size:15px}
.pbx-btn{background:var(--bx-gold);color:#1b1206;border:0;border-radius:12px;padding:13px 22px;
  font-size:15px;font-weight:700;cursor:pointer;flex:0 0 auto}
.pbx-btn:active{transform:translateY(1px)}
.pbx-inc-t{font-size:12px;letter-spacing:.12em;text-transform:uppercase;color:var(--bx-dim);
  font-weight:700;margin-bottom:10px}
.pbx-inc{display:flex;flex-direction:column;gap:0;margin-bottom:12px}
.pbx-incrow{display:grid;grid-template-columns:24px 1fr;gap:10px;padding:9px 0;
  border-bottom:1px solid var(--bx-line);align-items:start}
.pbx-incrow:last-child{border-bottom:0}
.pbx-incrow i{width:20px;height:20px;border-radius:50%;background:rgba(46,148,156,.18);
  color:var(--bx-br2);display:flex;align-items:center;justify-content:center;font-style:normal;
  font-size:11px;font-weight:700;margin-top:1px}
.pbx-incrow small{display:block;color:var(--bx-dim);font-size:12px;margin-top:1px}
.pbx-inc-main{font-weight:600;font-size:14px}
.pbx-det{border-top:1px solid var(--bx-line);padding-top:4px}
.pbx-det details{border-bottom:1px solid var(--bx-line)}
.pbx-det details:last-child{border-bottom:0}
.pbx-det summary{cursor:pointer;padding:11px 0;font-weight:600;font-size:13.5px;list-style:none;
  display:flex;justify-content:space-between;align-items:center;gap:10px}
.pbx-det summary::-webkit-details-marker{display:none}
.pbx-det summary:after{content:"⌄";color:var(--bx-br2);font-size:16px;line-height:1}
.pbx-det details[open] summary:after{content:"⌃"}
.pbx-det-body{padding:0 0 12px;font-size:13px;color:var(--bx-dim)}
.pbx-cheaper{font-size:12.5px;color:var(--bx-dim);margin-top:12px}
.pbx-cheaper b{color:var(--bx-ink)}
.pbx-wide{margin-top:16px}
.pbx-open-t{font-size:12px;letter-spacing:.12em;text-transform:uppercase;color:var(--bx-dim);
  font-weight:700;margin:0 0 10px}
.pbx-panes{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.pbx-pane{background:var(--bx-card);border:1px solid var(--bx-line);border-radius:18px;padding:16px 18px}
.pbx-pane h3{margin:0 0 12px;font-size:14px;font-weight:700}
.pbx-line{position:relative;padding-left:22px}
.pbx-stop{position:relative;padding:0 0 16px}
.pbx-stop:last-child{padding-bottom:0}
.pbx-stop:before{content:"";position:absolute;left:-16px;top:5px;width:9px;height:9px;border-radius:50%;
  background:var(--bx-br2)}
.pbx-stop:after{content:"";position:absolute;left:-12px;top:16px;bottom:0;width:1px;background:var(--bx-line)}
.pbx-stop:last-child:after{display:none}
.pbx-stop b{display:block;font-size:14px}
.pbx-stop small{color:var(--bx-dim);font-size:12.5px}
.pbx-tiles{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}
.pbx-tile{text-align:left;background:rgba(255,255,255,.03);border:1px solid var(--bx-line);
  border-radius:14px;padding:12px;color:var(--bx-ink);cursor:pointer;display:flex;
  flex-direction:column;gap:6px;min-height:96px}
.pbx-tile.on{border-color:var(--bx-br2);box-shadow:0 0 0 1px var(--bx-br2) inset}
.pbx-tile-k{font-size:12.5px;color:var(--bx-dim);line-height:1.35}
.pbx-tile-p{font-size:16px;font-weight:800;margin-top:auto}
.pbx-tile-g{font-size:11.5px;color:var(--bx-gold)}
@media (max-width:900px){
  .pbx-grid{grid-template-columns:1fr}
  .pbx-panes{grid-template-columns:1fr}
  .pbx-price b{font-size:29px}
  .pbx-card{padding:16px}
  .pbx-selrow{flex-wrap:wrap}
  .pbx-sel{flex:1 1 46%;font-size:13px;padding:0 10px}
}
@media (max-width:480px){
  .pbx-sel{flex:1 1 100%}
  .pbx-dates{flex-wrap:wrap;overflow:visible;padding-right:0}
  .pbx-date{flex:1 1 44%}
  .pbx-date i{display:none}
  .pbx-tiles{grid-template-columns:1fr 1fr;gap:8px}
  .pbx-tile{padding:10px;min-height:88px}
  .pbx-pay{flex-direction:column;align-items:stretch;gap:10px}
  .pbx-btn{width:100%}
  .pbx-h{font-size:18px}
}
.pbx-acc{display:flex;flex-direction:column;gap:8px}
.pbx-acc-note{font-size:12px;color:#6b7d82;margin:2px 0 10px}
.pbx-acc-row{border:1px solid rgba(0,0,0,.09);border-radius:12px;overflow:hidden;background:#fff}
.pbx-acc-h{display:flex;align-items:center;gap:10px;width:100%;padding:11px 13px;background:none;border:0;cursor:pointer;text-align:left;font:inherit}
.pbx-acc-n{flex:1 1 auto;min-width:0;font-size:13.5px;color:var(--solid3,#0b3f49);font-weight:600;line-height:1.25}
.pbx-acc-p{flex:0 0 auto;font-size:13px;color:var(--brand2,#1f7f8c);font-weight:700;white-space:nowrap}
.pbx-acc-c{flex:0 0 auto;color:#8fa1a6;transition:transform .18s}
.pbx-acc-row.open .pbx-acc-c{transform:rotate(180deg)}
.pbx-acc-b{display:none;border-top:1px solid rgba(0,0,0,.07);background:#fbfdfc}
.pbx-acc-row.open .pbx-acc-b{display:block}
.pbx-acc-m{display:flex;justify-content:space-between;align-items:center;gap:10px;width:100%;padding:10px 13px;background:none;border:0;border-bottom:1px solid rgba(0,0,0,.05);cursor:pointer;font:inherit;font-size:13px;color:#3e5157;text-align:left}
.pbx-acc-m:last-child{border-bottom:0}
.pbx-acc-m b{color:var(--solid3,#0b3f49);white-space:nowrap}
.pbx-acc-m:hover{background:rgba(31,127,140,.06)}
.pbx-acc-m.on{background:rgba(31,127,140,.1)}
.pbx-acc-m.on b{color:var(--brand2,#1f7f8c)}
.pbx-chart{margin-top:14px;padding:16px 18px;border-radius:16px;background:var(--card,#fff);border:1px solid rgba(0,0,0,.08)}
.pbx-chart-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:10px;margin-bottom:12px}
.pbx-chart-head b{font-size:15px;color:var(--solid3,#0b3f49)}
.pbx-chart-head span{font-size:12px;color:#6b7d82}
.pbx-bars{display:flex;align-items:flex-end;gap:4px;height:96px;overflow-x:auto;padding:14px 2px 0}
.pbx-bar{flex:1 0 auto;min-width:18px;max-width:44px;height:100%;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;gap:4px;background:none;border:0;padding:0;cursor:pointer}
.pbx-bar i{display:block;width:100%;border-radius:4px 4px 0 0;background:linear-gradient(180deg,var(--brand,#2e949c),var(--brand2,#1f7f8c));opacity:.55;transition:opacity .15s,transform .15s}
.pbx-bar b{font-size:10px;color:#7b8c91;font-weight:500}
.pbx-bar:hover i{opacity:.85}
.pbx-bar.best i{background:linear-gradient(180deg,#4bb37f,#2f8f63);opacity:.95}
.pbx-bar.on i{opacity:1}
.pbx-bar.on b{color:var(--solid3,#0b3f49);font-weight:700}
.pbx-chart-foot{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;margin-top:10px;font-size:12.5px;color:#556}
.pbx-chart-foot b{color:var(--solid3,#0b3f49)}
.pbx-link{color:var(--brand2,#1f7f8c);font-weight:600;text-decoration:none;white-space:nowrap}
.pbx-link:hover{text-decoration:underline}
.pbx-gosearch{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.pbx-gosearch a{display:inline-flex;align-items:center;gap:6px;padding:9px 14px;border-radius:10px;border:1px solid rgba(31,127,140,.35);color:var(--brand2,#1f7f8c);font-size:13px;font-weight:600;text-decoration:none;background:rgba(31,127,140,.05)}
.pbx-gosearch a:hover{background:rgba(31,127,140,.12)}
@media (max-width:480px){.pbx-bars{height:78px;gap:3px}.pbx-bar{min-width:14px}.pbx-chart{padding:14px}}
"""

JS = r"""
(function(){
  var B = window.__PBX; if(!B) return;
  var fmt = function(v){ return String(Math.round(v)).replace(/\B(?=(\d{3})+(?!\d))/g,"\u202f"); };
  var $ = function(s,r){ return (r||document).querySelector(s); };
  var $$ = function(s,r){ return Array.prototype.slice.call((r||document).querySelectorAll(s)); };
  var cur = {date:B.sel.date, idx:0};

  function pool(){ return (B.d[cur.date]||[]).slice(); }
  function curPack(){ var p = pool(); return p[Math.min(cur.idx, p.length-1)] || null; }

  function paint(){
    var p = curPack(); if(!p) return;
    $$(".pbx-date").forEach(function(b){ b.classList.toggle("on", b.dataset.d === cur.date); });
    $("#pbx-price").textContent = fmt(p.price) + " \u20bd";
    $("#pbx-note").textContent = (B.sel.paxLabel) + " \u00b7 " + B.sel.nights + " " + B.sel.nw +
      " \u00b7 \u0432\u044b\u043b\u0435\u0442 " + B.sel.dates[cur.date];
    $("#pbx-room").textContent = p.room || "\u2014";
    $("#pbx-meal").textContent = p.meal || "\u2014";
    if (p.flight) {
      $("#pbx-flight").textContent = (p.air ? p.air + ", \u0440\u0435\u0439\u0441 " : "\u0420\u0435\u0439\u0441 ") + p.flight;
      $("#pbx-flight-note").textContent = "\u041f\u0440\u044f\u043c\u043e\u0439 \u0440\u0435\u0439\u0441, \u0432\u0440\u0435\u043c\u044f \u0432 \u0431\u0438\u043b\u0435\u0442\u0435";
    } else {
      $("#pbx-flight").textContent = "\u041f\u0435\u0440\u0435\u043b\u0451\u0442 \u0432\u043a\u043b\u044e\u0447\u0451\u043d";
      $("#pbx-flight-note").textContent = "\u0442\u043e\u043b\u044c\u043a\u043e \u043f\u0440\u044f\u043c\u044b\u0435 \u0440\u0435\u0439\u0441\u044b, \u0440\u0435\u0439\u0441 \u0438 \u0432\u0440\u0435\u043c\u044f \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442 \u043c\u0435\u043d\u0435\u0434\u0436\u0435\u0440";
    }
    var of = $("#pbx-open-flight");
    if (of) of.textContent = p.flight || "\u0443\u0442\u043e\u0447\u043d\u044f\u0435\u0442 \u043c\u0435\u043d\u0435\u0434\u0436\u0435\u0440";
    accRender();
    $$(".pbx-bar").forEach(function(b){ b.classList.toggle("on", b.dataset.d === cur.date); });
    var cn = $("#pbx-chart-note");
    if (cn) cn.innerHTML = "<b>" + B.sel.dates[cur.date] + "</b> \u2014 " + fmt(p.price) + " \u20bd";
    updMore();
    updTotal();
  }

  var RSTOP = {"\u043d\u043e\u043c\u0435\u0440":1,"\u043a\u043e\u043c\u043d\u0430\u0442\u0430":1,"room":1,"\u0441":1,"\u043d\u0430":1,"\u0432":1,"\u0432\u043e":1,"the":1,"and":1,"with":1};
  function rkey(s){
    var w = String(s || "").toLowerCase().split(/[^0-9a-z\u0430-\u044f\u0451]+/).filter(function(x){ return x && !RSTOP[x]; });
    var E = ["\u043e\u043c","\u043e\u0439","\u044b\u0439","\u0430\u044f","\u043e\u0435","\u0438\u0435","\u044b\u0445","\u0430\u043c","\u0430\u0445","\u0435\u043c","\u044b\u043c","\u0438\u0439"];
    w = w.map(function(x){
      for (var i = 0; i < E.length; i++){
        if (x.length - E[i].length >= 3 && x.slice(-E[i].length) === E[i]) return x.slice(0, -E[i].length);
      }
      return x;
    });
    w.sort();
    return w.join(" ") || String(s || "").toLowerCase();
  }

  function bindAcc(){
    $$(".pbx-acc-h").forEach(function(h){
      h.addEventListener("click", function(){
        var r = h.parentNode, willOpen = !r.classList.contains("open");
        $$(".pbx-acc-row").forEach(function(o){
          o.classList.remove("open");
          var oh = o.querySelector(".pbx-acc-h");
          if (oh) oh.setAttribute("aria-expanded", "false");
        });
        if (willOpen) { r.classList.add("open"); h.setAttribute("aria-expanded", "true"); }
      });
    });
    $$(".pbx-acc-m").forEach(function(m){
      m.addEventListener("click", function(){ cur.idx = parseInt(m.dataset.i, 10); paint(); });
    });
  }

  function accRender(){
    var box = $("#pbx-acc"); if(!box) return;
    var p2 = pool().slice(0, 6), order = [], g = {};
    p2.forEach(function(v, i){
      var k = rkey(v.room);
      if (!g[k]) { g[k] = []; order.push(k); }
      g[k].push([i, v]);
    });
    order.sort(function(a, b){ return g[a][0][1].price - g[b][0][1].price; });
    var cp = (p2[Math.min(cur.idx, p2.length - 1)] || {}).price;
    box.innerHTML = order.map(function(k){
      var items = g[k];
      var low = Math.min.apply(null, items.map(function(x){ return x[1].price; }));
      var label = items.slice().sort(function(a, b){ return a[1].price - b[1].price; })[0][1].room;
      var open = items.some(function(x){ return x[1].price === cp; });
      var seen = {}, uniq = [];
      items.forEach(function(x){
        var mk = rkey(x[1].meal);
        if (!seen[mk] || x[1].price < seen[mk][1].price) { seen[mk] = x; }
      });
      Object.keys(seen).forEach(function(mk){ uniq.push(seen[mk]); });
      uniq.sort(function(a, b){ return a[1].price - b[1].price; });
      var rows = uniq.map(function(x){
        var on = x[1].price === cp ? " on" : "";
        return '<button type="button" class="pbx-acc-m' + on + '" data-i="' + x[0] + '">' +
          '<span>' + x[1].meal + '</span><b>' + fmt(x[1].price) + " \u20bd</b></button>";
      }).join("");
      return '<div class="pbx-acc-row' + (open ? " open" : "") + '">' +
        '<button type="button" class="pbx-acc-h" aria-expanded="' + (open ? "true" : "false") + '">' +
        '<span class="pbx-acc-n">' + label + '</span>' +
        '<span class="pbx-acc-p">\u043e\u0442 ' + fmt(low) + " \u20bd</span>" +
        '<svg class="pbx-acc-c" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">' +
        '<path d="M2 4l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.7"/></svg>' +
        '</button><div class="pbx-acc-b">' + rows + '</div></div>';
    }).join("");
    var note = $("#pbx-acc-note");
    var seenN = {}, un = 0;
    pool().forEach(function(v){ var k2 = rkey(v.room) + "|" + rkey(v.meal); if(!seenN[k2]){ seenN[k2] = 1; un++; } });
    if (note) note.textContent = un > 1
      ? ("\u0412\u0441\u0435\u0433\u043e " + un + " " + pl(un, "\u0432\u0430\u0440\u0438\u0430\u043d\u0442", "\u0432\u0430\u0440\u0438\u0430\u043d\u0442\u0430", "\u0432\u0430\u0440\u0438\u0430\u043d\u0442\u043e\u0432") + " \u043d\u0430 " + B.sel.dates[cur.date] + " \u2014 \u043d\u0430\u0436\u043c\u0438\u0442\u0435 \u043d\u0430 \u043d\u043e\u043c\u0435\u0440, \u0447\u0442\u043e\u0431\u044b \u0440\u0430\u0441\u043a\u0440\u044b\u0442\u044c \u043f\u0438\u0442\u0430\u043d\u0438\u0435 \u0438 \u0446\u0435\u043d\u044b")
      : ("\u041d\u0430 " + B.sel.dates[cur.date] + " \u0434\u043e\u0441\u0442\u0443\u043f\u0435\u043d \u043e\u0434\u0438\u043d \u0432\u0430\u0440\u0438\u0430\u043d\u0442");
    bindAcc();

  var goBtn = $("#pbx-go");
  if (goBtn) {
    goBtn.addEventListener("click", function(){
      var p = curPack() || (pool() || [])[0];
      if (!p) return;
      var c = B.sel.city || "\u0421\u0430\u043c\u0430\u0440\u0430";
      var g = B.sel.gen || c;
      if (typeof window.openLead === "function") { window.openLead(c, String(p.price), g); }
      else { location.href = "/poisk/"; }
    });
  }
  }

  function pl(n, a, b, c){
    n = Math.abs(n);
    if (n % 10 === 1 && n % 100 !== 11) return a;
    if (n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14)) return b;
    return c;
  }
  function updMore(){
    var seenU = {}, nu = 0;
    pool().forEach(function(v){ var ku = rkey(v.room) + "|" + rkey(v.meal); if(!seenU[ku]){ seenU[ku] = 1; nu++; } });
    var k = nu - 1, m1 = $("#pbx-more1"), m2 = $("#pbx-more2");
    var txt = k > 0 ? ("\u0415\u0449\u0451 " + k + " " + pl(k, "\u0432\u0430\u0440\u0438\u0430\u043d\u0442", "\u0432\u0430\u0440\u0438\u0430\u043d\u0442\u0430", "\u0432\u0430\u0440\u0438\u0430\u043d\u0442\u043e\u0432") + " \u043d\u0430 " + B.sel.dates[cur.date]) : ("\u0414\u0440\u0443\u0433\u0438\u0445 \u0432\u0430\u0440\u0438\u0430\u043d\u0442\u043e\u0432 \u043d\u0430 " + B.sel.dates[cur.date] + " \u043d\u0435\u0442");
    if (m1) m1.textContent = txt;
    if (m2) m2.textContent = txt;
  }

  function updTotal(){
    var p = curPack(), box = $("#pbx-ins"), tot = $("#pbx-total");
    if (!p || !box) return;
    var ins = box.checked ? B.ins : 0;
    tot.innerHTML = ins ? "\u0418\u0442\u043e\u0433\u043e \u0441\u043e \u0441\u0442\u0440\u0430\u0445\u043e\u0432\u043a\u043e\u0439: <b>" +
      fmt(p.price + ins) + " \u20bd</b>" : "";
  }

  function go(d){ if (B.d[d]) { cur.date = d; cur.idx = 0; paint(); } }
  $$(".pbx-date").forEach(function(b){
    b.addEventListener("click", function(){ go(b.dataset.d); });
  });
  $$(".pbx-bar").forEach(function(b){
    b.addEventListener("click", function(){ go(b.dataset.d); });
  });
  bindAcc();

  var goBtn = $("#pbx-go");
  if (goBtn) {
    goBtn.addEventListener("click", function(){
      var p = curPack() || (pool() || [])[0];
      if (!p) return;
      var c = B.sel.city || "\u0421\u0430\u043c\u0430\u0440\u0430";
      var g = B.sel.gen || c;
      if (typeof window.openLead === "function") { window.openLead(c, String(p.price), g); }
      else { location.href = "/poisk/"; }
    });
  }
  var ins = $("#pbx-ins");
  if (ins) ins.addEventListener("change", updTotal);
  paint();
})();
"""


def _ordered(vs, picker):
    """Стартовый («хороший») вариант первым, остальные — по цене."""
    if not vs:
        return vs
    b = picker(vs)
    return [b] + [v for v in vs if v is not b][:5]


_RSTOP = {"номер", "комната", "room", "с", "на", "в", "во", "the", "and", "with"}


_REND = ("ом", "ой", "ый", "ая", "ое", "ие", "ых", "ам", "ах", "ем", "ым", "ий")


def _stem(w: str) -> str:
    for e in _REND:
        if w.endswith(e) and len(w) - len(e) >= 3:
            return w[:-len(e)]
    return w


def _rkey(name: str) -> str:
    """Ключ для склейки одинаковых номеров, названных по-разному."""
    import re
    w = [x for x in re.split(r"[^0-9a-zа-яё]+", (name or "").lower()) if x and x not in _RSTOP]
    w = sorted(_stem(x) for x in w)
    return " ".join(w) or (name or "").lower()


def _uniq_n(vs):
    """Сколько разных комбинаций номер+питание (без повторов по операторам)."""
    return len({(_rkey(v["room"]), _rkey(v["meal"])) for v in vs})


def _acc(vs, sel_price):
    """Гармошка номеров: строка на категорию, внутри — питания и цены."""
    groups, order = {}, []
    for i, v in enumerate(vs):
        k = _rkey(v["room"])
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append((i, v))
    order.sort(key=lambda k: min(x[1]["price"] for x in groups[k]))
    out = []
    for k in order:
        items = groups[k]
        low = min(x[1]["price"] for x in items)
        label = min(items, key=lambda x: x[1]["price"])[1]["room"]
        open_ = any(v["price"] == sel_price for _, v in items)
        best = {}
        for i, v in items:
            mk = _rkey(v["meal"])
            if mk not in best or v["price"] < best[mk][1]["price"]:
                best[mk] = (i, v)
        rows = "".join(
            f'<button type="button" class="pbx-acc-m{" on" if v["price"] == sel_price else ""}" data-i="{i}">'
            f'<span>{v["meal"]}</span><b>{PB.money(v["price"])} ₽</b></button>'
            for i, v in sorted(best.values(), key=lambda x: x[1]["price"]))
        out.append(
            f'<div class="pbx-acc-row{" open" if open_ else ""}">'
            f'<button type="button" class="pbx-acc-h" aria-expanded="{"true" if open_ else "false"}">'
            f'<span class="pbx-acc-n">{label}</span>'
            f'<span class="pbx-acc-p">от {PB.money(low)} ₽</span>'
            f'<svg class="pbx-acc-c" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">'
            f'<path d="M2 4l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.7"/></svg>'
            f'</button><div class="pbx-acc-b">{"".join(rows)}</div></div>')
    return "".join(out)


def _tiles(variants, sel_price):
    out = []
    for v in variants:
        cls = "pbx-tile on" if v["price"] == sel_price else "pbx-tile"
        out.append(
            f'<button type="button" class="{cls}">'
            f'<span class="pbx-tile-k">{v["room"]}</span>'
            f'<span class="pbx-tile-k">{v["meal"]}</span>'
            f'<span class="pbx-tile-p">{PB.money(v["price"])} ₽</span></button>')
    return "".join(out)


def own_pick(series, cities, paxes, nights):
    """Свой выбор: Самара важнее, 2 взрослых, 7 ночей если есть, дата не раньше +2 дней."""
    from datetime import timedelta
    edge = (date.today() + timedelta(days=2)).isoformat()
    pax = "2AD" if "2AD" in paxes else (paxes[0] if paxes else "2AD")
    city = "Самара" if "Самара" in cities else next(
        (c for c in cities if c.lower() in ("казань", "уфа", "тольятти")), None)
    if not city:
        cov = {}
        for (c, p, n), dmap in series.items():
            if p == pax:
                cov[c] = cov.get(c, 0) + len(dmap)
        city = max(cov, key=lambda k: cov[k]) if cov else cities[0]
    have = [n for (c, p, n) in series if (c, p) == (city, pax)]
    nt = 7 if 7 in have else max(have, key=lambda n: len(series[(city, pax, n)]))
    dmap = series[(city, pax, nt)]
    ok = [d for d in sorted(dmap) if d >= edge] or sorted(dmap)
    d0 = min(ok, key=lambda d: dmap[d]["min"])
    return {"city": city, "pax": pax, "nights": nt, "date": d0}


def build(conn: sqlite3.Connection, hotel) -> str:
    h = dict(hotel) if not isinstance(hotel, dict) else hotel
    series, items, cities, paxes, nights = PB.collect(conn, h["id"])
    if not series:
        return ('<section class="pbx" id="ofr" data-pb="v11"><style>' + CSS + '</style>'
                '<div class="pbx-card"><div class="pbx-tag">Предложение</div>'
                '<h2 class="pbx-h">Живых цен сейчас нет</h2>'
                '<div class="pbx-sub">Менеджер подберёт тур вручную и пришлёт варианты.</div></div></section>')

    sel = own_pick(series, cities, paxes, nights)
    city, pax, nt, d0 = sel["city"], sel["pax"], sel["nights"], sel["date"]
    n_ad = adults(pax)

    dmap = series.get((city, pax, nt)) or {}
    from datetime import timedelta
    edge = (date.today() + timedelta(days=2)).isoformat()
    dates = [d for d in sorted(dmap) if d >= edge]
    if not dates:
        dates = sorted(dmap)
    # 3 ближайшие даты + самая дешёвая, если ещё не в списке
    shown = dates[:3]
    cheap = min(dates, key=lambda d: dmap[d]["min"])
    if cheap not in shown:
        shown.append(cheap)
    if d0 not in shown:
        shown = [d0] + shown
    shown = sorted(shown)[:4]

    def variants(d):
        rows = items.get((city, pax, nt, d)) or []
        seen, out = set(), []
        for r in sorted(rows, key=lambda x: x["price"]):
            room_raw = (r.get("room") or "").strip()
            room = room_ru(room_raw)
            meal = (r.get("meal") or "по программе отеля").strip()
            key = (room, meal)
            if key in seen:
                continue
            seen.add(key)
            out.append({"room": room, "room_raw": room_raw, "meal": meal,
                        "price": int(r["price"]),
                        "flight": (r.get("flight") or "").strip(),
                        "air": PB.air_name(r.get("airline") or "") if r.get("airline") else "",
                        "times": (r.get("times") or "").strip()})
        def fit(v):
            low = (v["room"] + " " + v["room_raw"]).lower()
            bad = ("quadruple", "4 twin", "triple", "single", "bunk",
                   "четырёхмест", "четырехмест", "трёхмест", "трехмест", "одномест")
            return not any(w in low for w in bad)
        good = [v for v in out if fit(v)]
        return good or out

    def pick_base(vs):
        """Стартовый вариант: обычный номер с питанием, не четырёхместный и не «без питания»."""
        def good(v):
            low = (v["room"] + " " + v["room_raw"]).lower()
            if any(w in low for w in ("quadruple", "4 twin", "triple", "single", "bunk",
                                      "четырёхмест", "четырехмест", "трёхмест", "трехмест", "одномест")):
                return False
            m = v["meal"].lower()
            return not ("без питания" in m or "(ro)" in m)
        cand = [v for v in vs if good(v)]
        return (cand or vs)[0]

    base_pool = variants(d0) or variants(dates[0])
    if not base_pool:
        return ('<section class="pbx" id="ofr" data-pb="v11"><style>' + CSS + '</style>'
                '<div class="pbx-card"><div class="pbx-tag">Предложение</div>'
                '<h2 class="pbx-h">Даты уточняются</h2>'
                '<div class="pbx-sub">Менеджер подберёт вариант и пришлёт цены.</div></div></section>')
    base = pick_base(base_pool)
    # стартовый вариант — первым, дальше по цене, всего не больше шести
    base_pool = [base] + [v for v in base_pool if v is not base][:5]

    # ---- левая колонка ----
    chips = "".join(
        f'<button type="button" class="pbx-date{" on" if d == d0 else ""}" data-d="{d}">'
        f'<b>{PB.dlabel(d)}</b></button>' 
        for d in shown)

    sel_city = f'Вылет из {PB.city_from(city)}'
    sel_pax = f"Туристы · {pax_word(n_ad)}"

    # ---- правая колонка: включено ----
    flight_main = base["flight"] or ""
    flight_lbl = (f'{base["air"]}, рейс {flight_main}' if flight_main and base["air"]
                  else (f'Рейс {flight_main}' if flight_main else "Перелёт включён"))
    flight_sub = base["times"] if base["times"] else "прямой, время в билете"
    if not flight_main:
        flight_sub = "только прямые рейсы, без стыковок — рейс и время подтвердит менеджер"

    km = h.get("airport_km") or ""
    if isinstance(km, float) and km.is_integer():
        km = int(km)
    if isinstance(km, str) and km.replace(".", "", 1).isdigit():
        km = int(float(km))
    tr_lbl = f"Трансфер {km} км" if km else "Трансфер включён"
    tr_sub = "групповой, аэропорт — отель — аэропорт; индивидуальный — по запросу"

    # «есть дешевле» — другой отель в той же дате/городе
    cheaper = None
    try:
        rows = conn.execute(
            "SELECT o.hotel_id, h.name, MIN(o.price) p FROM offers o JOIN hotels h ON h.id=o.hotel_id"
            " WHERE o.hotel_id<>? AND o.date_from=? AND o.nights=? AND o.pax=? AND o.price>0"
            " AND (o.city IS NULL OR o.city LIKE ?) GROUP BY o.hotel_id ORDER BY p LIMIT 1",
            (h["id"], d0, nt, pax, city[:3] + "%")).fetchone()
        if rows and rows["p"] and rows["p"] < base["price"]:
            cheaper = (rows["name"], int(rows["p"]))
    except sqlite3.Error:
        cheaper = None

    # ---- график динамики: цена по датам вылета ----
    chart_dates = dates[:16]
    all_dates = sorted(set(shown) | set(chart_dates))
    dv = {}
    for d in all_dates:
        vs = _ordered(variants(d), pick_base)
        if vs:
            dv[d] = vs
    chart_dates = [d for d in chart_dates if d in dv] or shown

    cmin = min(dmap[d]["min"] for d in chart_dates)
    cmax = max(dmap[d]["min"] for d in chart_dates)
    span = max(cmax - cmin, 1)

    def bar(d):
        price = dmap[d]["min"]
        pct = 26 + int(round((price - cmin) / span * 58)) if cmax > cmin else 84
        on = " on" if d == d0 else ""
        best = " best" if price == cmin else ""
        return (f'<button type="button" class="pbx-bar{on}{best}" data-d="{d}" '
                f'title="{pickup(d)} — {PB.money(price)} ₽"><i style="height:{pct}%"></i>'
                f'<b>{d[8:10]}</b></button>')

    bars = "".join(bar(d) for d in chart_dates)
    chart_lbl = f"из {PB.city_from(city)} · {nt} {nights_word(nt)} · {'за двоих' if n_ad == 2 else 'за ' + pax_word(n_ad)}"

    # данные для JS
    data = {"sel": {"date": d0, "dates": {d: pickup(d) for d in all_dates}, "nights": nt,
                    "city": city, "gen": PB.city_from(city),
                    "nw": nights_word(nt), "paxLabel": "за двоих" if n_ad == 2 else f"за {pax_word(n_ad)}"},
            "ins": INS_ADULT * n_ad,
            "chart": [[d, dmap[d]["min"]] for d in chart_dates],
            "d": dv}

    n_variants = _uniq_n(base_pool)
    more_txt = (f'Ещё {n_variants - 1} {plural(n_variants - 1, "вариант", "варианта", "вариантов")} на {pickup(d0)}'
                if n_variants > 1 else f'Других вариантов на {pickup(d0)} нет')
    open_flight = (f'<div class="pbx-stop"><b>Отправление · {city}</b>'
                   f'<small>{base["times"] or "время в билете"}</small></div>'
                   f'<div class="pbx-stop"><b>{flight_lbl}</b>'
                   f'<small>прямой рейс,{" " + base["times"] if base["times"] else " время в билете"}</small></div>'
                   f'<div class="pbx-stop"><b>Прилёт · {h.get("region") or h.get("country") or ""}</b>'
                   f'<small>трансфер до отеля включён</small></div>'
                   f'<div class="pbx-stop"><b>Возвращение · {pickup((date.fromisoformat(d0) + timedelta(days=nt)).isoformat())}</b>'
                   f'<small>рейс и время подтвердит менеджер</small></div>')

    return f'''<section class="pbx" id="ofr" data-pb="v11"><style>{CSS}</style>
<div class="pbx-grid">
  <div class="pbx-card">
    <div class="pbx-tag">Предложение</div>
    <h2 class="pbx-h">{h.get("name") or ""}</h2>
    <div class="pbx-sub">{(h.get("region") or h.get("country") or "").strip()} · {h.get("stars") or "?"}*{f' · {km} км от аэропорта' if km else ''}</div>
    <div class="pbx-selrow">
      <span class="pbx-sel">{sel_city}<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M2 4l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.6"/></svg></span>
      <span class="pbx-sel">{sel_pax}<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M2 4l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.6"/></svg></span>
    </div>
    <div class="pbx-dates">{chips}</div>
    <div class="pbx-price"><b id="pbx-price">{PB.money(base["price"])} ₽</b></div>
    <div class="pbx-pricenote" id="pbx-note">{"за двоих" if n_ad == 2 else f"за {pax_word(n_ad)}"} · {nt} {nights_word(nt)} · вылет {pickup(d0)}</div>
    <label class="pbx-ins"><input type="checkbox" id="pbx-ins">
      <span><b>Страховка от невыезда — {PB.money(INS_ADULT * n_ad)} ₽</b> за {pax_word(n_ad)}.
      В цену тура не входит: не привязана к оператору, и оформить её можно не всегда.</span></label>
    <div class="pbx-total" id="pbx-total"></div>
    <div class="pbx-pay">
      <div class="pbx-pay-note"><b>Сегодня 0 ₽</b> — это заявка, не оплата. Деньги берём после
        подтверждения: оплата 100 % до вылета.</div>
      <button type="button" class="pbx-btn" id="pbx-go">Оставить заявку</button>
    </div>
  </div>

  <div class="pbx-card">
    <div class="pbx-inc-t">Включено в цену</div>
    <div class="pbx-inc">
      <div class="pbx-incrow"><i>✓</i><div><span class="pbx-inc-main" id="pbx-flight">{flight_lbl}</span><small id="pbx-flight-note">{flight_sub}</small></div></div>
      <div class="pbx-incrow"><i>✓</i><div><span class="pbx-inc-main" id="pbx-room">{base["room"]}</span><small>{nt} {nights_word(nt)}</small></div></div>
      <div class="pbx-incrow"><i>✓</i><div><span class="pbx-inc-main" id="pbx-meal">{base["meal"]}</span><small>по программе отеля</small></div></div>
      <div class="pbx-incrow"><i>✓</i><div><span class="pbx-inc-main">{tr_lbl}</span><small>{tr_sub}</small></div></div>
    </div>
    <div class="pbx-det">
      <details><summary>Детали перелёта</summary>
        <div class="pbx-det-body">{flight_lbl}<br>{flight_sub}. Обратный рейс подтверждает менеджер — в расписании его пока нет.<br>
        {more_txt} — номер и питание отличаются, перелёт тот же. Список — в панели «Номера и цены» ниже.</div>
      </details>
    </div>
    {f'<div class="pbx-cheaper">Есть дешевле на эту дату: <b>{cheaper[0].title()}</b> — {PB.money(cheaper[1])} ₽</div>' if cheaper else ''}
  </div>
</div>

<div class="pbx-wide">
  <div class="pbx-open-t">Раскрыто</div>
  <div class="pbx-panes">
    <div class="pbx-pane">
      <h3>Детали перелёта</h3>
      <div class="pbx-line">{open_flight}</div>
    </div>
    <div class="pbx-pane">
      <h3>Номера и цены</h3>
      <div class="pbx-acc-note" id="pbx-acc-note">{more_txt}</div>
      <div class="pbx-acc" id="pbx-acc">{_acc(base_pool[:6], base["price"])}</div>
    </div>
  </div>
</div>
<div class="pbx-chart">
  <div class="pbx-chart-head"><b>Динамика цены</b><span>{chart_lbl}</span></div>
  <div class="pbx-bars" id="pbx-bars">{bars}</div>
  <div class="pbx-chart-foot">
    <span id="pbx-chart-note"><b>{pickup(d0)}</b> — {PB.money(base["price"])} ₽</span>
    <span>Столбик — самая низкая цена на эту дату, нажмите чтобы пересчитать</span>
  </div>
</div>
<div class="pbx-gosearch">
  <a href="https://izzitravel.ru/poisk/">Смотреть все предложения в поиске →</a>
</div>
<script>window.__PBX = {json.dumps(data, ensure_ascii=False, separators=(",", ":"))};</script>
<script>{JS}</script>
</section>
'''
