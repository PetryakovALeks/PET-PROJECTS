"""Страницы модуля «Прогнозирование финансовых показателей»."""
from datetime import date

import numpy as np
from django.contrib import messages
from django.core.cache import cache
from django.db.models import Count, Max
from django.shortcuts import redirect, render
from django.utils import timezone

from accounts.roles import role_required

from . import datagen, ml, plots, rules
from .models import FinIndicator, FinValue, ForecastRun

# прогноз пересчитывается и раньше, если изменились данные или модели (см. data_version)
CACHE_SECONDS = 24 * 3600

SCENARIOS = [("base", "Ставка не меняется"), ("soft", "Снижение на 0,25 п.п. в месяц"),
             ("tight", "Повышение на 2 п.п."), ("custom", "Своя ставка к концу горизонта")]


def latest_runs():
    """Записи журнала последнего обучения: {код показателя: запись}."""
    last = ForecastRun.objects.first()
    if not last:
        return {}
    return {r.indicator_id: r for r in ForecastRun.objects.filter(model_file=last.model_file)}


def _yoy(values, i):
    return (values[i] / values[i - 12] - 1) * 100 if i >= 12 and values[i - 12] else None


@role_required("finance")
def indicators(request):
    periods, series = datagen.load_series()
    if not periods:
        return render(request, "finforecast/indicators.html", {"empty": True})
    inds = list(FinIndicator.objects.all())
    last = len(periods) - 1
    table = []
    for ind in inds:
        v = series[ind.code]
        year = float(np.sum(v[-12:])) if ind.kind == "flow" else None
        year_ly = float(np.sum(v[-24:-12])) if ind.kind == "flow" else None
        table.append({"ind": ind, "last": v[last], "ly": v[last - 12], "yoy": _yoy(v, last),
                      "year": year, "year_yoy": (year / year_ly - 1) * 100 if year_ly else None})
    code = request.GET.get("code", "NET_PROFIT")
    if code not in series:
        code = "NET_PROFIT"
    ind = next(i for i in inds if i.code == code)
    nim, cir, cor = plots.rolling_ratios(series)
    ctx = {
        "table": table, "period": periods[-1], "first": periods[0], "months": len(periods), "code": code, "ind": ind,
        "inds": inds, "nim": nim[-1], "cir": cir[-1], "cor": cor[-1],
        "ltd": series["LOAN_PORTFOLIO"][-1] / series["CLIENT_FUNDS"][-1] * 100,
        "chart_history": plots.history(periods, {ind.name: series[code]}, ind.unit),
        "chart_ratios": plots.ratios(periods[11:], nim, cir, cor),
    }
    return render(request, "finforecast/indicators.html", ctx)


@role_required("finance")
def forecast(request):
    targets = list(FinIndicator.objects.exclude(code="KEY_RATE"))
    if not targets:
        return render(request, "finforecast/forecast.html", {"empty": True})
    code = request.GET.get("code", "NET_PROFIT")
    if code not in {t.code for t in targets}:
        code = "NET_PROFIT"
    horizon = int(request.GET.get("h", 6)) if request.GET.get("h", "6") in ("3", "6", "12") else 6
    scenario = request.GET.get("scenario", "base")
    if scenario not in dict(SCENARIOS):
        scenario = "base"
    try:
        target_rate = float(request.GET.get("rate", "").replace(",", ".")) if scenario == "custom" else None
    except ValueError:
        target_rate, scenario = None, "base"
    ind = next(t for t in targets if t.code == code)
    ctx = {"targets": targets, "code": code, "ind": ind, "horizon": horizon, "scenario": scenario,
           "scenarios": SCENARIOS, "rate": target_rate}
    key = f"finforecast:{data_version()}:{code}:{horizon}:{scenario}:{target_rate}"
    data = cache.get(key)
    if data is None:
        data = _compute_forecast(code, ind, horizon, scenario, target_rate)
        data["computed_at"] = timezone.now()
        cache.set(key, data, CACHE_SECONDS)
    ctx.update(data)
    return render(request, "finforecast/forecast.html", ctx)


def data_version():
    """Версия данных для ключа кэша прогноза: последнее обучение и последний загруженный месяц.
    После нового обучения или загрузки истории ключ меняется, и прогноз считается заново."""
    last_run = ForecastRun.objects.order_by("-created_at", "-id").values_list("id", flat=True).first()
    agg = FinValue.objects.aggregate(last=Max("period"), n=Count("id"))
    return f"{last_run}-{agg['last']}-{agg['n']}"


def _compute_forecast(code, ind, horizon, scenario, target_rate):
    """Тяжёлая часть страницы прогноза (модели, правила, график). Результат кэшируется."""
    fc = ml.forecast(code, horizon, scenario, target_rate)
    if fc is None:
        return {"fc": None}
    ctx = {"fc": fc}
    periods, series = datagen.load_series()
    hist = series[code]
    best = fc["models"][fc["best"]]
    rows = []
    for i, p in enumerate(fc["periods"]):
        ly_idx = len(periods) - 12 + i
        ly = hist[ly_idx] if ly_idx < len(periods) else None
        rows.append({"period": p, "value": best["value"][i], "lo": best["lo"][i], "hi": best["hi"][i],
                     "key": fc["key_path"][i], "ly": ly, "yoy": (best["value"][i] / ly - 1) * 100 if ly else None})
    runs = latest_runs()
    run = runs.get(code)
    comp = ml.forecast_components(horizon, scenario, target_rate)
    facts = rules.compute_facts(comp)
    profit_run = runs.get("NET_PROFIT")
    quality = profit_run.metrics[profit_run.best_model]["mape"] if profit_run else None
    recs, derived, log = rules.infer(facts, quality)
    ctx.update({
        "rows": rows, "run": run, "best": fc["best"], "total": sum(best["value"]),
        "best_mape": run.metrics[fc["best"]]["mape"] if run else None,
        "metrics": sorted(run.metrics.items(), key=lambda kv: kv[1]["mape"]) if run else [],
        "facts": [(rules.FACT_NAMES[k], facts[k]) for k in rules.FACT_NAMES if k in facts],
        "nim_now": facts["nim_now"], "nim_fc": facts["nim_fc"],
        "recs": recs, "derived": derived, "log": log,
        "chart": plots.forecast(periods, hist, fc, ind.unit),
        "fc_data_date": periods[-1],
    })
    return ctx


@role_required("finance_model")
def models(request):
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "load":
                months, rows = datagen.load_history()
                messages.success(request, f"Загружена история показателей: {months} мес., {rows} значений.")
            elif action == "train":
                runs = ml.train_all(request.user.username)
                messages.success(request, f"Модели обучены по {len(runs)} показателям, прогнозы сохранены.")
        except Exception as exc:  # показываем причину пользователю, а не страницу с ошибкой
            messages.error(request, f"Не удалось выполнить операцию: {exc}")
        return redirect("finforecast:models")
    runs = latest_runs()
    inds = {i.code: i for i in FinIndicator.objects.all()}
    table = []
    for code, run in sorted(runs.items(), key=lambda kv: inds[kv[0]].order):
        m = run.metrics
        best = m[run.best_model]
        base = m.get(ml.NAIVE)
        table.append({"ind": inds[code], "run": run, "best": best,
                      "naive": base, "gain": (1 - best["mape"] / base["mape"]) * 100 if base else None})
    code = request.GET.get("code", "INT_EXPENSE")
    run = runs.get(code) or next(iter(runs.values()), None)
    ctx = {"table": table, "run": run, "inds": [i for i in inds.values() if i.code in runs], "code": code,
           "history_months": datagen.FinValue.objects.filter(indicator_id="KEY_RATE").count()}
    if run:
        unit = inds[run.indicator_id].unit
        bt = run.backtest
        origins = [date.fromisoformat(o) for o in bt["origins"]]
        shown = [m for m, _ in sorted(run.metrics.items(), key=lambda kv: kv[1]["mape"])][:3]
        ctx.update({
            "code": run.indicator_id, "ind": inds[run.indicator_id],
            "metrics": sorted(run.metrics.items(), key=lambda kv: kv[1]["mape"]),
            "chart_mape": plots.mape_bars(run.metrics, run.best_model),
            "chart_h": plots.mape_by_horizon(run.metrics, shown),
            "chart_bt": plots.backtest(origins, bt["facts"], bt["preds"], shown, unit),
            "chart_imp": plots.importance(run.importance) if run.importance else "",
            "chart_loss": plots.loss_curve(run.loss_curve) if run.loss_curve else "",
        })
    return render(request, "finforecast/models.html", ctx)
