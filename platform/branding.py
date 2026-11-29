#!/usr/bin/env python3
"""Бренд-тема для карточки отеля: одна рыба — любой лейбл.

Берёт готовый HTML карточки (эталон — /otel/amwaj-v3/) и подменяет
только оформление: цвета, логотип, контакты, мессенджеры, метку печати.
Разметка и данные отеля не меняются, поэтому любая правка вёрстки
делается один раз и работает у всех брендов.

    python3 platform/branding.py --in outbox/site/amwaj-v3 --out outbox/site/amwaj-funsun --brand funsun
    python3 platform/branding.py --list
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BRANDS = ROOT / "brands.json"


def load() -> dict:
    return {k: v for k, v in json.loads(BRANDS.read_text(encoding="utf-8")).items()
            if not k.startswith("_")}


def root_css(c: dict) -> str:
    return ":root{" + ";".join(f"--{k}:{v}" for k, v in c.items()) + "}"


def apply(html: str, brand: dict) -> str:
    # 1. палитра
    html = re.sub(r":root\{[^}]*\}", root_css(brand["colors"]), html, count=1)

    # 2. логотип в шапке (текстовый лейбл)
    old_title = brand.get("_old_title")
    if old_title:
        html = html.replace(old_title, brand["title"])

    # 3. контакты: телефон и почта
    if brand.get("phone"):
        html = re.sub(r'tel:\+[\d\-() ]+', "tel:" + re.sub(r"[^\d+]", "", brand["phone"]), html)
        html = re.sub(r">\+7[\d ()-]{10,}<", ">" + brand["phone"] + "<", html)
    if brand.get("email"):
        html = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", brand["email"], html) if brand.get("_replace_email", True) else html

    # 4. ссылка на бота
    tg = (brand.get("messengers") or {}).get("telegram")
    if tg:
        html = re.sub(r"https://t\.me/[\w_]+", tg, html)

    # 5. метка печати и её цвет
    label = brand.get("stamp_label")
    if label:
        html = html.replace("ПРОВЕРЕНО ЛИЧНО", label)
    if brand.get("accent_dark"):
        html = html.replace("#c0392b", brand["accent_dark"])

    # 6. печать и подпись комментария: на операторских лейблах нашу инспекцию не приписываем
    if brand.get("stamp_show") is False:
        html = re.sub(r'<svg class="stamp[^"]*".*?</svg>', "", html, flags=re.S)
        html = re.sub(r'<div class="inspect">.*?</div>', "", html, flags=re.S)
        html = re.sub(r'Проверено лично · ноябрь 2026', "", html)
    if brand.get("comment_label"):
        html = re.sub(r'Комментарий менеджера [^<·]+', brand["comment_label"], html)

    # 7. строка отмены (у операторских лейблов может не быть)
    if brand.get("cancel") == "":
        html = re.sub(r'<div class="cancel">.*?</div>', "", html, flags=re.S)

    return html


def build(src: Path, out: Path, key: str, brands: dict) -> Path:
    brand = dict(brands[key])
    html_path = src / "index.html"
    html = html_path.read_text(encoding="utf-8", errors="ignore")
    # откуда взялось название бренда в шапке — определяем по первому бренду в списке
    first = brands[next(iter(brands))]
    brand["_old_title"] = first["title"]
    brand["_replace_email"] = bool(brand.get("email"))
    new = apply(html, brand)
    out.mkdir(parents=True, exist_ok=True)
    for p in src.iterdir():
        if p.name == "index.html":
            continue
        dst = out / p.name
        if p.is_dir():
            if not dst.exists():
                shutil.copytree(p, dst)
        else:
            shutil.copy2(p, dst)
    (out / "index.html").write_text(new, encoding="utf-8")
    return out / "index.html"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src")
    ap.add_argument("--out", dest="out")
    ap.add_argument("--brand")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    brands = load()
    if a.list:
        for k, v in brands.items():
            print(f"{k}\t{v['title']}\t{v.get('colors_source','')}")
        return
    p = build(Path(a.src), Path(a.out), a.brand, brands)
    print(f"ok {p} ({p.stat().st_size} байт)")


if __name__ == "__main__":
    main()
