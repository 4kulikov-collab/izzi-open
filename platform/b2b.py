#!/usr/bin/env python3
"""Правда-матка под паролем (решение владельца 24.11.2026).

Что это: внутренняя страница отеля для менеджеров — то, что туристу не показываем
(«что ещё стоит знать до брони», кому не продавать, разбор по номерам).
Такие страницы лежат ВНЕ корня сайта (`/srv/izzitravel/_b2b/<slug>.html`) и отдаются
только по ключу доступа — тому же, что у кабинета подборок.

Почему так: прямой адрес `/otel/amwaj/manager.html` ничего не проверял — кто узнал
ссылку, тот и читал. Правило: текст для менеджеров открывается человеку, а не ссылке.

Маршруты:
  GET  /b2b/            — список доступных страниц (для вошедших)
  GET  /b2b/<slug>      — страница отеля; без ключа — форма входа
  POST /b2b/login       — вход по ключу, cookie на 30 дней
  GET  /b2b/logout      — выход
"""
import html
import os
import pathlib
import re

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

import keys

ROUTER = APIRouter()
B2B_DIR = pathlib.Path(os.environ.get("B2B_DIR", "/srv/izzi-private/b2b"))
# Фрагменты правды-матки: вставляются внутрь ПУБЛИЧНОЙ карточки отеля,
# но только после проверки ключа. В статике сайта их текста нет.
TRUTH_DIR = pathlib.Path(os.environ.get("TRUTH_DIR", "/srv/izzi-private/b2b/truth"))
COOKIE = "tb_cab"

CSS = (
    "body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:#f6f4ef;"
    "display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0}"
    ".b{background:#fff;padding:32px 28px;border-radius:14px;box-shadow:0 10px 30px rgba(13,70,83,.12);max-width:380px}"
    "h1{color:#0d4653;font-size:20px;margin:0 0 14px}input{width:100%;box-sizing:border-box;padding:11px 13px;"
    "border:1px solid #d8d2c6;border-radius:9px;font-size:15px}"
    "button{margin-top:12px;width:100%;padding:12px;border:0;border-radius:9px;background:#0d4653;color:#fff;"
    "font-size:15px;cursor:pointer}p{color:#8d8577;font-size:13px;margin:12px 0 0}"
    "a{color:#0d4653}"
)


def _login(hint="", status=200, next_url=""):
    body = (
        '<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex,nofollow">'
        '<title>Правда-матка · вход</title>'
        f'<style>{CSS}</style>'
        f'<form class="b" method="post" action="/b2b/login"><h1>Правда-матка</h1>'
        f'<input type="hidden" name="next" value="{html.escape(next_url)}">'
        f'<input name="key" placeholder="ключ доступа" autofocus>'
        f'<button>Войти</button><p>{html.escape(hint or "Страница для сотрудников. Ключ выдаёт IzzI.")}</p></form>'
    )
    return HTMLResponse(body, status_code=status)


def _person(request: Request):
    """Кто пришёл: имя из ключа или None."""
    token = (request.cookies.get(COOKIE) or "").strip()
    info = keys.check(token)
    return (info.get("person"), token) if info.get("ok") else (None, "")


def _bar(person: str) -> str:
    """Полоса сверху: видно, что это внутренний документ и кто вошёл."""
    css = (
        "<style>.b2bbar{position:sticky;top:0;z-index:99;display:flex;gap:10px;align-items:center;"
        "justify-content:space-between;padding:8px 14px;background:#0d4653;color:#fff;"
        "font:13px/1.3 -apple-system,Segoe UI,Roboto,sans-serif}"
        ".b2bbar b{font-weight:700}.b2bbar a{color:#cfe6e9;text-decoration:none}</style>"
    )
    return (css + '<div class="b2bbar"><span>Правда-матка · для сотрудников · <b>'
            + html.escape(person) + '</b></span><a href="/b2b/">все отели</a>'
            ' · <a href="/b2b/logout">выйти</a></div>')


@ROUTER.get("/b2b/", response_class=HTMLResponse)
def b2b_index(request: Request):
    person, _ = _person(request)
    if not person:
        return _login(next_url="/b2b/")
    items = sorted(p.stem for p in B2B_DIR.glob("*.html")) if B2B_DIR.is_dir() else []
    rows = "".join(f'<li><a href="/b2b/{html.escape(s)}">{html.escape(s)}</a></li>' for s in items)
    return HTMLResponse(
        '<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex,nofollow">'
        f'<title>Правда-матка</title><style>{CSS}body{{display:block;padding:28px}}'
        'ul{line-height:1.9;font-size:16px}</style>'
        + _bar(person) + f'<h1>Правда-матка: {len(items)} страниц</h1><ul>{rows}</ul>')


@ROUTER.get("/b2b/login", response_class=HTMLResponse)
def b2b_login_form(next: str = ""):
    """Форма входа по прямой ссылке (из карточки отеля)."""
    return _login(next_url=next)


@ROUTER.post("/b2b/login")
def b2b_login(key: str = Form(""), next: str = Form("")):
    info = keys.check((key or "").strip())
    if not info.get("ok"):
        return _login("Ключ не подошёл или отозван.", status=401, next_url=next)
    target = next if re.match(r"^/(b2b/[A-Za-z0-9_-]*|otel/[A-Za-z0-9_-]+/?)$", next or "") else "/b2b/"
    resp = RedirectResponse(target, status_code=303)
    resp.set_cookie(COOKIE, key.strip(), max_age=30 * 24 * 3600, httponly=True,
                    samesite="lax", secure=True, path="/")
    return resp


@ROUTER.get("/b2b/logout")
def b2b_logout():
    resp = RedirectResponse("/b2b/", status_code=303)
    resp.delete_cookie(COOKIE, path="/")
    return resp


@ROUTER.get("/b2b/truth/{slug}")
def b2b_truth(slug: str, request: Request):
    """Фрагмент правды-матки для вставки в публичную карточку отеля.

    Без ключа — 401 и ни строчки текста. Текст живёт только здесь,
    в статике сайта его нет вообще.
    """
    no_store = {"Cache-Control": "no-store, max-age=0", "X-Robots-Tag": "noindex"}
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", slug or ""):
        return JSONResponse({"ok": False, "error": "bad_slug"}, status_code=400, headers=no_store)
    person, _ = _person(request)
    if not person:
        return JSONResponse({"ok": False, "error": "auth"}, status_code=401, headers=no_store)
    path = TRUTH_DIR / f"{slug}.html"
    if not path.is_file():
        return JSONResponse({"ok": False, "error": "no_truth"}, status_code=404, headers=no_store)
    return JSONResponse(
        {"ok": True, "person": person, "html": path.read_text(encoding="utf-8", errors="replace")},
        headers=no_store,
    )


@ROUTER.get("/b2b/{slug}", response_class=HTMLResponse)
def b2b_page(slug: str, request: Request):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", slug or ""):
        return _login("Нет такой страницы.")
    person, _ = _person(request)
    path = B2B_DIR / f"{slug}.html"
    if not person:
        return _login(next_url=f"/b2b/{slug}")
    if not path.is_file():
        frag = TRUTH_DIR / f"{slug}.html"
        if frag.is_file():
            return HTMLResponse(
                '<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex,nofollow">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<title>Правда-матка · {html.escape(slug)}</title>'
                '<style>body{margin:0;padding:18px;background:#f3eee3}</style>'
                + _bar(person) + '<div style="max-width:860px;margin:0 auto">'
                + frag.read_text(encoding="utf-8", errors="replace") + '</div>'
            )
        return HTMLResponse(
            '<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex,nofollow">'
            f'<style>{CSS}body{{display:block;padding:28px}}</style>' + _bar(person)
            + f'<h1>Страницы «{html.escape(slug)}» пока нет</h1>'
              '<p>Она появляется, когда отель осмотрен и карточка заполнена. '
              '<a href="/b2b/">Все отели</a></p>', status_code=404)
    text = path.read_text(encoding="utf-8", errors="replace")
    head = '<meta name="robots" content="noindex,nofollow">'
    if "<head>" in text:
        text = text.replace("<head>", "<head>" + head, 1)
    bar = _bar(person)
    text = text.replace("</body>", bar + "</body>", 1) if "</body>" in text else bar + text
    return HTMLResponse(text)
