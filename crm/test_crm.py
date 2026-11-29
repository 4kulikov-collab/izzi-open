"""Приёмка мини-CRM: живой HTTP-прогон по критериям задачи T009.

Проверяет на запущенном сервере:
  1) канбан-страница открывается (200 + разметка);
  2) сделка создаётся через API;
  3) смена этапа видна в истории (from → to, кто и когда);
  4) задачи с дедлайном создаются, фильтруются и просрочка считается;
  5) изоляция брендов: сделка одного tenant не видна у другого.

    python3 crm/test_crm.py                 # http://127.0.0.1:8097
    CRM_URL=http://127.0.0.1:8097 python3 crm/test_crm.py
"""
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("CRM_URL", "http://127.0.0.1:8097").rstrip("/")
TENANT = os.environ.get("CRM_TEST_TENANT", "crm-test")
OK, FAIL = [], []
TOKEN = None


def _service_token() -> str:
    """Служебный ключ CRM: из окружения или из ~/.config/hermes-crm.env (600).

    Панель с 24.11.2026 закрыта входом, а приёмке нужно завести проверочный бренд
    и его пользователя — это операция через бренды, её делает только служебный ключ.
    """
    t = os.environ.get("CRM_SERVICE_TOKEN", "").strip()
    if t:
        return t
    try:
        for line in open(os.path.expanduser("~/.config/hermes-crm.env"), encoding="utf-8"):
            if line.startswith("CRM_SERVICE_TOKEN="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def call(method: str, path: str, body=None, expect: int = 200, service: bool = False):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if data else {}
    key = _service_token() if service else ""
    if key:
        headers["X-CRM-Token"] = key
    elif TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            payload = r.read().decode()
            status, text = r.status, payload
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read().decode()
    if status != expect:
        raise AssertionError(f"{method} {path} → HTTP {status}, ждали {expect}: {text[:300]}")
    try:
        return json.loads(text) if text.startswith(("{", "[")) else text
    except json.JSONDecodeError:
        return text


def check(name: str, fn):
    try:
        detail = fn()
        OK.append((name, detail or "ok"))
        print(f"  OK   {name} — {detail or 'ok'}")
    except Exception as e:  # noqa: BLE001
        FAIL.append((name, str(e)))
        print(f"  FAIL {name} — {e}")


def main() -> int:
    stamp = dt.datetime.now().strftime("%H%M%S")

    # 0. вход. С 24.11.2026 панель и API закрыты сессией (CRM_REQUIRE_SESSION=1).
    # Приёмке нужно: завести проверочный бренд и его владельца (это делает служебный
    # ключ), затем работать уже от лица этого бренда — как настоящий менеджер.
    global TOKEN
    import secrets
    if not _service_token():
        raise SystemExit("нет служебного ключа CRM (CRM_SERVICE_TOKEN или ~/.config/hermes-crm.env) — "
                         "приёмка не сможет завести проверочный бренд")
    qa_login = f"qa-{stamp}"
    qa_password = "qa-" + secrets.token_hex(12)
    call("POST", "/crm/api/tenants", {"tenant_id": TENANT, "name": "Проверочный бренд"},
         expect=200, service=True)
    call("POST", "/crm/api/users", {"tenant_id": TENANT, "login": qa_login, "name": "Приёмка",
                                    "password": qa_password, "role": "owner"},
         expect=200, service=True)
    TOKEN = call("POST", "/crm/api/login",
                 {"tenant_id": TENANT, "login": qa_login, "password": qa_password})["token"]

    # 0b. сервер и конфигурация
    check("health", lambda: f"{call('GET', '/crm/api/health')['db']}")
    call("POST", "/crm/api/tenants", {"tenant_id": TENANT, "name": "Проверочный бренд"}, expect=200)
    funnels = call("GET", f"/crm/api/funnels?tenant_id={TENANT}")["items"]
    if not funnels:
        raise SystemExit("нет воронки — сначала python3 crm/seed.py")
    funnel = funnels[0]
    stages = funnel["stages"]
    first, second = stages[0], stages[2]
    won_stage = next(s for s in stages if s["kind"] == "won")

    # 1. канбан-страница
    def kanban():
        html = call("GET", "/crm/")
        assert isinstance(html, str) and "канбан" in html.lower(), "нет разметки канбана"
        return f"{len(html)} байт, воронок у бренда: {len(funnels)}"
    check("канбан открывается (GET /crm/)", kanban)

    # 2. сделка через API + история создания
    deal = call("POST", "/crm/api/deals", {
        "tenant_id": TENANT,
        "title": f"Приёмка T009 {stamp}",
        "funnel_id": funnel["id"],
        "stage_id": first["id"],
        "amount": 184500,
        "responsible": "Иззи",
        "source": "приёмка",
        "changed_by": "test_crm",
        "comment": "создание через API",
    })

    def created():
        assert deal["id"] > 0
        assert deal["stage_id"] == first["id"], "сделка не на первом этапе"
        assert deal["amount"] == 184500
        assert deal["status"] == "open"
        assert len(deal["history"]) == 1, f"история при создании: {len(deal['history'])} строк"
        return f"id={deal['id']}, этап «{deal['stage_name']}», история: 1 строка"
    check("сделка создаётся через API", created)

    # 3. смена этапа видна в истории
    moved = call("POST", f"/crm/api/deals/{deal['id']}/stage", {
        "stage_id": second["id"], "changed_by": "Иззи", "comment": "клиент выбрал отель",
    })

    def stage_history():
        assert moved["stage_id"] == second["id"]
        assert len(moved["history"]) == 2, f"после перехода строк истории: {len(moved['history'])}"
        last = moved["history"][-1]
        assert last["from_stage_id"] == first["id"], "не записан прежний этап"
        assert last["to_stage_id"] == second["id"], "не записан новый этап"
        assert last["changed_by"] == "Иззи" and last["comment"], "не записан автор/комментарий"
        reread = call("GET", f"/crm/api/deals/{deal['id']}")
        assert len(reread["history"]) == 2, "история не сохранилась в базе"
        return (f"«{last['from_stage_name']}» → «{last['to_stage_name']}», "
                f"{last['changed_by']}, {last['changed_at'][:16]}")
    check("смена этапа видна в истории", stage_history)

    # 3b. закрытие сделки переводом на финальный этап
    def close_deal():
        closed = call("POST", f"/crm/api/deals/{deal['id']}/stage",
                      {"stage_id": won_stage["id"], "changed_by": "Иззи", "comment": "оплата"})
        assert closed["status"] == "won", f"статус {closed['status']}"
        assert closed["closed_at"], "нет даты закрытия"
        assert len(closed["history"]) == 3
        return f"статус won, история: 3 строки, этап «{closed['stage_name']}»"
    check("перевод на этап won закрывает сделку", close_deal)

    # 4. задачи с дедлайном
    soon = (dt.datetime.now() + dt.timedelta(days=1)).replace(microsecond=0).isoformat(timespec="minutes")
    late = (dt.datetime.now() - dt.timedelta(days=2)).replace(microsecond=0).isoformat(timespec="minutes")

    def tasks():
        t1 = call("POST", "/crm/api/tasks", {
            "tenant_id": TENANT, "title": f"Позвонить по оплате {stamp}",
            "deal_id": deal["id"], "due_at": soon, "assigned_to": "Иззи"})
        t2 = call("POST", "/crm/api/tasks", {
            "tenant_id": TENANT, "title": f"Просроченная {stamp}",
            "deal_id": deal["id"], "due_at": late})
        assert t1["due_at"] == soon, "дедлайн не сохранился"
        due = call("GET", f"/crm/api/tasks?tenant_id={TENANT}&due_before={soon}")
        titles = [x["title"] for x in due["items"]]
        assert t1["title"] in titles and t2["title"] in titles, "фильтр по дедлайну не вернул задачи"
        over = [x for x in due["items"] if x["id"] == t2["id"]][0]
        assert over["overdue"] is True, "просрочка не отмечена"
        done = call("POST", f"/crm/api/tasks/{t1['id']}/done")
        assert done["status"] == "done" and done["done_at"]
        return f"задач по фильтру: {due['count']}, просрочка отмечена, закрытие работает"
    check("задачи с дедлайном", tasks)

    # 5. примечания, звонки, контакт, лид
    def extras():
        c = call("POST", "/crm/api/contacts", {"tenant_id": TENANT, "name": f"Клиент {stamp}",
                                              "phone": "+7 000 000-00-00"})
        ld = call("POST", "/crm/api/leads", {"tenant_id": TENANT, "name": f"Лид {stamp}",
                                             "source": "сайт", "contact_id": c["id"]})
        conv = call("POST", f"/crm/api/leads/{ld['id']}/convert", {"title": f"Из лида {stamp}", "amount": 50000})
        assert conv["lead_id"] == ld["id"], "лид не привязан к сделке"
        assert call("GET", f"/crm/api/leads/{ld['id']}")["status"] == "converted"
        call("POST", f"/crm/api/deals/{deal['id']}/notes",
             {"tenant_id": TENANT, "body": "Клиент просит вид на море", "author": "Иззи"})
        call("POST", f"/crm/api/deals/{deal['id']}/calls",
             {"tenant_id": TENANT, "direction": "out", "duration_sec": 95, "result": "дозвонились"})
        full = call("GET", f"/crm/api/deals/{deal['id']}")
        assert len(full["notes"]) == 1 and len(full["calls"]) == 1
        return "контакт/лид→сделка/примечание/звонок записаны"
    check("контакт, лид, примечание, звонок", extras)

    # 6. канбан отдаёт сделку, отчёт считает
    def board():
        b = call("GET", f"/crm/api/board?tenant_id={TENANT}&funnel_id={funnel['id']}")
        ids = [d["id"] for c in b["columns"] for d in c["deals"]]
        assert deal["id"] in ids, "сделки нет на канбане"
        rep = call("GET", f"/crm/api/report?tenant_id={TENANT}")
        assert rep["totals"]["deals"] > 0 and rep["totals"]["history_rows"] > 0
        return f"колонок {len(b['columns'])}, сделок {b['totals']['deals']}, строк истории {rep['totals']['history_rows']}"
    check("канбан-данные и отчёт", board)

    # 7. карточка сделки открывается
    def card():
        html = call("GET", f"/crm/deal?id={deal['id']}")
        assert isinstance(html, str) and "История этапов" in html
        return f"{len(html)} байт"
    check("карточка сделки открывается", card)

    # 8. изоляция брендов
    def isolation():
        # Чужой бренд закрыт на входе: ни доска, ни запись не отдаются.
        try:
            call("GET", "/crm/api/board?tenant_id=travelhub63", expect=403)
        except AssertionError as e:
            raise AssertionError(f"чужой бренд отдаёт доску: {e}")
        try:
            call("POST", "/crm/api/deals", {
                "tenant_id": "travelhub63", "title": "чужая", "stage_id": second["id"]}, expect=403)
        except AssertionError:
            raise AssertionError("этап чужого бренда принят")
        # Служебный ключ видит оба бренда — иначе мост заявок с сайта не смог бы работать.
        call("GET", "/crm/api/board?tenant_id=travelhub63", service=True)
        return "чужой бренд: доска 403, запись 403; служебный ключ видит оба"
    check("изоляция по tenant_id", isolation)

    # 9. чужой этап внутри воронки
    def wrong_funnel():
        try:
            call("GET", "/crm/api/funnels?tenant_id=travelhub63", expect=403)
        except AssertionError as e:
            raise AssertionError(f"чужие воронки читаются: {e}")
        fs = call("GET", "/crm/api/funnels?tenant_id=travelhub63", service=True)["items"]
        if not fs:
            return "у travelhub63 нет воронки — пропуск"
        try:
            call("POST", f"/crm/api/deals/{deal['id']}/stage",
                 {"stage_id": fs[0]["stages"][0]["id"]}, expect=403)
        except AssertionError as e:
            raise AssertionError(f"переход в чужую воронку не отклонён: {e}")
        return "воронки чужого бренда закрыты (403), переход в чужой этап отклонён"
    check("запрет перехода в чужую воронку", wrong_funnel)

    # 10. тур и туристы в сделке + список договоров (нужен вход владельцем)
    # сессия владельца уже открыта в начале main() — второй раз не заводим

    def tour_roundtrip():
        body = {
            "operator_id": None, "company_id": None, "deal_number": f"TEST-{stamp}",
            "country": "Египет", "departure_city": "Самара",
            "date_from": "2026-12-20", "date_to": "2026-12-30", "nights": 10,
            "hotel_info": "ALBATROS AQUA VITA 5*", "adults": 2, "children": 1,
            "tour_price": 285000, "info_service_price": 3000,
            "tourists": [{"fio": "Проверочный Турист", "birth_date": "1990-01-01"},
                         {"fio": "Проверочный Ребёнок", "birth_date": "2016-05-05", "is_child": True}],
        }
        call("POST", f"/crm/api/deals/{deal['id']}/tour", body)
        got = call("GET", f"/crm/api/deals/{deal['id']}/tour")
        assert got["tour"]["country"] == "Египет", "страна не сохранилась"
        assert float(got["tour"]["tour_price"]) == 285000, "цена не сохранилась"
        assert len(got["tourists"]) == 2, f"туристов {len(got['tourists'])}, ждали 2"
        assert got["tourists"][1]["is_child"] == 1, "ребёнок не отмечен"
        return f"тур сохранён, туристов {len(got['tourists'])}, цена {got['tour']['tour_price']}"
    check("тур и туристы в сделке", tour_roundtrip)

    def contracts_list():
        got = call("GET", f"/crm/api/deals/{deal['id']}/contracts")
        assert isinstance(got["items"], list), "нет списка договоров"
        return f"договоров по сделке: {len(got['items'])}"
    check("список договоров по сделке", contracts_list)

    # убираем сессию приёмки, чтобы в базе не копились живые входы
    import sqlite3
    con = sqlite3.connect(os.path.join(os.path.dirname(os.path.abspath(__file__)), "crm.db"))
    con.execute("DELETE FROM sessions WHERE user_agent IN ('test_crm', 'Python-urllib')")
    con.execute("DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE login LIKE 'qa-%')")
    con.execute("DELETE FROM users WHERE login LIKE 'qa-%'")
    con.commit()
    con.close()
    TOKEN = None

    print()
    print(f"ИТОГО: успешно {len(OK)}, провалено {len(FAIL)}")
    if FAIL:
        for n, e in FAIL:
            print(f"  - {n}: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
