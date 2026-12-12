"""
Интеллектуальный модуль прогнозирования финансовых показателей банка.

Для каждого прогнозируемого показателя сравниваются семь моделей:
    1) сезонная наивная модель - «темп прироста как год назад» (опорный уровень качества);
    2) экспоненциальное сглаживание Хольта (статистический метод, которым в АИС уже
       прогнозируются KPI филиалов, см. dashboard/forecast.py);
    3) линейная регрессия с L2-регуляризацией (Ridge) на признаках из features.py;
    4) случайный лес регрессионных деревьев;
    5) градиентный бустинг деревьев;
    6) многослойный перцептрон (нейронная сеть 10-16-8-1, ReLU, оптимизатор Adam);
    7) ансамбль - среднее прогнозов моделей 3-6.

Качество проверяется ретроспективно со скользящим началом прогноза (rolling origin):
модель обучается только на данных до месяца o и прогнозирует месяцы o, o+1, ..., o+H−1,
затем начало сдвигается на месяц вперёд. По ошибкам на 12 таких «срезах» считаются MAPE,
MAE и RMSE; лучшая модель выбирается по наименьшей MAPE. Стандартное отклонение
относительных ошибок на каждом шаге h даёт интервал прогноза ±1,96·σh.

Производные показатели (чистый процентный доход и чистая прибыль) моделью не обучаются,
а собираются из прогнозов слагаемых по формулам отчётности.
"""
import math
from datetime import datetime

import joblib
import numpy as np
from django.conf import settings
from django.db import transaction
from sklearn.compose import TransformedTargetRegressor
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.neural_network import MLPRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from dashboard.forecast import fit_forecast

from . import datagen
from .features import FEATURES, build_dataset, feature_row, future_periods, growth, key_rate_path
from .models import ForecastPoint, ForecastRun

H = 6            # горизонт ретро-проверки, месяцев
ORIGINS = 12     # число срезов ретро-проверки
Z95 = 1.96

NAIVE, HOLT, RIDGE, FOREST, BOOST, MLP, ENSEMBLE = (
    "Сезонная наивная", "Сглаживание Хольта", "Линейная регрессия", "Случайный лес",
    "Градиентный бустинг", "Нейронная сеть (MLP)", "Ансамбль моделей")
ML_MODELS = {
    RIDGE: lambda: make_pipeline(StandardScaler(), Ridge(alpha=3.0)),
    FOREST: lambda: RandomForestRegressor(n_estimators=200, max_depth=5, min_samples_leaf=3, random_state=42),
    BOOST: lambda: GradientBoostingRegressor(n_estimators=150, learning_rate=0.05, max_depth=2, subsample=0.8,
                                             random_state=42),
    # у нейросети стандартизуются и признаки, и целевая переменная (темпы прироста малы по модулю)
    MLP: lambda: TransformedTargetRegressor(
        regressor=make_pipeline(StandardScaler(), MLPRegressor(
            hidden_layer_sizes=(16, 8), activation="relu", solver="adam", alpha=0.5, learning_rate_init=0.005,
            max_iter=1500, tol=1e-6, n_iter_no_change=100, random_state=42)),
        transformer=StandardScaler()),
}
ALL_MODELS = [NAIVE, HOLT, RIDGE, FOREST, BOOST, MLP, ENSEMBLE]
DERIVED = {"NII": ("INT_INCOME", "INT_EXPENSE"), "NET_PROFIT": None}
SUM_MODEL = "Сборка из прогнозов слагаемых"


# ---------- прогноз одной моделью ----------

def fit_ml(name, y, key, periods, end=None):
    """Обучает ML-модель на истории до индекса end. Целевая переменная - темп прироста z(t)."""
    X, z = build_dataset(y, key, periods, end)
    model = ML_MODELS[name]()
    model.fit(X, z)
    return model


def growth_bounds(y, n_hist):
    """Допустимый диапазон темпа прироста: наблюдавшийся в истории минимум и максимум,
    расширенные на четверть размаха. Ограничение не даёт рекурсивному прогнозу «разойтись»,
    когда ошибка одного шага попадает в признаки следующих шагов."""
    z = growth(y[:n_hist])[1:]
    lo, hi = float(np.min(z)), float(np.max(z))
    pad = (hi - lo) * 0.25
    return lo - pad, hi + pad


def recursive_forecast(model, y, key_full, periods_full, n_hist, horizon):
    """Рекурсивный прогноз на horizon шагов: каждый спрогнозированный темп подставляется
    в лаги следующего шага. key_full и periods_full покрывают историю и горизонт."""
    z = list(growth(y[:n_hist]))
    z_min, z_max = growth_bounds(y, n_hist)
    level = float(y[n_hist - 1])
    out = []
    for h in range(horizon):
        t = n_hist + h
        x = feature_row(np.array(z + [np.nan]), key_full, periods_full[t].month, t)
        z_hat = min(max(float(model.predict(np.array([x]))[0]), z_min), z_max)
        level *= math.exp(z_hat)
        z.append(z_hat)
        out.append(level)
    return out


def naive_forecast(y, n_hist, horizon):
    """Сезонная наивная модель: в каждом месяце тот же темп прироста, что год назад."""
    z = list(growth(y[:n_hist]))
    level, out = float(y[n_hist - 1]), []
    for h in range(horizon):
        z_hat = z[n_hist + h - 12]
        level *= math.exp(z_hat)
        z.append(z_hat)
        out.append(level)
    return out


def holt_forecast(y, n_hist, horizon):
    return list(fit_forecast(list(y[:n_hist]), horizon)["forecast"])


def forecast_all(fitted, y, key_full, periods_full, n_hist, horizon):
    """Прогнозы всех моделей: {модель: [значения на горизонт]}."""
    res = {NAIVE: naive_forecast(y, n_hist, horizon), HOLT: holt_forecast(y, n_hist, horizon)}
    for name, model in fitted.items():
        res[name] = recursive_forecast(model, y, key_full, periods_full, n_hist, horizon)
    res[ENSEMBLE] = list(np.mean([res[n] for n in ML_MODELS], axis=0))
    return res


# ---------- ретро-проверка ----------

def metrics(actual, predicted):
    a, p = np.array(actual, dtype=float), np.array(predicted, dtype=float)
    err = p - a
    return {"mape": float(np.mean(np.abs(err) / np.abs(a))) * 100, "mae": float(np.mean(np.abs(err))),
            "rmse": float(np.sqrt(np.mean(err ** 2)))}


def backtest(y, key, periods, horizon=H, origins=ORIGINS):
    """Ретро-проверка со скользящим началом. Возвращает {модель: [[прогноз h=1..H] по срезам]} и факты."""
    n = len(y)
    starts = list(range(n - horizon - origins + 1, n - horizon + 1))
    preds = {m: [] for m in ALL_MODELS}
    facts = []
    for o in starts:
        fitted = {name: fit_ml(name, y, key, periods, end=o) for name in ML_MODELS}
        res = forecast_all(fitted, y, key, periods, o, horizon)
        for m in ALL_MODELS:
            preds[m].append(res[m])
        facts.append(list(y[o:o + horizon]))
    return starts, preds, facts


def summarize(preds, facts, horizon=H):
    """Метрики каждой модели и σ относительной ошибки по шагам горизонта."""
    out = {}
    for m, rows in preds.items():
        flat_p = [v for r in rows for v in r]
        flat_a = [v for r in facts for v in r]
        mt = metrics(flat_a, flat_p)
        rel = np.array(rows) / np.array(facts) - 1
        mt["sigma_h"] = [float(np.std(rel[:, h], ddof=1)) for h in range(horizon)]
        mt["mape_h"] = [float(np.mean(np.abs(rel[:, h]))) * 100 for h in range(horizon)]
        out[m] = mt
    return out


def combine(code, comp):
    """Производный показатель из прогнозов слагаемых (массивы одинаковой длины)."""
    nii = np.array(comp["INT_INCOME"]) - np.array(comp["INT_EXPENSE"])
    if code == "NII":
        return nii
    pretax = nii + np.array(comp["FEE_INCOME"]) - np.array(comp["OPEX"]) - np.array(comp["PROVISIONS"])
    return np.where(pretax > 0, pretax * (1 - datagen.TAX_RATE), pretax)


# ---------- обучение и сохранение ----------

def train_all(user="system"):
    """Ретро-проверка и обучение моделей по всем показателям. Возвращает список записей журнала."""
    periods, series = datagen.load_series()
    if len(periods) < MIN_MONTHS:
        raise ValueError(f"Для обучения нужно не меньше {MIN_MONTHS} месяцев истории, в базе {len(periods)}")
    key = series["KEY_RATE"]
    bundle = {"trained_at": datetime.now().isoformat(timespec="seconds"), "last_period": periods[-1],
              "models": {}, "best": {}, "sigma": {}, "features": FEATURES}
    bt_store, results = {}, {}
    for code in datagen.TARGETS:
        y = series[code]
        starts, preds, facts = backtest(y, key, periods)
        summ = summarize(preds, facts)
        best = min(summ, key=lambda m: summ[m]["mape"])
        fitted = {name: fit_ml(name, y, key, periods) for name in ML_MODELS}
        bundle["models"][code] = fitted
        bundle["best"][code] = best
        bundle["sigma"][code] = {m: summ[m]["sigma_h"] for m in summ}
        bt_store[code] = (starts, preds, facts)
        results[code] = summ

    # производные показатели: ретро-проверка сборки из прогнозов лучших моделей слагаемых
    for code in DERIVED:
        starts = bt_store["INT_INCOME"][0]
        rows_p, rows_a = [], []
        for i, o in enumerate(starts):
            comp_p = {c: bt_store[c][1][bundle["best"][c]][i] for c in datagen.TARGETS}
            rows_p.append(list(combine(code, comp_p)))
            rows_a.append(list(series[code][o:o + H]))
        summ = summarize({SUM_MODEL: rows_p}, rows_a)
        bundle["best"][code] = SUM_MODEL
        bundle["sigma"][code] = {SUM_MODEL: summ[SUM_MODEL]["sigma_h"]}
        bt_store[code] = (starts, {SUM_MODEL: rows_p}, rows_a)
        results[code] = summ

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    settings.ML_MODELS_DIR.mkdir(exist_ok=True)
    path = settings.ML_MODELS_DIR / f"finforecast_{stamp}.joblib"
    joblib.dump(bundle, path)
    runs = _save_runs(user, periods, series, bundle, results, bt_store, path)
    return runs


def _importance(fitted):
    """Важность признаков: среднее по случайному лесу и градиентному бустингу (сумма = 1)."""
    imp = (np.array(fitted[FOREST].feature_importances_) + np.array(fitted[BOOST].feature_importances_)) / 2
    return {f: float(v) for f, v in zip(FEATURES, imp / imp.sum())}


@transaction.atomic
def _save_runs(user, periods, series, bundle, results, bt_store, path):
    runs = []
    n_obs = len(periods) - 14
    for code, summ in results.items():
        starts, preds, facts = bt_store[code]
        fitted = bundle["models"].get(code)
        run = ForecastRun.objects.create(
            user=user, indicator_id=code, train_from=periods[0], train_to=periods[-1], observations=n_obs,
            horizon=H, best_model=bundle["best"][code], metrics=summ,
            importance=_importance(fitted) if fitted else {},
            loss_curve=[float(v) for v in fitted[MLP].regressor_[-1].loss_curve_] if fitted else [],
            backtest={"origins": [periods[o].isoformat() for o in starts], "facts": facts,
                      "preds": {m: preds[m] for m in preds}},
            model_file=path.name)
        fc = forecast(code, horizon=12, bundle=bundle, periods=periods, series=series)
        ForecastPoint.objects.bulk_create([
            ForecastPoint(run=run, period=p, model=m, value=v, lo=lo, hi=hi)
            for m, vals in fc["models"].items()
            for p, v, lo, hi in zip(fc["periods"], vals["value"], vals["lo"], vals["hi"])])
        runs.append(run)
    return runs


MIN_MONTHS = 14 + H + ORIGINS + 12


def latest_bundle():
    """Последний обученный набор моделей или None."""
    run = ForecastRun.objects.first()
    if not run:
        return None
    path = settings.ML_MODELS_DIR / run.model_file
    if not path.exists():
        return None
    return joblib.load(path)


# ---------- прогноз для интерфейса ----------

def _interval(values, sigma_h):
    lo, hi = [], []
    for h, v in enumerate(values):
        s = sigma_h[h] if h < len(sigma_h) else sigma_h[-1] * math.sqrt((h + 1) / len(sigma_h))
        lo.append(v * (1 - Z95 * s) if v >= 0 else v * (1 + Z95 * s))
        hi.append(v * (1 + Z95 * s) if v >= 0 else v * (1 - Z95 * s))
    return lo, hi


def forecast(code, horizon=6, scenario="base", target_rate=None, bundle=None, periods=None, series=None):
    """Прогноз показателя всеми моделями при заданном сценарии ключевой ставки.

    Возвращает словарь: периоды прогноза, путь ставки, {модель: {value, lo, hi}}, лучшая модель."""
    if bundle is None:
        bundle = latest_bundle()
        if bundle is None:
            return None
    if periods is None:
        periods, series = datagen.load_series()
    n = len(periods)
    fut = future_periods(periods[-1], horizon)
    path = key_rate_path(float(series["KEY_RATE"][-1]), horizon, scenario, target_rate)
    key_full = np.concatenate([series["KEY_RATE"], path])
    periods_full = list(periods) + fut

    def one(c):
        return forecast_all(bundle["models"][c], series[c], key_full, periods_full, n, horizon)

    models = {}
    if code in DERIVED:
        comp = {c: one(c)[bundle["best"][c]] for c in datagen.TARGETS}
        vals = list(combine(code, comp))
        lo, hi = _interval(vals, bundle["sigma"][code][SUM_MODEL])
        models[SUM_MODEL] = {"value": vals, "lo": lo, "hi": hi}
    else:
        for m, vals in one(code).items():
            lo, hi = _interval(vals, bundle["sigma"][code][m])
            models[m] = {"value": [float(v) for v in vals], "lo": lo, "hi": hi}
    return {"code": code, "periods": fut, "key_path": path, "models": models, "best": bundle["best"][code],
            "trained_at": bundle["trained_at"], "scenario": scenario}


def forecast_components(horizon=6, scenario="base", target_rate=None):
    """Прогнозы лучшими моделями по всем показателям (для правил и сводной таблицы)."""
    bundle = latest_bundle()
    if bundle is None:
        return None
    periods, series = datagen.load_series()
    out = {}
    for code in list(datagen.TARGETS) + list(DERIVED):
        fc = forecast(code, horizon, scenario, target_rate, bundle, periods, series)
        out[code] = fc["models"][fc["best"]]["value"]
    return {"periods": future_periods(periods[-1], horizon), "values": out, "history_periods": periods,
            "history": series, "key_path": key_rate_path(float(series["KEY_RATE"][-1]), horizon, scenario,
                                                         target_rate)}
