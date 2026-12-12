"""
Построение графиков для веб-интерфейса.

Графики рисуются на сервере библиотекой matplotlib и встраиваются в страницу в виде SVG.
Так интерфейс работает без доступа к интернету (не нужны внешние JS-библиотеки),
а те же функции используются при формировании отчётов Word.
"""
import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from matplotlib.ticker import AutoLocator, FuncFormatter, MaxNLocator, ScalarFormatter  # noqa: E402

# Палитра совпадает с переменными в static/css/app.css: один фирменный чернильно-синий,
# остальные цвета несут смысл (зелёный - норма, охра - внимание, кирпичный - риск/просрочка).
INK, SLATE, BRICK, OCHRE, OLIVE = "#2f4b7c", "#8e98a6", "#a8382a", "#b07d1a", "#4d7346"
PALETTE = [INK, SLATE, BRICK, OCHRE, OLIVE, "#6f5a8a", "#c2b9a6"]
# старые имена оставлены, чтобы не править вызовы во всех модулях
NAVY, TEAL, CORAL, GOLD, GREY = INK, OLIVE, BRICK, OCHRE, SLATE
# шкалы для тепловых карт: последовательная (бумага -> фирменный синий) и расходящаяся (риск -> норма)
SEQ_CMAP = LinearSegmentedColormap.from_list("ink", ["#f5f3ee", "#a9b6cb", INK, "#1a2c4a"])
DIV_CMAP = LinearSegmentedColormap.from_list("risk", [BRICK, "#e3b9a8", "#f5f3ee", "#b7c8ae", OLIVE])
_CMAPS = {"Blues": SEQ_CMAP, "YlGnBu": SEQ_CMAP, "RdYlGn": DIV_CMAP}

# Веб-графики подстраиваются под тему интерфейса (светлую или тёмную). В SVG для страниц
# цвета палитры заменяются на CSS-переменные --chart-*, которые задаются в static/css/app.css
# для каждой темы. Графики для Word (fmt="png") рисуются в исходной светлой палитре.
CHART_VARS = {
    INK: "var(--chart-1)",
    SLATE: "var(--chart-2)",
    BRICK: "var(--chart-3)",
    OCHRE: "var(--chart-4)",
    OLIVE: "var(--chart-5)",
    "#6f5a8a": "var(--chart-6)",
    "#c2b9a6": "var(--chart-7)",
    "#9a5a1f": "var(--chart-8)",
    "#6e2018": "var(--chart-9)",
    "#7d9a6f": "var(--chart-10)",
    "#4a515b": "var(--chart-text-muted)",
    "#c9c3b6": "var(--chart-axis)",
    "#ebe7de": "var(--chart-grid)",
    "#1c2129": "var(--chart-text)",
    "#000000": "var(--chart-text)",
    "#e4e8ee": "var(--chart-track)",
    "#fffefb": "var(--chart-edge)",
}

# Постоянный цвет каждой модели прогноза: одна модель - один цвет на всех графиках (ошибка MAPE,
# факт и прогноз, ретро-проверка). Основа - палитра Окабе - Ито, которую различают и люди
# с нарушениями цветового зрения. Здесь цвета для светлой темы и отчётов Word; в веб-графиках
# они заменяются на переменные --model-* из app.css, у тёмной темы там свои, более светлые оттенки.
MODEL_COLORS = {
    "Сезонная наивная": "#767b88",
    "Сглаживание Хольта": "#0072b2",
    "Линейная регрессия": "#009e73",
    "Случайный лес": "#a6761d",
    "Градиентный бустинг": "#d55e00",
    "Нейронная сеть (MLP)": "#b3588f",
    "Ансамбль моделей": "#6a4fc9",
    "Сборка из прогнозов слагаемых": "#00838f",
}
for _i, _c in enumerate(MODEL_COLORS.values(), start=1):
    CHART_VARS[_c] = f"var(--model-{_i})"
# штриховка лидера рисуется цветом фона графика, поэтому видна на любом цвете столбца
HATCH_COLOR = "#fffefb"


def model_color(name, i=0):
    """Цвет модели прогноза; для неизвестной модели - цвет из общей палитры."""
    return MODEL_COLORS.get(name, PALETTE[i % len(PALETTE)])


def soft_axes(ax):
    """Тонкая рамка только слева и снизу в цвет осей темы (а не чёрная, которая в тёмной теме светится)."""
    right = ax.yaxis.get_ticks_position() == "right"      # вторая шкала (twinx) остаётся справа
    ax.spines["top"].set_visible(False)
    ax.spines["right" if not right else "left"].set_visible(False)
    for side in ("bottom", "right" if right else "left"):
        ax.spines[side].set_color("#c9c3b6")
    ax.tick_params(colors="#4a515b", labelcolor="#1c2129")
    ax._soft = True
# тепловые карты встраиваются картинкой, поэтому их шкалы подобраны так, чтобы читаться в обеих темах
SEQ_CMAP_WEB = LinearSegmentedColormap.from_list("plum", ["#f6eef8", "#e0bfe7", "#b07cbd", "#7c3a8c", "#3e1747"])
DIV_CMAP_WEB = LinearSegmentedColormap.from_list("risk_web", ["#e5484d", "#f4b6b8", "#ece9f5", "#a7e3c4", "#1fa971"])
_CMAPS_WEB = {"Blues": SEQ_CMAP_WEB, "YlGnBu": SEQ_CMAP_WEB, "RdYlGn": DIV_CMAP_WEB}
HEAT_TEXT_DARK, HEAT_TEXT_LIGHT = "#141218", "#ffffff"   # цвета подписей в ячейках (не перекрашиваются)


def _themed(svg_text):
    for color, var in CHART_VARS.items():
        svg_text = svg_text.replace(color, var)
    # рамка легенды: в тёмной теме белая подложка выглядела бы пятном
    svg_text = svg_text.replace("fill: #ffffff; opacity: 0.8; stroke: #cccccc",
                                "fill: var(--chart-edge); opacity: 0.8; stroke: var(--chart-axis)")
    return svg_text


# Подсказки при наведении на веб-графиках. Элементу графика задаётся gid «tip-N», а текст
# подсказки запоминается; при сохранении SVG группа с этим id получает атрибут data-tip,
# который показывает static/js/theme.js. В Word-отчёты (PNG) подсказки не попадают.
_TIPS = {}
_tip_seq = [0]


def _tip(artist, text):
    _tip_seq[0] += 1
    gid = f"tip-{_tip_seq[0]}"
    artist.set_gid(gid)
    _TIPS[gid] = text


def _full(v):
    """Число целиком, с пробелами между разрядами: 60 476 357 или 11,4."""
    if isinstance(v, float) and not v.is_integer() and abs(v) < 1000:
        return f"{v:,.1f}".replace(",", "\u00a0").replace(".", ",")
    return f"{v:,.0f}".replace(",", "\u00a0")


def _point_tips(ax, xs, ys, names, color):
    """Невидимые точки поверх линии: на них наводится курсор, чтобы увидеть значение."""
    for x, y, name in zip(xs, ys, names):
        if y is None:
            continue
        pt, = ax.plot([x], [y], marker="o", markersize=11, linestyle="none", color=color, alpha=0.001)
        _tip(pt, name)


def _apply_tips(svg_text):
    import html
    import re

    def repl(m):
        gid = m.group(1)
        tip = _TIPS.pop(gid, None)
        if tip is None:
            return m.group(0)
        kind = "pt" if tip.startswith("\x00") else "bar"
        return f'<g id="{gid}" class="tip {kind}" data-tip="{html.escape(tip.lstrip(chr(0)), quote=True)}">'
    return re.sub(r'<g id="(tip-\d+)">', repl, svg_text)


def _thousands(x, _pos=None):
    if abs(x) >= 1_000_000:
        return f"{x / 1_000_000:.1f} млн".replace(".", ",")
    if abs(x) >= 1_000:
        return f"{x / 1_000:.0f} тыс"
    return f"{x:.0f}"


def _ru_number(x, _pos=None):
    """Подпись деления: десятичная запятая, крупные числа - с пробелами между разрядами."""
    if abs(x) >= 10_000:
        return f"{x:,.0f}".replace(",", "\u00a0")
    s = f"{x:.6f}".rstrip("0").rstrip(".")
    return ("\u2212" + s[1:] if s.startswith("-") else s).replace(".", ",")


def value_label(v):
    """Подпись значения у столбца: дробные меньше единицы - с двумя знаками (0,35), остальные - с одним."""
    if isinstance(v, float) and not v.is_integer():
        return (f"{v:.2f}" if abs(v) < 1 else f"{v:.1f}").replace(".", ",")
    return str(int(v)) if isinstance(v, float) else str(v)


def hide_value_axis(ax, axis="y"):
    """У столбцов уже подписаны значения - числовая ось и сетка их только дублируют. Название оси
    (единицы измерения) остаётся."""
    if axis == "y":
        ax.tick_params(axis="y", left=False, right=False, labelleft=False, labelright=False)
        ax.spines["left"].set_visible(False)
        ax.spines["right"].set_visible(False)
    else:
        ax.tick_params(axis="x", bottom=False, labelbottom=False)
        ax.spines["bottom"].set_visible(False)
        ax.spines["top"].set_visible(False)
    ax.grid(False)
    ax._values_labelled = axis


def _is_plain(ax):
    """Обычная ось с данными (не тепловая карта, не цветовая шкала, не полосы долей без рамки)."""
    return not ax.images and ax.get_label() != "<colorbar>" and any(sp.get_visible() for sp in ax.spines.values())


def _fit_texts(fig):
    """Подписи значений не должны выходить за область графика: если подпись вылезает за край,
    границы оси раздвигаются (несколько проходов, потому что при этом сдвигаются и сами подписи)."""
    for _ in range(4):
        fig.canvas.draw()
        changed = False
        for ax in fig.axes:
            texts = [t for t in ax.texts if t.get_visible() and t.get_text()]
            if not texts or ax.images:
                continue
            box = ax.get_window_extent()
            ext = [t.get_window_extent() for t in texts]
            right = max(e.x1 for e in ext) - box.x1
            top = max(e.y1 for e in ext) - box.y1
            left = box.x0 - min(e.x0 for e in ext)
            x0, x1 = ax.get_xlim()
            y0, y1 = ax.get_ylim()
            k = 1.08
            if right > 0 and box.width > 0:
                x1 = x1 + right / box.width * (x1 - x0) * k
                changed = True
            if left > 0 and box.width > 0 and x0 < 0:
                x0 = x0 - left / box.width * (x1 - x0) * k
                changed = True
            if top > 0 and box.height > 0 and not ax.yaxis_inverted():
                y1 = y1 + top / box.height * (y1 - y0) * k
                changed = True
            ax.set_xlim(x0, x1)
            ax.set_ylim(y0, y1)
        if not changed:
            break


def _nice_top(ax, axis):
    """Ось заканчивается «круглым» делением не ниже максимума данных, а не обрывается под ним."""
    is_y = axis is ax.yaxis
    if (ax.yaxis_inverted() if is_y else ax.xaxis_inverted()):
        return
    lo, hi = ax.get_ylim() if is_y else ax.get_xlim()
    top = ax.dataLim.y1 if is_y else ax.dataLim.x1
    ticks = [t for t in axis.get_major_locator().tick_values(lo, hi * 1.3) if t >= top - 1e-9]
    if ticks and top > 0 and hi < ticks[0] <= top + (hi - lo) * 0.3:
        (ax.set_ylim if is_y else ax.set_xlim)(lo, ticks[0])


def _polish(fig):
    """Общий вид всех графиков: рамка только слева и снизу, 4-6 делений на числовых осях,
    десятичная запятая в подписях делений, подписи значений не выходят за край."""
    for ax in fig.axes:
        if not _is_plain(ax):
            continue
        if not getattr(ax, "_soft", False):
            soft_axes(ax)
        for axis in (ax.xaxis, ax.yaxis):
            if axis.get_scale() != "linear":
                continue
            if type(axis.get_major_locator()) is AutoLocator:
                axis.set_major_locator(MaxNLocator(nbins=5, steps=[1, 2, 5, 10]))
                _nice_top(ax, axis)
            if type(axis.get_major_formatter()) is ScalarFormatter:
                axis.set_major_formatter(FuncFormatter(_ru_number))
    _fit_texts(fig)


def _to_svg(fig, fmt="svg"):
    _polish(fig)
    buf = io.BytesIO()
    fig.savefig(buf, format=fmt, bbox_inches="tight", transparent=(fmt == "svg"), dpi=150)
    plt.close(fig)
    data = buf.getvalue()
    if fmt == "svg":
        text = data.decode("utf-8")
        # убираем заголовок XML и фиксированные размеры, чтобы SVG тянулся по ширине блока
        text = text[text.find("<svg"):]
        text = _themed(text)
        text = _apply_tips(text)
        return text.replace('width="', 'data-w="', 1).replace('height="', 'data-h="', 1)
    return data


def _thin_labels(ax, labels, size):
    """Подписи месяцев по оси X не должны слипаться: оставляем каждую k-ю (не больше ~7 на графике
    обычной ширины)."""
    n = len(labels)
    room = max(int(size[0] * 0.85), 4)
    if n > room:
        step = -(-n // room)
        ax.set_xticks(range(0, n, step), [labels[i] for i in range(0, n, step)])


def line_chart(labels, series, money=True, size=(8.5, 3), fmt="svg"):
    fig, ax = plt.subplots(figsize=size)
    for i, (name, values) in enumerate(series.items()):
        ax.plot(labels, values, marker="o", markersize=3, linewidth=2, color=PALETTE[i % len(PALETTE)], label=name)
        if fmt == "svg":
            _point_tips(ax, labels, values, [f"\x00{lab}\n{name}: {_full(v)}" for lab, v in zip(labels, values)],
                        PALETTE[i % len(PALETTE)])
    if money:
        ax.yaxis.set_major_formatter(FuncFormatter(_thousands))
    ax.tick_params(axis="x", rotation=0)
    _thin_labels(ax, labels, size)
    if len(series) > 1:
        ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=len(series))
    return _to_svg(fig, fmt)


def bar_chart(labels, values, color=NAVY, money=False, horizontal=False, size=(8.5, 3), annotate=True, fmt="svg",
              colors=None):
    fig, ax = plt.subplots(figsize=size)
    cols = colors or color
    if horizontal:
        bars = ax.barh(labels, values, color=cols)
        ax.invert_yaxis()
        ax.grid(axis="y", visible=False)
        if money:
            ax.xaxis.set_major_formatter(FuncFormatter(_thousands))
    else:
        bars = ax.bar(labels, values, color=cols, width=0.6)
        ax.grid(axis="x", visible=False)
        if money:
            ax.yaxis.set_major_formatter(FuncFormatter(_thousands))
    if fmt == "svg":
        for b, lab, v in zip(bars, labels, values):
            _tip(b, f"{lab}: {_full(v)}")
    if not horizontal and len(labels) > 8:          # длинный ряд месяцев; категории не прореживаем
        _thin_labels(ax, list(labels), size)
    if annotate:
        hide_value_axis(ax, "x" if horizontal else "y")
        for b, v in zip(bars, values):
            txt = _thousands(v) if money else value_label(v)
            if horizontal:
                ax.annotate(txt, (b.get_width(), b.get_y() + b.get_height() / 2), xytext=(3, 0),
                            textcoords="offset points", va="center", fontsize=8)
            else:
                ax.annotate(txt, (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 2),
                            textcoords="offset points", ha="center", fontsize=8)
    return _to_svg(fig, fmt)


def grouped_bar(labels, series, money=False, size=(8.5, 3), fmt="svg"):
    import numpy as np
    fig, ax = plt.subplots(figsize=size)
    n = len(series)
    x = np.arange(len(labels))
    w = 0.8 / n
    for i, (name, vals) in enumerate(series.items()):
        bars = ax.bar(x + i * w - 0.4 + w / 2, vals, width=w, color=PALETTE[i % len(PALETTE)], label=name)
        if fmt == "svg":
            for b, lab, v in zip(bars, labels, vals):
                _tip(b, f"{lab}\n{name}: {_full(v)}")
    ax.set_xticks(x, labels)
    ax.grid(axis="x", visible=False)
    if money:
        ax.yaxis.set_major_formatter(FuncFormatter(_thousands))
    ax.legend(ncol=n, loc="lower left", bbox_to_anchor=(0, 1.0))
    return _to_svg(fig, fmt)


def donut(labels, values, size=(3.2, 3.4), fmt="svg", colors=None):
    """Структура по долям. Раньше рисовалась кольцевой диаграммой, теперь - горизонтальными
    полосами: длины сравниваются точнее, чем углы, и подписи стоят прямо у значений."""
    total = sum(values) or 1
    n = len(values)
    w = max(size[0], 3.6)
    fig, ax = plt.subplots(figsize=(w, 0.42 * n + 0.3))
    cols = colors or [INK] * n
    y = range(n)
    ax.barh(y, [total] * n, color="#e4e8ee", height=0.62)
    bars = ax.barh(y, values, color=cols, height=0.62)
    if fmt == "svg":
        for b, lab, v in zip(bars, labels, values):
            _tip(b, f"{lab}: {_full(v)} ({v * 100 / total:.1f} %)".replace(".", ","))
    ax.set_yticks(list(y), labels)
    ax.invert_yaxis()
    ax.set_xlim(0, total * 1.0)
    ax.grid(False)
    ax.tick_params(axis="y", length=0, labelsize=9)
    ax.set_xticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    for i, v in enumerate(values):
        ax.annotate(f"{v}  ·  {v * 100 / total:.0f}%", (total, i), xytext=(6, 0), textcoords="offset points",
                    va="center", ha="left", fontsize=9, color="#1c2129")
    return _to_svg(fig, fmt)


def histogram(values, bins=10, color=CORAL, xlabel="", size=(7, 3), thresholds=(), fmt="svg"):
    fig, ax = plt.subplots(figsize=size)
    counts, edges, patches = ax.hist(values, bins=bins, color=color, edgecolor="#fffefb")
    if fmt == "svg":
        for c, a, b, p in zip(counts, edges[:-1], edges[1:], patches):
            _tip(p, f"{_full(float(round(a, 2)))} – {_full(float(round(b, 2)))}: {int(c)}")
    for t in thresholds:
        ax.axvline(t, color="#1c2129", linestyle=(0, (3, 3)), linewidth=1)
    ax.set_xlabel(xlabel)
    ax.grid(axis="x", visible=False)
    return _to_svg(fig, fmt)


def heatmap(matrix, row_labels, col_labels, fmt_value="{:.0f}", cmap="Blues", size=(9, 3.4), xlabel="", ylabel="",
            vmin=None, vmax=None, fmt="svg"):
    import numpy as np
    fig, ax = plt.subplots(figsize=size)
    data = np.array(matrix, dtype=float)
    diverging = cmap in ("RdYlGn", "RdBu", "coolwarm")
    cmaps = _CMAPS_WEB if fmt == "svg" else _CMAPS
    im = ax.imshow(data, cmap=cmaps.get(cmap, cmap), aspect="auto", vmin=vmin, vmax=vmax)
    ax.set_xticks(range(len(col_labels)), col_labels)
    ax.set_yticks(range(len(row_labels)), row_labels)
    ax.grid(False)
    for s in ax.spines.values():
        s.set_visible(False)
    lo = vmin if vmin is not None else np.nanmin(data)
    hi = vmax if vmax is not None else np.nanmax(data)
    for i in range(data.shape[0]):
        for j in range(data.shape[1]):
            v = data[i, j]
            if np.isnan(v):
                continue
            t = (v - lo) / ((hi - lo) or 1)
            dark = (t < 0.15 or t > 0.85) if diverging else t > 0.55
            if fmt == "svg":
                color = HEAT_TEXT_LIGHT if dark else HEAT_TEXT_DARK
            else:
                color = "white" if dark else "#1c2129"
            ax.text(j, i, fmt_value.format(v), ha="center", va="center", fontsize=8, color=color)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
    cb.outline.set_visible(False)
    return _to_svg(fig, fmt)


def roc_curves(curves, size=(5.5, 4.2), fmt="svg", ylabel="Доля найденных уходящих (TPR)"):
    """curves: {название: (fpr, tpr, auc)}"""
    fig, ax = plt.subplots(figsize=size)
    for i, (name, (fpr, tpr, auc)) in enumerate(curves.items()):
        ax.plot(fpr, tpr, linewidth=2, color=PALETTE[i % len(PALETTE)], label=f"{name} (AUC={auc:.3f})")
    ax.plot([0, 1], [0, 1], linestyle="--", color=GREY, linewidth=1)
    ax.set_xlabel("Доля ложных срабатываний (FPR)")
    ax.set_ylabel(ylabel)
    ax.legend(loc="lower right", fontsize=8)
    return _to_svg(fig, fmt)


def schedule_vs_fact(dates_plan, plan_cum, dates_fact, fact_cum, size=(8.5, 3), fmt="svg"):
    fig, ax = plt.subplots(figsize=size)
    ax.step(dates_plan, plan_cum, where="post", color=NAVY, linewidth=2, label="По графику")
    if dates_fact:
        ax.step(dates_fact, fact_cum, where="post", color=CORAL, linewidth=2, label="Фактически оплачено")
    ax.yaxis.set_major_formatter(FuncFormatter(_thousands))
    ax.legend(loc="upper left")
    import matplotlib.dates as mdates
    ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=7))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m.%Y"))
    return _to_svg(fig, fmt)


def pd_history(dates, pd_pct, overdue_days, size=(13, 3), fmt="svg"):
    """PD договора по месяцам (линия) и дни просрочки (столбцы на второй оси)."""
    import matplotlib.dates as mdates
    fig, ax = plt.subplots(figsize=size)
    ax2 = ax.twinx()
    ax2.bar(dates, overdue_days, width=18, color=BRICK, alpha=0.25, label="Дней просрочки")
    ax2.set_ylabel("дней просрочки", color=BRICK)
    ax2.grid(False)
    ax2.spines["right"].set_visible(True)
    ax2.set_ylim(0, max(max(overdue_days) * 1.15, 10))
    ax.plot(dates, pd_pct, color=INK, linewidth=2, marker="o", markersize=2.5, label="PD, %")
    ax.set_ylabel("PD, %")
    ax.set_ylim(0, 100)
    ax.set_zorder(ax2.get_zorder() + 1)
    ax.patch.set_visible(False)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m.%Y"))
    lines = ax.get_legend_handles_labels()
    bars = ax2.get_legend_handles_labels()
    ax.legend(lines[0] + bars[0], lines[1] + bars[1], loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2)
    return _to_svg(fig, fmt)


def contributions(labels, values, size=(5.2, 3), fmt="svg"):
    """Вклад признаков в прогноз, в процентных пунктах: вправо (кирпичный) - повышает риск,
    влево (зелёный) - снижает."""
    n = len(values)
    fig, ax = plt.subplots(figsize=(size[0], max(0.36 * n + 0.6, 1.6)))
    cols = [BRICK if v > 0 else OLIVE for v in values]
    bars = ax.barh(range(n), values, color=cols, height=0.62)
    if fmt == "svg":
        for b, lab, v in zip(bars, labels, values):
            _tip(b, f"{lab}: {v:+.1f} п.п.".replace(".", ","))
    ax.set_yticks(range(n), labels)
    ax.invert_yaxis()
    ax.axvline(0, color="#1c2129", linewidth=0.8)
    ax.grid(axis="y", visible=False)
    lo, hi = min(min(values), 0), max(max(values), 0)
    pad = (hi - lo) * 0.2 + 0.5
    ax.set_xlim(lo - pad if lo < 0 else -0.5, hi + pad if hi > 0 else 0.5)
    ax.set_xlabel("изменение вероятности ухода, п.п.")
    hide_value_axis(ax, "x")
    for i, v in enumerate(values):
        ax.annotate(f"{v:+.1f}".replace(".", ","), (v, i), xytext=(4 if v >= 0 else -4, 0), textcoords="offset points",
                    va="center", ha="left" if v >= 0 else "right", fontsize=8)
    return _to_svg(fig, fmt)


def forecast_chart(labels, fact, plan, fc_labels, fc, lo, hi, plan_fc, money=False, size=(13, 3), fmt="svg"):
    """Факт и план по месяцам, прогноз с интервалом (заштрихованная полоса) и продолжение плана."""
    import numpy as np
    fig, ax = plt.subplots(figsize=size)
    n, k = len(labels), len(fc_labels)
    x, xf = np.arange(n), np.arange(n - 1, n + k)
    ax.plot(x, plan, color=SLATE, linewidth=1.5, linestyle=(0, (4, 3)), label="План")
    ax.plot(np.arange(n, n + k), plan_fc, color=SLATE, linewidth=1.5, linestyle=(0, (1, 2)))
    ax.plot(x, fact, color=INK, linewidth=2, marker="o", markersize=3, label="Факт")
    ax.fill_between(xf, [fact[-1]] + list(lo), [fact[-1]] + list(hi), color=OCHRE, alpha=0.18, linewidth=0,
                    label="Интервал прогноза 95 %")
    ax.plot(xf, [fact[-1]] + list(fc), color=OCHRE, linewidth=2, marker="o", markersize=3, label="Прогноз")
    if fmt == "svg":
        _point_tips(ax, x, fact, [f"\x00{lab}\nФакт: {_full(v)}\nПлан: {_full(p)}" for lab, v, p in zip(labels, fact, plan)], INK)
        _point_tips(ax, range(n, n + k), fc, [f"\x00{lab}\nПрогноз: {_full(v)}\nот {_full(a)} до {_full(b)}"
                                               for lab, v, a, b in zip(fc_labels, fc, lo, hi)], OCHRE)
    ax.axvline(n - 0.5, color="#c9c3b6", linewidth=1)
    ax.set_xticks(list(x) + list(range(n, n + k)), list(labels) + list(fc_labels))
    _thin_labels(ax, list(labels) + list(fc_labels), size)
    if money:
        ax.yaxis.set_major_formatter(FuncFormatter(_thousands))
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=4)
    return _to_svg(fig, fmt)
