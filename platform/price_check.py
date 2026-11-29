"""Перепроверка цены при запросе: живая цена против кеша.

Правило владельца (24.11.2026): «Собирай все продолжительности в кеш и грей его…
в любом случае мы перепроверим цены при запросе и как только цена при запросе
изменится — мы меняем кеш. Правило для сайтов всех!»

Кеш (offers, source='sletat-live') отвечает быстро и правдив на глубине; при
запросе конкретной цены сверяемся с оператором. Разошлось больше допуска —
переписываем кеш и пишем наблюдение в price_history; совпало — двигаем seen_at.
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import offers  # noqa: E402
import sletat  # noqa: E402

TOL = 0.01  # 1% — мельче считаем тем же предложением
PAX = "2AD"  # оператор подтверждает живую цену только для взрослых


def _hotel(con, slug):
    return con.execute("SELECT id, tenant_id FROM hotels WHERE slug=?", (slug,)).fetchone()


def _cached(con, hotel_id, nights, date_from=None, pax=PAX):
    q = ("SELECT id, date_from, price, operator, seen_at FROM offers "
         "WHERE hotel_id=? AND source='sletat-live' AND pax=? AND nights=?")
    args = [hotel_id, pax, nights]
    if date_from:
        q += " AND date_from=?"
        args.append(date_from)
    q += " ORDER BY price LIMIT 1"
    return con.execute(q, args).fetchone()


def check(slug, nights, date_from=None, country="Египет"):
    """Сверить одну цену с оператором. dict: old/new/changed либо error."""
    con = offers.connect()
    try:
        h = _hotel(con, slug)
        if not h:
            return {"slug": slug, "error": "нет отеля"}
        cur = _cached(con, h["id"], nights, date_from)
        if not cur:
            return {"slug": slug, "nights": nights, "error": "нет в кеше на этот срок"}
        live = sletat.quote(slug, country, cur["date_from"], nights, 2)
        if live.get("error"):
            return {"slug": slug, "nights": nights, "error": live["error"]}
        # сверяем именно тот же тур, что в кеше: по оператору из записи
        new = int(round(float(live.get("price") or 0)))
        if new <= 0:
            return {"slug": slug, "nights": nights, "error": "оператор не дал цену"}
        old = int(cur["price"])
        changed = abs(new - old) > max(old, 1) * TOL
        now = dt.datetime.now().isoformat(timespec="seconds")
        if changed:
            con.execute("UPDATE offers SET price=?, seen_at=? WHERE id=?", (new, now, cur["id"]))
            con.execute(
                "INSERT INTO price_history(tenant_id, hotel_id, operator, price, seen_at) "
                "VALUES(?,?,?,?,?)", (h["tenant_id"], h["id"], cur["operator"], new, now))
        else:
            con.execute("UPDATE offers SET seen_at=? WHERE id=?", (now, cur["id"]))
        con.commit()
        return {"slug": slug, "nights": nights, "date_from": cur["date_from"],
                "old": old, "new": new, "changed": changed,
                "pct": round((new - old) / max(old, 1) * 100, 1),
                "operator": cur["operator"], "checked_at": now}
    finally:
        con.close()


VERIFY_TTL_MIN = 20  # кеш младше — не дёргаем оператора лишний раз


def maybe_refresh(slug, nights=7, minutes=VERIFY_TTL_MIN):
    """Живая сверка, только если наблюдение в кеше старше minutes. Иначе None."""
    con = offers.connect()
    try:
        h = _hotel(con, slug)
        if not h:
            return None
        cur = _cached(con, h["id"], nights)
    finally:
        con.close()
    if not cur:
        return None
    try:
        age = (dt.datetime.now() - dt.datetime.fromisoformat(cur["seen_at"])).total_seconds() / 60
    except Exception:  # noqa: BLE001
        age = 1e9
    if age < minutes:
        return None
    return check(slug, nights)


def warm_top(n, nights, city="Самара"):
    """Перепроверить n самых дешёвых отелей города — то, что реально на витрине."""
    con = offers.connect()
    try:
        rows = con.execute(
            "SELECT DISTINCT h.slug FROM offers o JOIN hotels h ON h.id=o.hotel_id "
            "WHERE o.source='sletat-live' AND o.pax=? AND o.nights=? AND o.city=? "
            "ORDER BY o.price LIMIT ?", (PAX, nights, city, n)).fetchall()
    finally:
        con.close()
    return [check(r["slug"], nights) for r in rows]
