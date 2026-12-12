"""Графики модуля прогнозирования. Стиль и палитра - общие для всей АИС (bank/charts.py)."""
import numpy as np
from matplotlib.ticker import FuncFormatter

from bank.charts import BRICK, HATCH_COLOR, INK, OCHRE, PALETTE, _thousands, _to_svg, hide_value_axis, model_color, plt, soft_axes
from bank.queries import month_label

from .features import FEATURE_NAMES


def _money_axis(ax, unit):
    if unit != "%":
        ax.yaxis.set_major_formatter(FuncFormatter(_thousands))


def _sparse_ticks(ax, labels, step):
    idx = list(range(0, len(labels), step))
    ax.set_xticks(idx, [labels[i] for i in idx])


def history(periods, series, unit="тыс. руб.", size=(13, 3.2), fmt="svg"):
    """Динамика одного или нескольких показателей за всю историю."""
    fig, ax = plt.subplots(figsize=size)
    labels = [month_label(p) for p in periods]
    for i, (name, vals) in enumerate(series.items()):
        ax.plot(range(len(vals)), vals, linewidth=1.8, color=PALETTE[i % len(PALETTE)], label=name)
    _sparse_ticks(ax, labels, 6)
    _money_axis(ax, unit)
    if len(series) > 1:
        ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=len(series))
    for a in fig.axes:
        soft_axes(a)
    return _to_svg(fig, fmt)


def forecast(periods, fact, fc, unit="тыс. руб.", show_months=36, size=(13, 3.6), fmt="svg"):
    """История последних месяцев, прогноз лучшей модели с интервалом 95 % и прогнозы остальных моделей."""
    fig, ax = plt.subplots(figsize=size)
    hist_p, hist_v = periods[-show_months:], list(fact[-show_months:])
    n, k = len(hist_p), len(fc["periods"])
    labels = [month_label(p) for p in hist_p] + [month_label(p) for p in fc["periods"]]
    ax.plot(range(n), hist_v, color=INK, linewidth=2, marker="o", markersize=2.5, label="Факт")
    xf = list(range(n - 1, n + k))
    best = fc["models"][fc["best"]]
    for i, (name, m) in enumerate(fc["models"].items()):
        if name == fc["best"]:
            continue
        ax.plot(xf, [hist_v[-1]] + m["value"], linewidth=1.1, color=model_color(name, i + 1), alpha=0.75,
                linestyle=(0, (3, 2)), label=name)
    best_color = model_color(fc["best"])
    ax.fill_between(xf, [hist_v[-1]] + best["lo"], [hist_v[-1]] + best["hi"], color=best_color, alpha=0.16,
                    linewidth=0, label="Интервал 95 %")
    ax.plot(xf, [hist_v[-1]] + best["value"], color=best_color, linewidth=2.6, marker="o", markersize=3,
            label=f"Прогноз: {fc['best']}")
    ax.axvline(n - 0.5, color="#c9c3b6", linewidth=1)
    _sparse_ticks(ax, labels, 3)
    _money_axis(ax, unit)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=4, fontsize=8)
    for a in fig.axes:
        soft_axes(a)
    return _to_svg(fig, fmt)


def backtest(origins, facts, preds, models, unit="тыс. руб.", size=(13, 3.2), fmt="svg"):
    """Ретро-проверка: факт и прогноз на месяц вперёд (h = 1) по каждому срезу."""
    fig, ax = plt.subplots(figsize=size)
    labels = [month_label(p) for p in origins]
    x = range(len(origins))
    ax.plot(x, [f[0] for f in facts], color=INK, linewidth=2.2, marker="o", markersize=3, label="Факт")
    for i, m in enumerate(models):
        ax.plot(x, [p[0] for p in preds[m]], linewidth=1.5, marker=".", color=model_color(m, i), label=m)
    ax.set_xticks(list(x), labels)
    _money_axis(ax, unit)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=len(models) + 1, fontsize=8)
    for a in fig.axes:
        soft_axes(a)
    return _to_svg(fig, fmt)


def mape_bars(metrics, best, size=(6, 3), fmt="svg"):
    """MAPE моделей на ретро-проверке. У каждой модели свой цвет, лучшая (выбранная) заштрихована
    и подписана, чтобы её было видно и без различения цветов."""
    names = sorted(metrics, key=lambda m: metrics[m]["mape"])
    vals = [metrics[m]["mape"] for m in names]
    fig, ax = plt.subplots(figsize=size)
    bars = ax.barh(names, vals, color=[model_color(m, i) for i, m in enumerate(names)], height=0.62, linewidth=0)
    for b, m in zip(bars, names):
        if m == best:
            b.set_hatch("///")
            b.set_edgecolor(HATCH_COLOR)
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("MAPE, %")
    soft_axes(ax)
    hide_value_axis(ax, "x")       # значения подписаны у столбцов; место под подписи даёт _fit_texts
    for b, v, m in zip(bars, vals, names):
        text = f"{v:.2f}".replace(".", ",") + ("  ★ лучшая" if m == best else "")
        ax.annotate(text, (b.get_width(), b.get_y() + b.get_height() / 2), xytext=(4, 0),
                    textcoords="offset points", va="center", fontsize=8, fontweight="bold" if m == best else "normal")
    for a in fig.axes:
        soft_axes(a)
    return _to_svg(fig, fmt)


def mape_by_horizon(metrics, models, size=(6, 3), fmt="svg"):
    fig, ax = plt.subplots(figsize=size)
    for i, m in enumerate(models):
        vals = metrics[m]["mape_h"]
        ax.plot(range(1, len(vals) + 1), vals, marker="o", markersize=3, linewidth=1.8,
                color=model_color(m, i), label=m)
    ax.set_xticks(range(1, max(len(metrics[m]["mape_h"]) for m in models) + 1))
    ax.set_xlabel("Шаг прогноза h, мес.")
    ax.set_ylabel("MAPE, %")
    ax.legend(fontsize=8)
    for a in fig.axes:
        soft_axes(a)
    return _to_svg(fig, fmt)


def importance(imp, size=(6, 3.2), fmt="svg"):
    items = sorted(imp.items(), key=lambda kv: -kv[1])
    fig, ax = plt.subplots(figsize=size)
    ax.barh([FEATURE_NAMES[k] for k, _ in items], [v * 100 for _, v in items], color=INK, height=0.6)
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Вклад в прогноз, %")
    for a in fig.axes:
        soft_axes(a)
    return _to_svg(fig, fmt)


def loss_curve(curve, size=(6, 3), fmt="svg"):
    fig, ax = plt.subplots(figsize=size)
    ax.plot(range(1, len(curve) + 1), curve, color=BRICK, linewidth=1.8, label="Функция потерь (MSE/2 + штраф L2)")
    ax.set_xlabel("Эпоха")
    ax.set_ylabel("Значение функции потерь")
    ax.set_yscale("log")
    from matplotlib.ticker import FuncFormatter, LogLocator
    plain = FuncFormatter(lambda v, _p: f"{v:g}".replace(".", ","))
    ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1, 2, 5)))
    ax.yaxis.set_major_formatter(plain)
    ax.yaxis.set_minor_formatter(FuncFormatter(lambda v, _p: ""))
    ax.legend(fontsize=8)
    for a in fig.axes:
        soft_axes(a)
    return _to_svg(fig, fmt)


def ratios(periods, nim, cir, cor, size=(13, 3), fmt="svg"):
    """Относительные показатели эффективности по месяцам (скользящие 12 месяцев)."""
    fig, ax = plt.subplots(figsize=size)
    labels = [month_label(p) for p in periods]
    ax.plot(range(len(nim)), nim, color=INK, linewidth=2, label="Процентная маржа NIM, %")
    ax.plot(range(len(cor)), cor, color=BRICK, linewidth=2, label="Стоимость риска, % годовых")
    ax2 = ax.twinx()
    ax2.plot(range(len(cir)), cir, color=OCHRE, linewidth=2, linestyle=(0, (4, 2)), label="CIR, % (правая шкала)")
    ax2.grid(False)
    ax2.spines["right"].set_visible(True)
    _sparse_ticks(ax, labels, 6)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3)
    for a in fig.axes:
        soft_axes(a)
    return _to_svg(fig, fmt)


def rolling_ratios(series):
    """NIM, CIR и стоимость риска по скользящему окну 12 месяцев (с 12-го месяца истории)."""
    nii, fee, opex = series["NII"], series["FEE_INCOME"], series["OPEX"]
    prov, loans = series["PROVISIONS"], series["LOAN_PORTFOLIO"]
    nim, cir, cor = [], [], []
    for t in range(11, len(nii)):
        w = slice(t - 11, t + 1)
        avg_loans = float(np.mean(loans[w]))
        nim.append(float(np.sum(nii[w])) / avg_loans * 100)
        cir.append(float(np.sum(opex[w])) / float(np.sum(nii[w]) + np.sum(fee[w])) * 100)
        cor.append(float(np.sum(prov[w])) / avg_loans * 100)
    return nim, cir, cor
