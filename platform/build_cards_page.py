#!/usr/bin/env python3
"""Страница-карточки в вёрстке «журнал»: три отеля, почему каждый.

Читает JSON от ops/tour_cards.py и пишет platform/static/cards/index.html.
Вёрстка: бумага, тонкие линейки, крупная типографика Golos Text + Cormorant,
фото во всю ширину колонки, номер 01-03, цена крупными цифрами.
"""
import json
import os
import sys

SRC = sys.argv[1] if len(sys.argv) > 1 else '/opt/hermes-izzi/data/cards_egipet.json'
OUT = sys.argv[2] if len(sys.argv) > 2 else '/opt/hermes-izzi/platform/static/cards/index.html'

MONTHS = {1: 'января', 2: 'февраля', 3: 'марта', 4: 'апреля', 5: 'мая', 6: 'июня',
          7: 'июля', 8: 'августа', 9: 'сентября', 10: 'октября', 11: 'ноября', 12: 'декабря'}
MONTH_NOM = {1: 'январь', 2: 'февраль', 3: 'март', 4: 'апрель', 5: 'май', 6: 'июнь',
             7: 'июль', 8: 'август', 9: 'сентябрь', 10: 'октябрь', 11: 'ноябрь', 12: 'декабрь'}
TAGS = {'выгода': 'выгода', 'для семьи': 'для семьи', 'комфорт': 'комфорт', 'баланс': 'баланс'}


def money(v):
    return f'{v:,}'.replace(',', '\u2009')


GEN = {'самара': 'Самары', 'казань': 'Казани', 'москва': 'Москвы', 'уфа': 'Уфы'}


def gen_city(c):
    return GEN.get((c or '').lower(), c)


def esc(s):
    return (s or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


MEALS = {'AI': 'всё включено', 'HB': 'завтрак и ужин', 'BB': 'завтрак', 'FB': 'полный пансион',
         'OB': 'без питания', 'RO': 'без питания', 'UAI': 'ультра всё включено'}


def meal_ru(m):
    code = (m or '').split(' - ')[0].strip().upper()
    return MEALS.get(code, (m or '').split(' - ')[-1].strip() or 'питание уточняется')


def stars(n):
    return '★' * int(n or 0)


def card(c, i):
    why = ''.join(f'<li>{esc(w)}</li>' for w in c['why'])
    return f'''
      <article class="card">
        <div class="head"><span class="num">{i:02d}</span><span class="tagtop">{TAGS.get(c['why_tag'], c['why_tag'])}</span></div>
        <figure class="shot"><img src="{esc(c['pic'])}" alt="{esc(c['name'])}" loading="eager"></figure>
        <figcaption class="cap">{esc(c['region'])} · {int(c['stars'] or 0)}★ · {esc(meal_ru(c['meal']))}</figcaption>
        <h3 class="h">{esc(c['name'])}</h3>
        <ul class="why">{why}</ul>
        <div class="price"><span class="cur">от</span> {money(c['price'])}<span class="rub"> ₽</span></div>
        <div class="per">за двоих · {c['nights']} ночей · перелёт и отель</div>
        <div class="flight">{esc(c['flight_text'])}</div>
      </article>'''


def main():
    d = json.load(open(SRC, encoding='utf-8'))
    if d.get('error'):
        raise SystemExit('нет данных: ' + d['error'])
    year, month = 2027, 2
    checked = d['checked_at']
    where = d['country'] + (f' · {d["region"]}' if d.get('region') else '')
    cards = ''.join(card(c, i + 1) for i, c in enumerate(d['cards']))
    note = f'<p class="note">{esc(d["note"])}</p>' if d.get('note') else ''
    region_tail = f' · {esc(d["region"])}' if d.get('region') else ''
    html = f'''<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(where)} — три отеля</title>
<style>
@font-face{{font-family:Golos;src:url(/tm-ocean/assets/fonts/golos-400-cyrillic.woff2) format("woff2");font-weight:400;unicode-range:U+0400-045F,U+0490-0491}}
@font-face{{font-family:Golos;src:url(/tm-ocean/assets/fonts/golos-700-cyrillic.woff2) format("woff2");font-weight:700;unicode-range:U+0400-045F,U+0490-0491}}
@font-face{{font-family:Golos;src:url(/tm-ocean/assets/fonts/golos-800-cyrillic.woff2) format("woff2");font-weight:800;unicode-range:U+0400-045F,U+0490-0491}}
@font-face{{font-family:Golos;src:url(/tm-ocean/assets/fonts/golos-900-cyrillic.woff2) format("woff2");font-weight:900;unicode-range:U+0400-045F,U+0490-0491}}
@font-face{{font-family:Golos;src:url(/tm-ocean/assets/fonts/golos-400-latin.woff2) format("woff2");font-weight:400}}
@font-face{{font-family:Golos;src:url(/tm-ocean/assets/fonts/golos-800-latin.woff2) format("woff2");font-weight:800}}
@font-face{{font-family:Corm;src:url(/tm-ocean/assets/fonts/cormorant-cyr.woff2) format("woff2");font-weight:400 600;font-style:normal}}
*{{box-sizing:border-box}}
:root{{--paper:#f2efe9;--ink:#15181a;--soft:#6d6a64;--rule:#c9c3b8;--red:#c8102e}}
body{{margin:0;background:var(--paper);color:var(--ink);font-family:Golos,system-ui,sans-serif;
 -webkit-font-smoothing:antialiased}}
.wrap{{max-width:1260px;margin:0 auto;padding:34px 40px 46px}}
.top{{display:flex;justify-content:space-between;align-items:baseline;
 border-top:2px solid var(--ink);padding-top:10px;font-size:11px;letter-spacing:.18em;text-transform:uppercase}}
.top span{{color:var(--soft)}}
.kicker{{margin:34px 0 0;font-size:11px;letter-spacing:.22em;text-transform:uppercase;color:var(--red)}}
h1{{margin:14px 0 0;font-weight:900;font-size:clamp(44px,7.4vw,104px);line-height:.92;
 letter-spacing:-.025em;text-transform:uppercase}}
.sub{{margin:6px 0 0;font-family:Corm,Georgia,serif;font-style:italic;font-size:clamp(24px,3.4vw,44px);color:#3b3e40}}
.deck{{margin:18px 0 0;max-width:30ch;font-family:Corm,Georgia,serif;font-size:26px;line-height:1.24;color:#2a2d2f}}
.meta{{display:flex;gap:34px;margin:26px 0 0;padding:12px 0;border-top:1px solid var(--rule);
 border-bottom:1px solid var(--rule);font-size:11px;letter-spacing:.16em;text-transform:uppercase;color:var(--soft)}}
.meta b{{display:block;margin-top:5px;color:var(--ink);font-size:13px;letter-spacing:.06em;font-weight:700;text-transform:none}}
.note{{margin:12px 0 0;font-size:13px;color:var(--red);letter-spacing:.02em}}
.grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:44px;margin:26px 0 0}}
.card{{position:relative;padding:10px 0 0;border-top:1px solid var(--ink);display:flex;flex-direction:column}}
.head{{display:flex;justify-content:space-between;align-items:baseline;padding:0 0 9px}}
.num{{font-weight:900;font-size:12px;letter-spacing:.18em;color:var(--red)}}
.tagtop{{font-family:Corm,Georgia,serif;font-style:italic;font-size:16px;color:#4a4d4f}}

.shot{{margin:0;contains:paint}}
.shot{{display:block;position:relative;aspect-ratio:4/5;overflow:hidden;background:#dcd6cb}}
.shot img{{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;filter:saturate(1.02)}}
.cap{{margin-top:9px;font-size:10.5px;letter-spacing:.15em;text-transform:uppercase;color:var(--soft)}}
.h{{margin:8px 0 0;font-size:19px;line-height:1.16;font-weight:800;letter-spacing:.005em;text-transform:uppercase;min-height:2.32em}}
.tag{{margin-top:8px;font-family:Corm,Georgia,serif;font-style:italic;font-size:17px;color:var(--red)}}
.why{{margin:12px 0 0;padding:0;list-style:none;font-size:13.5px;line-height:1.45;color:#3b3e40}}
.why li{{padding:6px 0;border-top:1px solid rgba(201,195,184,.7)}}
.price{{margin-top:auto;padding-top:16px;font-weight:800;font-size:30px;letter-spacing:-.01em}}
.price .cur{{font-weight:400;font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:var(--soft);vertical-align:middle;margin-right:6px}}
.price .rub{{font-weight:400;font-size:20px}}
.per{{font-size:11.5px;color:var(--soft);margin-top:3px}}
.flight{{margin-top:12px;font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--ink);
 border-top:1px solid var(--ink);padding-top:8px;display:inline-block}}
.foot{{margin-top:34px;border-top:1px solid var(--rule);padding-top:10px;display:flex;justify-content:space-between;
 font-size:10.5px;letter-spacing:.08em;color:var(--soft);gap:20px}}
@media (max-width:900px){{
 .wrap{{padding:22px 20px 30px}}
 .grid{{grid-template-columns:1fr;gap:26px}}
 .card{{padding:0;border-left:0;border-top:1px solid var(--rule);padding-top:20px}}
 .card:first-child{{border-top:0;padding-top:0}}
 .deck{{font-size:21px}}
 .meta{{flex-wrap:wrap;gap:18px}}
}}
</style>
</head>
<body>
<div class="wrap">
  <div class="top"><div>турмаркет · самара</div><span>{MONTH_NOM[month]} 2027 / 01</span></div>
  <p class="kicker">направление</p>
  <h1>{esc(d['country'])}</h1>
  <p class="sub">из {esc(gen_city(d['from']))}{region_tail}</p>
  <p class="deck">Три отеля, к которым не стыдно отправить. Цифры — из выдачи операторов, перелёт включён.</p>
  <div class="meta">
    <div>ночей<b>{d['nights']}</b></div>
    <div>гостей<b>{d['adults']}</b></div>
    <div>города вылета<b>{esc(d['from'])}</b></div>
    <div>предложений в выдаче<b>{d['offers']}</b></div>
    <div>цена по направлению<b>от {money(d['median'])} ₽</b></div>
  </div>
  {note}
  <div class="grid">{cards}
  </div>
  <div class="foot">
    <div>Tourvisor · выгрузка {checked} · цены операторов, пересчитываются в момент бронирования</div>
    <div>точка входа: {esc(d['country']).lower()}</div>
  </div>
</div>
</body>
</html>'''
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, 'w', encoding='utf-8').write(html)
    print('written', OUT, len(html))


if __name__ == '__main__':
    main()
