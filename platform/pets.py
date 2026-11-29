"""Питомцы: личный питомец у каждого — менеджера, ученика, директора, владельца.

Правила (решение владельца 20.11.2026):
  * питомец не умирает и не деградирует — только растёт;
  * растёт от сделок (менеджеры) и от занятий/заданий (ученики);
  * вид выбирает человек в начале, имя даёт сам;
  * питомца можно скрыть и вернуть в любой момент;
  * у каждого свой: у менеджера, у директора, у владельца тоже.

Этапы: 1 — малыш, 2 — подросток, 3 — взрослый.

Поведение (T010):
  * утро (5–11), день (12–17), вечер (18–4) — разные наборы реплик;
  * отдельные реакции на закрытую сделку и на пройденное занятие;
  * реакция на долгое отсутствие (больше ABSENCE_DAYS дней);
  * одна и та же реплика не показывается дважды за день: учёт в pet_lines.

Неизменяемость: add_xp не принимает отрицательные очки, этап считается только
вверх (max(старый, новый)), распада опыта и смерти питомца в коде нет вообще.
"""
import datetime as dt
import os
import sqlite3

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get("PLATFORM_DB", os.path.join(BASE, "platform.db"))

SPECIES = {
    "cat":      {"имя": "кошка",    "этапы": ["котёнок", "подросток", "взрослая кошка"]},
    "dog":      {"имя": "собака",   "этапы": ["щенок", "подросток", "взрослый пёс"]},
    "dragon":   {"имя": "дракончик", "этапы": ["дракончик", "молодой дракон", "дракон"]},
    "mouse":    {"имя": "мышка",    "этапы": ["мышонок", "подросток", "взрослая мышь"]},
    "beaver":   {"имя": "бобрик",   "этапы": ["бобрёнок", "подросток", "взрослый бобёр"]},
    "capybara": {"имя": "капибара", "этапы": ["маленькая капибара", "подросток", "взрослая капибара"]},
}

# сколько очков нужно для перехода на этап 2 и 3
THRESHOLD = {2: 10, 3: 40}

# опыт за события: сделка весит больше занятия
XP = {"deal": 12, "lesson": 3}

# сколько дней молчания считаем долгим отсутствием
ABSENCE_DAYS = 3

SLOTS = ("утро", "день", "вечер")

# Наборы реплик. Порядок в списке — приоритет внутри дня:
# давно не показанные идут первыми.
REPLIES = {
    "утро": [
        "Доброе утро! Пока кофе не остыл — глянь, что нового в кеше цен.",
        "Утро. Самое время позвонить тем, кто вчера «подумает».",
        "Утро пахнет кофе и Турцией. С чего начнём?",
        "Доброе утро! Сегодня хороший день, чтобы кто-то улетел в отпуск.",
        "Я потянулся, ты — кофе. И поехали.",
    ],
    "день": [
        "День в разгаре. Как там твои заявки — двигаются?",
        "Обед? Возьми паузу на десять минут, я послежу за тишиной.",
        "Середина дня — хорошее время перезвонить тому, кто сомневался.",
        "Я тут рядом. Ты работаешь с людьми, а не с бумагами — не забывай.",
        "Днём особенно видно, кто горит идеей. Ты горишь.",
    ],
    "вечер": [
        "Вечер. Закрой ноутбук — завтра сделки будут свежее.",
        "Уже поздно, а ты всё ещё здесь. Отдых тоже часть работы.",
        "Хороший вечер, чтобы просто выдохнуть. Я рядом.",
        "Если сегодня был трудный турист — завтра он станет отличной историей.",
        "Вечером положено мечтать о море. Разрешаю.",
    ],
    "deal": [
        "Сделка закрыта! Я так и знал, что ты сможешь.",
        "Турист улетел, а я подрос. Спасибо, что взял меня на работу.",
        "Есть! Одна закрытая сделка — и день уже не зря.",
        "Ты закрыл сделку — я запомнил. Расту вместе с тобой.",
        "Отличная работа. Я горжусь, хотя виду не подаю.",
    ],
    "lesson": [
        "Занятие позади — и я стал чуть больше. Спасибо.",
        "Ты учился, я рос. Хороший обмен, правда?",
        "Ещё один урок в копилку. Уже чувствую, как расту.",
    ],
    "growth": [
        "Смотри-ка — я вырос! Спасибо за опыт.",
        "Новый этап. Я стал больше, а ты — опытнее.",
        "Расту не по дням, а по сделкам и занятиям.",
    ],
    "absence": [
        "Ты пропадал. Я не обижаюсь, просто скучал.",
        "С возвращением! Я всё это время был здесь.",
        "Давно не виделись. Расскажи, как ты?",
    ],
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS pets (
  owner_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL DEFAULT 'travelhub63',
  species TEXT NOT NULL,
  name TEXT NOT NULL,
  xp INTEGER NOT NULL DEFAULT 0,
  stage INTEGER NOT NULL DEFAULT 1,
  hidden INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  last_event TEXT,
  last_seen TEXT
);
CREATE TABLE IF NOT EXISTS pet_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  owner_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  points INTEGER NOT NULL,
  note TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pet_pending (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  owner_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  payload TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pet_lines (
  owner_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  line TEXT NOT NULL,
  last_day TEXT NOT NULL,
  last_at TEXT NOT NULL,
  PRIMARY KEY (owner_id, kind, line)
);
"""


def connect():
    con = sqlite3.connect(DB, timeout=15)
    con.row_factory = sqlite3.Row
    return con


def _columns(con, table):
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}


def init():
    con = connect()
    con.executescript(SCHEMA)
    # миграция старых баз: колонка last_seen появилась вместе с поведением
    if "last_seen" not in _columns(con, "pets"):
        con.execute("ALTER TABLE pets ADD COLUMN last_seen TEXT")
    con.commit()
    con.close()


def _now():
    return dt.datetime.now()


def _iso(now=None):
    return (now or _now()).isoformat(timespec="seconds")


# ---------- этапы ----------

def stage_for(xp):
    """Этап по очкам. Функция монотонна: больше очков — не меньше этап."""
    stage = 1
    for s, need in sorted(THRESHOLD.items()):
        if xp >= need:
            stage = s
    return stage


def progress(p):
    """Сколько процентов пути до следующего этапа пройдено."""
    stage, xp = p["stage"], p["xp"]
    if stage >= 3:
        return {"процент": 100, "нужно": 0, "до_следующего": 0, "следующий_этап": None}
    need = THRESHOLD[stage + 1]
    base = THRESHOLD.get(stage, 0)
    span = max(1, need - base)
    pct = int(round((xp - base) * 100 / span))
    return {"процент": max(0, min(100, pct)), "нужно": need,
            "до_следующего": max(0, need - xp), "следующий_этап": stage + 1}


def species_list():
    return [{"id": k, "имя": v["имя"], "этапы": v["этапы"]} for k, v in SPECIES.items()]


# ---------- питомец ----------

def create(owner_id, species, name, tenant_id="travelhub63"):
    if species not in SPECIES:
        raise ValueError(f"нет такого вида: {species}")
    if not (name or "").strip():
        raise ValueError("питомцу нужно имя — его даёт сам человек")
    init()
    con = connect()
    con.execute("""INSERT INTO pets(owner_id,tenant_id,species,name,xp,stage,hidden,created_at,last_seen)
                   VALUES (?,?,?,?,0,1,0,?,?)
                   ON CONFLICT(owner_id) DO NOTHING""",
                (owner_id, tenant_id, species, name.strip(), _iso(), _iso()))
    con.commit()
    con.close()
    return get(owner_id)


def get(owner_id):
    init()
    con = connect()
    row = con.execute("SELECT * FROM pets WHERE owner_id=?", (owner_id,)).fetchone()
    con.close()
    if not row:
        return None
    p = dict(row)
    sp = SPECIES.get(p["species"], {})
    p["вид"] = sp.get("имя", p["species"])
    p["этап_название"] = (sp.get("этапы") or ["", "", ""])[p["stage"] - 1]
    p["прогресс"] = progress(p)
    p["до_следующего"] = p["прогресс"]["до_следующего"]
    p["этапов"] = 3
    p["скрыт"] = bool(p["hidden"])
    return p


def touch(owner_id, now=None):
    con = connect()
    con.execute("UPDATE pets SET last_seen=? WHERE owner_id=?", (_iso(now), owner_id))
    con.commit()
    con.close()


def _grows(owner_id) -> bool:
    """Питомец растёт со ступени «практик»; новичку достаётся только выбор вида."""
    try:
        import roles_level
        return roles_level.can_grow_pet(owner_id)
    except Exception:
        return True  # не смогли определить — не мешаем работать


def add_xp(owner_id, points, kind="manual", note=""):
    """Начисляет опыт. Никогда не отнимает и не убивает: только вперёд.

    Правило владельца (23.11.2026): на ступени «новичок» питомец выбирается, но не растёт.
    Растёт со ступени «практик» и выше.
    """
    try:
        points = int(points)
    except (TypeError, ValueError):
        raise ValueError("очки должны быть числом")
    if points <= 0:
        return get(owner_id)
    p = get(owner_id)
    if not p:
        return None
    if not _grows(owner_id):
        return p
    xp = p["xp"] + points
    stage = max(p["stage"], stage_for(xp))  # этап только вверх
    con = connect()
    con.execute("UPDATE pets SET xp=?, stage=?, last_event=? WHERE owner_id=?",
                (xp, stage, f"{kind}:{points}", owner_id))
    con.execute("INSERT INTO pet_events(owner_id,kind,points,note,created_at) VALUES (?,?,?,?,?)",
                (owner_id, kind, points, note, _iso()))
    con.commit()
    con.close()
    if kind in ("deal", "lesson"):
        _queue(owner_id, kind)
    if stage > p["stage"]:
        _queue(owner_id, "growth")
    return get(owner_id)


def _queue(owner_id, kind):
    """Откладывает реакцию, чтобы она не потерялась, если человек не смотрел."""
    con = connect()
    con.execute("INSERT INTO pet_pending(owner_id,kind,created_at) VALUES (?,?,?)",
                (owner_id, kind, _iso()))
    con.execute("""DELETE FROM pet_pending WHERE owner_id=? AND id NOT IN
                   (SELECT id FROM pet_pending WHERE owner_id=? ORDER BY id DESC LIMIT 20)""",
                (owner_id, owner_id))
    con.commit()
    con.close()


def _credited(owner_id, note):
    con = connect()
    row = con.execute("SELECT id FROM pet_events WHERE owner_id=? AND note=?",
                      (owner_id, note)).fetchone()
    con.close()
    return bool(row)


def credit_deal(owner_id, deal_id, points=None):
    """Опыт за закрытую сделку. Повторно за ту же сделку не начисляется.

    Этап сделки здесь не проверяется: закрытие — решение человека, который
    вызвал начисление. Питомец не угадывает статусы CRM.
    """
    if not get(owner_id):
        raise ValueError("сначала заведите питомца")
    note = f"deal:{deal_id}"
    if _credited(owner_id, note):
        p = get(owner_id)
        p["уже_начислено"] = True
        return p
    con = connect()
    row = con.execute("SELECT id,title FROM deals WHERE id=?", (deal_id,)).fetchone()
    con.close()
    if not row:
        raise ValueError(f"нет такой сделки: {deal_id}")
    return add_xp(owner_id, points or XP["deal"], kind="deal", note=note)


def credit_lesson(owner_id, lesson_key, points=None):
    """Опыт за пройденное занятие. Ключ занятия уникален — повтор не начисляется."""
    if not (lesson_key or "").strip():
        raise ValueError("нужен ключ занятия")
    if not get(owner_id):
        raise ValueError("сначала заведите питомца")
    note = f"lesson:{lesson_key.strip()}"
    if _credited(owner_id, note):
        p = get(owner_id)
        p["уже_начислено"] = True
        return p
    return add_xp(owner_id, points or XP["lesson"], kind="lesson", note=note)


def hide(owner_id, hidden=True):
    con = connect()
    con.execute("UPDATE pets SET hidden=? WHERE owner_id=?", (1 if hidden else 0, owner_id))
    con.commit()
    con.close()
    return get(owner_id)


def rename(owner_id, name):
    if not (name or "").strip():
        raise ValueError("пустое имя")
    con = connect()
    con.execute("UPDATE pets SET name=? WHERE owner_id=?", (name.strip(), owner_id))
    con.commit()
    con.close()
    return get(owner_id)


# ---------- поведение ----------

def slot(now=None):
    """Время суток: утро 5–11, день 12–17, вечер 18–4."""
    h = (now or _now()).hour
    if 5 <= h < 12:
        return "утро"
    if 12 <= h < 18:
        return "день"
    return "вечер"


def _day(now=None):
    return (now or _now()).date().isoformat()


def _pick_line(owner_id, kind, pool, now=None):
    """Выбирает реплику, не показанную сегодня. Все показаны — возвращает None."""
    day = _day(now)
    con = connect()
    rows = {r["line"]: r["last_day"] for r in con.execute(
        "SELECT line,last_day FROM pet_lines WHERE owner_id=? AND kind=?", (owner_id, kind))}
    used_today = {ln for ln, d in rows.items() if d == day}
    free = [ln for ln in pool if ln not in used_today]
    if not free:
        con.close()
        return None
    line = sorted(free, key=lambda ln: (rows.get(ln) or "0000-01-01", pool.index(ln)))[0]
    con.execute("""INSERT INTO pet_lines(owner_id,kind,line,last_day,last_at) VALUES (?,?,?,?,?)
                   ON CONFLICT(owner_id,kind,line) DO UPDATE SET
                     last_day=excluded.last_day, last_at=excluded.last_at""",
                (owner_id, kind, line, day, _iso(now)))
    con.commit()
    con.close()
    return line


def _peek_pending(owner_id):
    """Первая отложенная реакция, не снимая её с очереди."""
    con = connect()
    row = con.execute("SELECT id,kind FROM pet_pending WHERE owner_id=? ORDER BY id LIMIT 1",
                      (owner_id,)).fetchone()
    con.close()
    return dict(row) if row else None


def _drop_pending(pending_id):
    con = connect()
    con.execute("DELETE FROM pet_pending WHERE id=?", (pending_id,))
    con.commit()
    con.close()


def _days_absent(p, now=None):
    stamp = p.get("last_seen") or p.get("last_event") or p.get("created_at")
    if not stamp:
        return 0
    try:
        last = dt.datetime.fromisoformat(stamp)
    except ValueError:
        return 0
    return max(0, ((now or _now()) - last).days)


def say(owner_id, now=None):
    """Реплика питомца. Порядок: реакция на событие -> отсутствие -> время суток.

    За день каждая реплика показывается не больше одного раза; когда набор
    на сегодня исчерпан, возвращается line=None (питомец уже всё сказал).
    """
    now = now or _now()
    p = get(owner_id)
    if not p:
        return None
    if p["hidden"]:
        return {"kind": None, "slot": slot(now), "line": None, "скрыт": True}

    # 1. реакция на закрытую сделку / занятие / рост.
    # Реакцию снимаем с очереди только когда реплику действительно сказали:
    # иначе набор на сегодня кончился бы и событие пропало навсегда.
    while True:
        item = _peek_pending(owner_id)
        if not item:
            break
        kind = item["kind"]
        line = _pick_line(owner_id, kind, REPLIES[kind], now)
        if not line:
            break
        _drop_pending(item["id"])
        touch(owner_id, now)
        return {"kind": kind, "slot": slot(now), "line": line, "этап": p["stage"]}

    # 2. долгое отсутствие
    days = _days_absent(p, now)
    if days > ABSENCE_DAYS:
        line = _pick_line(owner_id, "absence", REPLIES["absence"], now)
        if line:
            touch(owner_id, now)
            return {"kind": "absence", "slot": slot(now), "line": line,
                    "отсутствовал_дней": days}

    # 3. время суток
    s = slot(now)
    line = _pick_line(owner_id, s, REPLIES[s], now)
    touch(owner_id, now)
    return {"kind": s, "slot": s, "line": line, "отсутствовал_дней": days}


def pending_count(owner_id):
    con = connect()
    n = con.execute("SELECT COUNT(*) FROM pet_pending WHERE owner_id=?", (owner_id,)).fetchone()[0]
    con.close()
    return n
