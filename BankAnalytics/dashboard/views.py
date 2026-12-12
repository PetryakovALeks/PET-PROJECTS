"""Сводная панель руководителя и мониторинг KPI филиалов."""
from datetime import date

from django.shortcuts import render
from django.urls import reverse

from accounts.roles import can_access, role_required
from bank import charts, insights, queries
from bank.db import fetch_all, fetch_one

from . import forecast


@role_required("dashboard")
def index(request):
    s = queries.summary()
    turnover = queries.monthly_turnover(12)
    active = queries.monthly_active_clients(12)
    seg = queries.segments()
    by_branch = queries.portfolio_by("branch")
    risk_levels = fetch_all("""
        SELECT p.risk_level, count(*) AS n FROM mart.churn_prediction p JOIN mart.churn_model m USING (model_id)
        WHERE m.is_active AND p.calc_date = %s GROUP BY 1
    """, [s["features_date"]])
    lv = {r["risk_level"]: r["n"] for r in risk_levels}
    warns = forecast.warnings() if can_access(request.user, "kpi") else []
    events = queries.recent_events()
    section = {"customers": "customers", "credit": "credit"}
    for e in events:
        name, pk = e["link"]
        e["href"] = reverse(name, args=[pk]) if can_access(request.user, section[name.split(":")[0]]) else None
    ctx = {
        "events": events, "stamp_date": s["features_date"],
        "turnover_date": fetch_one("SELECT max(op_date) AS d FROM core.operation").get("d"),
        "headlines": insights.dashboard_headlines(turnover, active, s,
                                                  queries.high_risk_uncontacted(s["features_date"])),
        "s": s, "warns": [w for w in warns if w["level"] == "HIGH"][:5],
        "warn_high": sum(1 for w in warns if w["level"] == "HIGH"), "warn_total": len(warns),
        "warn_month": warns[0]["period"] if warns else None,
        "chart_turnover": charts.line_chart(
            [queries.month_label(r["m"]) for r in turnover],
            {"Зачисления": [float(r["credit"] or 0) for r in turnover],
             "Списания": [float(r["debit"] or 0) for r in turnover]}),
        "chart_active": charts.bar_chart([queries.month_label(r["m"]) for r in active], [r["active"] for r in active],
                                         color=charts.NAVY, size=(8.5, 3)),
        "chart_segments": charts.donut([r["name"] for r in seg], [r["clients"] for r in seg]),
        "chart_branches": charts.bar_chart([r["name"].replace("Филиал в г. ", "") for r in by_branch],
                                           [float(r["rest"]) for r in by_branch], money=True, horizontal=True,
                                           size=(8.5, 3)),
        "chart_risk": charts.donut(["Высокий", "Средний", "Низкий"], [lv.get("HIGH", 0), lv.get("MEDIUM", 0),
                                                                      lv.get("LOW", 0)],
                                   colors=[charts.CORAL, charts.GOLD, charts.TEAL]),
    }
    return render(request, "dashboard/index.html", ctx)


@role_required("kpi")
def kpi(request):
    periods = queries.kpi_periods()
    try:
        period = date.fromisoformat(request.GET.get("period", ""))
    except ValueError:
        period = periods[0] if periods else None
    rows = queries.kpi_table(period) if period else []
    kpis = []
    branches = []
    for r in rows:
        if r["kpi"] not in kpis:
            kpis.append(r["kpi"])
        if r["branch"] not in branches:
            branches.append(r["branch"])
    pct = {(r["branch"], r["kpi"]): float(r["pct"]) if r["pct"] is not None else None for r in rows}
    matrix = [[pct.get((b, k)) for k in kpis] for b in branches]
    short = {"Количество активных клиентов": "Активные\nклиенты", "Новые клиенты за месяц": "Новые\nклиенты",
             "Доля ушедших клиентов за месяц": "Отток", "Кредитный портфель (остаток ссудной задолженности)":
             "Кредитный\nпортфель", "Доля проблемных кредитов (NPL 90+)": "NPL 90+",
             "Остатки на счетах и вкладах клиентов": "Остатки\nклиентов"}
    all_kpi = fetch_all("SELECT kpi_code, name, unit FROM mart.kpi ORDER BY name")
    code = request.GET.get("kpi", "ACTIVE_CLIENTS")
    if code not in {k["kpi_code"] for k in all_kpi}:
        code = "ACTIVE_CLIENTS"
    branch_list = fetch_all("SELECT branch_id, name FROM ref.branch ORDER BY branch_id")
    branch = request.GET.get("branch", "")
    branch_id = int(branch) if branch.isdigit() and int(branch) in {b["branch_id"] for b in branch_list} else None
    fc = forecast.forecast_kpi(code, branch_id)
    money = code in ("LOAN_PORTFOLIO", "PASSIVES")
    fc_rows = []
    if fc:
        for i, m in enumerate(fc["fc_periods"]):
            fc_rows.append({"period": m, "forecast": fc["forecast"][i], "lo": fc["lo"][i], "hi": fc["hi"][i],
                            "plan": fc["plan_fc"][i], "prob": fc["prob"][i]})
    warns = forecast.warnings()
    ctx = {
        "headlines": insights.kpi_headlines(rows, period, warns), "stamp_date": period,
        "periods": periods, "period": period, "rows": rows, "kpi_code": code, "all_kpi": all_kpi,
        "branch_list": branch_list, "branch_id": branch_id, "fc": fc, "fc_rows": fc_rows, "warns": warns,
        "warn_month": warns[0]["period"] if warns else None,
        "warn_high": sum(1 for w in warns if w["level"] == "HIGH"),
        "fc_name": next(k["name"] for k in all_kpi if k["kpi_code"] == code).lower(),
        "kpi_unit": next(k["unit"] for k in all_kpi if k["kpi_code"] == code),
        "branch_name": next((b["name"] for b in branch_list if b["branch_id"] == branch_id), "все филиалы"),
        "chart_heat": charts.heatmap(matrix, [b.replace("Филиал в г. ", "") for b in branches],
                                     [short.get(k, k) for k in kpis], fmt_value="{:.0f}%", cmap="RdYlGn",
                                     vmin=80, vmax=120, size=(11, 3.4)) if rows else "",
        "chart_dyn": charts.forecast_chart([queries.month_label(m) for m in fc["periods"]], fc["fact"], fc["plan"],
                                           [queries.month_label(m) for m in fc["fc_periods"]], fc["forecast"],
                                           fc["lo"], fc["hi"], fc["plan_fc"], money=money) if fc else "",
    }
    return render(request, "dashboard/kpi.html", ctx)
