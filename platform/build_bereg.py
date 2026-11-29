# -*- coding: utf-8 -*-
"""Сборка журнала «Берег»: обложка + статьи. Пишет platform/static/bereg/."""
import os, sys, html, shutil
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bereg_content import ARTICLES

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "bereg")
BOT = "https://t.me/Travelhub63_bot"
TURMARKET = "https://izzitravel.ru/"

CSS = r"""
:root{
  --paper:#f7f4ee; --ink:#16242c; --sea:#0e5c66; --muted:#6b7c85; --line:#ded7c9; --sand:#efe9dd;
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font-family:Georgia,"Times New Roman",serif;font-size:18px;line-height:1.68}
img{display:block;max-width:100%}
a{color:inherit}
@font-face{font-family:Cormorant;src:url(/bereg/assets/cormorant-cyr.woff2) format("woff2");font-weight:300 700;font-style:italic;font-display:swap;unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:Cormorant;src:url(/bereg/assets/cormorant-lat.woff2) format("woff2");font-weight:300 700;font-style:italic;font-display:swap;unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
.disp{font-family:Cormorant,Georgia,serif;font-style:italic;font-weight:400;letter-spacing:-.01em;line-height:.92}
.sans{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif}

/* ── шапка ─────────────────────────────── */
.bar{position:sticky;top:0;z-index:50;background:rgba(247,244,238,.92);backdrop-filter:blur(12px);border-bottom:1px solid var(--line)}
.bar .in{max-width:1280px;margin:0 auto;padding:14px 28px;display:flex;align-items:center;gap:26px}
.mark{font-family:Cormorant,Georgia,serif;font-style:italic;font-size:26px;letter-spacing:.01em;text-decoration:none}
.nav{display:flex;gap:22px;margin-left:auto;align-items:center}
.nav a{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;font-size:11.5px;letter-spacing:.16em;text-transform:uppercase;text-decoration:none;color:var(--muted);transition:color .2s}
.nav a:hover{color:var(--sea)}
.nav .go{color:var(--ink);border-bottom:1px solid var(--ink);padding-bottom:2px}

/* ── обложка ───────────────────────────── */
.cover{position:relative;height:min(88vh,900px);min-height:520px;overflow:hidden;background:#cfd7d5}
.cover img{width:100%;height:100%;object-fit:cover;transform:scale(1.02)}
.cover .shade{position:absolute;inset:0;background:linear-gradient(to top,rgba(12,26,32,.66) 0%,rgba(12,26,32,.28) 42%,rgba(12,26,32,.06) 72%,rgba(12,26,32,.22) 100%)}
.cover .txt{position:absolute;left:0;right:0;bottom:0;padding:0 28px 34px;color:#fbf8f2}
.cover .kicker{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;font-size:11px;letter-spacing:.28em;text-transform:uppercase;opacity:.86;margin-bottom:14px}
.cover h1{margin:0;font-size:clamp(86px,17.5vw,268px);font-weight:400;text-shadow:0 2px 40px rgba(0,0,0,.18)}
.cover .sub{margin:34px 0 0;max-width:640px;font-size:clamp(17px,1.5vw,21px);line-height:1.5;color:#ece5d9}
.cover .issue{position:absolute;right:28px;bottom:34px;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;font-size:11px;letter-spacing:.2em;text-transform:uppercase;color:#f2ece1;opacity:.62}

/* ── вступление ────────────────────────── */
.intro{max-width:1280px;margin:0 auto;padding:78px 28px 46px;display:grid;grid-template-columns:1.15fr .85fr;gap:64px;align-items:end;border-bottom:1px solid var(--line)}
.intro .lede{font-family:Cormorant,Georgia,serif;font-style:italic;font-size:clamp(30px,3.4vw,46px);line-height:1.16;margin:0;letter-spacing:-.01em}
.intro .side{font-size:16.5px;line-height:1.72;color:#3c4f58;margin:0}
.intro .side b{font-weight:700;color:var(--ink)}
.rubrics{max-width:1280px;margin:0 auto;padding:22px 28px;display:flex;gap:10px;flex-wrap:wrap;border-bottom:1px solid var(--line)}
.chip{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--sea);border:1px solid var(--line);border-radius:999px;padding:7px 14px;text-decoration:none;background:#fdfbf6}

/* ── лента статей ──────────────────────── */
.feed{max-width:1280px;margin:0 auto;padding:56px 28px 90px}
.feature{display:grid;grid-template-columns:1.25fr .75fr;gap:52px;align-items:center;margin-bottom:72px;text-decoration:none}
.feature .ph{overflow:hidden;background:var(--sand)}
.feature img{width:100%;aspect-ratio:3/2;object-fit:cover;transition:transform 1.1s cubic-bezier(.2,.7,.2,1)}
.feature:hover img{transform:scale(1.045)}
.feature h2{font-family:Cormorant,Georgia,serif;font-style:italic;font-weight:400;font-size:clamp(34px,3.9vw,54px);line-height:1.04;margin:12px 0 16px;letter-spacing:-.012em}
.feature p{margin:0;color:#41535c;font-size:17px;line-height:1.7;max-width:44ch}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:64px 56px}
.card{text-decoration:none;display:block}
.card:nth-child(even){transform:translateY(48px)}
.card .ph{overflow:hidden;background:var(--sand);margin-bottom:18px}
.card img{width:100%;aspect-ratio:3/2;object-fit:cover;transition:transform 1.1s cubic-bezier(.2,.7,.2,1)}
.card:hover img{transform:scale(1.05)}
.card h3{font-family:Cormorant,Georgia,serif;font-style:italic;font-weight:400;font-size:clamp(26px,2.5vw,36px);line-height:1.1;margin:10px 0 10px;letter-spacing:-.01em}
.card p{margin:0 0 12px;color:#41535c;font-size:16.5px;line-height:1.66}
.kick{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;font-size:10.5px;letter-spacing:.2em;text-transform:uppercase;color:var(--sea)}
.meta{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:#93a0a6}

/* ── статья ────────────────────────────── */
.ahero{position:relative;height:min(62vh,660px);min-height:380px;overflow:hidden;background:var(--sand)}
.ahero img{width:100%;height:100%;object-fit:cover}
.ahero .shade{position:absolute;inset:0;background:linear-gradient(to top,rgba(10,24,30,.5),rgba(10,24,30,0) 58%)}
.art{max-width:720px;margin:0 auto;padding:56px 28px 40px}
.art .kickline{display:flex;gap:14px;align-items:center;margin-bottom:18px}
.art h1{font-family:Cormorant,Georgia,serif;font-style:italic;font-weight:400;font-size:clamp(34px,4.6vw,56px);line-height:1.05;letter-spacing:-.012em;margin:0 0 22px}
.art .lead{font-size:clamp(19px,2vw,22.5px);line-height:1.6;color:#2c4049;margin:0 0 30px}
.art .rule{height:1px;background:var(--line);margin:34px 0}
.art p{margin:0 0 22px}
.art h2{font-family:Cormorant,Georgia,serif;font-style:italic;font-weight:400;font-size:clamp(26px,3vw,34px);line-height:1.12;margin:44px 0 16px;letter-spacing:-.01em;color:var(--sea)}
.art .first::first-letter{float:left;font-family:Cormorant,Georgia,serif;font-style:italic;font-size:76px;line-height:.76;padding:8px 12px 0 0;color:var(--sea)}
.art blockquote{margin:36px 0;padding:6px 0 6px 26px;border-left:2px solid var(--sea);font-family:Cormorant,Georgia,serif;font-style:italic;font-size:clamp(24px,2.8vw,32px);line-height:1.28;color:#20343d}
.art ul{margin:0 0 24px;padding:0;list-style:none}
.art li{position:relative;padding-left:26px;margin-bottom:12px;line-height:1.66}
.art li::before{content:"";position:absolute;left:0;top:.72em;width:14px;height:1px;background:var(--sea)}
.figfull{max-width:1100px;margin:44px auto;padding:0 28px}
.figfull img{width:100%;background:var(--sand)}
.figfull figcaption{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;font-size:12px;color:var(--muted);margin-top:10px;letter-spacing:.02em}

/* ── подвал-призыв ─────────────────────── */
.cta{background:var(--ink);color:#f3eee4;padding:70px 28px}
.cta .in{max-width:900px;margin:0 auto;display:grid;grid-template-columns:1.2fr .8fr;gap:48px;align-items:center}
.cta h4{font-family:Cormorant,Georgia,serif;font-style:italic;font-weight:400;font-size:clamp(30px,3.6vw,46px);line-height:1.08;margin:0 0 12px}
.cta p{margin:0;color:#c9c2b5;font-size:16.5px;line-height:1.65}
.btn{display:inline-block;background:#f3eee4;color:var(--ink);text-decoration:none;padding:15px 26px;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;font-size:12px;letter-spacing:.14em;text-transform:uppercase;border-radius:2px}
.btn:hover{background:#fff}

.foot{padding:56px 28px 70px}
.foot .in{max-width:1280px;margin:0 auto;display:flex;gap:30px;align-items:flex-end;flex-wrap:wrap;border-top:1px solid var(--line);padding-top:28px}
.foot .big{font-family:Cormorant,Georgia,serif;font-style:italic;font-size:clamp(48px,7vw,96px);line-height:.9;color:#ddd5c6}
.foot .links{margin-left:auto;display:flex;gap:26px;flex-wrap:wrap}
.foot .links a{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;font-size:11px;letter-spacing:.16em;text-transform:uppercase;text-decoration:none;color:var(--muted)}
.foot .links a:hover{color:var(--sea)}

@media (max-width:900px){
  .bar .in{padding:12px 18px;gap:14px}
  .nav{gap:14px}
  .nav a{font-size:10px;letter-spacing:.12em}
}
@media (max-width:700px){
  .nav a:not(.go){display:none}
  .cover .issue{display:none}
  .cover .txt{padding-bottom:30px}
  .cover h1{font-size:clamp(74px,24vw,120px)}
  .art .first::first-letter{font-size:62px;padding:6px 10px 0 0}
  .cover{height:78vh;min-height:460px}
  .cover .txt{padding:0 18px 26px}
  .intro{grid-template-columns:1fr;gap:26px;padding:52px 18px 30px}
  .rubrics{padding:18px}
  .feed{padding:38px 18px 64px}
  .feature{grid-template-columns:1fr;gap:22px;margin-bottom:52px}
  .grid{grid-template-columns:1fr;gap:44px}
  .card:nth-child(even){transform:none}
  .art{padding:38px 18px 26px}
  .figfull{padding:0 18px;margin:34px auto}
  .cta{padding:52px 18px}
  .cta .in{grid-template-columns:1fr;gap:24px}
  .foot{padding:44px 18px 60px}
}
"""

BAR = """<header class="bar"><div class="in">
<a class="mark" href="/bereg/">берег</a>
<nav class="nav">
  <a href="/bereg/#turciya">Турция</a><a href="/bereg/#egipet">Египет</a><a href="/bereg/#oae">ОАЭ</a><a href="/bereg/#kak">Как выбирать</a>
  <a class="go" href="%s">Турмаркет</a>
</nav></div></header>""" % TURMARKET

CTA = """<section class="cta"><div class="in">
<div><h4>Подобрать берег под вас</h4><p>Напишите в бот: месяц, бюджет, с кем едете — вернёмся с вариантами в тот же день. Без звонков и анкет на двадцать вопросов.</p></div>
<div><a class="btn" href="%s">Написать в бот</a></div>
</div></section>""" % BOT


def esc(s):
    return html.escape(s, quote=False)


def head(title, desc, extra=""):
    return f"""<!DOCTYPE html><html lang="ru"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title><meta name="description" content="{esc(desc)}">
<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(desc)}"><meta property="og:type" content="article">
<link rel="stylesheet" href="/bereg/bereg.css">{extra}
</head><body>"""


def render_index():
    a = ARTICLES
    feat = a[0]
    cards = a[1:]
    rubs = []
    seen = set()
    for x in a:
        if x["rubric"] not in seen:
            seen.add(x["rubric"])
            rubs.append(f'<a class="chip" href="#{slugify(x["rubric"])}">{esc(x["rubric"])}</a>')
    grid = []
    for x in cards:
        grid.append(f"""<a class="card" id="{slugify(x['rubric'])}" href="/bereg/{x['slug']}/">
  <div class="ph"><img src="/bereg/assets/{x['hero']}-card.jpg" alt="{esc(x['title'])}" loading="lazy"></div>
  <div class="kick">{esc(x['rubric'])}</div>
  <h3>{esc(x['title'])}</h3>
  <p>{esc(x['lead'][:190])}</p>
  <div class="meta">{x['read']} мин чтения</div>
</a>""")
    body = f"""{BAR}
<section class="cover">
  <img src="/bereg/assets/bereg-shore.jpg" alt="Вода на песке">
  <div class="shade"></div>
  <div class="issue">№1 · ноябрь 2026</div>
  <div class="txt">
    <div class="kicker">журнал · travelhub63 · самара</div>
    <h1 class="disp">берег</h1>
    <p class="sub">О море без рекламных обещаний: когда ехать, как выбрать отель и что важно проверить до оплаты.</p>
  </div>
</section>
<section class="intro">
  <p class="lede">Отдых ломается не на цене, а на деталях: глубина у берега, ветер после обеда, ремонт в соседнем корпусе.</p>
  <p class="side">Мы — турагентство <b>TravelHub63</b>. Каждый отель в подборке проверяем сами: вход в воду, тень на пляже, что вокруг. Здесь пишем то, что обычно остаётся за кадром рекламных фотографий.</p>
</section>
<nav class="rubrics">{''.join(rubs)}</nav>
<section class="feed">
  <a class="feature" href="/bereg/{feat['slug']}/">
    <div class="ph"><img src="/bereg/assets/{feat['hero']}.jpg" alt="{esc(feat['title'])}"></div>
    <div>
      <div class="kick">{esc(feat['rubric'])}</div>
      <h2>{esc(feat['title'])}</h2>
      <p>{esc(feat['lead'])}</p>
      <div class="meta" style="margin-top:16px">{feat['read']} мин чтения · {esc(feat['date'])}</div>
    </div>
  </a>
  <div class="grid">{''.join(grid)}</div>
</section>
{CTA}
<footer class="foot"><div class="in">
  <div class="big disp">берег</div>
  <div class="links"><a href="{TURMARKET}">Турмаркет</a><a href="{BOT}">Бот</a><a href="/bereg/">Все статьи</a></div>
</div></footer>
</body></html>"""
    return head("Берег — журнал TravelHub63", "Журнал о море, отелях и берегах: когда ехать, как выбирать, что проверить до оплаты.") + body


def render_article(x):
    blocks = []
    first_para = True
    for b in x["blocks"]:
        t, v = b["t"], b["v"]
        if t == "p":
            cls = ' class="first"' if first_para else ""
            blocks.append(f"<p{cls}>{esc(v)}</p>")
            first_para = False
        elif t == "h2":
            blocks.append(f"<h2>{esc(v)}</h2>")
        elif t == "quote":
            blocks.append(f"<blockquote>{esc(v)}</blockquote>")
        elif t == "list":
            items = "".join(f"<li>{esc(i)}</li>" for i in v)
            blocks.append(f"<ul>{items}</ul>")
    rel = [y for y in ARTICLES if y["slug"] != x["slug"]][:2]
    more = "".join(f"""<a class="card" href="/bereg/{y['slug']}/"><div class="ph"><img src="/bereg/assets/{y['hero']}-card.jpg" alt="{esc(y['title'])}" loading="lazy"></div><div class="kick">{esc(y['rubric'])}</div><h3>{esc(y['title'])}</h3></a>""" for y in rel)
    body = f"""{BAR}
<div class="ahero"><img src="/bereg/assets/{x['hero']}.jpg" alt="{esc(x['title'])}"><div class="shade"></div></div>
<article class="art">
  <div class="kickline"><span class="kick">{esc(x['rubric'])}</span><span class="meta">{esc(x['date'])} · {x['read']} мин</span></div>
  <h1>{esc(x['title'])}</h1>
  <p class="lead">{esc(x['lead'])}</p>
  <div class="rule"></div>
  {''.join(blocks)}
  <p style="margin-top:38px;padding-top:18px;border-top:1px solid var(--line);font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;font-size:12.5px;line-height:1.7;color:#85949b">Температуры, сезоны и расписания — средние многолетние данные. По вашим датам мы каждый раз сверяем их заново: море и рейсы меняются.</p>
</article>
{CTA}
<section class="feed" style="padding-top:10px"><div class="grid" style="padding-top:20px">{more}</div></section>
<footer class="foot"><div class="in">
  <div class="big disp">берег</div>
  <div class="links"><a href="/bereg/">Ещё статьи</a><a href="{TURMARKET}">Турмаркет</a><a href="{BOT}">Бот</a></div>
</div></footer>
</body></html>"""
    return head(f"{x['title']} — Берег", x["lead"][:180]) + body


def slugify(s):
    m = {"Турция": "turciya", "Египет": "egipet", "ОАЭ": "oae", "Как выбирать": "kak", "Логистика": "logistika", "С детьми": "deti"}
    return m.get(s, "more")


def main():
    os.makedirs(ROOT, exist_ok=True)
    with open(os.path.join(ROOT, "bereg.css"), "w") as f:
        f.write(CSS)
    with open(os.path.join(ROOT, "index.html"), "w") as f:
        f.write(render_index())
    for x in ARTICLES:
        d = os.path.join(ROOT, x["slug"])
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w") as f:
            f.write(render_article(x))
    # ТЗ и планы — не в веб-корне
    docs = os.path.join(os.path.dirname(ROOT), "..", "docs", "bereg")
    os.makedirs(docs, exist_ok=True)
    for f in ("KIMI_BRIEF_BEREG.md", "SEO_PLAN_BEREG.md", "bereg-seo.html", "bereg-vizual.html"):
        p = os.path.join(ROOT, f)
        if os.path.exists(p):
            shutil.move(p, os.path.join(docs, f))
    print("собрано:", 1 + len(ARTICLES), "страниц; статей:", len(ARTICLES))


if __name__ == "__main__":
    main()
