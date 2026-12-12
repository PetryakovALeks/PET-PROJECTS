"""Фильтры шаблонов для вывода денег, процентов и уровней риска."""
from decimal import Decimal

from django import template
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from bank.insights import ago

register = template.Library()


@register.filter
def money(value, digits=2):
    """1234567.8 -> «1 234 567,80»"""
    if value is None or value == "":
        return "-"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return value
    s = f"{v:,.{int(digits)}f}".replace(",", " ").replace(".", ",")
    return s


@register.filter
def pct(value, digits=1):
    if value is None:
        return "-"
    return f"{float(value):.{int(digits)}f}".replace(".", ",") + " %"


@register.filter
def prob(value):
    """Вероятность 0..1 в процентах"""
    if value is None:
        return "-"
    return f"{float(value) * 100:.1f}".replace(".", ",") + " %"


@register.filter
def pp(value):
    """Изменение вероятности (доля) в процентных пунктах без знака: 0.243 -> «24,3 п.п.»"""
    if value is None:
        return "-"
    return f"{abs(float(value)) * 100:.1f}".replace(".", ",") + " п.п."


RISK = {"HIGH": ("Высокий", "red"), "MEDIUM": ("Средний", "amber"), "LOW": ("Низкий", "green")}


@register.filter
def risk_badge(level):
    name, color = RISK.get(level, (level or "-", "grey"))
    return mark_safe(f'<span class="badge badge-{color}">{name}</span>')


STATUS = {"ACTIVE": ("Действует", "green"), "OVERDUE": ("Просрочен", "red"), "CLOSED": ("Погашен", "grey"),
          "WRITTEN_OFF": ("Списан", "red"), "OPEN": ("Открыт", "green"), "BLOCKED": ("Заблокирован", "amber")}


@register.filter
def status_badge(code):
    name, color = STATUS.get(code, (code, "grey"))
    return mark_safe(f'<span class="badge badge-{color}">{name}</span>')


GRADE_COLORS = {"A": "green", "B": "green", "C": "amber", "D": "amber", "E": "red", "F": "red"}


@register.filter
def grade_badge(g):
    """Класс кредитного риска A-F внутренней модели PD"""
    if not g:
        return "-"
    return mark_safe(f'<span class="badge badge-{GRADE_COLORS.get(g, "grey")}">{g}</span>')


@register.filter
def svg(value):
    """Вставка SVG-графика как разметки"""
    return mark_safe(value or "")


@register.simple_tag(takes_context=True)
def query_replace(context, **kwargs):
    """Сохраняет текущие GET-параметры при переходе по страницам пагинации."""
    q = context["request"].GET.copy()
    for k, v in kwargs.items():
        q[k] = v
    return q.urlencode()


@register.simple_tag(takes_context=True)
def sort_th(context, key, label, num=False):
    """Заголовок колонки-ссылка: первый щелчок сортирует по возрастанию, повторный - по убыванию."""
    q = context["request"].GET.copy()
    cur = context.get("f", {}).get("sort", "")
    new = f"-{key}" if cur == key else key
    q["sort"] = new
    q.pop("page", None)
    mark = " ▲" if cur == key else (" ▼" if cur == f"-{key}" else "")
    cls = ' class="num"' if num else ""
    return mark_safe(f'<th{cls}><a class="sort{" on" if mark else ""}" href="?{q.urlencode()}">{label}{mark}</a></th>')


@register.filter
def asof(d):
    """Короткая метка даты данных в углу карточки: «на 01.11» (полная дата - во всплывающей подсказке)."""
    if not d:
        return ""
    return format_html('<span class="asof" title="Данные на {}">на {}</span>', d.strftime("%d.%m.%Y"), d.strftime("%d.%m"))


@register.simple_tag
def fresh(data_date=None, computed_at=None, label="обновлено"):
    """Метка свежести: «данные на 01.11.2026 · обновлено 3 минуты назад».

    computed_at - когда посчитаны цифры на странице (по умолчанию - сейчас; для закэшированного
    прогноза - время расчёта). Текст «N минут назад» дальше обновляет static/js/ui.js."""
    computed_at = computed_at or timezone.now()
    parts = []
    if data_date:
        parts.append(format_html("данные на <b>{}</b>", data_date.strftime("%d.%m.%Y")))
    text = f"{label} {ago((timezone.now() - computed_at).total_seconds())}"
    parts.append(format_html('<time class="ago" datetime="{}" data-label="{}" title="{}">{}</time>',
                             computed_at.isoformat(), label,
                             timezone.localtime(computed_at).strftime("%d.%m.%Y %H:%M"), text))
    return format_html('<div class="stamp">{}</div>', mark_safe(" · ".join(parts)))
