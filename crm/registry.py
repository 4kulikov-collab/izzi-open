"""Клиент единого федерального реестра туроператоров (ЕФРТ, ev.economy.gov.ru).

Зачем: по ФЗ-132 (ст. 17.6) в договоре о реализации туристского продукта
обязательно указываются сведения о туроператоре и его финансовом обеспечении.
Источник этих сведений — реестр туроператоров, а не память менеджера.
Модуль тянет карточку туроператора из ЕФРТ и нормализует её под нашу базу.

Публичный интерфейс:
    search(query)                 -> список найденных субъектов (операторы и агенты)
    subject(subject_id, stype)    -> карточка
    extract_pdf(subject_id, stype)-> PDF-выписка из реестра
    normalize(card, stype)        -> dict полей для tour_operators
    guarantee_status(row)         -> ('ok'|'expired'|'soon'|'missing', текст, дата)
"""

from __future__ import annotations

import datetime as dt
import base64
import json
import os
import threading
import time

import requests

BASE = "https://ev.economy.gov.ru/lk_exp/registry"
API = BASE + "/integ/public/subjects"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
SOURCE_NAME = "Единый федеральный реестр туроператоров (ЕФРТ)"

TYPES_RU = {
    "INBOUND": "въездной",
    "INTERNAL": "внутренний",
    "OUTBOUND": "выездной",
}

_lock = threading.Lock()
_session: requests.Session | None = None
_session_born = 0.0


class RegistryError(RuntimeError):
    pass


def _new_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept": "application/json",
                      "Referer": BASE + "/", "Origin": "https://ev.economy.gov.ru"})
    r = s.get(BASE + "/", timeout=25)
    if r.status_code != 200:
        raise RegistryError(f"реестр не открылся: HTTP {r.status_code}")
    return s


def session() -> requests.Session:
    """Сессия с cookie реестра; живёт 10 минут, потом пересоздаётся."""
    global _session, _session_born
    with _lock:
        if _session is None or time.time() - _session_born > 600:
            _session = _new_session()
            _session_born = time.time()
        return _session


def _call(method: str, url: str, **kw) -> requests.Response:
    for attempt in (1, 2):
        try:
            s = session()
            r = s.request(method, url, timeout=30, **kw)
            if r.status_code in (401, 403, 500) and attempt == 1:
                raise RegistryError(f"HTTP {r.status_code}")
            return r
        except Exception as exc:  # noqa: BLE001
            if attempt == 2:
                raise RegistryError(f"реестр не ответил: {exc}") from exc
            with _lock:
                global _session
                _session = None
    raise RegistryError("реестр не ответил")


def search(query: str, size: int = 25) -> list[dict]:
    """Поиск по РТО/РТА/ИНН/названию. Возвращает список субъектов."""
    r = _call("POST", API, json={"search": (query or "").strip()})
    if r.status_code != 200:
        raise RegistryError(f"поиск в реестре: HTTP {r.status_code}")
    data = r.json()
    out, seen = [], set()
    for s in data.get("subjects", []):
        key = (s.get("id"), s.get("type"), s.get("efrtId"))
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out


def all_operators() -> list[dict]:
    """Весь список туроператоров реестра (≈4700): id, name, РТО, ОГРН.

    Полный перечень отдаёт POST /integ/public/subjects/touroperators с пустым телом;
    обычный поиск возвращает максимум 25 записей, поэтому для полной сверки — только этот вызов.
    """
    r = _call("POST", BASE + "/integ/public/subjects/touroperators", json={})
    if r.status_code != 200:
        raise RegistryError(f"список операторов: HTTP {r.status_code}")
    data = r.json()
    out = []
    for o in data.get("touroperators") or []:
        out.append({
            "id": o.get("id"),
            "name": (o.get("name") or "").strip(),
            "reg_number": (o.get("efrtId") or "").strip(),
            "ogrn": (o.get("ogrn") or "").strip(),
        })
    return [o for o in out if o["id"] and o["name"]]


def find_operator(query: str) -> dict | None:
    """Найти именно туроператора: по РТО, затем по названию/ИНН."""
    subs = search(query)
    ops = [s for s in subs if (s.get("type") or "").upper() == "TOUROPERATOR"]
    if not ops:
        return None
    q = (query or "").lower().replace("рто", "").strip()
    for s in ops:
        if q and q in (s.get("efrtId") or "").lower().replace("рто", ""):
            return s
    return ops[0]


def subject(subject_id: str, stype: str = "TOUROPERATOR") -> dict:
    r = _call("GET", f"{API}/{subject_id}", params={"subjectType": stype})
    if r.status_code != 200 or not r.content:
        raise RegistryError(f"карточка не получена: HTTP {r.status_code}")
    return r.json()


def extract_pdf(subject_id: str, stype: str = "TOUROPERATOR") -> bytes:
    r = _call("GET", f"{API}/{subject_id}/extract", params={"subjectType": stype})
    if r.status_code != 200 or not r.content:
        raise RegistryError(f"выписка не получена: HTTP {r.status_code}")
    if r.content.startswith(b"%PDF"):
        return r.content
    # реестр отдаёт выписку в JSON: {"filename": "...", "file": "<base64>"}
    try:
        d = r.json()
        raw = base64.b64decode(d.get("file") or "")
    except Exception as exc:  # noqa: BLE001
        raise RegistryError(f"выписка не распознана: {exc}") from exc
    if not raw.startswith(b"%PDF"):
        raise RegistryError("в ответе реестра нет PDF-выписки")
    return raw


def _money(v) -> str:
    if v in (None, "", 0):
        return "0"
    try:
        return f"{int(float(v)):,}".replace(",", " ")
    except (TypeError, ValueError):
        return str(v)


def _ru_date(v) -> str:
    if not v:
        return ""
    try:
        return dt.date.fromisoformat(str(v)[:10]).strftime("%d.%m.%Y")
    except ValueError:
        return str(v)


def _pick_security(op: dict) -> dict:
    """Выбрать нужный полис из списка financialSecurity.

    У оператора их бывает несколько — отдельно по выездному и по внутреннему/въездному
    туризму, с разными суммами и сроками. Для договоров нам нужен выездной: берём запись
    с OUTBOUND, из них действующую, из действующих — с самым поздним сроком.
    """
    secs = [s for s in (op.get("financialSecurity") or []) if isinstance(s, dict)]
    if not secs:
        return {}

    def end(s):
        try:
            return dt.date.fromisoformat(str(s.get("validTo") or "")[:10])
        except ValueError:
            return dt.date.min

    def active(s):
        try:
            start = dt.date.fromisoformat(str(s.get("validFrom") or "")[:10])
            return start <= dt.date.today() <= end(s)
        except ValueError:
            return False

    outbound = [s for s in secs if "OUTBOUND" in (s.get("tourismTypes") or [])]
    pool = outbound or secs
    return max([s for s in pool if active(s)] or pool, key=end)


def normalize(card: dict, stype: str = "TOUROPERATOR") -> dict:
    """Карточка ЕФРТ -> поля нашей таблицы tour_operators."""
    op = card.get("tourOperator") or {}
    sec = _pick_security(op)
    scope = ", ".join(TYPES_RU.get(t, t) for t in (sec.get("tourismTypes") or []))
    all_secs = [{
        "amount": s.get("amount"),
        "tourismTypes": [TYPES_RU.get(t, t) for t in (s.get("tourismTypes") or [])],
        "documentType": s.get("documentType"),
        "documentNumber": s.get("documentNumber"),
        "documentDate": s.get("documentDate"),
        "validFrom": s.get("validFrom"),
        "validTo": s.get("validTo"),
        "issuerName": " ".join((s.get("issuerName") or "").split()),
    } for s in (op.get("financialSecurity") or []) if isinstance(s, dict)]
    types = [TYPES_RU.get(t, t) for t in (op.get("tourismTypes") or [])]
    checked = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    period = ""
    if sec.get("validFrom") or sec.get("validTo"):
        period = f"{_ru_date(sec.get('validFrom'))} - {_ru_date(sec.get('validTo'))}".strip(" -")
    doc = ""
    if sec.get("documentNumber"):
        doc = f"№ {sec['documentNumber']}"
        if sec.get("documentDate"):
            doc += f" от {_ru_date(sec['documentDate'])}"
    amt = sec.get("amount")
    if amt in (None, "", 0) and ("не требуется" in (sec.get("issuerName") or "")
                                or "Ассоциации" in (sec.get("issuerName") or "")):
        amount_txt = "не требуется"   # выездная сфера обеспечена решением ассоциации
    elif amt in (None, ""):
        amount_txt = _money(op.get("financialSecurityAmount"))
    else:
        amount_txt = _money(amt)
    return {
        "name": (card.get("shortName") or card.get("fullName") or "").strip(),
        "full_name": (card.get("fullName") or "").strip(),
        "reg_name": (card.get("shortName") or "").strip(),
        "reg_number": (card.get("efrtId") or "").strip(),
        "address": (card.get("address") or "").strip(),
        "site": (op.get("webResource") or "").strip(),
        "guarantee_method": (sec.get("documentType") or "").strip(),
        "guarantee_scope": scope,
        "guarantees": all_secs,
        "guarantee_amount": amount_txt,
        "guarantee_contract": doc,
        "guarantee_period": period,
        "guarantee_company": " ".join((sec.get("issuerName") or "").split()),
        "guarantee_company_address": (sec.get("issuerAddress") or "").strip(),
        # новые поля
        "reg_agent_number": (card.get("efrtaId") or "").strip(),
        "inn": (card.get("inn") or "").strip(),
        "kpp": (card.get("kpp") or "").strip(),
        "ogrn": (card.get("ogrn") or "").strip(),
        "registry_site": (op.get("webResource") or "").strip(),
        "registry_spheres": ", ".join(types),
        "guarantee_valid_from": str(sec.get("validFrom") or "")[:10],
        "guarantee_valid_to": str(sec.get("validTo") or "")[:10],
        "guarantee_document": (sec.get("documentNumber") or "").strip(),
        "guarantee_document_date": str(sec.get("documentDate") or "")[:10],
        "personal_fund": _money(op.get("personalFund")),
        "outbound_total_price": _money(op.get("outboundTotalPrice")),
        "outbound_travelers": _money(op.get("outboundTravelersCount")),
        "registry_checked_at": checked,
        "registry_source": SOURCE_NAME,
        "registry_url": f"{BASE}/to/{card.get('id')}",
        "registry_json": json.dumps(card, ensure_ascii=False),
    }


def guarantee_status(row) -> dict:
    """Состояние финансового обеспечения по данным реестра."""
    try:
        to = (row["guarantee_valid_to"] if "guarantee_valid_to" in row.keys() else "") or ""
    except (KeyError, TypeError, IndexError):
        to = ""
    checked = ""
    try:
        checked = row["registry_checked_at"] or ""
    except (KeyError, TypeError, IndexError):
        checked = ""
    if not to:
        return {"state": "missing", "days_left": None,
                "text": "нет данных реестра — договор собирать нельзя, пока не сверено"}
    try:
        d = dt.date.fromisoformat(to[:10])
    except ValueError:
        return {"state": "missing", "days_left": None, "text": "срок не распознан"}
    left = (d - dt.date.today()).days
    if left < 0:
        return {"state": "expired", "days_left": left,
                "text": f"финобеспечение истекло {_ru_date(to)} — по ФЗ-132 договор выдавать нельзя"}
    if left <= 14:
        return {"state": "soon", "days_left": left,
                "text": f"финобеспечение действует до {_ru_date(to)} (осталось {left} дн.)"}
    return {"state": "ok", "days_left": left,
            "text": f"финобеспечение действует до {_ru_date(to)}"}


def save_extract(subject_id: str, stype: str, dest_dir: str, name_hint: str = "") -> str:
    """Скачать выписку из реестра в файл, вернуть путь."""
    os.makedirs(dest_dir, exist_ok=True)
    pdf = extract_pdf(subject_id, stype)
    safe = "".join(ch for ch in (name_hint or subject_id) if ch.isalnum() or ch in "-_ ")[:40].strip()
    path = os.path.join(dest_dir, f"efrt_{safe or subject_id}_{dt.date.today():%Y%m%d}.pdf")
    with open(path, "wb") as f:
        f.write(pdf)
    return path
