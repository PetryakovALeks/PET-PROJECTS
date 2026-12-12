"""
Предобработка рядов и формирование признаков для моделей прогноза.

Модели предсказывают не сам показатель, а его логарифмический темп прироста за месяц:
    z(t) = ln y(t) − ln y(t−1).
Так ряд становится стационарнее (уходит общий тренд роста банка), а прогноз уровня
восстанавливается обратно: y(t) = y(t−1) · exp(ẑ(t)).

Признаки для месяца t (всё известно на конец месяца t−1):
    темпы прироста с лагами 1, 2, 3 и 12 месяцев (лаг 12 - тот же месяц прошлого года, сезонность),
    средний темп за последние 3 и 12 месяцев (краткосрочная и годовая тенденция),
    номер месяца в виде синуса и косинуса (календарь без «разрыва» между декабрём и январём),
    ключевая ставка в прошлом месяце и её изменение за 3 месяца (внешний фактор).
"""
import math

import numpy as np

FEATURES = ["z_lag1", "z_lag2", "z_lag3", "z_lag12", "z_ma3", "z_ma12", "month_sin", "month_cos",
            "key_rate", "key_chg3"]
FEATURE_NAMES = {
    "z_lag1": "Темп прироста месяц назад", "z_lag2": "Темп прироста 2 мес. назад",
    "z_lag3": "Темп прироста 3 мес. назад", "z_lag12": "Темп прироста год назад (сезонность)",
    "z_ma3": "Средний темп за 3 мес.", "z_ma12": "Средний темп за 12 мес.",
    "month_sin": "Месяц года (синус)", "month_cos": "Месяц года (косинус)",
    "key_rate": "Ключевая ставка", "key_chg3": "Изменение ключевой ставки за 3 мес.",
}
MIN_HISTORY = 14  # первый месяц, для которого есть все лаги: z(t−12) требует y(t−13)


def growth(y):
    """Логарифмические темпы прироста. z[0] не определён (NaN)."""
    y = np.asarray(y, dtype=float)
    z = np.full(len(y), np.nan)
    z[1:] = np.diff(np.log(y))
    return z


def feature_row(z, key, month, t):
    """Признаки для прогноза z[t] по данным до t−1 включительно. month - номер месяца t (1..12)."""
    angle = 2 * math.pi * (month - 1) / 12
    return [
        z[t - 1], z[t - 2], z[t - 3], z[t - 12],
        float(np.mean(z[t - 3:t])), float(np.mean(z[t - 12:t])),
        math.sin(angle), math.cos(angle),
        key[t - 1], key[t - 1] - key[t - 4],
    ]


def build_dataset(y, key, periods, end=None):
    """Обучающая выборка (X, z) по истории до индекса end (не включая)."""
    end = len(y) if end is None else end
    z = growth(y[:end])
    X, target = [], []
    for t in range(MIN_HISTORY, end):
        X.append(feature_row(z, key, periods[t].month, t))
        target.append(z[t])
    return np.array(X), np.array(target)


def next_month(d):
    return d.replace(year=d.year + 1, month=1) if d.month == 12 else d.replace(month=d.month + 1)


def future_periods(last, horizon):
    out, d = [], last
    for _ in range(horizon):
        d = next_month(d)
        out.append(d)
    return out


def key_rate_path(last_rate, horizon, scenario="base", target=None):
    """Сценарий ключевой ставки на горизонт прогноза.
    base - ставка не меняется; soft - снижение на 0,25 п.п. в месяц (не ниже 7,5 %);
    tight - повышение на 2 п.п. в первый месяц; custom - линейный переход к ставке target."""
    if scenario == "soft":
        return [max(7.5, last_rate - 0.25 * h) for h in range(1, horizon + 1)]
    if scenario == "tight":
        return [last_rate + 2.0] * horizon
    if scenario == "custom" and target is not None:
        return [last_rate + (target - last_rate) * h / horizon for h in range(1, horizon + 1)]
    return [last_rate] * horizon
