# Расчёты B2B. Вызывается только из раздела /staff: результат в публичные страницы и JSON не попадает.
# Если в проекте уже есть своя service.b2b_math — оставьте её и поправьте импорт в app.py.


def b2b_math(buy_eur: float, agent_commission_pct: float, markup_pct: float) -> dict:
    # Закупка — сколько платим поставщику. Наценка — наш процент сверху закупки.
    # Комиссия агента считается от цены продажи. Маржа — что остаётся нам после закупки и комиссии.
    buy = max(float(buy_eur), 0.0)
    sale = buy * (1 + float(markup_pct) / 100)
    commission = sale * float(agent_commission_pct) / 100
    margin = sale - buy - commission
    return {
        'sale_eur': round(sale, 2),
        'commission_eur': round(commission, 2),
        'margin_eur': round(margin, 2),
        'margin_pct': round(margin / sale * 100, 1) if sale > 0 else 0.0,
    }
