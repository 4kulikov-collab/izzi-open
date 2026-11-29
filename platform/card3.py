"""Карточка отеля в принятом эталонном виде (владелец 23.11.2026).

Эталон — свёрстанный обзор отеля (outbox/egypt-cards-owner.pdf): фото сверху,
название, строка «страна · регион · осмотр дата · статус», КОРОТКО ОБ ОТЕЛЕ,
КОМУ ПОДХОДИТ, зелёная плашка СИЛЬНЫЕ СТОРОНЫ и красная ПОДВОДНЫЕ КАМНИ,
жёлтая плашка ЭКСПЕРТНО ОТ МЕНЕДЖЕРА, подпись «Обзор: <менеджер> · офис TravelHub63».

Правка 23.11.2026 (владелец: «слишком крупные блоки, цена должна быть видна без скрола»):
фото — невысокая карусель во всю ширину, цена с кнопкой — сразу под ней поверх фото,
характеристики — узкие плитки, дальше текст мельче и плотнее.

Фото — только с осмотра менеджера (knowledge/famtrip/**/<slug>/media), не сток оператора.
Данные — из card.md той же папки.
"""
import difflib
import glob
import html
import json
import os
import re
import sqlite3
import sys

from PIL import Image as PILImage

BASE = "/opt/hermes-izzi"
FT = os.path.join(BASE, "knowledge/famtrip")
STATIC_FT = os.path.join(BASE, "platform/static/famtrip")
DB = os.path.join(BASE, "platform/platform.db")

sys.path.insert(0, os.path.join(BASE, "ops"))
try:  # переиспользуем разбор карточек, чтобы веб и PDF читали одинаково
    from hotels_pdf import parse_card
except Exception:  # pragma: no cover
    parse_card = None

STATUS = {"proposed": "черновик", "approved": "принят", "rejected": "отклонён"}
MEAL = {"AI": "Всё включено", "AL": "Всё включено", "HB": "Полупансион", "BB": "Завтраки",
        "FB": "Полный пансион", "UAI": "Ультра всё включено", "RO": "Без питания"}

MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август",
          "сентябрь", "октябрь", "ноябрь", "декабрь"]
MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
              "сентября", "октября", "ноября", "декабря"]
MONTHS_PREP = ["январе", "феврале", "марте", "апреле", "мае", "июне", "июле", "августе",
               "сентябре", "октябре", "ноябре", "декабре"]

# что на сайте не показываем: оценки и жалобы — их место в разговоре с менеджером
NEG = ("нет ", "нет,", "отсутств", "шумно", "ветрено", "ветер ", "сильный ветер", "платн",
       "дорого", "уставш", "слаб", "плохо", "грязн", "минус", "недостат", "проблем",
       "старый", "совков", "очеред", "разочаров", "не советую", "не понрав", "из 10", "из 5",
       "простой отель", "требует ремонта")


def month_year(date_str: str, gen: bool = False) -> str:
    """20.11.2026 или 2026-11-20 → «ноябрь 2026» (gen=True: «в ноябре 2026»)."""
    m = re.match(r"(\d{2})\.(\d{2})\.(\d{4})", date_str or "")
    year, mon = (m.group(3), int(m.group(2))) if m else (None, None)
    if not m:
        m = re.match(r"(\d{4})-(\d{2})", date_str or "")
        if m:
            year, mon = m.group(1), int(m.group(2))
    if not year or not mon or not 1 <= mon <= 12:
        return ""
    return f"{'в ' if gen else ''}{MONTHS_PREP[mon - 1] if gen else MONTHS[mon - 1]} {year}"


def is_neg(t: str) -> bool:
    low = " " + (t or "").lower()
    return any(w in low for w in NEG)


def make_review(sec: dict, stars: str, who: str) -> tuple:
    """Разбор после осмотра: честно и по делу, без оценок и жалоб.

    Если менеджер написал раздел «Разбор для сайта» — берём его как есть.
    Иначе собираем: вердикт из комментария инспектора (до слова «минусы») + плюсы.
    """
    hand = [x for x in sec.get("Разбор для сайта", []) if x.strip()]
    if hand:
        body = " ".join(re.sub(r"\*\*", "", x).strip() for x in hand)
        return re.sub(r"\s+", " ", body).strip(), True
    # сырые заметки с осмотра на сайт не выкладываем: только текст, написанный для сайта
    return "", False

    verdict = ""
    for raw in sec.get("Комментарий инспектора", []) + sec.get("Выжимка", []):
        t = re.sub(r"\*\*", "", raw)
        t = re.sub(r"^Записал:.*?\.\s*", "", t)
        t = re.sub(r"\s+", " ", t).strip()
        if len(t) < 40:
            continue
        t = re.split(r"[;,]?\s*(?:минусы|из минусов|недостатки|подводные камни)\s*[—:–-]", t,
                     maxsplit=1, flags=re.I)[0]
        t = t.strip(" .;—-")
        if len(t) > 30 and not is_neg(t):
            verdict = t
            break

    raw_good = (sec.get("Плюсы", []) + sec.get("Территория и пляж", [])
                + sec.get("Питание", []) + sec.get("Анимация и дети", []))
    if not [x for x in raw_good if len(x) > 22]:
        # авто-карточки: нормальных разделов нет, есть дословные заметки менеджера
        raw_good = raw_good + sec.get("Дословно от менеджера", [])
    junk = ("добавлено фото", "разметку собирает", "автопополнение", "_")
    good = [short(x, 120) for x in raw_good
            if len(x) > 12 and not is_neg(x) and not any(j in x.lower() for j in junk)]
    seen, uniq = set(), []
    for g in good:
        key = g[:22].lower()
        if key not in seen:
            seen.add(key)
            uniq.append(g)
    low_verdict = verdict.lower()
    uniq = [x for x in uniq if x[:22].lower() not in low_verdict]
    clause = ", ".join(x[0].lower() + x[1:] for x in uniq[:4])
    parts = []
    if verdict:
        parts.append(verdict.rstrip(".") + ".")
    if clause:
        parts.append(("В отеле " if not verdict else "Ещё ") + clause + ".")
    return re.sub(r"\s+", " ", " ".join(parts)).strip(), False


_INDEX = None


# ── данные ────────────────────────────────────────────────────────────────────
def card_index():
    """Все карточки осмотров: ключ — hotel_slug из frontmatter (или имя папки)."""
    global _INDEX
    if _INDEX is None:
        _INDEX = {}
        for path in glob.glob(os.path.join(FT, "**", "card.md"), recursive=True):
            folder = os.path.basename(os.path.dirname(path))
            entry = {"path": path, "media": os.path.join(os.path.dirname(path), "media")}
            _INDEX[folder] = entry
            try:
                head = open(path, encoding="utf-8").read(1200)
                m = re.search(r"^hotel_slug:\s*(\S+)", head, re.M)
                if m:
                    _INDEX[m.group(1).strip()] = entry
            except OSError:
                pass
    return _INDEX


def is_verified(entry):
    """Метку «осмотрен» ставим только там, где есть дата осмотра и живой инспектор."""
    if not entry:
        return False
    try:
        head = open(entry["path"], encoding="utf-8").read(2000)
    except OSError:
        return False
    m = re.search(r"^inspected_at:\s*(.+)$", head, re.M)
    when = (m.group(1) if m else "").lower()
    if not re.match(r"\s*(\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2})", when):
        return False
    if "уточняется" in when or "со слов" in when:
        return False
    m = re.search(r"^inspector:\s*(.+)$", head, re.M)
    who = (m.group(1) if m else "").lower()
    return bool(who) and "переписк" not in who


def find_card(slug: str):
    """Карточка по слагу отеля в базе. Только явная привязка: без догадок."""
    idx = card_index()
    if slug in idx:
        return idx[slug]
    base = re.sub(r"-\d+$", "", slug)
    return idx.get(base)


def hotel(slug: str):
    con = sqlite3.connect(DB, timeout=20)
    con.row_factory = sqlite3.Row
    try:
        row = con.execute("SELECT * FROM hotels WHERE slug=?", (slug,)).fetchone()
        if not row:
            return None, None
        offer = con.execute(
            "SELECT price, date_from, nights, operator, meal, seen_at FROM offers "
            "WHERE hotel_id=? AND currency='RUB' ORDER BY price ASC LIMIT 1", (row["id"],)).fetchone()
        return row, offer
    finally:
        con.close()


def media_files(entry: dict, limit: int = 16):
    """Фото осмотра: сначала с осмысленными именами, потом остальные."""
    if not entry:
        return []
    files = [f for f in glob.glob(os.path.join(entry["media"], "*.jpg"))
             if "thumb" not in os.path.basename(f).lower()]
    named = sorted(f for f in files if not re.match(r"^foto-\d+\.jpg$", os.path.basename(f)))
    plain = sorted(files)
    out, seen = [], set()
    for f in named + plain:
        if f not in seen:
            seen.add(f)
            out.append(f)
        if len(out) >= limit:
            break
    return out


def publish_photos(folder: str, files: list) -> list:
    """Копия фото для сайта: 1600 px по длинной стороне, q82. Возвращает имена для /static."""
    dst_dir = os.path.join(STATIC_FT, folder)
    os.makedirs(dst_dir, exist_ok=True)
    names = []
    for src in files:
        name = os.path.basename(src)
        dst = os.path.join(dst_dir, name)
        if not os.path.exists(dst):
            try:
                im = PILImage.open(src).convert("RGB")
                im.thumbnail((1600, 1600), PILImage.LANCZOS)
                im.save(dst, "JPEG", quality=82, optimize=True)
            except Exception:
                continue
        names.append(name)
    return names


def short(text: str, limit: int = 130) -> str:
    t = re.sub(r"\*\*", "", text or "").strip()
    t = re.sub(r"^[•°\-\s]+", "", t)
    if len(t) <= limit:
        return t.rstrip(" .;,")
    cut = t[:limit]
    dot = cut.rfind(". ")
    if dot > 60:
        return cut[:dot + 1]
    return cut.rsplit(" ", 1)[0].rstrip(" ,;") + "…"


def pick_expert(items):
    for raw in items:
        t = re.sub(r"\*\*", "", raw).strip()
        t = re.sub(r"^[А-ЯЁ][а-яё]+,\s*[0-9.]+\s*:\s*", "", t)
        if len(t) < 12:
            continue
        if t.lower().startswith(("сводка", "загрузка на дату", "контингент")):
            continue
        low = t.lower()
        if "пока пусто" in low or "не получен" in low:
            continue
        q = re.findall(r"«([^»]{10,220})»", t)
        return q[0] if q else t
    return ""


def build(slug: str):
    row, offer = hotel(slug)
    if row is None:
        return None
    entry = find_card(slug)
    folder = os.path.basename(os.path.dirname(entry["path"])) if entry else ""
    fm, sec = ({}, {})
    if entry and parse_card:
        fm, sec = parse_card(entry["path"])
    elif entry:
        fm, sec = {"hotel": row["name"]}, {}

    name = fm.get("hotel") or row["name"]
    country = fm.get("country") or row["country"] or ""
    region = fm.get("region") or row["region"] or ""
    inspected = (fm.get("inspected_at") or "").split("(")[0].strip()
    status = STATUS.get(fm.get("status", ""), fm.get("status", ""))
    seen_month = month_year(inspected)
    meta = " · ".join(x for x in (country, region, f"осмотр: {seen_month.lower()}" if seen_month else "") if x)
    seen_gen = month_year(inspected, gen=True)

    facts = []
    for key in ("Территория и пляж", "Номера", "Питание", "Анимация и дети"):
        for x in sec.get(key, [])[:2]:
            phrase = short(x)
            if len(phrase) > 8:
                facts.append(phrase)
    fit = [short(x, 140) for x in sec.get("Для кого подходит / не подходит", [])[:3]]
    # публично — только «кому подходит»: «не подходит / не для» с сайта убираем (владелец 23.11.2026)
    fit = [x for x in fit if not re.match(r"^\s*(не\s+подход|не\s+для|не\s+рекоменд|не\s+стоит)", x, re.I)]
    pros = [short(x, 110) for x in sec.get("Плюсы", [])[:4]]
    cons = [short(x, 110) for x in sec.get("Минусы и подводные камни", [])[:3]]
    # не повторяем в «Коротко» то, что уже сказано в «Подводных камнях»
    facts = [f for f in facts if not is_neg(f)]
    cons_keys = [c[:28].lower() for c in cons]
    facts = [f for f in facts if not any(f[:28].lower() in k or k in f[:28].lower() for k in cons_keys)]
    if not facts:  # нет карточки осмотра — берём описание из базы, но без выдумок
        desc = re.sub(r"<[^>]+>", " ", row["description"] or "")
        for part in re.split(r"(?<=[.!?])\s+", desc):
            part = part.strip()
            if len(part) > 40:
                facts.append(short(part, 150))
            if len(facts) >= 4:
                break

    expert_items = [x for x in sec.get("Экспертно от менеджера", []) if x.strip()]
    picked = [x for x in expert_items
              if re.sub(r"\*\*|:", "", x).strip().lower().startswith(("вердикт", "чем цеплять"))]
    expert_lines = picked or expert_items[:2]
    expert_quote = pick_expert(sec.get("Комментарий инспектора", []))
    who = (fm.get("inspector") or "").split("(")[0].strip()

    stars = str(row["stars"] or "").rstrip("*")
    verified = is_verified(entry)
    review, review_hand = make_review(sec, stars, who) if verified else ("", False)

    photos = publish_photos(folder or slug, media_files(entry, 16))
    # фото Слетата (1000×740) идут первыми: фото с осмотра телефонные, они в конце
    sl = []
    try:
        keys = row.keys()
    except AttributeError:
        keys = row
    if "sletat_photos" in keys:
        try:
            sl = [u for u in json.loads(row["sletat_photos"] or "[]") if str(u).startswith("http")]
        except Exception:
            sl = []
    photos = (sl[:12] + photos)[:14]
    return {
        "review": review, "review_hand": review_hand, "seen_month": seen_month, "seen_gen": seen_gen,
        "verified": verified,
        "row": dict(row), "offer": dict(offer) if offer else None,
        "name": name, "meta": meta, "facts": facts, "fit": fit,
        "pros": pros, "cons": cons, "expert_lines": expert_lines,
        "expert_quote": expert_quote, "who": who, "photos": photos, "folder": folder,
        "has_card": bool(entry),
    }


# ── вёрстка ───────────────────────────────────────────────────────────────────
CSS = """
*{box-sizing:border-box}
body{margin:0;background:#fff;color:#16202a;
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
  -webkit-font-smoothing:antialiased}
.wrap{max-width:1000px;margin:0 auto;padding:14px 20px 54px}
a{color:#0d4653}
.hero{position:relative;height:320px;border-radius:8px;overflow:hidden;background:#0d4653}
.hero .sl{position:absolute;inset:0;opacity:0;transition:opacity .3s}
.hero .sl.on{opacity:1}
.hero img{display:block;width:100%;height:100%;object-fit:cover;cursor:zoom-in}
.hero .grad{position:absolute;inset:0;pointer-events:none;
  background:linear-gradient(to top,rgba(8,14,18,.85),rgba(8,14,18,.18) 52%,rgba(8,14,18,0))}
.hero .cap{position:absolute;left:18px;right:18px;bottom:34px;color:#fff}
.chips{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px}
.chip{background:rgba(255,255,255,.18);border:1px solid rgba(255,255,255,.28);border-radius:999px;
  padding:2px 9px;font-size:11.5px;line-height:1.6;backdrop-filter:blur(3px)}
.chip.star{background:#ffc43d;border-color:#ffc43d;color:#3a2a00;font-weight:700}
.chip.seen{background:#0f8a5f;border-color:#0f8a5f;color:#fff;font-weight:600}
.seenline{display:inline-block;background:#0f8a5f;color:#fff;font-size:12px;font-weight:600;padding:5px 11px;border-radius:999px;margin:12px 0 0}
.review{background:#FFF3E0;border:1px solid #F3C08A;border-radius:8px;padding:12px 15px 10px;margin:0 0 14px}
.review .lab{font-size:10px;letter-spacing:1.1px;text-transform:uppercase;font-weight:700;color:#b45309;
  margin-bottom:5px}
.review p{margin:0;font-size:14.5px;line-height:1.5;color:#3d2a15}
.review .who{font-size:11.5px;color:#8a5a12;margin-top:7px}
h1{font-size:27px;line-height:1.15;margin:0 0 4px;letter-spacing:-.3px}
.sub{font-size:12.5px;color:rgba(255,255,255,.88)}
.na{position:absolute;top:50%;transform:translateY(-50%);width:32px;height:32px;border:0;
  border-radius:50%;background:rgba(12,20,26,.42);color:#fff;font-size:19px;line-height:30px;
  cursor:pointer;padding:0}
.na.l{left:10px}.na.r{right:10px}
.cnt{position:absolute;right:12px;top:10px;background:rgba(12,20,26,.5);color:#fff;font-size:11px;
  border-radius:999px;padding:2px 9px}
.buy{display:flex;align-items:center;gap:16px;flex-wrap:wrap;border:1px solid #e7e0d6;background:#fff;
  border-radius:10px;padding:11px 15px;margin:-22px 10px 12px;position:relative;z-index:5;
  box-shadow:0 8px 20px rgba(13,70,83,.12)}
.sum{font-size:24px;font-weight:700;color:#0d4653;line-height:1.1}
.dsum{font-size:11.5px;color:#6b7c8c;margin-top:3px}
.qrow{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-left:auto}
.qrow input,.qrow select{border:1px solid #d8d2c7;border-radius:6px;padding:7px 10px;font-size:13px;
  background:#fff;color:#16202a}
.btn{border:0;border-radius:6px;padding:9px 15px;font-size:13.5px;font-weight:600;color:#fff;
  background:linear-gradient(90deg,#ff5a3c,#ff9f1c);cursor:pointer;white-space:nowrap}
.qres{flex-basis:100%;font-size:13px;color:#0d4653}
.qres:empty{display:none}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:1px;background:#e7e0d6;border:1px solid #e7e0d6;
  border-radius:8px;overflow:hidden;margin:0 0 14px}
.tile{background:#fff;padding:8px 12px}
.tile b{display:block;font-size:10px;letter-spacing:.7px;text-transform:uppercase;color:#8b9aa6;
  font-weight:600;margin-bottom:2px}
.tile span{font-size:15px;font-weight:600;color:#0d4653}
h2{font-size:10.5px;letter-spacing:1.2px;text-transform:uppercase;color:#16202a;margin:14px 0 6px;
  font-weight:700}
ul.dots{list-style:none;margin:0;padding:0}
ul.dots li{position:relative;padding-left:15px;margin:0 0 4px;font-size:14px;line-height:1.4}
ul.dots li:before{content:"°";position:absolute;left:0;top:-1px;font-weight:700}
.cards{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:14px 0 10px}
.cards.one{grid-template-columns:1fr;max-width:620px}
.card{border-radius:6px;padding:9px 13px 7px;font-size:13.5px;line-height:1.36}
.card .lab{font-size:10px;letter-spacing:1.1px;text-transform:uppercase;font-weight:700;margin-bottom:4px}
.card.green{background:#EAF7EF;border:1px solid #BBE5C9}
.card.green .lab{color:#1f7a4d}
.card.red{background:#FFF0EA;border:1px solid #F6C6B4}
.card.red .lab{color:#a8410f}
.card ul{margin:0;padding-left:16px}
.card li{margin:0 0 3px}
.expert{background:#FFF3E0;border:1px solid #F3C08A;border-radius:6px;padding:10px 13px 8px;margin:10px 0 8px}
.expert .lab{font-size:10px;letter-spacing:1.1px;text-transform:uppercase;font-weight:700;color:#b45309;
  margin-bottom:4px}
.expert p{margin:0 0 4px;font-size:13.5px;line-height:1.4;color:#3d2a15}
.expert .q{font-style:italic;font-size:14.5px}
.expert .who{font-size:11px;color:#8a5a12;margin-top:5px}
.sign{border-top:1px solid #DCE7F1;margin-top:10px;padding-top:7px;color:#6b7c8c;font-size:11.5px}
.gal{display:grid;grid-template-columns:repeat(6,1fr);gap:6px;margin:7px 0 0}
.gal img{display:block;width:100%;height:80px;object-fit:cover;border-radius:4px;cursor:zoom-in}
.nocard{background:#f6f4f0;border-radius:6px;padding:11px 13px;color:#6b7c8c;font-size:13px}
@media(max-width:720px){
  .wrap{padding:8px 12px 40px}
  .hero{height:225px;border-radius:0;margin:0 -12px}
  .hero .cap{left:12px;right:12px;bottom:26px}
  h1{font-size:22px}
  .sub{font-size:11.5px}
  .buy{margin:-14px 2px 10px;padding:9px 12px;gap:8px}
  .sum{font-size:21px}
  .qrow{margin-left:0;width:100%}
  .qrow input{flex:1 1 118px}
  .qrow select{flex:0 0 72px}
  .qrow .btn{flex:1 1 100%;text-align:center}
  .tiles{grid-template-columns:1fr 1fr}
  .cards{grid-template-columns:1fr;gap:10px}
  .gal{grid-template-columns:repeat(3,1fr)}
  .gal img{height:72px}
}
"""

CAROUSEL_JS = """
(function(){
 var hero=document.querySelector('.hero'); if(!hero) return;
 var sl=[].slice.call(hero.querySelectorAll('.sl')), n=sl.length, k=0,
     cnt=hero.querySelector('.cnt');
 function show(i){k=(i+n)%n; sl.forEach(function(s,j){s.classList.toggle('on',j===k);});
   if(cnt)cnt.textContent=(k+1)+' / '+n;}
 var l=hero.querySelector('.na.l'), r=hero.querySelector('.na.r');
 if(l)l.onclick=function(e){e.stopPropagation();show(k-1);};
 if(r)r.onclick=function(e){e.stopPropagation();show(k+1);};
 var x=null;
 hero.addEventListener('touchstart',function(e){x=e.touches[0].clientX;},{passive:true});
 hero.addEventListener('touchend',function(e){if(x===null)return;var d=e.changedTouches[0].clientX-x;
   x=null; if(Math.abs(d)>40)show(k+(d<0?1:-1));});
 show(0);
})();
"""

LB_JS = """
(function(){
 var box=document.createElement('div');
 box.style.cssText='position:fixed;inset:0;background:rgba(10,16,20,.94);display:none;z-index:99;';
 box.innerHTML='<div style="position:absolute;inset:24px 24px 54px;display:flex;align-items:center;justify-content:center">'
  +'<img style="max-width:100%;max-height:100%;object-fit:contain;border-radius:4px">'
  +'<div class="lbnav" style="position:absolute;left:0;top:50%;transform:translateY(-50%);width:46px;height:46px;border-radius:50%;background:rgba(255,255,255,.16);color:#fff;font-size:26px;line-height:44px;text-align:center;cursor:pointer;user-select:none">\\u2039</div>'
  +'<div class="lbnav" style="position:absolute;right:0;top:50%;transform:translateY(-50%);width:46px;height:46px;border-radius:50%;background:rgba(255,255,255,.16);color:#fff;font-size:26px;line-height:44px;text-align:center;cursor:pointer;user-select:none">\\u203a</div></div>'
  +'<div class="lbcnt" style="position:absolute;left:0;right:0;bottom:18px;text-align:center;color:#cfd8e3;font-size:13px"></div>';
 document.body.appendChild(box);
 var arr=[],i=0,img=box.querySelector('img'),cnt=box.querySelector('.lbcnt');
 function collect(){arr=[].slice.call(document.images).map(function(x){return x.dataset.full;}).filter(Boolean);}
 function show(){img.src=arr[i];cnt.textContent=(i+1)+' / '+arr.length;}
 function go(n){if(!arr.length)collect();i=(n+arr.length)%arr.length;show();}
 document.addEventListener('click',function(e){
   var t=e.target;
   if(t.tagName==='IMG'&&t.dataset.full){collect();i=Math.max(0,arr.indexOf(t.dataset.full));show();
     box.style.display='block';return;}
   if(t.classList&&t.classList.contains('lbnav')){go(i+(t.textContent.indexOf('\\u2039')>=0?-1:1));return;}
   if(t===box||t===img){box.style.display='none';}
 });
 document.addEventListener('keydown',function(e){
   if(box.style.display!=='block')return;
   if(e.key==='Escape')box.style.display='none';
   if(e.key==='ArrowLeft')go(i-1);
   if(e.key==='ArrowRight')go(i+1);
 });
 var x0=null;
 box.addEventListener('touchstart',function(e){x0=e.touches[0].clientX;});
 box.addEventListener('touchend',function(e){if(x0===null)return;var dx=e.changedTouches[0].clientX-x0;x0=null;
   if(Math.abs(dx)>40)go(i+(dx<0?1:-1));});
})();
"""


def esc(s: str) -> str:
    return html.escape(s or "", quote=True)


def page(tenant: dict, slug: str):
    d = build(slug)
    if d is None:
        return None
    photos = d["photos"]
    base_url = f"/static/famtrip/{d['folder'] or slug}/"
    tslug = d["row"].get("tenant_id") or (tenant.get("id") if isinstance(tenant, dict) else str(tenant))
    row = d["row"]

    def img(name, cls=""):
        src = name if str(name).startswith("http") else base_url + esc(name)
        return (f'<img class="{cls}" src="{src}" data-full="{src}" '
                f'alt="{esc(d["name"])}" loading="lazy">')

    parts = [f'<!doctype html><html lang="ru"><head><meta charset="utf-8">'
             f'<meta name="viewport" content="width=device-width,initial-scale=1">'
             f'<title>{esc(d["name"])} — {esc(d["meta"])}</title><style>{CSS}</style></head><body>'
             f'<div class="wrap">']

    # 1. фото: невысокая карусель во всю ширину, поверх — чипы, название, место и дата осмотра
    if d["verified"]:
        parts.append('<div class="seenline">✓ Осмотрен нашим менеджером'
                     + (f' · {esc(d["seen_month"])}' if d["seen_month"] else "")
                     + '</div>')

    if photos:
        slides = "".join(f'<div class="sl{" on" if i == 0 else ""}">{img(p)}</div>'
                         for i, p in enumerate(photos))
        place = " · ".join(x for x in (row.get("region"), row.get("country")) if x)
        star = f'<span class="chip star">{row.get("stars")}*</span>' if row.get("stars") else ""
        seen = ""
        parts.append(f'<div class="hero">{slides}<div class="grad"></div>'
                     f'<button class="na l" aria-label="Предыдущее фото">‹</button>'
                     f'<button class="na r" aria-label="Следующее фото">›</button>'
                     f'<div class="cnt">1 / {len(photos)}</div>'
                     f'<div class="cap"><div class="chips">{star}'
                     f'<span class="chip">{esc(place or d["meta"])}</span></div>'
                     f'<h1>{esc(d["name"])}</h1>'
                     f'<div class="sub">{esc(d["meta"])}</div></div></div>')

    # 2. цена — сразу, без прокрутки
    o = d["offer"]
    import datetime as _dt
    dq = (_dt.date.today() + _dt.timedelta(days=30)).isoformat()
    if o:
        price = f'{o["price"]:,}'.replace(",", " ")
        bits = [f'{o.get("nights") or ""} ночей'.strip(),
                MEAL.get((o.get("meal") or "").upper(), o.get("meal") or "")]
        when = (o.get("date_from") or "")[:10]
        if when:
            bits.append(f'например {when[8:10]}.{when[5:7]}.{when[:4]}')
        price_html = (f'<div><div class="sum">от {price} ₽</div>'
                      f'<div class="dsum">{esc(" · ".join(b for b in bits if b))} · минимум по ближайшим датам</div></div>')
    else:
        price_html = ('<div><div class="sum">цену уточним</div>'
                      '<div class="dsum">посчитаем на ваши даты</div></div>')

    parts.append(f'''<div class="buy">{price_html}
      <div class="qrow">
        <input id="qdate" type="date" value="{dq}">
        <select id="qnights"><option>7</option><option selected>9</option><option>10</option><option>12</option><option>14</option></select>
        <button class="btn" id="qgo">Уточнить цену</button>
      </div>
      <div class="qres" id="qres"></div></div>''')

    # 2b. витрина живых предложений: город вылета, даты ±5 дней, ступени доплат
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import offers as _offers_mod
        _block = _offers_mod.card_block(slug)
        if _block:
            parts.append(_block)
    except Exception:
        pass

    # 3. характеристики узкими плитками
    tiles = []
    if row.get("sea_distance"):
        tiles.append(("До моря", f'{row["sea_distance"]} м'))
    if o and o.get("meal"):
        tiles.append(("Питание", MEAL.get(o["meal"].upper(), o["meal"])))
    if row["stars"]:
        tiles.append(("Отель", f"{int(row['stars'])}*"))
    if d["seen_month"]:
        tiles.append(("Осмотр", d["seen_month"]))
    if tiles:
        parts.append('<div class="tiles">' + "".join(
            f'<div class="tile"><b>{esc(k)}</b><span>{esc(v)}</span></div>' for k, v in tiles[:4]) + "</div>")

    if d["review"]:
        parts.append('<div class="review"><div class="lab">Разбор после осмотра</div>'
                     f'<p>{esc(d["review"])}</p>'
                     f'<div class="who">{esc(d["who"] or "менеджер TravelHub63")}'
                     + (f' · осмотр: {esc(d["seen_month"].lower())}' if d["seen_month"] else "")
                     + ' · офис TravelHub63</div></div>')

    if d["facts"]:
        parts.append('<h2>Коротко об отеле</h2><ul class="dots">' +
                     "".join(f"<li>{esc(x)}</li>" for x in d["facts"][:5]) + "</ul>")
    if d["fit"]:
        parts.append('<h2>Кому подходит</h2><ul class="dots">' +
                     "".join(f"<li>{esc(x)}</li>" for x in d["fit"][:2]) + "</ul>")

    if d["pros"]:
        parts.append('<div class="cards one"><div class="card green"><div class="lab">Сильные стороны</div><ul>' +
                     "".join(f"<li>{esc(x)}</li>" for x in d["pros"][:5]) + "</ul></div></div>")

    if False and (d["expert_lines"] or d["expert_quote"]):
        body = ""
        if d["expert_quote"]:
            body += f'<p class="q"><b>«{esc(d["expert_quote"])}»</b></p>'
        for it in d["expert_lines"][:3]:
            bold, _, tail = it.partition(":")
            if tail and len(bold) <= 22:
                body += f"<p><b>{esc(bold.strip())}:</b> {esc(tail.strip())}</p>"
            else:
                body += f"<p>{esc(it)}</p>"
        who = d["who"] or "команда TravelHub63"
        if "менеджер" not in who.lower():
            who += ", менеджер"
        parts.append('<div class="expert"><div class="lab">Экспертно от менеджера</div>' +
                     body + f'<div class="who">{esc(who)} TravelHub63 · материалы инспекции</div></div>')
    elif not d["has_card"]:
        parts.append('<div class="nocard">Обзор этого отеля мы ещё не делали — цена и фотографии от оператора. '
                     'Личные впечатления появятся после осмотра.</div>')

    parts.append('<div class="sign">Осмотр: ' + esc(d["who"] or "менеджер TravelHub63")
                 + (f' · {esc(d["seen_month"])}' if d["seen_month"] else "")
                 + ' · офис TravelHub63</div>')

    if photos:
        parts.append(f'<h2>Все фото отеля · {len(photos)}</h2><div class="gal">' +
                     "".join(img(x) for x in photos) + "</div>")

    parts.append(f'''<script>
var HOTEL={json.dumps(slug)},TENANT={json.dumps(tslug)};
document.getElementById('qgo').onclick=function(){{
  var d=document.getElementById('qdate').value, n=document.getElementById('qnights').value,
      r=document.getElementById('qres');
  if(!d){{r.textContent='Выберите дату заезда — и посчитаю.';return;}}
  r.textContent='Считаю…';
  fetch('/api/live-price',{{method:'POST',headers:{{'Content-Type':'application/json'}},
    body:JSON.stringify({{tenant:TENANT,hotel:HOTEL,date:d,nights:+n,adults:2}})}})
   .then(function(x){{return x.json();}})
   .then(function(j){{
     if(j.price){{var nn=j.nights||n;r.textContent='На '+d.split('-').reverse().join('.')+', '+nn+' ночей, 2 взрослых: от '
       + String(j.price).replace(/\\B(?=(\\d{{3}})+(?!\\d))/g,' ')+' ₽'+(j.operator?(' · '+j.operator):'');}}
     else {{r.textContent=j.message||j.error||'На эти даты цен нет — подберу похожие.';}}
   }}).catch(function(){{r.textContent='Не дозвонился до поиска цен. Попробую ещё раз через минуту.';}});
}};
{CAROUSEL_JS}
{LB_JS}
</script>''')
    parts.append("</div></body></html>")
    return "".join(parts)
