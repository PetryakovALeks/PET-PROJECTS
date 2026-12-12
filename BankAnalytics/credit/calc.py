"""Расчёт аннуитетного графика платежей (те же формулы, что в ЛР3 и в представлении v_loan_schedule)."""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal


def add_months(d: date, m: int) -> date:
    import calendar
    y, mo = divmod(d.month - 1 + m, 12)
    year, month = d.year + y, mo + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def money(x) -> Decimal:
    return Decimal(x).quantize(Decimal("0.01"), ROUND_HALF_UP)


def annuity_schedule(amount, rate, term, start: date):
    """Возвращает (платёж, список строк графика). rate - годовая ставка в процентах."""
    s = Decimal(str(amount))
    j = Decimal(str(rate)) / Decimal(1200)
    payment = money(s * j * (1 + j) ** term / ((1 + j) ** term - 1)) if j else money(s / term)
    rest, rows = s, []
    for m in range(1, term + 1):
        interest = money(rest * j)
        principal = rest if m == term else payment - interest
        rest -= principal
        rows.append({"n": m, "date": add_months(start, m), "payment": interest + principal,
                     "interest": interest, "principal": principal, "rest": rest})
    return payment, rows
