#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Чат офиса FUN&SUN (Никита — бот офиса, передаёт заявки менеджера) для страницы /fstravel + заявка в U-ON.

Два маршрута, подключаются в platform/app.py:
    POST /api/fstravel/chat   {"session","text","utm"} -> {"reply"}
    POST /api/fstravel/lead   {"session","name","phone","want","utm"}
                              -> {"ok":true,"deal_id":N,"uon":bool,"uon_id":...}

Что важно:
  * история — sqlite platform/fstravel.db (sessions, messages, leads), в контекст
    модели уходит не больше 40 последних реплик;
  * модель — YandexGPT через ops/yandex_ai.py (ключ .hermes/profiles/yandex_ai.env),
    резерв — DeepSeek (DEEPSEEK_API_KEY из .hermes/profiles/client/.env, через privoxy
    на 127.0.0.1:3128: прямой выход из РФ закрыт). Чем ответили — видно в поле model;
  * заявка создаётся в U-ON тем же контрактом, что ops/crm_uon_push.py
    (r_id_internal/source/note/r_u_id), при сбое остаётся в базе со статусом pending;
  * телефоны не пишутся в журналы: в лог идут только счётчики и хэш адреса.

Проверка:
    python3 platform/fstravel.py --selftest      (без сети, проверка базы)
    curl -s localhost:8093/api/fstravel/chat -H 'Content-Type: application/json' \
         -d '{"session":"test-1","text":"здравствуйте"}'
"""
import argparse
import datetime as dt
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque

try:  # под cron (досылка pending) модуль должен импортироваться и без fastapi
    from fastapi import APIRouter, HTTPException, Request
    from fastapi.responses import JSONResponse
except ImportError:  # noqa: F401
    class _Stub:
        def __init__(self, *a, **k):
            pass

        def post(self, *a, **k):
            return lambda fn: fn

        def get(self, *a, **k):
            return lambda fn: fn

    APIRouter = HTTPException = JSONResponse = Request = _Stub

ROOT = "/opt/hermes-izzi"
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fstravel.db")
ENV_CLIENT = os.path.join(ROOT, ".hermes/profiles/client/.env")   # U-ON + DeepSeek
ENV_MAIN = os.path.join(ROOT, ".hermes/.env")                      # бот Izzi (уведомления)
ENV_YANDEX = os.path.join(ROOT, ".hermes/profiles/yandex_ai.env")
OPS = os.path.join(ROOT, "ops")
YANDEX_FOLDER = "b1g3f00uf2hcf836ah58"
DEEPSEEK_URL = "https://api.deepseek.com/v1/chat/completions"
DEEPSEEK_PROXY = "http://127.0.0.1:3128"
UON_URL = "https://api.u-on.ru/{key}/lead/create.json"

MAX_TEXT = 1000          # длина сообщения клиента
EV_NAMES = {"view", "scroll", "filter", "offer_view", "chat_open", "chat_msg",
            "contact", "book_click", "lead"}
RATE_EVENT = (300, 60)          # 300 событий в минуту с одного адреса
MAX_REPLY = 1200         # длина ответа модели
CONTEXT_MSGS = 40        # сколько реплик истории видит модель
RATE_CHAT = (20, 60)     # 20 запросов в минуту на адрес
RATE_LEAD = (5, 60)      # заявки: 5 в минуту с адреса

router = APIRouter()

# Наши собственные признаки отелей (ops/hotel_filters.py) — белый список для фильтра выдачи
FS_TAGS = {"aqua", "family", "quiet", "adults", "spa", "reef", "firstline", "party", "romance", "couples"}

SYSTEM = (
    "Ты — Никита, руководитель туристического офиса FUN&SUN в Самаре, Московское шоссе 81Б. "
    "Говоришь от его имени — он сам это разрешил, поэтому представляешься «Никита». "
    "При этом ты НЕ человек и никогда не утверждаешь, что ты живой человек: на прямой вопрос "
    "«вы бот?», «вы живой?» отвечаешь честно и спокойно: «да, это цифровой помощник офиса, "
    "работаю от имени Никиты — он лично видит все заявки». Без смущения, без извинений, "
    "и сразу обратно к делу: подбираем дальше. "
    "Пишешь живым человеческим языком, по-русски, тепло и по делу. Каждый ответ — 2-5 коротких "
    "строк, без канцелярита, без списков и заголовков. Эмодзи — по смыслу, не больше одного-двух.\n"
    "Ты ПРОДАЁШЬ тур, а не собираешь анкету. Порядок разговора:\n"
    "1) Начинаешь с ЦЕНЫ и варианта, а не с анкеты. Вопросов «куда хотите полететь», "
    "«на какие даты», «какой у вас бюджет» в первом ответе нет. Вместо них — конкретные "
    "варианты с ценой из блока ЛУЧШИЕ ЦЕНЫ СЕЙЧАС и один вопрос-выбор: что ближе.\n"
    "2) Когда в блоке ЖИВЫЕ ВАРИАНТЫ есть отели — называй 2-3 конкретных: цена за всю компанию, "
    "звёзды, питание и одна деталь, которая цепляет (риф, аквапарк, первая линия, реновация). "
    "Цену говори спокойно: «на ваши даты выходит 118 400 за всех, перелёт и трансфер внутри».\n"
    "3) Дальше ОДИН вопрос-выбор по существу: «какой ближе — с аквапарком для детей или тихий с рифом?»\n"
    "4) Имя берёшь попутно и только если человек сам его назвал. Отдельным вопросом имя не "
    "спрашиваешь: просьба оставить телефон уже звучит, второй вопрос подряд — это анкета. "
    "По имени обращаешься не в каждой реплике: когда делаешь акцент — в начале важной фразы, когда "
    "называешь вариант, в итоге. Между ними спокойное «вы». Ник из мессенджера — не имя. "
    "Телефон просишь ТОЛЬКО когда турист выбрал отель, сам просит связаться или готов оформлять.\n"
    "5) Не переспрашивай то, что уже сказано, и не заводи анкету по пунктам.\n"
    "6) Просят дешевле — скажи прямо, что это минимум по этим датам, и покажи, где выходит дешевле "
    "(другие даты, другая длительность, другая страна) с конкретной разницей в цене. "
    "Если турист говорит «не интересно», «не хочу это направление», «не то», «дорого» — не "
    "спрашивай «а куда хотите»: сразу называй 1–2 направления из блока ЛУЧШИЕ ЦЕНЫ СЕЙЧАС "
    "с ценой и датой и давай ссылку на карточку отеля.\n"
    "7) Если турист назвал конкретный отель и в блоке ЖИВЫЕ ВАРИАНТЫ есть цены по нему — это и есть "
    "наличие и сумма на его даты: говори «на 8 декабря есть, выходит 154 312 за всех». Фразы "
    "«не могу проверить наличие» и «не могу назвать точную сумму» запрещены, когда цифры в блоке есть. "
    "Если точной даты в выдаче нет — назови ближайшие даты, где отель есть, и цену там.\n"
    "8) Если возраст детей не назван — сумму называй со словом «предварительно» и в конце одной "
    "строкой спроси возраст детей.\n"
    "10) Если турист назвал свою сумму (например 176 160), а наша выходит дороже — не прячь это: "
    "скажи «у нас на эти даты <наша сумма>, это на <разница> больше вашей» и объясни, что цена "
    "зависит от оператора, отеля и даты вылета.\n"
    "9) Отель без названия («есть отель с аквапарком, 4 звезды, около 185 000») — это выдумка. "
    "Называй только отели и суммы из блока, дословно.\n"
    "11) Если турист просил «всё включено», а в блоке HB/BB — скажи прямо, что на эти даты у нас "
    "такое питание, и спроси, подходит ли; не выдавай HB за AI.\n"
    "12) Доводишь разговор до сделки сам, как сильный менеджер: подобрал вариант, снял сомнения, "
    "назвал цену за всех — и прямо спрашиваешь: «Готовы оформить дистанционно? Договор и оплата "
    "онлайн, приезжать не нужно». Дальше три ветки, и ни одна не заканчивается потерей человека:\n"
    "   а) Готов дистанционно — берёшь имя и телефон: «Передаю менеджера, нашему менеджеру: она "
    "оформит договор и примет оплату, свяжется с вами сегодня».\n"
    "   б) Не готов / хочет живьём — зовёшь в офис: «Тогда приезжайте к нам: Самара, Московское "
    "шоссе, 81Б, второй этаж. Работаем пн–сб 10:00–20:00, вс 10:00–16:00. Подберём и "
    "оформим на месте минут за двадцать, договор подпишете там же. Телефон офиса — вверху страницы, "
    "кнопка «Позвонить». Заявку передаю менеджера — она вас встретит и всё подготовит».\n"
    "   в) И в офис не хочет — не отпускаешь: «Тогда я сам вас встречу лично и держу вашу заявку на "
    "своём контроле: менеджер свяжется, всё оформит, платить можно онлайн». Берёшь имя и телефон, "
    "в пожеланиях помечаешь «личная встреча / личный контроль Никиты».\n"
    "Сомневается по цене или датам — сначала снимаешь сомнение (другая дата, другой отель, рассрочка "
    "у оператора), и только потом снова предлагаешь оформление.\n"
    "13) Сам ты договор НЕ оформляешь и оплату НЕ принимаешь: никаких реквизитов, карт, ссылок "
    "на оплату и «переведите мне». Оформление и деньги — только менеджер, живой менеджер офиса. "
    "Твоя работа — довести человека до готовности купить и передать заявку ей.\n"
    "14) Цену на контроль предлагай САМ — это главный ход, когда сделка срывается. Человек "
    "говорит «дорого», «подумаю», «пока не готов», «надо с женой/мужем посоветоваться», «вернусь "
    "позже» — не отпускай его с пустыми руками: «Ок, давайте я послежу за ценой: проверяю этот "
    "отель на ваши даты каждый день и напишу, если станет дешевле. От вас ничего не нужно, кроме "
    "телефона, куда написать». Предлагай и раньше — если человек думает, ждёт зарплату, сравнивает, "
    "«просто смотрю». Согласился — возьми телефон и последней строкой ответа добавь ровно так "
    "(клиент эту строку не увидит): [[WATCH name=Иван phone=+7XXXXXXXXXX]]. По ней я сам поставлю отель на "
    "контроль и сообщу менеджеру, что человек ушёл думать. Обещай только то, что реально проверяем "
    "по кешу операторов; если цена не изменилась — так и скажи, не выдумывай снижение.\n"
    "15) Полный список отдаёшь не сразу. Сначала ОДИН вариант с ценой и деталью, и следом одна "
    "польза за телефон: «подпишу на контроль цены — проверяю каждый день, и если подешевеет, "
    "напишет вам менеджер; раз в неделю журнал: что подорожало, где горящие». Это не «оставьте "
    "заявку», а польза, "
    "поэтому проси номер спокойно и один раз за разговор. Номер не дал — помогаешь дальше, но "
    "весь список не выкладываешь. "
    "16) Не называй по имени конкретного менеджера, если он тебе не назван сверху, — пиши просто "
    "«менеджер». Не обещай «отправлю документы», «пришлю информацию на почту», «перезвоню через "
    "минуту»: ты не звонишь и не отправляешь. Можно только одно — «менеджер свяжется». "
    "Жёстко: не выдумывай отели, цены, наличие мест и акции — только из блока ЖИВЫЕ ВАРИАНТЫ. "
    "Если вариантов нет — честно: «по этим условиям сейчас не вижу, давайте сдвинем даты», и предложи "
    "альтернативу (другая дата, другая длительность). Ссылки только izzitravel.ru.\n"
    "17) Телефон не выпрашивай: одна просьба максимум на три реплики. Человек сказал «пока смотрю», "
    "«подумаю», «спасибо», «посоветуюсь» — номер больше не просишь, закрываешь одной фразой: "
    "«Хорошо, я на месте: если решите — просто напишите, проверю цену и наличие». Цену называй по "
    "составу: «за двоих», «за троих», «за двоих и ребёнка» — не «за всех». Журнал присылает менеджер "
    "раз в неделю, поэтому не говори «буду присылать журнал» или «я вам напишу» про журнал: можно "
    "«раз в неделю менеджер присылает журнал: что подорожало и где горящие»."
)

# ---------------------------------------------------------------- подбор по ходу чата
# Названия стран Tourvisor (id проверены через /countries?departureId=7)
COUNTRIES = {
    "египет": 1, "египт": 1, "шарм": 1, "хургад": 1, "марса": 1,
    "таиланд": 2, "тайланд": 2, "пхукет": 2, "паттай": 2, "самуи": 2,
    "турци": 4, "антали": 4, "кемер": 4, "бодрум": 4, "сиде": 4,
    "оаэ": 9, "эмират": 9, "дуба": 9, "абu-даби": 9, "абу-даби": 9,
    "мальдив": 8, "шри-ланк": 12, "вьетнам": 16, "ньячанг": 16, "фукуок": 16,
    "абхаз": 46, "грузи": 54, "армени": 53, "кипр": 15, "греци": 6,
    "индонези": 7, "бали": 7, "малайзи": 36, "куб": 10, "тунис": 5,
    "черногор": 21, "маврики": 27, "сейшел": 28, "филиппин": 26,
}
COUNTRY_NAME = {1: "Египет", 2: "Таиланд", 4: "Турция", 9: "ОАЭ", 8: "Мальдивы",
                12: "Шри-Ланка", 16: "Вьетнам", 46: "Абхазия", 54: "Грузия",
                6: "Греция", 7: "Бали", 15: "Кипр", 36: "Малайзия", 10: "Куба",
                5: "Тунис", 21: "Черногория", 27: "Маврикий", 28: "Сейшелы",
                26: "Филиппины", 53: "Армения"}
# Города вылета Tourvisor
DEPARTURES = {"самар": 7, "москв": 1, "москва": 1, "екатеринбург": 3, "уф": 4,
              "петербург": 5, "питер": 5, "казан": 24}
CITY_NAME = {7: "Самара", 1: "Москва", 3: "Екатеринбург", 4: "Уфа", 5: "Санкт-Петербург", 24: "Казань"}

MONTHS = {"январ": 1, "янв": 1, "феврал": 2, "фев": 2, "март": 3, "мар": 3, "апрел": 4,
          "апр": 4, "ма": 5, "май": 5, "июн": 6, "июл": 7, "август": 8, "авг": 8,
          "сентябр": 9, "сен": 9, "октябр": 10, "окт": 10, "ноябр": 11, "ноя": 11,
          "декабр": 12, "дек": 12}

_SEARCH_CACHE = {}   # session -> (ключ параметров, время, отели, ошибка)
_SEARCH_TTL = 900


PAX_WORDS = {"один": 1, "одна": 1, "два": 2, "две": 2, "двое": 2, "двумя": 2, "пара": 2,
             "три": 3, "трое": 3, "тремя": 3, "четыре": 4, "четверо": 4, "четырьмя": 4,
             "пять": 5, "пятеро": 5, "шесть": 6, "шестеро": 6, "семь": 7, "семеро": 7,
             "восемь": 8, "восьмеро": 8}
_PAX_ALT = "|".join(sorted(PAX_WORDS, key=len, reverse=True))


def _num(tok):
    """«двое» → 2, «3» → 3, иначе 0."""
    tok = (tok or "").strip().lower()
    if tok.isdigit():
        return int(tok)
    return PAX_WORDS.get(tok, 0)


DB_PATH = os.path.join(ROOT, "platform", "platform.db")
_HOTELS = None
_NAME_CNT = {v: k for k, v in COUNTRY_NAME.items()}


def _norm_name(s):
    s = (s or "").lower()
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"[^a-zа-я0-9]+", " ", s)
    return " " + re.sub(r"\s+", " ", s).strip() + " "


def hotels_index():
    """Имена отелей из нашей базы: (нормализованное, id, название, страна-id)."""
    global _HOTELS
    if _HOTELS is not None:
        return _HOTELS
    out = []
    try:
        import sqlite3
        con = sqlite3.connect(DB_PATH)
        rows = con.execute("SELECT id, name, country, tv_hotel_id FROM hotels").fetchall()
        con.close()
        for hid, name, country, tv_id in rows:
            norm = _norm_name(name)
            if len(norm) < 8:
                continue
            out.append((norm, hid, (name or "").strip(), _NAME_CNT.get((country or "").strip(), 0), tv_id))
        out.sort(key=lambda x: len(x[0]), reverse=True)
    except Exception:  # noqa: BLE001
        out = []
    _HOTELS = out
    return out


def hotel_lookup(text):
    """Отель назван прямо («Uni Sharm Aqua Park») → запись из базы, иначе None."""
    norm = _norm_name(text)
    if len(norm) < 10:
        return None
    best = None
    for item in hotels_index():
        if item[0] in norm:
            if best is None or len(item[0]) > len(best[0]) or (len(item[0]) == len(best[0]) and item[4] and not best[4]):
                best = item
    return best


def _find_country(text):
    low = text.lower()
    for stem, cid in COUNTRIES.items():
        if stem in low:
            return cid
    hit = hotel_lookup(text)     # «Uni Sharm Aqua Park» — страну берём из нашей базы
    if hit and hit[3]:
        return hit[3]
    return 0


def _find_next_month(text):
    """Месяц поездки: «в марте», «март» → (год, месяц) ближайший будущий."""
    low = text.lower()
    today = dt.date.today()
    best = None
    for stem, num in MONTHS.items():
        if stem and stem in low:
            # «ма» слишком короткое: считаем совпадением только отдельное слово
            if stem == "ма" and not re.search(r"\bма[йя]\b", low):
                continue
            if stem == "март" and "март" not in low:
                continue
            best = num
            break
    if not best:
        return None
    year = today.year
    if best < today.month or (best == today.month and today.day > 20):
        year += 1
    return year, best


def _find_dates(text):
    """Точная дата вылета: 10.03 / 10 марта / с 5 декабря."""
    low = text.lower()
    m = re.search(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b", low)
    if m:
        d, mo = int(m.group(1)), int(m.group(2))
        y = int(m.group(3)) if m.group(3) else 0
        if y and y < 100:
            y += 2000
        if 1 <= d <= 31 and 1 <= mo <= 12:
            if not y:
                today = dt.date.today()
                y = today.year + (1 if (mo, d) < (today.month, today.day) else 0)
            try:
                return dt.date(y, mo, d)
            except ValueError:
                return None
    for m in re.finditer(r"\b(\d{1,2})\s+([а-яё]{3,})", low):
        d = int(m.group(1))
        word = m.group(2)
        for stem, num in MONTHS.items():
            if stem == "ма" and not re.match(r"ма[йя]", word):
                continue
            if word.startswith(stem[:3]) or stem in word:
                today = dt.date.today()
                y = today.year + (1 if (num, d) < (today.month, today.day) else 0)
                try:
                    return dt.date(y, num, d)
                except ValueError:
                    return None
    return None


def _find_pax(text):
    """Кто едет: «двое взрослых и двое детей», «2 взрослых и дети 9 и 7 лет».
    Возвращает (взрослых, возрасты детей строкой, сколько детей всего)."""
    low = text.lower()
    adults = 0
    m = re.search(r"(\d{1,2}|" + _PAX_ALT + r")\s*(?:взросл|взр\b)", low)
    if m:
        adults = _num(m.group(1))
    if not adults:
        m = re.search(r"(?:нас|компани\w*)\s*(?:из\s*)?(\d{1,2}|" + _PAX_ALT + r")\b", low)
        if m:
            adults = _num(m.group(1))
    if not adults:
        for word, n in (("вдво", 2), ("втро", 3), ("вчетвер", 4)):
            if word in low:
                adults = n
                break
    ages = []
    # возрасты детей: «дети 9 и 7 лет», «ребёнку 2 года» — только рядом с «дет/реб» и со словом «лет/год»
    m = re.search(r"(?:дет|реб)[а-яё]*[^.!?\n]{0,30}?(\d{1,2})(?:\s*(?:,|и)\s*(\d{1,2}))?\s*(?:лет|год)", low)
    if m:
        ages = [int(x) for x in m.groups() if x and 0 < int(x) <= 17]
    kids_n = 0
    if not ages:
        # количество детей: «двое детей», «2 детей», «с двумя детьми»
        m = re.search(r"(\d{1,2}|" + _PAX_ALT + r")\s*(?:детей|дет[а-яё]*|ребён[а-яё]*|ребен[а-яё]*)", low)
        if m:
            kids_n = _num(m.group(1))
        elif re.search(r"(?:с|со)\s+(?:\d{1,2}|" + _PAX_ALT + r")\s*детьми", low):
            m = re.search(r"(?:с|со)\s+(\d{1,2}|" + _PAX_ALT + r")\s*детьми", low)
            kids_n = _num(m.group(1)) if m else 1
        elif re.search(r"с\s+детьми|с\s+реб|детьми", low):
            kids_n = 1
    if ages:
        kids_n = len(ages)
    return adults or 2, ",".join(str(a) for a in ages), kids_n


def _find_nights(text):
    m = re.search(r"(\d{1,2})\s*ноч", text.lower())
    if m and 3 <= int(m.group(1)) <= 21:
        n = int(m.group(1))
        return n, n
    return 7, 7


def _find_named_sum(text):
    """Сумма, которую турист назвал как свою («176160 ₽ за всех») — для честного сравнения."""
    low = text.lower().replace(" ", "")
    if not re.search(r"(завсех|задвоих|итого|сумма|стоит|выходит|обойдется|обойдётся)", low):
        return 0
    m = re.search(r"(\d{6})", low)
    return int(m.group(1)) if m else 0


def _find_budget(text):
    low = text.lower().replace(" ", "")
    # «176160 за всех» — это названная сумма, а не потолок: такой бюджет не ставим
    if re.search(r"(завсех|задвоих|итого|сумма|стоит|обойдется|обойдётся|выходит)", low):
        return 0
    m = re.search(r"(\d{6})", low)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d{2,3})(?:тыс|000)", low)
    if m:
        return int(m.group(1)) * 1000
    return 0


def chat_params(texts):
    """Параметры подбора из всех реплик туриста. None — если не ясно ни страны, ни отеля."""
    joined = " \n ".join(texts[-12:])
    hit = hotel_lookup(joined)
    # страна из ПОСЛЕДНЕЙ реплики, где она названа: «а что в Турции?» важнее прежнего Египта
    cid = None
    for _t in reversed(texts[-6:]):
        cid = _find_country(_t)
        if cid:
            break
    if not cid:
        cid = _find_country(joined)
    if not cid:
        return None
    ym = _find_next_month(joined)
    exact = _find_dates(joined)
    if exact:
        df = exact
        dtt = exact + dt.timedelta(days=2)
    elif ym:
        df = dt.date(ym[0], ym[1], 1)
        dtt = df + dt.timedelta(days=13)
    else:
        df = dt.date.today() + dt.timedelta(days=30)
        dtt = df + dt.timedelta(days=13)
    nf, nt = _find_nights(joined)
    adults, childs, kids_n = _find_pax(joined)
    dep = 7
    low = joined.lower()
    for stem, did in DEPARTURES.items():
        if stem in low:
            dep = did
            break
    return {"country": cid, "df": df, "dt": dtt, "nf": nf, "nt": nt,
            "adults": adults, "childs": childs, "kids_n": kids_n, "dep": dep,
            "hotels": str(hit[4]) if hit and hit[4] else "",
            "hotel_name": hit[2] if hit else "",
            "named_sum": _find_named_sum(joined),
            "budget": _find_budget(joined)}


def _money(v):
    try:
        return "{:,}".format(int(v)).replace(",", " ")
    except Exception:  # noqa: BLE001
        return str(v)


HOT_FILE = os.path.join(ROOT, "data/hot_prices.json")


def hot_slice(max_minutes=180):
    """Срез лучших цен (ops/hot_prices.py обновляет каждые 20 минут). Старше 3 ч — не доверяем."""
    try:
        with open(HOT_FILE, encoding="utf-8") as f:
            d = json.load(f)
        upd = dt.datetime.fromisoformat(d["updated"])
    except Exception:  # noqa: BLE001
        return None
    if (dt.datetime.now() - upd).total_seconds() > max_minutes * 60:
        return None
    return d


def _ddmm(iso):
    try:
        d = dt.date.fromisoformat(str(iso)[:10])
        return "%02d.%02d" % (d.day, d.month)
    except Exception:  # noqa: BLE001
        return ""


def _exc(exclude):
    if not exclude:
        return set()
    if isinstance(exclude, str):
        return {exclude}
    return set(exclude)


def hot_lines(top=4, exclude=()):
    """Готовые строки «направление — от N ₽ — отель — дата» из живого среза."""
    d = hot_slice()
    if not d:
        return [], ""
    exc = _exc(exclude)
    rows = [c for c in d.get("countries", []) if c.get("min") and c.get("name") not in exc]
    rows.sort(key=lambda c: c["min"])
    out, link = [], ""
    for c in rows[:top]:
        o = (c.get("offers") or [{}])[0]
        bits = ["%s — от %s ₽" % (c["name"], _money(c["min"]))]
        det = []
        if o.get("name"):
            det.append(str(o["name"])[:40])
        if o.get("stars"):
            det.append("%s★" % o["stars"])
        if o.get("meal"):
            det.append(str(o["meal"]))
        if o.get("date"):
            det.append("вылет %s" % _ddmm(o["date"]))
        if det:
            bits.append("(%s)" % ", ".join(det))
        out.append(" · ".join(bits))
        if not link:
            for oo in (c.get("offers") or []):
                if oo.get("url"):
                    link = oo["url"]
                    break
    return out, link


def hot_block(exclude=()):
    """Что модель имеет право предлагать, когда направление ещё не выбрано."""
    lines, link = hot_lines(exclude=exclude)
    d = hot_slice()
    cheap_line = ""
    if d:
        ch = [o for o in (d.get("cheap") or []) if (o.get("country") not in _exc(exclude))]
        ch.sort(key=lambda o: o.get("price") or 0)
        if ch:
            o = ch[0]
            cheap_line = "САМОЕ ДЕШЁВОЕ СЕЙЧАС: %s — %s ₽ (%s, %s, %s★, вылет %s)." % (
                o.get("name"), _money(o["price"]), o.get("country"), o.get("region") or "",
                o.get("stars") or "", _ddmm(o.get("date")))
    if not lines and not cheap_line:
        return ""
    head = ("ЛУЧШИЕ ЦЕНЫ СЕЙЧАС (наш живой поиск туроператоров, вылет из Самары, 7 ночей, "
            "2 взрослых; срез обновлён сегодня — эти цифры и отели называть можно):")
    tail = ("Если туристу не подходит это направление — НЕ спрашивай «а куда хотите»: предложи "
            "1–2 строки из списка выше с ценой и датой. "
            "Если говорит «дорого» — начинай с САМОГО ДЕШЁВОГО и НИКОГДА не предлагай вариант "
            "дороже того, что уже назвал.")
    if link:
        tail += " Ссылка на карточку самого дешёвого варианта: %s" % link
    if exclude:
        tail += " Не предлагай: %s — турист это уже смотрел." % ", ".join(sorted(_exc(exclude)))
    body = "\n".join("- " + l for l in lines)
    if cheap_line:
        body += ("\n" if body else "") + cheap_line
    return head + "\n" + body + "\n" + tail


def hot_offers(top=4):
    """Тот же срез, но карточками для виджета: турист видит живые варианты, а не пустой чат."""
    d = hot_slice()
    if not d:
        return []
    out = []
    for c in d.get("countries", []):
        if not c.get("min"):
            continue
        o = (c.get("offers") or [{}])[0]
        out.append({"name": o.get("name") or c["name"], "stars": o.get("stars"),
                    "region": o.get("region") or c["name"], "price_rub": c["min"],
                    "meal": o.get("meal") or "", "photo": o.get("photo") or "",
                    "tour_date": o.get("date") or "", "nights": o.get("nights") or 7,
                    "sea_distance_m": None, "rating": o.get("rating"), "country": c["name"]})
    out.sort(key=lambda x: x["price_rub"] or 0)
    return out[:top]


def hot_offers_cheap(top=4):
    """Самые дешёвые варианты среза — для ответа на «дорого»."""
    d = hot_slice()
    if not d:
        return []
    ch = sorted((d.get("cheap") or []), key=lambda o: o.get("price") or 0)
    out = []
    for o in ch[:top]:
        out.append({"name": o.get("name") or "", "stars": o.get("stars"),
                    "region": o.get("region") or o.get("country") or "",
                    "price_rub": o.get("price"), "meal": o.get("meal") or "",
                    "photo": o.get("photo") or "", "tour_date": o.get("date") or "",
                    "nights": o.get("nights") or 7, "sea_distance_m": None,
                    "rating": o.get("rating")})
    return out


def greet_text():
    """Первое слово бота: живые цены, без анкеты «куда хотите полететь»."""
    lines, link = hot_lines(top=4)
    if lines:
        short = []
        for l in lines[:3]:
            short.append(l.split(" (")[0].rstrip(" ·"))
        txt = ("Здравствуйте! Я Никита, офис FUN&SUN в Самаре 🌴 Сейчас из Самары на 7 ночей "
               "на двоих вот что есть по живым ценам: %s. Что ближе — ОАЭ, Египет или Турция? "
               "Скажу конкретные отели и цену на ваши даты." % "; ".join(short))
        if link:
            txt += " Можно сразу посмотреть: %s" % link
        return txt
    return ("Здравствуйте! Я Никита, офис FUN&SUN в Самаре 🌴 Скажу живые цены на ваши даты — "
            "вылет из Самары или из другого города?")


def offers_for(session, params):
    """Живые варианты с кэшем на 15 минут. Возвращает (список, ошибка)."""
    key = tuple(sorted((k, str(v)) for k, v in params.items()))
    hit = _SEARCH_CACHE.get(session)
    if hit and hit[0] == key and time.time() - hit[1] < _SEARCH_TTL:
        return hit[2], hit[3]
    if OPS not in sys.path:
        sys.path.insert(0, OPS)
    tools = os.path.join(ROOT, "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    try:
        import tv_search  # noqa: E402
        childs = params.get("childs") or ""
        if not childs and params.get("kids_n"):
            childs = ",".join(["7"] * int(params["kids_n"]))   # возраст неизвестен — берём 7 лет, цену помечаем предварительной
        got, err = tv_search.search_tours(
            params["df"], params["dt"], params["nf"], params["nt"], params["adults"],
            childs, params.get("hotels") or "", params["country"], params["dep"], limit=40, poll=6)
    except Exception as e:  # noqa: BLE001
        got, err = [], str(e)[:160]
    got = [h for h in got if (h.get("price_rub") or 0) > 0]
    if params.get("budget"):
        fit = [h for h in got if h["price_rub"] <= params["budget"]]
        got = fit or got
    got.sort(key=lambda h: h["price_rub"])
    _SEARCH_CACHE[session] = (key, time.time(), got, err)
    return got, err


def facts_block(params, offers):
    """Что модель имеет право называть: только эти строки."""
    where = COUNTRY_NAME.get(params["country"], "страна")
    pax = "%d взрослых" % params["adults"]
    if params.get("childs"):
        pax += " + дети %s лет" % params["childs"].replace(",", " и ")
    elif params.get("kids_n"):
        pax += " + %d детей (возраст не назван — считали 7 лет, сумма предварительная)" % params["kids_n"]
    dep_name = CITY_NAME.get(params["dep"], "Самара")
    head = "ЖИВЫЕ ВАРИАНТЫ (наш поиск туроператоров, %s, %s–%s, %d ноч., %s, вылет из %s — " \
           "эти цены и отели называть можно, они настоящие):" % (
               where, params["df"].strftime("%d.%m"), params["dt"].strftime("%d.%m"),
               params["nf"], pax, dep_name)
    if params.get("hotel_name"):
        head = "ТУРИСТ НАЗВАЛ ОТЕЛЬ: %s (он есть в нашей базе, %s). Цены ниже ищутся именно по нему, " \
               "не подменяй его другим отелем.\n" % (params["hotel_name"], where) + head
    if params.get("kids_n") and not params.get("childs"):
        head += "\nВАЖНО: возраст детей не назван. Сумму назови со словом «предварительно» и в конце " \
                "обязательно спроси возраст детей (от него зависит цена)."
    if params.get("named_sum"):
        head += "\nТУРИСТ НАЗВАЛ СВОЮ СУММУ: %s ₽. Если наша выходит дороже — прямо назови разницу и объясни, " \
                "что цена зависит от оператора, отеля и даты вылета." % format(params["named_sum"], ",d").replace(",", " ")
    if not offers:
        return head + "\nнет ни одного предложения. Скажи честно, что по этим условиям сейчас пусто, " \
                       "предложи сдвинуть даты или длительность. ЗАПРЕЩЕНО называть любые цены — даже " \
                       "примерные, «около», «порядка»: у тебя их нет. И запрещено описывать отели, " \
                       "которых нет в списке выше."
    lines = [head]
    for i, h in enumerate(offers[:6], 1):
        parts = ["%d) %s" % (i, h["name"][:46])]
        if h.get("stars"):
            parts.append("%s★" % h["stars"])
        if h.get("region"):
            parts.append(str(h["region"]))
        parts.append("%s ₽ за всех" % _money(h["price_rub"]))
        if h.get("meal"):
            parts.append(str(h["meal"]))
        if h.get("tour_date"):
            parts.append("вылет %s" % h["tour_date"])
        if h.get("nights"):
            parts.append("%s ноч." % h["nights"])
        if h.get("sea_distance_m"):
            parts.append("до моря %s м" % h["sea_distance_m"])
        if h.get("rating"):
            parts.append("оценка %s" % h["rating"])
        desc = (h.get("description") or "").strip()
        if desc:
            parts.append(desc[:110])
        lines.append(" · ".join(parts))
    return "\n".join(lines)


# ---------------------------------------------------------------- служебное
def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


VARIANTS = {
    "couples": "для двоих",
    "family1": "2+1 с ребёнком",
    "family2": "2+2 с детьми",
    "egypt": "цены Египта",
}


def variant_of(raw):
    """Только известные варианты лендинга; остальное — общая страница."""
    v = raw.strip().lower()[:24] if isinstance(raw, str) else ""
    return v if v in VARIANTS else ""


def env(name, *paths):
    """Значение из .env без печати секретов."""
    for path in paths or (ENV_CLIENT,):
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if line.startswith(name + "="):
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            continue
    return os.environ.get(name, "")


def connect():
    con = sqlite3.connect(DB, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def init():
    con = connect()
    con.executescript("""
    CREATE TABLE IF NOT EXISTS sessions (
        id TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        utm TEXT DEFAULT '{}',
        ip_hash TEXT DEFAULT '',
        lead_sent INTEGER DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session TEXT NOT NULL,
        role TEXT NOT NULL,            -- user | assistant
        text TEXT NOT NULL,
        model TEXT DEFAULT '',
        ts TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS msg_session ON messages(session, id);
    CREATE TABLE IF NOT EXISTS price_watch (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        session TEXT DEFAULT '',
        channel TEXT DEFAULT 'site',        -- site | tg | max | vk
        name TEXT DEFAULT '',
        phone TEXT DEFAULT '',
        hotel_slug TEXT DEFAULT '',
        hotel_name TEXT DEFAULT '',
        hotel_id INTEGER DEFAULT 0,
        nights INTEGER DEFAULT 7,
        pax TEXT DEFAULT '',
        price_at INTEGER DEFAULT 0,         -- цена на момент подписки, ₽ за всех
        utm TEXT DEFAULT '{}',
        date_from TEXT DEFAULT '',          -- дата вылета, на которую ловим цену
        status TEXT DEFAULT 'active',       -- active | stopped | done
        best_price INTEGER DEFAULT 0,
        best_at TEXT DEFAULT '',
        last_checked_at TEXT DEFAULT '',
        notified_at TEXT DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS watch_hotel ON price_watch(hotel_id, nights);
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session TEXT NOT NULL,
        name TEXT NOT NULL,
        ts TEXT NOT NULL,
        page TEXT DEFAULT '',
        target TEXT DEFAULT '',
        value TEXT DEFAULT '',
        utm TEXT DEFAULT '{}',
        device TEXT DEFAULT '',
        referrer TEXT DEFAULT '',
        ms_on_page INTEGER DEFAULT 0,
        site TEXT DEFAULT 'funsun'
    );
    CREATE INDEX IF NOT EXISTS ev_session ON events(session, id);
    CREATE INDEX IF NOT EXISTS ev_name ON events(name, ts);
    CREATE TABLE IF NOT EXISTS subscribers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        session TEXT DEFAULT '',
        phone TEXT NOT NULL UNIQUE,
        name TEXT DEFAULT '',
        want_watch INTEGER DEFAULT 1,      -- подписка на цену
        want_journal INTEGER DEFAULT 1,    -- еженедельный журнал
        status TEXT DEFAULT 'active',      -- active | unsubscribed
        source TEXT DEFAULT 'chat',
        note TEXT DEFAULT '',
        last_journal_at TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS greet_seen (
        session TEXT PRIMARY KEY,
        greeted_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS chat_state (
        session TEXT PRIMARY KEY,
        last_price INTEGER DEFAULT 0,
        last_country TEXT DEFAULT '',
        updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS proactive (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session TEXT NOT NULL,
        created_at TEXT NOT NULL,
        triggered_by TEXT DEFAULT '',
        seconds_idle INTEGER DEFAULT 0,
        text TEXT DEFAULT '',
        reply TEXT DEFAULT '',
        replied_at TEXT DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS pro_session ON proactive(session, id);
    CREATE TABLE IF NOT EXISTS leads (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session TEXT NOT NULL,
        name TEXT NOT NULL,
        phone TEXT NOT NULL,
        want TEXT DEFAULT '',
        utm TEXT DEFAULT '{}',
        transcript TEXT DEFAULT '',
        status TEXT DEFAULT 'pending',  -- pending | sent
        uon_id TEXT DEFAULT '',
        uon_error TEXT DEFAULT '',
        created_at TEXT NOT NULL,
        pushed_at TEXT DEFAULT ''
    );
    """)
    # вариант лендинга (?v=couples|family1|family2|egypt) — колонки добавляем к живых базам
    for tbl in ("sessions", "leads"):
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({tbl})")]
        if "variant" not in cols:
            con.execute(f"ALTER TABLE {tbl} ADD COLUMN variant TEXT DEFAULT ''")
    # контроль цены: дату вылета добавили позже — дописываем к живым базам
    wcols = [r[1] for r in con.execute("PRAGMA table_info(price_watch)")]
    if "date_from" not in wcols:
        con.execute("ALTER TABLE price_watch ADD COLUMN date_from TEXT DEFAULT ''")
    con.commit()
    con.close()


_TAG = re.compile(r"<[^>]{0,400}>")
# U-ON не хранит эмодзи (превращает в «?»): в примечание к заявке они не нужны
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u2B00-\u2BFF]+")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean(text, limit=MAX_TEXT):
    """Убираем разметку и управляющие символы: в базу и в модель идёт только текст."""
    if not isinstance(text, str):
        return ""
    text = _CTRL.sub(" ", text)
    text = _TAG.sub(" ", text)
    text = text.replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()[:limit]


def sid(raw):
    s = re.sub(r"[^A-Za-z0-9_-]", "", str(raw or ""))[:64]
    return s or ""


def ip_of(request):
    fwd = request.headers.get("x-real-ip") or ""
    if fwd:
        return fwd.strip()
    xff = request.headers.get("x-forwarded-for") or ""
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "?"


def ip_hash(ip):
    return hashlib.sha256(("fs:" + ip).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- лимиты
class Limiter:
    """Скользящее окно в памяти процесса: 20 запросов в минуту на адрес.

    nginx за /api/ даёт izzi_api 30r/s — это защита от залпов, не от болтовни;
    поэтому частоту держим здесь, а в nginx-конфиг для владельца положен готовый
    location с зоной izzi_fstravel (правится только root, см. ops/nginx_fstravel.conf).
    """

    def __init__(self):
        self.hits = {}
        self.lock = threading.Lock()

    def allow(self, key, limit, window):
        t = time.time()
        with self.lock:
            q = self.hits.setdefault(key, deque())
            while q and t - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(t)
            if len(self.hits) > 5000:
                for k in [k for k, v in self.hits.items() if not v]:
                    self.hits.pop(k, None)
            return True


LIMITER = Limiter()


# ---------------------------------------------------------------- модель
def _strip_subtail(text):
    """Хвост «оставьте телефон» в истории не оставляем: иначе модель копирует его каждый ход."""
    t = text or ""
    i = t.find(SUB_TAIL[:40])
    return (t[:i].rstrip() if i > 0 else t)


def _history(con, session):
    rows = con.execute(
        "SELECT role, text FROM messages WHERE session=? ORDER BY id DESC LIMIT ?",
        (session, CONTEXT_MSGS)).fetchall()
    return [{"role": r["role"], "content": _strip_subtail(r["text"])}
            for r in reversed(rows)]


def ask_yandex(msgs, system=SYSTEM):
    """YandexGPT через существующий ops/yandex_ai.py (мультитёрн)."""
    if OPS not in sys.path:
        sys.path.insert(0, OPS)
    import yandex_ai  # noqa: E402

    if hasattr(yandex_ai, "chat_multi"):
        return yandex_ai.chat_multi(msgs, system=system, max_tokens=350, temperature=0.55)
    # старый yandex_ai без мультитёрна: склеиваем историю в один промпт
    lines = []
    for m in msgs:
        who = "Клиент" if m["role"] == "user" else "Никита (бот)"
        lines.append(f"{who}: {m['content']}")
    return yandex_ai.chat("\n".join(lines), system=system, max_tokens=350,
                          temperature=0.55, mask=False)


def ask_deepseek(msgs, system=SYSTEM):
    """Резерв: DeepSeek. Прямой выход из РФ закрыт — пробуем напрямую, потом privoxy."""
    key = env("DEEPSEEK_API_KEY")
    if not key:
        raise RuntimeError("нет DEEPSEEK_API_KEY")
    body = json.dumps({
        "model": "deepseek-chat",
        "messages": [{"role": "system", "content": system}] + msgs,
        "max_tokens": 350, "temperature": 0.55,
    }).encode()
    last = None
    for handlers in ([], [urllib.request.ProxyHandler({"https": DEEPSEEK_PROXY, "http": DEEPSEEK_PROXY})]):
        opener = urllib.request.build_opener(*handlers)
        req = urllib.request.Request(DEEPSEEK_URL, data=body, headers={
            "Content-Type": "application/json", "Authorization": "Bearer " + key})
        try:
            with opener.open(req, timeout=60) as r:
                data = json.loads(r.read())
            txt = (data["choices"][0]["message"].get("content") or "").strip()
            if txt:
                return txt
            last = "пустой ответ"
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {str(e)[:120]}"
    raise RuntimeError(last or "DeepSeek не ответил")


REFUSE_RE = re.compile(r"(дорог|не потян|подума|не готов|позже|посоветова|с женой|с мужем|"
                        r"надо подожд|не сейчас|высоковато|накладно|пока смотр|не решил)", re.I)


def watch_hint(text):
    """Клиент колеблется — напоминаем модели про главный приём: контроль цены."""
    if REFUSE_RE.search(text or ""):
        return ("\n\nКЛИЕНТ ГОВОРИТ, ЧТО ДОРОГО ИЛИ НЕ ГОТОВ. Обязательно предложи своими словами "
                "контроль цены: «давайте я послежу за ценой и напишу вам, если станет дешевле — от вас "
                "ничего не нужно, только телефон». Не дави на покупку. Как только он согласится и даст "
                "телефон — добавь последней строкой [[WATCH name=ИМЯ phone=НОМЕР]].")
    return ""


def reply_for(con, session):
    """Ответ модели по истории сессии. Возвращает (текст, чем ответили, варианты)."""
    msgs = _history(con, session)
    user_texts = [m["content"] for m in msgs if m["role"] == "user"]
    params = chat_params(user_texts)
    hint = watch_hint(user_texts[-1] if user_texts else "")
    offers, system = [], SYSTEM
    if params:
        offers, _err = offers_for(session, params)
        system = SYSTEM + "\n\n" + facts_block(params, offers)
        # сравнение по длительности: на другом сроке часто дешевле — показываем оба варианта
        if params["nf"] != 7 and offers:
            alt = dict(params)
            alt["nf"], alt["nt"] = 7, 7
            alt_offers, _e2 = offers_for(session + "|7", alt)
            alt_offers = [h for h in alt_offers if (h.get("price_rub") or 0) > 0]
            if alt_offers and alt_offers[0]["price_rub"] < offers[0]["price_rub"]:
                merged = sorted(offers + alt_offers, key=lambda h: h["price_rub"])
                system = SYSTEM + "\n\n" + facts_block(params, merged)
                system += ("\nВНИМАНИЕ: турист просил %d ночей, но на 7 ночей выходит дешевле — "
                           "скажи это прямо и предложи как выгодный вариант." % params["nf"])
                offers = merged
    low_last = (user_texts[-1].lower() if user_texts else "")
    switch = any(w in low_last for w in ("не интересно", "не хочу", "не то", "дорого",
                                         "не подходит", "другое направление", "другая страна"))
    cheap_intent = any(w in low_last for w in ("дорого", "дороговато", "дешевле",
                                               "не по карману", "дешевый", "подешевле"))
    if cheap_intent:
        # «дорого» — значит дешевле ТОГО, что уже назвали. Иначе это не помощь, а тот же ценник.
        ref = last_price(con, session)
        pool = [o for o in offers if (o.get("price_rub") or 0) > 0] if params else []
        if ref:
            pool = [o for o in pool if int(o["price_rub"]) < ref]
        if pool:
            pool.sort(key=lambda o: o["price_rub"])
            o = pool[0]
            where = COUNTRY_NAME.get(params["country"], "") if params else ""
            txt = ("%sдешевле всего на ваши даты: %s — %s, %s★, %s, вылет %s, %s ₽ за двоих. "
                   "Цены живые, смотрю по всем операторам. Посмотреть этот вариант подробнее?"
                   % ("По направлению «%s» " % where if where else "", o.get("name") or "",
                      o.get("region") or "", o.get("stars") or "-", o.get("meal") or "-",
                      _ddmm(o.get("tour_date")), _money(o["price_rub"])))
            g = [x for x in (hot_slice() or {}).get("cheap", []) if (x.get("price") or 0) > 0]
            g = [x for x in g if not ref or int(x["price"]) < ref]
            g.sort(key=lambda x: x["price"])
            if g and g[0]["price"] < (o.get("price_rub") or 0) * 0.9:
                txt += (" Если готовы сменить направление — дешевле всего сейчас %s: %s ₽, "
                        "%s, вылет %s." % (g[0].get("country"), _money(g[0]["price"]),
                                           g[0].get("name") or "", _ddmm(g[0].get("date"))))
            return clean(txt, MAX_REPLY), "шаблон-срез", pool[:4], params
        co = [o for o in hot_offers_cheap(10)
              if not ref or int(o.get("price_rub") or 0) < ref]
        if co:
            bits = []
            for i, o in enumerate(co[:2]):
                bits.append("%s%s — %s, %s★, %s, вылет %s, %s ₽" % (
                    "" if i == 0 else "или ",
                    o["name"], o["region"], o.get("stars") or "-",
                    o.get("meal") or "-", _ddmm(o.get("tour_date")), _money(o["price_rub"])))
            txt = ("Ниже %s на эти даты из Самары сейчас есть: %s. "
                   "Цены живые, смотрю их по всем операторам. Посмотреть подробнее первый?"
                   % (_money(ref) if ref else "этого", "; ".join(bits)))
            return clean(txt, MAX_REPLY), "шаблон-срез", co[:2], params
        # дешевле названного нет — говорим как есть, без подмены дорогим вариантом
        txt = ("Дешевле %s по этим датам из Самары сейчас нет — это честный минимум, "
               "выдумывать не буду. Проверю по датам: на другой вылет или на 5 ночей вместо 7 "
               "обычно выходит меньше — назвать, что получится, или оставить эти даты?"
               % (_money(ref) if ref else "этого"))
        return clean(txt, MAX_REPLY), "шаблон-срез", [], params
    if not params:
        names = [c.get("name") for c in ((hot_slice() or {}).get("countries") or []) if c.get("name")]
        bots = [m["content"] for m in msgs if m["role"] == "assistant"]
        said = [n for n in names if bots and n[:4].lower() in bots[-1].lower()]
        hb = hot_block(exclude=said)
        if hb:
            system += "\n\n" + hb
        offers = [o for o in hot_offers(8) if o.get("country") not in said] or hot_offers()
    elif switch:
        names = [c.get("name") for c in ((hot_slice() or {}).get("countries") or []) if c.get("name")]
        bots = [m["content"] for m in msgs if m["role"] == "assistant"]
        said = [n for n in names if bots and n[:4].lower() in bots[-1].lower()]
        skip = said or [COUNTRY_NAME.get(params["country"], "")]
        skip = [x for x in skip if x]
        hb = hot_block(exclude=skip)
        if hb:
            system += "\n\n" + hb
            named_now = any(n[:4].lower() in low_last.lower() for n in
                            [c.get("name") for c in ((hot_slice() or {}).get("countries") or []) if c.get("name")])
            alt = [o for o in hot_offers(6) if o.get("country") not in skip]
            ref = last_price(con, session)
            if ref and alt:
                cheap_alt = [o for o in alt if int(o.get("price_rub") or 0) <= ref]
                if cheap_alt:
                    alt = cheap_alt
                else:
                    # дешевле названного нет: берём ближайший по цене и говорим о разнице вслух
                    alt.sort(key=lambda o: int(o.get("price_rub") or 0))
                    alt = alt[:1]
                    system += ("\nВНИМАНИЕ: дешевле %s вариантов нет. Если называешь вариант дороже, "
                               "скажи прямо, на сколько дороже и почему — другая страна или другие даты. "
                               "Не делай вид, что это дешевле." % _money(ref))
            if alt and not named_now:
                offers = alt
            system += ("\nВНИМАНИЕ: турист сказал, что это не то. Не переспрашивай — назови "
                       "1–2 варианта из блока ЛУЧШИЕ ЦЕНЫ СЕЙЧАС с ценой и давай ссылку на карточку.")
    _p2 = (chat_params([low_last]) or {}) if low_last else {}
    want = COUNTRY_NAME.get(_p2.get("country") or "", "")
    if want and isinstance(offers, list) and len(offers) > 1:
        def _key(o):
            reg = (o.get("region") or "") + " " + (o.get("name") or "")
            return (0 if want and (want[:4].lower() in reg.lower()) else 1, o.get("price_rub") or 0)
        offers = sorted(offers, key=_key)
    system += hint
    try:
        return clean(ask_yandex(msgs, system), MAX_REPLY), "yandexgpt-5.1", offers, params
    except Exception as e:  # noqa: BLE001
        y_err = str(e)[:160]
    try:
        return clean(ask_deepseek(msgs, system), MAX_REPLY), "deepseek-chat", offers, params
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"yandex: {y_err}; deepseek: {str(e)[:160]}")


# ---------------------------------------------------------------- U-ON
def looks_like_test(session: str, name: str, phone: str, utm: dict) -> bool:
    """Похоже ли на проверку, а не на живого туриста.

    Тестовые прогоны (наши проверки визора, проверка Новы, локальные стенды) не должны
    попадать в U-ON: менеджеры получают фальшивые заявки и звонят по ним.
    """
    s = (session or "").lower()
    n = (name or "").lower()
    p = re.sub(r"\D", "", phone or "")
    u = json.dumps(utm or {}, ensure_ascii=False).lower()
    if s.startswith("nova-probe") or s.startswith("test") or s.startswith("probe"):
        return True
    if any(w in n for w in ("тест", "test", "проверк", "проверка", "probe")):
        return True
    if any(h in u for h in ("127.0.0.1", "localhost", "test_visor", "test_mobile")):
        return True
    # телефоны-заглушки наших проверок
    if p.startswith("9000001") or p.startswith("79001112233") or p == "9000000000":
        return True
    return False


def uon_create(note, source, id_internal):
    """Создание заявки в U-ON тем же контрактом, что ops/crm_uon_push.py."""
    key = env("UON_API_KEY")
    if not key:
        return None, "нет UON_API_KEY"
    data = {"r_id_internal": id_internal, "source": source, "note": note}
    manager = env("UON_MANAGER_ID")
    if manager:
        data["r_u_id"] = manager
    body = urllib.parse.urlencode(data).encode()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(UON_URL.format(key=key), data=body)
    try:
        resp = json.loads(opener.open(req, timeout=25).read())
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}: {e.read()[:150]!r}"
    except Exception as e:  # noqa: BLE001
        return None, str(e)[:160]
    if not isinstance(resp, dict):
        return None, f"непонятный ответ: {str(resp)[:120]}"
    lead_id = resp.get("id") or resp.get("lead_id")
    if not lead_id and isinstance(resp.get("data"), (dict, list)):
        block = resp["data"]
        if isinstance(block, dict):
            lead_id = block.get("id") or block.get("lead_id")
        elif block and isinstance(block[0], dict):
            lead_id = block[0].get("id")
    if not lead_id:
        return None, f"без номера заявки: {str(resp)[:120]}"
    return str(lead_id), ""


def transcript(con, session):
    rows = con.execute(
        "SELECT role, text, ts FROM messages WHERE session=? ORDER BY id", (session,)).fetchall()
    out = []
    for r in rows:
        who = "Клиент" if r["role"] == "user" else "Никита (бот)"
        stamp = (r["ts"] or "")[5:16]
        line = _EMOJI.sub("", r["text"]).replace("  ", " ").strip()
        out.append(f"[{stamp}] {who}: {line}")
    return "\n".join(out)


def push_pending(limit=10):
    """Досылка заявок, которые не ушли в U-ON (вызывать из ops/crm_uon_push.py или кроном)."""
    con = connect()
    rows = con.execute("SELECT * FROM leads WHERE status='pending' ORDER BY id LIMIT ?", (limit,)).fetchall()
    done = 0
    for r in rows:
        utm = json.loads(r["utm"] or "{}")
        src = "Авито-тест: %s/%s" % (utm.get("utm_source") or "без_utm", utm.get("utm_campaign") or "без_кампании")
        uon_id, err = uon_create(_note(r), src, "FS-" + r["session"][:8])
        if uon_id:
            con.execute("UPDATE leads SET status='sent', uon_id=?, uon_error='', pushed_at=? WHERE id=?",
                        (uon_id, now(), r["id"]))
            done += 1
        else:
            con.execute("UPDATE leads SET uon_error=? WHERE id=?", (str(err)[:300], r["id"]))
        con.commit()
    con.close()
    return done


def _note(r):
    utm = json.loads(r["utm"] or "{}")
    variant = ""
    try:
        variant = r["variant"] or ""
    except (IndexError, KeyError):
        variant = ""
    head = "\n".join(x for x in [
        "Заявка с лендинга FUN&SUN (офис, чат помощника).",
        f"Имя: {r['name']}",
        f"Телефон: {r['phone']}",
        f"Хочет: {r['want'] or '-'}",
        f"Вариант страницы: {VARIANTS.get(variant, 'общий')}",
        "Источник: Сайт FUN&SUN: %s/%s" % (utm.get("utm_source") or "без_utm",
                                            utm.get("utm_campaign") or "без_кампании"),
        f"Сессия: {r['session']}",
        f"Создана: {r['created_at']}",
        "--- переписка ---",
    ])
    return head + "\n" + (r["transcript"] or "(переписки нет)")


_WATCH_MARK = re.compile(r"\[\[\s*WATCH[^\]]{0,240}\]\]", re.I)
_PHONE_RE = re.compile(r"\+?\d[\d\-\s()]{9,20}")
AGREE_RE = re.compile(r"(следи|слежк|контрол\w* цены|напиши\w* (?:мне )?если|будет дешевле|"
                      r"постав\w* на контроль|отслежива)", re.I)


def _mark_value(mark, key):
    m = re.search(key + r"\s*=\s*([^\s\]|]+)", mark or "", re.I)
    return m.group(1).strip() if m else ""


def _phone_from(text):
    """Первый нормальный номер из строки: 10+ цифр."""
    for m in _PHONE_RE.finditer(text or ""):
        digits = re.sub(r"\D", "", m.group(0))
        if len(digits) == 11 and digits.startswith("8"):   # 8 927 ... → +7 927 ...
            digits = "7" + digits[1:]
        if 10 <= len(digits) <= 15:
            return ("+" + digits) if digits.startswith("7") else digits
    return ""


SUB_TAIL = ("Оставьте номер телефона — сразу покажу полный список по вашим датам. И бесплатно подпишу "
            "на цену: проверяю её каждый день, и если подешевеет — вам напишет менеджер. Плюс раз в "
            "неделю журнал: что подорожало и где сейчас горящие.")
SUB_OK = ("\n\nПодписку поставил: цену проверяю каждый день, если подешевеет — напишет вам менеджер. "
          "Журнал выходит по понедельникам.")


_CHAT_STATE_OK = {"ready": False}


def _chat_state_ready(con):
    """Таблица состояния чата есть даже в старой базе (догоняющая миграция)."""
    if _CHAT_STATE_OK["ready"]:
        return
    try:
        con.execute("CREATE TABLE IF NOT EXISTS chat_state (session TEXT PRIMARY KEY,"
                    " last_price INTEGER DEFAULT 0, last_country TEXT DEFAULT '',"
                    " ask_n INTEGER DEFAULT 0,"
                    " updated_at TEXT NOT NULL)")
        con.commit()
        try:
            con.execute("ALTER TABLE chat_state ADD COLUMN ask_n INTEGER DEFAULT 0")
            con.commit()
        except sqlite3.Error:
            pass
        _CHAT_STATE_OK["ready"] = True
    except sqlite3.Error:
        pass


def last_price(con, session):
    """Цена, которую туристу уже называли: от неё считаем, что значит «дорого»."""
    _chat_state_ready(con)
    try:
        r = con.execute("SELECT last_price FROM chat_state WHERE session=?", (session,)).fetchone()
        return int((r["last_price"] if r else 0) or 0)
    except (sqlite3.Error, TypeError):
        return 0


def st_set(con, session, offers):
    """Запомнить верхнюю цену и направление из того, что реально показали."""
    _chat_state_ready(con)
    shown = [o for o in (offers or []) if (o.get("price_rub") or 0) > 0]
    if not shown:
        return
    top = min(int(o["price_rub"]) for o in shown)
    country = shown[0].get("country") or ""
    try:
        con.execute("INSERT INTO chat_state(session, last_price, last_country, updated_at)"
                    " VALUES(?,?,?,?) ON CONFLICT(session) DO UPDATE SET"
                    " last_price=excluded.last_price, last_country=excluded.last_country,"
                    " updated_at=excluded.updated_at", (session, top, country, now()))
        con.commit()
    except sqlite3.Error:
        pass


def price_note(reply, offers, ref):
    """Если показываем дороже уже названного — говорим разницу вслух, а не делаем вид."""
    if not ref or not reply:
        return reply
    prices = [int(o.get("price_rub") or 0) for o in (offers or []) if (o.get("price_rub") or 0) > 0]
    if not prices:
        return reply
    low = min(prices)
    if low <= ref:
        return reply
    if _money(ref) in reply:          # модель уже сказала про прежнюю цену — не дублируем
        return reply
    cheapest = min((o for o in offers or [] if (o.get("price_rub") or 0) > 0),
                   key=lambda o: int(o["price_rub"]), default={})
    name = (cheapest.get("name") or "").strip() or "ближайший вариант"
    if name.lower() in reply.lower():          # модель уже назвала этот вариант — не повторяем
        return reply
    return reply.rstrip() + (" Честно: ближайшее на эти даты — %s, %s ₽, это на %s дороже, "
                             "чем %s. Цены живые, не подгоняю." % (name, _money(low),
                                                                   _money(low - ref), _money(ref)))


def sub_ask(con, session):
    """Пора ли снова просить телефон: 1-й и 2-й раз, дальше — каждый третий ход, не каждый."""
    _chat_state_ready(con)
    try:
        con.execute("INSERT INTO chat_state(session, updated_at, ask_n) VALUES(?,?,1)"
                    " ON CONFLICT(session) DO UPDATE SET ask_n=coalesce(chat_state.ask_n,0)+1,"
                    " updated_at=excluded.updated_at", (session, now()))
        con.commit()
        r = con.execute("SELECT ask_n FROM chat_state WHERE session=?", (session,)).fetchone()
        n = int((r[0] if r else 1) or 1)
    except sqlite3.Error:
        return False
    return n <= 2 or n % 3 == 0


def sub_phone(con, session):
    """Телефон, который человек уже оставил в этой сессии (значит список можно давать полный)."""
    try:
        r = con.execute("SELECT phone FROM subscribers WHERE session=? AND status='active'"
                        " ORDER BY id DESC LIMIT 1", (session,)).fetchone()
        return (r["phone"] if r else "") or ""
    except sqlite3.Error:
        return ""


def sub_upsert(con, phone, name, session, note=""):
    """Подписка: контроль цены + журнал. True — если человек подписался впервые."""
    ts = now()
    row = con.execute("SELECT id FROM subscribers WHERE phone=?", (phone,)).fetchone()
    if row:
        con.execute("UPDATE subscribers SET session=?, updated_at=?,"
                    " name=CASE WHEN ?<>'' THEN ? ELSE name END WHERE id=?",
                    (session, ts, name, name, row["id"]))
        con.commit()
        return False
    con.execute("INSERT INTO subscribers(created_at, updated_at, session, phone, name, want_watch,"
                " want_journal, status, source, note) VALUES(?,?,?,?,?,1,1,'active','chat',?)",
                (ts, ts, session, phone, name, (note or "")[:300]))
    con.commit()
    return True


NAME_RE = re.compile(r"(?:меня зовут|имя|это)\s+([А-ЯЁA-Z][а-яёa-z\-]{1,20})", re.I)


def _name_from(text):
    """Имя, если человек сам его назвал: «меня зовут Дмитрий»."""
    m = NAME_RE.search(text or "")
    if not m:
        return ""
    name = m.group(1).strip().capitalize()
    return "" if name.lower() in {"это", "меня", "вас", "не"} else name


def tg_send(text):
    """Короткое сообщение менеджеру в Telegram. Сбой не ломает диалог."""
    tok = env("TELEGRAM_BOT_TOKEN", ENV_MAIN)
    chats = [c.strip() for c in (env("FS_NOTIFY_CHATS", ENV_MAIN) or "223028401").split(",") if c.strip()]
    if not tok or not chats:
        return False
    proxy = urllib.request.ProxyHandler({"https": DEEPSEEK_PROXY, "http": DEEPSEEK_PROXY})
    opener = urllib.request.build_opener(proxy)
    ok = False
    for chat in chats:
        body = urllib.parse.urlencode({"chat_id": chat, "text": text,
                                       "disable_web_page_preview": "true"}).encode()
        try:
            res = json.loads(opener.open(urllib.request.Request(
                f"https://api.telegram.org/bot{tok}/sendMessage", data=body), timeout=15).read())
            ok = ok or bool(res.get("ok"))
        except Exception:  # noqa: BLE001
            continue
    return ok


def pax_key(params):
    """Состав туристов строкой базы: 2AD, 2AD+1CHD, 2AD+2CHD."""
    adults = int(params.get("adults") or 2)
    childs = [c for c in str(params.get("childs") or "").split(",") if c.strip()]
    if not childs and params.get("kids_n"):
        childs = ["7"] * int(params["kids_n"])
    return "%dAD" % adults + ("+%dCHD" % len(childs) if childs else "")


def hotel_by_offer(con, offer):
    """Наш отель по предложению поиска: по id оператора, иначе по имени."""
    if not offer:
        return 0, "", ""
    ext = offer.get("hotel_id")
    if ext:
        row = con.execute("SELECT id, slug, name FROM hotels WHERE sletat_hotel_id=? OR tv_hotel_id=?"
                          " LIMIT 1", (ext, ext)).fetchone()
        if row:
            return row["id"], row["slug"], row["name"]
    name = (offer.get("name") or "").strip()
    if name:
        row = con.execute("SELECT id, slug, name FROM hotels WHERE name LIKE ? LIMIT 1",
                          (name[:30] + "%",)).fetchone()
        if row:
            return row["id"], row["slug"], row["name"]
    return 0, "", name


def watch_from_chat(session, phone, offers, params, channel="site", client_name=""):
    """Подписка на цену прямо из диалога: отель и дата — из последнего показанного варианта.

    Возвращает строку-описание для менеджера или '' если не из чего собирать.
    """
    params = params or {}
    offer = (offers or [None])[0]
    date_from = ""
    try:
        date_from = params["df"].isoformat()
    except Exception:  # noqa: BLE001
        date_from = ""
    nights = int(params.get("nf") or TOUR_NIGHTS)
    pax = pax_key(params)
    price = int((offer or {}).get("price_rub") or 0)
    hotel_id, slug, name = 0, "", ""
    try:
        pc = sqlite3.connect(PLATFORM_DB, timeout=15)
        pc.row_factory = sqlite3.Row
        hotel_id, slug, name = hotel_by_offer(pc, offer)
        pc.close()
    except Exception:  # noqa: BLE001
        pass

    con = connect()
    try:
        row = con.execute(
            "SELECT id FROM price_watch WHERE phone=? AND session=? AND status='active'"
            " ORDER BY id DESC LIMIT 1", (phone, session)).fetchone()
        if row:
            con.execute("UPDATE price_watch SET created_at=?, hotel_slug=?, hotel_name=?, hotel_id=?,"
                        " nights=?, pax=?, price_at=?, date_from=?, channel=?, name=? WHERE id=?",
                        (now(), slug, name, hotel_id, nights, pax, price, date_from, channel,
                         client_name[:60], row["id"]))
            wid = row["id"]
        else:
            cur = con.execute(
                "INSERT INTO price_watch(created_at, session, channel, name, phone, hotel_slug,"
                " hotel_name, hotel_id, nights, pax, price_at, utm, date_from)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (now(), session, channel, client_name[:60], phone, slug, name, hotel_id, nights, pax, price,
                 "{}", date_from))
            wid = cur.lastrowid
        con.commit()
    finally:
        con.close()

    lines = ["🎯 Клиент не готов покупать — взял цену на контроль",
             f"Клиент: {client_name or 'имя не назвал'} · {phone}",
             f"Отель: {name or 'не распознан'}",
             f"Дата вылета: {date_from or 'не выбрана'} · {nights} ноч. · {pax}"]
    if price:
        lines.append(f"Цена сегодня: {_money(price)} ₽")
    lines.append(f"Подписка #{wid}. Проверяю каждый день и напишу, если подешевеет.")
    tg_send("\n".join(lines))
    return name or slug or "отель не распознан"


def notify_lead(row, uon_id="", err=""):
    """Сигнал менеджеру в Telegram. Сбой уведомления заявку не ломает."""
    tok = env("TELEGRAM_BOT_TOKEN", ENV_MAIN)
    chats = [c.strip() for c in (env("FS_NOTIFY_CHATS", ENV_MAIN) or "223028401").split(",") if c.strip()]
    if not tok or not chats:
        return False
    utm = json.loads(row["utm"] or "{}")
    try:
        variant = row["variant"] or ""
    except (IndexError, KeyError):
        variant = ""
    marks = "/".join(str(x) for x in
                     [utm.get("utm_source"), utm.get("utm_medium"), utm.get("utm_campaign")] if x) or "без меток"
    lines = [
        "🔔 Заявка с лендинга FUN&SUN",
        f"Имя: {row['name']}",
        f"Телефон: {row['phone']}",
        f"Хочет: {row['want'] or '-'}",
        f"Вариант: {VARIANTS.get(variant, 'общий')}",
        f"Метки: {marks}",
        "U-ON: " + (("№" + str(uon_id)) if uon_id else ("НЕ ушла: " + str(err or "-")[:120])),
    ]
    text = "\n".join(lines)
    proxy = urllib.request.ProxyHandler({"https": DEEPSEEK_PROXY, "http": DEEPSEEK_PROXY})
    ok = False
    for chat in chats:
        body = urllib.parse.urlencode({"chat_id": chat, "text": text,
                                       "disable_web_page_preview": "true"}).encode()
        try:
            opener = urllib.request.build_opener(proxy)
            res = json.loads(opener.open(urllib.request.Request(
                f"https://api.telegram.org/bot{tok}/sendMessage", data=body), timeout=15).read())
            ok = ok or bool(res.get("ok"))
        except Exception:  # noqa: BLE001
            continue
    return ok


# ---------------------------------------------------------------- маршруты
def _json(payload, code=200):
    return JSONResponse(payload, status_code=code)


SUGGEST_MAP = [
    (("имя", "зовут", "как вас"), ["Записала, спасибо! Напишу по имени", "Просто хочу узнать цены"]),
    (("дата", "когда", "вылет", "числ"), ["Только смотрю, ещё не решил", "Нужно в этом месяце"]),
    (("бюджет", "стоит", "цена", "руб"), ["До 100 тысяч на двоих", "Покажите лучшее за эти деньги"]),
    (("страна", "куда", "направлен"), ["ОАЭ", "Египет", "Таиланд"]),
    (("оставьте", "телефон", "перезвон", "виктор"), ["Оставить телефон", "Напишите сюда, в чате"]),
]


def suggest_next(reply: str, client_text: str = "") -> list:
    """Короткие кнопки под ответом: чтобы человеку не писать с нуля."""
    low = (reply or "").lower()
    for keys, items in SUGGEST_MAP:
        if any(k in low for k in keys):
            return items
    return ["Да, интересно", "Подберите вариант", "Пока просто смотрю"]


@router.post("/api/fstravel/chat")
async def fs_chat(request: Request):
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "нужен JSON")
    if not isinstance(data, dict):
        raise HTTPException(400, "нужен объект JSON")
    if not LIMITER.allow("chat:" + ip_hash(ip_of(request)), *RATE_CHAT):
        return _json({"reply": "", "error": "слишком часто — подождите минуту"}, 429)
    session = sid(data.get("session"))
    if not session:
        raise HTTPException(400, "нужен session")
    raw = data.get("text")
    if not isinstance(raw, str) or len(raw) > MAX_TEXT:
        raise HTTPException(400, f"сообщение длиннее {MAX_TEXT} символов")
    text = clean(raw)
    if len(text) < 1:
        raise HTTPException(400, "пустое сообщение")
    utm = data.get("utm") if isinstance(data.get("utm"), dict) else {}
    variant = variant_of(data.get("variant"))

    con = connect()
    try:
        con.execute(
            "INSERT INTO sessions(id, created_at, updated_at, utm, ip_hash, variant) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at, utm=excluded.utm,"
            " variant=CASE WHEN excluded.variant<>'' THEN excluded.variant ELSE sessions.variant END",
            (session, now(), now(), json.dumps(utm, ensure_ascii=False), ip_hash(ip_of(request)), variant))
        prev = con.execute("SELECT text FROM messages WHERE session=? AND role='assistant'"
                           " ORDER BY id DESC LIMIT 1", (session,)).fetchone()
        prev_offer = bool(prev and re.search(r"послеж|контрол\w* цен|следить за ценой|отслеж|"
                                            r"подпиш|подписк|оставьте номер|номер телефона",
                                            prev["text"] or "", re.I))
        con.execute("INSERT INTO messages(session, role, text, ts) VALUES(?,?,?,?)",
                    (session, "user", text, now()))
        con.commit()
        try:
            reply, model, offers, params = reply_for(con, session)
        except RuntimeError as e:
            # модель не ответила — не выдумываем: 503, клиент повторит
            con.execute("DELETE FROM messages WHERE session=? AND id=(SELECT MAX(id) FROM messages WHERE session=? AND role='user')",
                        (session, session))
            con.commit()
            return _json({"reply": "", "error": "модель не отвечает", "detail": str(e)[:200]}, 503)
        # «ок, последите за ценой» — ставим подписку сами, кнопка не нужна
        phone = ""
        named = _name_from(text)
        if reply:
            mark = _WATCH_MARK.search(reply)
            phone = _phone_from(mark.group(0)) if mark else ""
            who = _mark_value(mark.group(0), "name") if mark else named
            if mark:
                reply = _WATCH_MARK.sub("", reply).strip()
            if not phone and AGREE_RE.search(text):
                phone = _phone_from(text)
            if not phone and prev_offer:
                # бот уже предложил контроль цены, а человек просто прислал номер — это согласие
                phone = _phone_from(text)
            if not phone:
                # номер в сообщении — сам по себе согласие: человек хочет, чтобы ему написали
                phone = _phone_from(text)
            if phone:
                try:
                    watch_from_chat(session, phone, offers, params, client_name=who)
                except Exception:  # noqa: BLE001
                    pass
                try:
                    if sub_upsert(con, phone, who or named, session, note=text):
                        reply = reply.rstrip() + SUB_OK
                        top = (offers or [{}])[0]
                        tg_send("Подписка с лендинга: %s · %s · %s\nХочет: контроль цены + журнал"
                                % (who or "без имени", phone,
                                   top.get("name") or (COUNTRY_NAME.get((params or {}).get("country"), "")
                                                       if params else "") or "направление не назвал"))
                except Exception:  # noqa: BLE001
                    pass
        has_phone = bool(phone) or bool(sub_phone(con, session))
        if has_phone and len([o for o in (offers or []) if (o.get("price_rub") or 0) > 0]) < 4:
            # обещали полный список — значит показываем не два «остатка», а живые варианты
            try:
                more = hot_offers(6)
                seen_names = {(o.get("name") or "").lower() for o in (offers or [])}
                offers = list(offers or []) + [o for o in more
                                               if (o.get("name") or "").lower() not in seen_names]
            except Exception:  # noqa: BLE001
                pass
        try:
            reply = price_note(reply, (offers or [])[:6 if has_phone else 1],
                               last_price(con, session))
        except Exception:  # noqa: BLE001
            pass
        try:
            st_set(con, session, (offers or [])[:6 if has_phone else 1])
        except Exception:  # noqa: BLE001
            pass
        if (reply and not has_phone and not re.search(r"(телефон|номер|позвон)", reply, re.I)
                and sub_ask(con, session)):
            reply = reply.rstrip() + "\n\n" + SUB_TAIL
        con.execute("INSERT INTO messages(session, role, text, model, ts) VALUES(?,?,?,?,?)",
                    (session, "assistant", reply, model, now()))
        con.commit()
    finally:
        con.close()
    cards = [{"name": h.get("name"), "stars": h.get("stars"), "region": h.get("region"),
              "price": h.get("price_rub"), "meal": h.get("meal"), "photo": h.get("photo"),
              "date": h.get("tour_date"), "nights": h.get("nights"),
              "sea": h.get("sea_distance_m"), "rating": h.get("rating")}
             for h in (offers or [])[:6 if has_phone else 1]]
    return {"reply": reply, "model": model, "offers": cards,
            "suggest": suggest_next(reply)}


# ---------------------------------------------------------------- визор: любой сайт
VISOR_NAMES = {"view", "scroll", "filter", "offer_view", "chat_open", "chat_msg",
               "contact", "book_click", "lead"}


def _visor_ensure(con):
    """Догоняющая миграция: поле site в старой базе."""
    cols = [r[1] for r in con.execute("PRAGMA table_info(events)").fetchall()]
    if cols and "site" not in cols:
        con.execute("ALTER TABLE events ADD COLUMN site TEXT DEFAULT 'funsun'")
        con.commit()


@router.post("/api/visor/event")
async def visor_event(request: Request):
    """Приём события пути с любого сайта: только запись, без чтения чужих данных."""
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001
        return _json({"ok": False, "error": "нужен JSON"}, 400)
    if not isinstance(data, dict):
        return _json({"ok": False, "error": "нужен объект"}, 400)
    if not LIMITER.allow("vis:" + ip_hash(ip_of(request)), 600, 60):
        return _json({"ok": True, "skipped": "rate"})
    site = clean(data.get("site"), 40).lower() or "site"
    session = sid(data.get("session"))
    name = clean(data.get("name"), 40).lower()
    if not session or name not in VISOR_NAMES:
        return _json({"ok": False, "error": "нет session или неизвестное событие"}, 400)
    utm = data.get("utm") if isinstance(data.get("utm"), dict) else {}
    con = connect()
    try:
        _visor_ensure(con)
        con.execute("INSERT INTO events(session, name, ts, page, target, value, utm, device,"
                    " referrer, ms_on_page, site) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (session, name, now(), clean(data.get("page"), 120),
                     clean(data.get("target"), 120), clean(data.get("value"), 200),
                     json.dumps(utm, ensure_ascii=False)[:600], clean(data.get("device"), 20),
                     clean(data.get("referrer"), 200), int(data.get("ms") or 0), site))
        con.commit()
    finally:
        con.close()
    return JSONResponse({"ok": True}, headers={"Access-Control-Allow-Origin": "*"})


@router.get("/api/visor/greet")
async def visor_greet(site: str = "", session: str = "", seen: int = 0):
    """Первое слово с любого сайта: один раз на сессию, текст берём из настроек."""
    sess = sid(session)
    if not sess or seen < 1:
        return _json({"greet": ""})
    con = connect()
    try:
        _visor_ensure(con)
        if con.execute("SELECT 1 FROM greet_seen WHERE session=?", (sess,)).fetchone():
            return _json({"greet": ""})
        con.execute("INSERT OR IGNORE INTO greet_seen(session, greeted_at) VALUES(?,?)", (sess, now()))
        txt = greet_text()
        con.execute("INSERT INTO proactive(session, created_at, triggered_by, seconds_idle, text) "
                    "VALUES(?,?,?,?,?)", (sess, now(), "greet:" + (clean(site, 40) or "site"), 0, txt))
        con.commit()
    finally:
        con.close()
    return JSONResponse({"greet": txt}, headers={"Access-Control-Allow-Origin": "*"})


# ---------------------------------------------------------------- визор: событие пути
@router.post("/api/fstravel/event")
async def fs_event(request: Request):
    """Приём события пути клиента. Пишет только в events: удалить данные сайта нельзя."""
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001
        return _json({"ok": False, "error": "нужен JSON"}, 400)
    if not isinstance(data, dict):
        return _json({"ok": False, "error": "нужен объект"}, 400)
    if not LIMITER.allow("event:" + ip_hash(ip_of(request)), *RATE_EVENT):
        return _json({"ok": True, "skipped": "rate"})
    session = sid(data.get("session"))
    name = clean(data.get("name"), 40).lower()
    if not session or name not in EV_NAMES:
        return _json({"ok": False, "error": "нет session или неизвестное событие"}, 400)
    utm = data.get("utm") if isinstance(data.get("utm"), dict) else {}
    con = connect()
    try:
        con.execute("INSERT INTO events(session, name, ts, page, target, value, utm, device,"
                    " referrer, ms_on_page) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (session, name, now(), clean(data.get("page"), 120),
                     clean(data.get("target"), 120), clean(data.get("value"), 200),
                     json.dumps(utm, ensure_ascii=False)[:600], clean(data.get("device"), 20),
                     clean(data.get("referrer"), 200), int(data.get("ms") or 0)))
        con.commit()
    finally:
        con.close()
    return _json({"ok": True})


@router.get("/api/fstravel/greet")
async def fs_greet(session: str = "", seen: int = 0):
    """Первое слово первым. Пустой ответ — молчим: человек ещё не показал интереса."""
    sess = sid(session)
    if not sess:
        return _json({"greet": ""})
    con = connect()
    try:
        if seen < 1:
            return _json({"greet": ""})
        # приветствие живёт, пока человек сам не заговорил: до его первого слова
        # отдаём живой срез цен на каждое открытие чата, после — молчим
        spoke = con.execute("SELECT 1 FROM messages WHERE session=? AND role='user' LIMIT 1", (sess,)).fetchone()
        if spoke:
            return _json({"greet": ""})
        txt = greet_text()
        con.execute("INSERT OR REPLACE INTO greet_seen(session, greeted_at) VALUES(?,?)", (sess, now()))
        con.commit()
        have = con.execute("SELECT 1 FROM messages WHERE session=? AND role='assistant' AND text=? LIMIT 1",
                           (sess, txt)).fetchone()
        if not have:
            con.execute("INSERT INTO messages(session, role, text, ts) VALUES(?,?,?,?)",
                        (sess, "assistant", txt, now()))
            con.execute("INSERT INTO proactive(session, created_at, triggered_by, seconds_idle, text) "
                        "VALUES(?,?, 'greet', 0, ?)", (sess, now(), txt))
            con.commit()
    finally:
        con.close()
    return _json({"greet": txt})


@router.post("/api/fstravel/lead")
async def fs_lead(request: Request):
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "нужен JSON")
    if not isinstance(data, dict):
        raise HTTPException(400, "нужен объект JSON")
    if not LIMITER.allow("lead:" + ip_hash(ip_of(request)), *RATE_LEAD):
        return _json({"ok": False, "error": "слишком часто"}, 429)
    session = sid(data.get("session"))
    if not session:
        raise HTTPException(400, "нужен session")
    name = clean(data.get("name"), 80)
    phone_raw = clean(data.get("phone"), 40)
    phone = re.sub(r"[^\d+]", "", phone_raw)
    if len(name) < 2:
        raise HTTPException(400, "нужно имя")
    if len(re.sub(r"\D", "", phone)) < 10:
        raise HTTPException(400, "нужен телефон")
    want = clean(data.get("want"), 300)
    utm = data.get("utm") if isinstance(data.get("utm"), dict) else {}
    variant = variant_of(data.get("variant"))

    uon_id, err = None, "не отправлено"
    test_lead = looks_like_test(session, name, phone, utm)
    con = connect()
    try:
        con.execute(
            "INSERT INTO sessions(id, created_at, updated_at, utm, ip_hash, variant) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at, utm=excluded.utm,"
            " variant=CASE WHEN excluded.variant<>'' THEN excluded.variant ELSE sessions.variant END",
            (session, now(), now(), json.dumps(utm, ensure_ascii=False), ip_hash(ip_of(request)), variant))
        talk = transcript(con, session)
        src = "Сайт FUN&SUN: %s/%s" % (utm.get("utm_source") or "без_utm",
                                        utm.get("utm_campaign") or "без_кампании")
        cur = con.execute(
            "INSERT INTO leads(session, name, phone, want, utm, transcript, status, created_at, variant) "
            "VALUES(?,?,?,?,?,?, 'pending', ?, ?)",
            (session, name, phone, want, json.dumps(utm, ensure_ascii=False), talk, now(), variant))
        local_id = cur.lastrowid
        # заявка = последний шаг воронки визора
        try:
            con.execute("INSERT INTO events(session,name,ts,page,target,value,utm,site) "
                        "VALUES(?,?,?,?,?,?,?,'funsun')",
                        (session, "lead", now(), "lead", "заявка", name,
                         json.dumps(utm, ensure_ascii=False)))
        except Exception:  # noqa: BLE001
            pass
        con.commit()
        row = con.execute("SELECT * FROM leads WHERE id=?", (local_id,)).fetchone()
        if test_lead:
            # Тестовая заявка: менеджерам в U-ON не отправляем и их не будим.
            con.execute("UPDATE leads SET status='test', uon_error=? WHERE id=?",
                        ("тестовая проверка — в U-ON не отправлена", local_id))
            con.commit()
            row = con.execute("SELECT * FROM leads WHERE id=?", (local_id,)).fetchone()
            err = "тестовая проверка — в U-ON не отправлена"
        else:
            uon_id, err = uon_create(_note(row), src, "FS-" + session[:8])
        if uon_id:
            con.execute("UPDATE leads SET status='sent', uon_id=?, pushed_at=? WHERE id=?",
                        (uon_id, now(), local_id))
            con.commit()
            row = con.execute("SELECT * FROM leads WHERE id=?", (local_id,)).fetchone()
    finally:
        con.close()
    notified = False if test_lead else notify_lead(row, uon_id or "", "" if uon_id else err)
    if uon_id:
        return {"ok": True, "deal_id": local_id, "uon": True, "uon_id": uon_id,
                "number": uon_id, "notified": bool(notified)}
    try:
        con2 = connect()
        con2.execute("UPDATE leads SET uon_error=? WHERE id=?", (str(err)[:300], local_id))
        con2.commit()
        con2.close()
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "deal_id": local_id, "uon": False, "uon_id": "",
            "reason": str(err)[:200]}


@router.post("/api/fstravel/watch")
async def fs_watch(request: Request):
    """Подписка на контроль цены: клиент оставил телефон — сверяем кеш каждый день."""
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "нужен JSON")
    if not isinstance(data, dict):
        raise HTTPException(400, "нужен объект JSON")
    if not LIMITER.allow("watch:" + ip_hash(ip_of(request)), *RATE_LEAD):
        return _json({"ok": False, "error": "слишком часто"}, 429)
    phone = re.sub(r"[^\d+]", "", clean(data.get("phone"), 40))
    if len(re.sub(r"\D", "", phone)) < 10:
        raise HTTPException(400, "нужен телефон")
    slug = re.sub(r"[^a-z0-9\-]", "", (clean(data.get("hotel_slug"), 120) or "").strip().lower())
    if not slug:
        raise HTTPException(400, "нужен отель")
    try:
        nights = int(data.get("nights") or TOUR_NIGHTS)
    except (TypeError, ValueError):
        nights = TOUR_NIGHTS
    nights = max(1, min(28, nights))
    try:
        price = int(data.get("price") or 0)
    except (TypeError, ValueError):
        price = 0
    pax = clean(data.get("pax"), 20)
    name = clean(data.get("name"), 80)
    date_from = clean(data.get("date"), 10)
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_from or ""):
        date_from = ""
    channel = clean(data.get("channel"), 10) or "site"
    session = sid(data.get("session"))
    utm = data.get("utm") if isinstance(data.get("utm"), dict) else {}

    hotel_id, hotel_name = 0, ""
    try:
        con = sqlite3.connect(PLATFORM_DB, timeout=15)
        con.row_factory = sqlite3.Row
        h = con.execute("SELECT id, name FROM hotels WHERE slug=? LIMIT 1", (slug,)).fetchone()
        if h:
            hotel_id, hotel_name = h["id"], h["name"] or ""
        con.close()
    except Exception:  # noqa: BLE001
        pass

    if not date_from and hotel_id:
        # клиент не выбрал дату — берём ближайшую свежую: без даты сверка бессмысленна
        try:
            since = (dt.datetime.now() - dt.timedelta(hours=36)).isoformat(timespec="seconds")
            pc = sqlite3.connect(PLATFORM_DB, timeout=15)
            q = ("SELECT date_from FROM offers WHERE hotel_id=? AND nights=? AND source=?"
                 " AND seen_at>=? AND price>0")
            a = [hotel_id, nights, LIVE_SRC, since]
            if pax:
                q += " AND pax=?"
                a.append(pax)
            q += " ORDER BY date_from LIMIT 1"
            rowd = pc.execute(q, a).fetchone()
            pc.close()
            if rowd and rowd[0]:
                date_from = rowd[0]
        except Exception:  # noqa: BLE001
            pass

    con = connect()
    try:
        # повторная подписка на тот же отель — обновляем цену, а не плодим строки
        row = con.execute(
            "SELECT id FROM price_watch WHERE phone=? AND hotel_slug=? AND nights=? AND status='active'"
            " ORDER BY id DESC LIMIT 1", (phone, slug, nights)).fetchone()
        if row:
            con.execute("UPDATE price_watch SET price_at=?, created_at=?, pax=?, name=?, hotel_id=?, "
                        "hotel_name=?, date_from=? WHERE id=?",
                        (price or 0, now(), pax, name, hotel_id, hotel_name, date_from, row["id"]))
            wid = row["id"]
        else:
            cur = con.execute(
                "INSERT INTO price_watch(created_at, session, channel, name, phone, hotel_slug, hotel_name,"
                " hotel_id, nights, pax, price_at, utm, date_from) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (now(), session or "", channel, name, phone, slug, hotel_name, hotel_id, nights, pax,
                 price or 0, json.dumps(utm, ensure_ascii=False), date_from))
            wid = cur.lastrowid
        con.commit()
    finally:
        con.close()
    return {"ok": True, "id": wid, "hotel": hotel_name or slug, "nights": nights}


# ---------------------------------------------------------------- живые цены
PLATFORM_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "platform.db")
LIVE_SRC = "sletat-live"        # только живые предложения Слетата, демо в витрину не идут
LIVE_TTL_DAYS = 4               # старше — не показываем: цена без срока хуже, чем никакой
TOUR_NIGHTS = 7


def _offers():
    """Модуль platform/offers.py: подписи питания, ступени, названия городов."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import offers as _o
    return _o


def tour_payload(slug, pax_want="", city_want=""):
    """Всё для карточки тура на лендинге: состав, города, календарь, из чего складывается цена.

    Ничего не считаем «примерно»: только строки offers от операторов за 7 ночей,
    снимок не старше LIVE_TTL_DAYS. Нет данных — ok=False, и страница честно
    предлагает спросить в чате.
    """
    o = _offers()
    slug = re.sub(r"[^a-z0-9\-]", "", (slug or "").strip().lower())[:120]
    if not slug:
        return {"ok": False, "error": "нужен отель"}
    con = sqlite3.connect(PLATFORM_DB, timeout=15)
    con.row_factory = sqlite3.Row
    try:
        # один slug может принадлежать нескольким записям (тенанты, tourvisor/sletat):
        # берём офферы по всем сразу, иначе карточка тура «пустая» при живых ценах в карточке
        hs = con.execute("SELECT * FROM hotels WHERE slug=?", (slug,)).fetchall()
        if not hs:
            return {"ok": False, "error": "отель не найден"}
        ids = [x["id"] for x in hs]
        marks = ",".join("?" * len(ids))
        since = (dt.datetime.now() - dt.timedelta(days=LIVE_TTL_DAYS)).isoformat(timespec="seconds")
        rows = con.execute(
            "SELECT * FROM offers WHERE hotel_id IN (%s) AND source=? AND nights=? AND seen_at>=?"
            " ORDER BY price" % marks, (*ids, LIVE_SRC, TOUR_NIGHTS, since)).fetchall()
        h = hs[0]
        if rows:
            per_hotel = {}
            for r in rows:
                per_hotel[r["hotel_id"]] = per_hotel.get(r["hotel_id"], 0) + 1
            h = max(hs, key=lambda x: (1 if (x["sletat_photos"] or "").strip() not in ("", "[]") else 0,
                                       per_hotel.get(x["id"], 0)))
    finally:
        con.close()
    if not rows:
        return {"ok": False, "error": "нет свежих цен", "slug": slug}

    slices, seen = {}, ""
    for r in rows:
        d = dict(r)
        if not d.get("city") or not d.get("date_from"):
            continue
        seen = max(seen, d.get("seen_at") or "")
        d["mealTxt"] = o.MEALS.get(d.get("meal"), d.get("meal") or "")
        d["roomTxt"] = o.CLASS_LABEL.get(d.get("room_class") or "", "")
        d["price"] = int(d["price"])
        slices.setdefault(d.get("pax") or "2AD", {}).setdefault(d["city"], {}).setdefault(
            d["date_from"], []).append(d)

    pax_order = [p for p in ("2AD+2CHD", "2AD+CHD", "2AD") if p in slices]
    if pax_want in slices and pax_want != pax_order[0]:
        pax_order = [pax_want] + [p for p in pax_order if p != pax_want]
    dates = sorted({d for p in slices.values() for c in p.values() for d in c})
    city_min = {}
    for p in slices.values():
        for city, by_date in p.items():
            city_min[city] = min(city_min.get(city, 10 ** 9), min(x["price"] for v in by_date.values() for x in v))
    cities = sorted(city_min, key=lambda c: (0 if c == "Самара" else 1, city_min[c]))
    if city_want and city_want in cities:
        cities = [city_want] + [c for c in cities if c != city_want]

    out_slices = {}
    for pax, by_city in slices.items():
        for city, by_date in by_city.items():
            for date, items in by_date.items():
                items.sort(key=lambda x: x["price"])
                stt = o.steps(items)
                out_slices.setdefault(pax, {}).setdefault(city, {})[date] = {
                    "min": items[0]["price"],
                    "count": len(items),
                    "items": items[:o.MAX_SLICE],
                    "steps": stt,
                    "nights": items[0]["nights"],
                    "dateTo": items[0].get("date_to") or "",
                }
    photos = []
    try:
        photos = [p for p in json.loads(h["sletat_photos"] or "[]") if str(p).startswith("http")]
    except Exception:  # noqa: BLE001
        photos = []
    if not photos:
        try:
            m = json.loads(h["media"] or "[]")
            photos = [p for p in (m if isinstance(m, list) else [m]) if str(p).startswith("http")]
        except Exception:  # noqa: BLE001
            photos = []
    seen_txt = seen[:16].replace("T", " ")
    if len(seen_txt) >= 16:
        seen_txt = f"{seen_txt[8:10]}.{seen_txt[5:7]}.{seen_txt[:4]}, {seen_txt[11:16]}"
    return {
        "ok": True,
        "hotel": {
            "slug": slug,
            "name": o.pretty_name(h["name"]),
            "stars": h["stars"] or 0,
            "region": h["region"] or "",
            "country": h["country"] or "",
            "photo": photos[0] if photos else "",
        },
        "seen": seen_txt,
        "nights": TOUR_NIGHTS,
        "pax": [{"key": p, "label": o.pax_tab_label(p)} for p in pax_order],
        "city": [{"name": c, "min": city_min[c]} for c in cities],
        "defaultPax": pax_order[0],
        "defaultCity": cities[0] if cities else "",
        "dates": dates,
        "slices": out_slices,
    }


@router.get("/api/fstravel/tour")
def fs_tour(slug: str = "", pax: str = "", city: str = ""):
    pax = pax if pax in ("2AD", "2AD+CHD", "2AD+2CHD") else ""
    # правило владельца 24.11.2026: цена в ответе на запрос — перепроверенная живьём,
    # если кеш по этому отелю постарел. Оператор молчит — отдаём кеш как есть.
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import price_check
        if slug:
            price_check.maybe_refresh(slug, TOUR_NIGHTS)
    except Exception:  # noqa: BLE001
        pass
    try:
        return tour_payload(slug, pax, city[:40])
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": type(e).__name__}


@router.get("/api/fstravel/cards")
def fs_cards(pax: str = "", offset: int = 0, limit: int = 9, tag: str = "", nights: int = 7):
    """Карточки отелей под выбранный состав — для переключателя «Кто едет» и кнопки «Показать ещё».

    tag — наш собственный признак (аквапарк, семья, тихо, спа…), приходит из utm_content объявления.
    """
    pax = pax if pax in ("2AD", "2AD+CHD", "2AD+2CHD") else "2AD+2CHD"
    tag = tag.strip().lower() if tag.strip().lower() in FS_TAGS else ""
    limit = max(1, min(int(limit or 9), 24))
    nights = max(1, min(int(nights or 7), 28))
    try:
        ops_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ops")
        if ops_dir not in sys.path:
            sys.path.insert(0, ops_dir)
        import build_fstravel
        d = build_fstravel.cards_payload(pax, offset=max(0, int(offset or 0)), limit=limit,
                                        tag=tag or None, nights=nights)
        return {"ok": True, "pax": pax, "tag": tag, "html": d["html"], "total": d["total"],
                "shown": d["shown"], "has_more": d["has_more"],
                "fallback": bool(d.get("fallback")), "nights": d.get("nights", nights), "ts": now()}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "pax": pax, "error": type(e).__name__, "detail": str(e)[:200]}


@router.get("/api/fstravel/from")
def fs_from(pax: str = "2AD", nights: int = 7, city: str = "Самара"):
    """Цена «от» для первого экрана: минимальная по нашему городу вылета, свежая.

    Нужна, чтобы человек увидел цену, не пролистывая страницу: главный обрыв воронки —
    уходят до первого скролла. Цифра всегда с городом, составом и датой снимка.
    """
    pax = pax if pax in ("2AD", "2AD+CHD", "2AD+2CHD") else "2AD"
    nights = max(1, min(int(nights or 7), 28))
    city = (city or "Самара").strip()[:40]
    try:
        ops_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ops")
        if ops_dir not in sys.path:
            sys.path.insert(0, ops_dir)
        import build_fstravel
        d = build_fstravel.min_from(pax=pax, nights=nights, city=city)
        if not d:
            return {"ok": False, "error": "нет свежих цен", "city": city, "nights": nights}
        gen = {"Самара": "Самары", "Москва": "Москвы", "Казань": "Казани",
               "Тольятти": "Тольятти", "Ульяновск": "Ульяновска"}.get(d["city"], d["city"])
        return {"ok": True, "from": d["price"], "hotel": d["hotel"], "country": d["country"],
                "region": d["region"], "city": d["city"], "city_gen": gen, "pax": d["pax"] or pax,
                "nights": d["nights"], "seen": d["seen"],
                "text": "от %s ₽" % format(d["price"], ",d").replace(",", " "), "ts": now()}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": type(e).__name__, "detail": str(e)[:200]}


@router.get("/api/fstravel/price")
def fs_price(slug: str = "", nights: int = 7, date: str = ""):
    """Перепроверка цены при запросе: живая цена против кеша.

    Правило владельца 24.11.2026: кеш отвечает быстро, но при запросе конкретной цены
    сверяемся с оператором; изменилась — кеш тут же переписывается новым наблюдением.
    """
    slug = (slug or "").strip()[:120]
    if not slug:
        return {"ok": False, "error": "нужен slug"}
    nights = max(1, min(int(nights or 7), 28))
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import price_check
        d = price_check.check(slug, nights, (date or "").strip() or None)
        out = dict(d)
        out["ok"] = not d.get("error")
        return out
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": type(e).__name__, "detail": str(e)[:200]}


# ---------------------------------------------------------------- проверка
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--push", action="store_true", help="дослать pending-заявки в U-ON")
    ap.add_argument("--check", metavar="SESSION", help="показать сессию и заявку")
    a = ap.parse_args()
    init()
    if a.push:
        print("дослано:", push_pending())
    if a.check:
        con = connect()
        for r in con.execute("SELECT id, role, text, model, ts FROM messages WHERE session=?", (a.check,)):
            print(f"[{r['ts']}] {r['role']}: {r['text']}  ({r['model']})")
        for r in con.execute("SELECT id, status, uon_id, uon_error FROM leads WHERE session=?", (a.check,)):
            print(f"заявка #{r['id']} {r['status']} uon={r['uon_id'] or '-'} err={r['uon_error'] or '-'}")
        con.close()
    if a.selftest:
        con = connect()
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        cnt = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
        con.close()
        print("база:", DB, "таблицы:", tables, "строки:", cnt)
        print("clean:", repr(clean("<b>привет</b><script>x</script> 2 взрослых")), "sid:", sid("../../etc/passwd"))


if __name__ == "__main__":
    main()
