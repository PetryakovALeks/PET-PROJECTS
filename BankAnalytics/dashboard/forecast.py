"""
Прогноз KPI филиалов на ближайшие месяцы и предупреждения о риске невыполнения плана.

Метод - экспоненциальное сглаживание Хольта с затухающим трендом:
    уровень  L(t) = α·y(t) + (1 − α)·(L(t−1) + φ·T(t−1))
    тренд    T(t) = β·(L(t) − L(t−1)) + (1 − β)·φ·T(t−1)
    прогноз  ŷ(t+h) = L(t) + (φ + φ² + … + φ^h)·T(t)
Параметры α, β, φ подбираются перебором по наименьшей ошибке прогноза на один шаг вперёд.
При β = 0 тренд не учитывается (простое экспоненциальное сглаживание): для рядов без
выраженного тренда этот вариант часто оказывается лучшим.

Интервал прогноза: ŷ ± 1,96·σ·√h, где σ - стандартное отклонение ошибок на один шаг.
План на будущие месяцы продолжается линейно по последним планам (для постоянного плана
это то же значение, для растущего плана портфеля - следующий шаг роста).

Вероятность выполнения плана: P = Φ((ŷ − план) / σh) для показателей «больше - лучше»
и P = Φ((план − ŷ) / σh) для оттока и доли NPL, где Φ - функция нормального распределения.
"""
import math
from datetime import date

import numpy as np

from bank import queries
from bank.db import fetch_all

LOWER_IS_BETTER = {"CHURN_RATE", "NPL_SHARE"}
ALPHAS = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
BETAS = [0.0, 0.1, 0.2, 0.3]
PHIS = [0.8, 0.9, 1.0]
HORIZON = 3


def holt(y, alpha, beta, phi):
    """Сглаживание ряда. Возвращает (ошибки прогноза на шаг вперёд, уровень, тренд)."""
    level = y[0]
    trend = (y[1] - y[0]) if beta > 0 else 0.0
    errors = []
    for t in range(1, len(y)):
        pred = level + phi * trend
        errors.append(y[t] - pred)
        new_level = alpha * y[t] + (1 - alpha) * (level + phi * trend)
        trend = beta * (new_level - level) + (1 - beta) * phi * trend if beta > 0 else 0.0
        level = new_level
    return np.array(errors), level, trend


def fit_forecast(y, horizon=HORIZON):
    """Подбор параметров и прогноз на horizon шагов с интервалом 95 %."""
    y = [float(v) for v in y]
    if len(y) < 4:
        raise ValueError("Для прогноза нужно не меньше 4 месяцев истории")
    best = None
    for a in ALPHAS:
        for b in BETAS:
            for p in PHIS if b > 0 else [1.0]:
                err, level, trend = holt(y, a, b, p)
                sse = float(np.sum(err[1:] ** 2))  # первую ошибку не считаем: она зависит от начальных значений
                if best is None or sse < best[0] - 1e-9:
                    best = (sse, a, b, p, err, level, trend)
    _sse, a, b, p, err, level, trend = best
    sigma = float(np.std(err[1:], ddof=1)) if len(err) > 2 else float(abs(err[-1]))
    fc, lo, hi, damp = [], [], [], 0.0
    for h in range(1, horizon + 1):
        damp += p ** h
        v = level + damp * trend
        w = 1.96 * sigma * math.sqrt(h)
        fc.append(v)
        lo.append(v - w)
        hi.append(v + w)
    method = "простое сглаживание" if b == 0 else ("Хольт" if p == 1.0 else "Хольт с затуханием тренда")
    return {"forecast": fc, "lo": lo, "hi": hi, "sigma": sigma, "alpha": a, "beta": b, "phi": p, "method": method,
            "mape": float(np.mean(np.abs(err[1:]) / np.maximum(np.abs(np.array(y[2:])), 1e-9))) * 100}


def extend_plan(plan, horizon=HORIZON):
    """Продолжение плана: линейный тренд по последним 6 месяцам."""
    vals = [float(v) for v in plan if v is not None][-6:]
    if not vals:
        return [None] * horizon
    if len(vals) == 1:
        return vals * horizon
    k, b = np.polyfit(np.arange(len(vals)), vals, 1)
    return [round(float(k * (len(vals) - 1 + h) + b), 6) for h in range(1, horizon + 1)]


def _norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def plan_probability(code, forecast, plan, sigma_h):
    if plan is None:
        return None
    if sigma_h <= 0:
        ok = forecast <= plan if code in LOWER_IS_BETTER else forecast >= plan
        return 1.0 if ok else 0.0
    z = (plan - forecast) / sigma_h if code in LOWER_IS_BETTER else (forecast - plan) / sigma_h
    return _norm_cdf(z)


def next_months(last, n=HORIZON):
    out, y, m = [], last.year, last.month
    for _ in range(n):
        m += 1
        if m > 12:
            y, m = y + 1, 1
        out.append(date(y, m, 1))
    return out


def series(kpi_code, branch_id=None):
    """История плана и факта: по филиалу или по банку в целом (сумма, для % - среднее)."""
    if branch_id:
        return fetch_all("""
            SELECT period, plan_value::float AS plan, fact_value::float AS fact
            FROM mart.kpi_value WHERE kpi_code = %s AND branch_id = %s ORDER BY period
        """, [kpi_code, branch_id])
    return [{"period": r["period"], "plan": float(r["plan"] or 0), "fact": float(r["fact"] or 0)}
            for r in queries.kpi_dynamics(kpi_code)]


def forecast_kpi(kpi_code, branch_id=None, horizon=HORIZON):
    rows = series(kpi_code, branch_id)
    if len(rows) < 4:
        return None
    res = fit_forecast([r["fact"] for r in rows], horizon)
    res["periods"] = [r["period"] for r in rows]
    res["fact"] = [r["fact"] for r in rows]
    res["plan"] = [r["plan"] for r in rows]
    res["fc_periods"] = next_months(rows[-1]["period"], horizon)
    res["plan_fc"] = extend_plan(res["plan"], horizon)
    res["prob"] = [plan_probability(kpi_code, f, p, res["sigma"] * math.sqrt(h + 1))
                   for h, (f, p) in enumerate(zip(res["forecast"], res["plan_fc"]))]
    return res


def warnings(horizon_month=1):
    """Прогноз выполнения плана на следующий месяц по всем филиалам и KPI.
    Отсортировано по вероятности выполнения плана, самые проблемные - первыми."""
    kpis = fetch_all("SELECT kpi_code, name, unit FROM mart.kpi ORDER BY kpi_code")
    branches = fetch_all("SELECT branch_id, name FROM ref.branch ORDER BY branch_id")
    out = []
    h = horizon_month - 1
    for k in kpis:
        for b in branches:
            res = forecast_kpi(k["kpi_code"], b["branch_id"])
            if not res:
                continue
            plan, fc, p = res["plan_fc"][h], res["forecast"][h], res["prob"][h]
            if p is None:
                continue
            pct = None
            if plan:
                pct = (plan / fc * 100 if k["kpi_code"] in LOWER_IS_BETTER and fc else fc / plan * 100)
            out.append({"kpi_code": k["kpi_code"], "kpi": k["name"], "unit": k["unit"], "branch_id": b["branch_id"],
                        "branch": b["name"], "period": res["fc_periods"][h], "forecast": fc,
                        "lo": res["lo"][h], "hi": res["hi"][h], "plan": plan, "pct": pct, "prob": p,
                        "level": "HIGH" if p < 0.4 else "MEDIUM" if p < 0.7 else "LOW",
                        "last_fact": res["fact"][-1], "method": res["method"]})
    out.sort(key=lambda r: r["prob"])
    return out
