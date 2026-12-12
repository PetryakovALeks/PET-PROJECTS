"""
Формирование истории финансовых показателей банка для модуля прогнозирования.

В учебной базе bank_ais операции клиентов есть только за последние 12 месяцев, а для обучения
моделей прогноза нужна история за несколько лет. Поэтому помесячная управленческая отчётность
банка (процентные доходы и расходы, комиссии, операционные расходы, резервы, портфель и
средства клиентов) формируется модельно, по экономическим зависимостям:

* остатки кредитного портфеля и средств клиентов за 2026 год берутся из базы (mart.kpi_value,
  сумма по филиалам), а более ранние значения восстанавливаются назад по темпам роста,
  которые различаются по периодам (пандемия 2020 года, шок 2022 года, высокие ставки 2024-2025 гг.);
* доходность кредитов и стоимость привлечения зависят от ключевой ставки Банка России
  с запаздыванием (кредиты переоцениваются медленнее, вклады - быстрее);
* у комиссий и операционных расходов есть сезонность (декабрьский пик, январский спад);
* стоимость риска резко растёт в кризисные периоды.

Генератор детерминирован (фиксированное зерно), поэтому при каждой загрузке получаются
одни и те же данные и результаты обучения воспроизводимы.
"""
from datetime import date
from decimal import Decimal

import numpy as np
from django.db import transaction

from bank.db import fetch_all

from .models import FinIndicator, FinValue

FIRST_PERIOD = date(2019, 1, 1)
TAX_RATE = 0.20
SEED = 2026

# Справочник показателей: код, наименование, тип, группа, прогнозируется ли моделью, формула, рост - хорошо
INDICATORS = [
    ("INT_INCOME", "Процентные доходы", "flow", "Доходы", True, "", True),
    ("INT_EXPENSE", "Процентные расходы", "flow", "Расходы", True, "", False),
    ("NII", "Чистый процентный доход", "flow", "Финансовый результат", False,
     "Процентные доходы − процентные расходы", True),
    ("FEE_INCOME", "Чистый комиссионный доход", "flow", "Доходы", True, "", True),
    ("OPEX", "Операционные расходы", "flow", "Расходы", True, "", False),
    ("PROVISIONS", "Отчисления в резервы на возможные потери", "flow", "Расходы", True, "", False),
    ("NET_PROFIT", "Чистая прибыль", "flow", "Финансовый результат", False,
     "(ЧПД + комиссии − опер. расходы − резервы) × (1 − 20 %)", True),
    ("LOAN_PORTFOLIO", "Кредитный портфель", "stock", "Баланс", True, "", True),
    ("CLIENT_FUNDS", "Средства клиентов", "stock", "Баланс", True, "", True),
    ("KEY_RATE", "Ключевая ставка Банка России", "rate", "Внешние факторы", False, "", False),
]
TARGETS = [c for c, _n, _k, _g, is_target, _f, _h in INDICATORS if is_target]

# Решения Банка России по ключевой ставке до осени 2024 года (дата начала действия, ставка, %).
# Более поздние значения читаются из справочника ref.key_rate базы bank_ais.
KEY_RATE_HISTORY = [
    (date(2018, 12, 17), 7.75), (date(2019, 6, 17), 7.50), (date(2019, 7, 29), 7.25), (date(2019, 9, 9), 7.00),
    (date(2019, 10, 28), 6.50), (date(2019, 12, 16), 6.25), (date(2020, 2, 10), 6.00), (date(2020, 4, 27), 5.50),
    (date(2020, 6, 22), 4.50), (date(2020, 7, 27), 4.25), (date(2021, 3, 22), 4.50), (date(2021, 4, 26), 5.00),
    (date(2021, 6, 15), 5.50), (date(2021, 7, 26), 6.50), (date(2021, 9, 13), 6.75), (date(2021, 10, 25), 7.50),
    (date(2021, 12, 20), 8.50), (date(2022, 2, 14), 9.50), (date(2022, 2, 28), 20.00), (date(2022, 4, 11), 17.00),
    (date(2022, 5, 4), 14.00), (date(2022, 5, 27), 11.00), (date(2022, 6, 14), 9.50), (date(2022, 7, 25), 8.00),
    (date(2022, 9, 19), 7.50), (date(2023, 7, 24), 8.50), (date(2023, 8, 15), 12.00), (date(2023, 9, 18), 13.00),
    (date(2023, 10, 30), 15.00), (date(2023, 12, 18), 16.00), (date(2024, 7, 29), 18.00), (date(2024, 9, 16), 19.00),
]

FEE_SEASON = [0.86, 0.94, 1.00, 1.00, 0.98, 1.03, 1.05, 1.06, 1.00, 1.01, 1.03, 1.17]
OPEX_SEASON = [0.90, 0.97, 1.04, 1.00, 0.99, 1.00, 1.01, 0.99, 1.00, 1.01, 1.02, 1.32]


def months_between(start, end):
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append(date(y, m, 1))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def key_rate_by_month(periods):
    """Ключевая ставка, действовавшая на 15-е число каждого месяца."""
    decisions = list(KEY_RATE_HISTORY)
    last_known = decisions[-1][0]
    for r in fetch_all("SELECT date_from, rate::float AS rate FROM ref.key_rate ORDER BY date_from"):
        if r["date_from"] > last_known:
            decisions.append((r["date_from"], r["rate"]))
    out = []
    for p in periods:
        day = date(p.year, p.month, 15)
        out.append([rate for d, rate in decisions if d <= day][-1])
    return np.array(out)


def _between(p, a, b):
    return date(*a, 1) <= p <= date(*b, 1)


def _loan_growth(p):
    if _between(p, (2020, 4), (2020, 6)):
        return -0.003
    if _between(p, (2020, 7), (2021, 12)):
        return 0.016
    if _between(p, (2022, 3), (2022, 6)):
        return -0.010
    if _between(p, (2022, 7), (2023, 12)):
        return 0.014
    if _between(p, (2024, 10), (2025, 6)):
        return 0.003
    if _between(p, (2025, 7), (2025, 12)):
        return 0.007
    return 0.010 if p.year == 2024 else 0.011


def _funds_growth(p):
    if p == date(2022, 2, 1):
        return -0.040
    if _between(p, (2022, 3), (2022, 5)):
        return 0.030
    if _between(p, (2023, 8), (2024, 12)):
        return 0.016
    if p.year == 2025:
        return 0.012
    season = {12: 0.025, 1: -0.020}.get(p.month, 0.0)
    return 0.009 + season


def _cost_of_risk(p):
    if _between(p, (2020, 4), (2020, 9)):
        return 0.032
    if _between(p, (2022, 3), (2022, 8)):
        return 0.036
    if _between(p, (2024, 11), (2025, 8)):
        return 0.021
    return 0.011


def anchor_stocks(periods):
    """Факт портфеля и пассивов за 2026 год из витрины KPI (сумма по филиалам, тыс. руб.)."""
    rows = fetch_all("""
        SELECT kpi_code, period, sum(fact_value)::float AS fact FROM mart.kpi_value
        WHERE kpi_code IN ('LOAN_PORTFOLIO', 'PASSIVES') GROUP BY 1, 2 ORDER BY 2
    """)
    loans = {r["period"]: r["fact"] for r in rows if r["kpi_code"] == "LOAN_PORTFOLIO"}
    funds = {r["period"]: r["fact"] for r in rows if r["kpi_code"] == "PASSIVES"}
    return loans, funds


def build_history(end=None):
    """Строит помесячную историю показателей. Возвращает (список периодов, {код: массив значений})."""
    rng = np.random.default_rng(SEED)
    loans_fact, funds_fact = anchor_stocks(None)
    if end is None:
        end = max(loans_fact) if loans_fact else date(2026, 10, 1)
    periods = months_between(FIRST_PERIOD, end)
    n = len(periods)
    key = key_rate_by_month(periods)

    # остатки: от последнего известного месяца назад по темпам роста
    loans, funds = np.zeros(n), np.zeros(n)
    last_loan = loans_fact.get(periods[-1], 4_500_000.0)
    last_fund = funds_fact.get(periods[-1], 5_900_000.0)
    loans[-1], funds[-1] = last_loan, last_fund
    for i in range(n - 1, 0, -1):
        p = periods[i]
        if p in loans_fact and periods[i - 1] in loans_fact:
            loans[i - 1] = loans_fact[periods[i - 1]]
        else:
            g = _loan_growth(p) + (-0.006 if p.month == 1 else 0) + rng.normal(0, 0.005)
            loans[i - 1] = loans[i] / (1 + g)
        if p in funds_fact and periods[i - 1] in funds_fact:
            funds[i - 1] = funds_fact[periods[i - 1]]
        else:
            g = _funds_growth(p) + rng.normal(0, 0.010)
            funds[i - 1] = funds[i] / (1 + g)

    def lag(arr, k):
        return np.concatenate([np.repeat(arr[0], k), arr[:-k]])

    loans_avg = (loans + lag(loans, 1)) / 2
    funds_avg = (funds + lag(funds, 1)) / 2
    # доходность кредитов реагирует на ставку через 3 месяца, стоимость вкладов - через 1 месяц
    loan_yield = 0.085 + 0.62 * lag(key, 3) / 100
    fund_cost = 0.012 + 0.46 * lag(key, 1) / 100
    int_income = loans_avg * loan_yield / 12 * (1 + rng.normal(0, 0.015, n))
    int_expense = funds_avg * fund_cost / 12 * (1 + rng.normal(0, 0.015, n))

    t = np.arange(n)
    month_idx = np.array([p.month - 1 for p in periods])
    fee = 6170 * 1.008 ** t * np.array(FEE_SEASON)[month_idx] * (1 + rng.normal(0, 0.03, n))
    opex = 12560 * 1.0065 ** t * np.array(OPEX_SEASON)[month_idx] * (1 + rng.normal(0, 0.025, n))
    cor = np.array([_cost_of_risk(p) for p in periods])
    provisions = loans * cor / 12 * rng.lognormal(0, 0.18, n)

    nii = int_income - int_expense
    pretax = nii + fee - opex - provisions
    net_profit = np.where(pretax > 0, pretax * (1 - TAX_RATE), pretax)
    values = {
        "INT_INCOME": int_income, "INT_EXPENSE": int_expense, "NII": nii, "FEE_INCOME": fee, "OPEX": opex,
        "PROVISIONS": provisions, "NET_PROFIT": net_profit, "LOAN_PORTFOLIO": loans, "CLIENT_FUNDS": funds,
        "KEY_RATE": key,
    }
    return periods, {k: np.round(v, 2) for k, v in values.items()}


@transaction.atomic
def load_history():
    """Заполняет справочник показателей и таблицу значений. Повторный вызов перезаписывает данные."""
    for order, (code, name, kind, group, is_target, formula, hib) in enumerate(INDICATORS, start=1):
        FinIndicator.objects.update_or_create(code=code, defaults={
            "name": name, "kind": kind, "group": group, "is_target": is_target, "formula": formula,
            "higher_is_better": hib, "order": order, "unit": "%" if kind == "rate" else "тыс. руб."})
    periods, values = build_history()
    FinValue.objects.all().delete()
    rows = []
    for code, arr in values.items():
        for p, v in zip(periods, arr):
            rows.append(FinValue(indicator_id=code, period=p, value=Decimal(str(round(float(v), 2))),
                                 source="справочник ЦБ" if code == "KEY_RATE" else "отчётность"))
    FinValue.objects.bulk_create(rows)
    return len(periods), len(rows)


def load_series():
    """Все ряды из базы: (периоды, {код: np.array}). Порядок периодов - по возрастанию."""
    rows = FinValue.objects.order_by("period").values_list("indicator_id", "period", "value")
    data, periods = {}, []
    for code, p, v in rows:
        data.setdefault(code, {})[p] = float(v)
        if code == "KEY_RATE":
            periods.append(p)
    return periods, {code: np.array([d[p] for p in periods]) for code, d in data.items()}
