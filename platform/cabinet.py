"""Личный кабинет подборок: кто, когда и по кому собирал, плюс архив.

Зачем: подборка уходит туристу ссылкой и живёт сама, а менеджеру нужен журнал — открыть
через неделю и понять, что там лежит, для кого и почём. Страница закрыта ключом доступа
(тем же, что выдаётся расширению): без живого ключа не показываем ничего.

Вход: `/cabinet` и ключ в поле, либо `/cabinet?key=<ключ>`. Фильтры: поиск по клиенту и телефону, автор, активные/архив.
"""
import html
import datetime as dt

import podbory


def _money(v):
    try:
        return f"{int(v):,}".replace(",", " ") + " ₽"
    except Exception:
        return "—"


def _phone(p):
    if not p:
        return "—"
    return f'<a href="tel:{html.escape(p)}">{html.escape(p)}</a>'


def _fmt_date(s):
    try:
        d = dt.datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
        return d.strftime("%d.%m.%Y %H:%M")
    except Exception:
        return s or ""


STYLE = """
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;background:#f6f7f8;color:#16202a}
.wrap{max-width:1040px;margin:0 auto;padding:26px 16px 60px}
h1{font-family:'Cormorant Garamond',Georgia,serif;font-weight:600;font-size:30px;color:#0d4653}
.sub{color:#6b7c8c;font-size:13px;margin-top:4px}
.bar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:18px 0 14px}
.bar a,.bar span.tab{padding:8px 14px;border-radius:999px;background:#fff;border:1px solid #e2e8ee;
  color:#2b3d4f;font-size:13px;text-decoration:none}
.bar a.on{background:#0d4653;color:#fff;border-color:#0d4653}
form{display:flex;gap:8px;margin-left:auto}
input[type=search]{padding:8px 12px;border:1px solid #d7e0e8;border-radius:999px;font-size:13px;min-width:220px}
button{padding:8px 14px;border-radius:999px;border:0;background:#0d4653;color:#fff;font-size:13px;cursor:pointer}
.card{background:#fff;border:1px solid #e6eaef;border-radius:16px;padding:14px 16px;margin-bottom:10px;
  display:grid;grid-template-columns:1fr auto;gap:12px;align-items:center}
.who{font-size:15px;font-weight:700}
.who small{font-weight:500;color:#6b7c8c;font-size:12.5px;display:block;margin-top:2px}
.meta{color:#6b7c8c;font-size:12.5px;margin-top:6px;line-height:1.5}
.meta b{color:#16202a;font-weight:600}
.right{text-align:right;white-space:nowrap}
.sum{font-size:15px;font-weight:700;color:#0f8a5f}
.act{display:inline-block;margin-top:8px;font-size:12.5px;color:#c2410c;text-decoration:none;font-weight:700}
.act.mut{color:#8593a1;font-weight:500}
.empty{background:#fff;border:1px dashed #d7e0e8;border-radius:16px;padding:26px;text-align:center;color:#8593a1}
.note{margin-top:22px;color:#8593a1;font-size:12px}
@media(max-width:640px){.card{grid-template-columns:1fr}.right{text-align:left}}
"""


def page(key, q="", author="", archived=0, limit=300):
    rows = podbory.listing(author=author or None, q=q or None, archived=archived, limit=limit)
    authors = podbory.authors()
    base = f"/cabinet?key={html.escape(key)}" if key else "/cabinet"
    tabs = []
    for flag, label in ((0, "Активные"), (1, "Архив")):
        cls = " class=\"on\"" if int(archived) == flag else ""
        href = f"{base}&archived={flag}" + (f"&author={html.escape(author)}" if author else "") + \
               (f"&q={html.escape(q)}" if q else "")
        tabs.append(f'<a{cls} href="{href}">{label} ({len(podbory.listing(archived=flag, limit=9999))})</a>')
    author_chips = [f'<a class="{"on" if not author else ""}" href="{base}&archived={archived}">Все</a>']
    for a in authors:
        on = " class=\"on\"" if author and a["author"].lower() == author.lower() else ""
        author_chips.append(
            f'<a{on} href="{base}&archived={archived}&author={html.escape(a["author"])}">'
            f'{html.escape(a["author"])} ({a["n"]})</a>')
    cards = []
    for r in rows:
        who = html.escape(r.get("client_name") or "Без имени клиента")
        phone = _phone(r.get("client_phone"))
        title = html.escape(r.get("title") or "Подборка отелей")
        to_arch = 0 if r.get("archived") else 1
        arch_label = "Вернуть из архива" if r.get("archived") else "В архив"
        cards.append(
            '<div class="card">'
            f'<div><div class="who">{who} · {phone}</div>'
            f'<div class="meta">{title}<br>'
            f'<b>{html.escape(r.get("author") or "автор неизвестен")}</b> · '
            f'{html.escape(_fmt_date(r.get("created_at")))} · '
            f'<b>{r.get("hotels_count")}</b> отелей · наценка {r.get("markup")}%</div></div>'
            '<div class="right">'
            f'<div class="sum" title="итого для клиента, с наценкой">{_money(r.get("total_price"))}</div>'
            f'<a class="act" href="/p/{html.escape(r["pid"])}" target="_blank" rel="noopener">Открыть подборку</a><br>'
            f'<a class="act mut" href="{base}&archive={html.escape(r["pid"])}&to={to_arch}">{arch_label}</a>'
            '</div></div>')
    body = "".join(cards) or '<div class="empty">Пока пусто: подборок здесь нет.</div>'
    q_html = html.escape(q or "")
    return (
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Кабинет подборок — IzzI</title>'
        '<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@600&display=swap" rel="stylesheet">'
        f'<style>{STYLE}</style></head><body><div class="wrap">'
        '<h1>Кабинет подборок</h1>'
        '<div class="sub">Кто, когда и по какому клиенту собирал подборку. Архив хранит всё, что сняли с глаз.</div>'
        f'<div class="bar">{"".join(tabs)}<form method="get" action="/cabinet">'
        f'<input type="hidden" name="key" value="{html.escape(key)}">'
        f'<input type="hidden" name="archived" value="{int(archived)}">'
        f'<input type="search" name="q" value="{q_html}" placeholder="Клиент или телефон">'
        '<button>Найти</button></form></div>'
        f'<div class="bar">{"".join(author_chips)}</div>'
        f'{body}'
        '<div class="note">Вход по ключу запоминается в этом браузере на 30 дней · '
        '<a href="/cabinet/logout">выйти</a></div>'
        '</div></body></html>'
    )
