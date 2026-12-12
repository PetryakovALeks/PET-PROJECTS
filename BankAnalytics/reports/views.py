"""Страница выгрузки отчётов."""
from datetime import date

from django.http import HttpResponse
from django.shortcuts import render

from accounts.roles import can_access, role_required
from bank import queries

from . import builders

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _file(data, name, ctype):
    resp = HttpResponse(data, content_type=ctype)
    resp["Content-Disposition"] = f'attachment; filename="{name}"'
    return resp


@role_required("reports")
def index(request):
    return render(request, "reports/index.html", {"periods": queries.kpi_periods(),
                                                  "can_credit": can_access(request.user, "credit"),
                                                  "can_churn": can_access(request.user, "churn"),
                                                  "can_kpi": can_access(request.user, "kpi")})


@role_required("churn")
def risk_excel(request):
    from bank import clientfilter
    get = request.GET.copy()
    if "level" in get and "risk" not in get:  # старый формат ссылки
        get["risk"] = get["level"]
    v = clientfilter.parse(get, default_risk="HIGH", default_sort="-prob")
    rows = clientfilter.query(v, only_with_prediction=True)
    return _file(builders.risk_list_xlsx(rows=rows), f"risk_list_{date.today():%Y%m%d}.xlsx", XLSX)


@role_required("kpi")
def kpi_excel(request):
    period = date.fromisoformat(request.GET.get("period")) if request.GET.get("period") else queries.kpi_periods()[0]
    return _file(builders.kpi_xlsx(period), f"kpi_{period:%Y_%m}.xlsx", XLSX)


@role_required("credit")
def portfolio_excel(request):
    return _file(builders.portfolio_xlsx(), f"credit_portfolio_{date.today():%Y%m%d}.xlsx", XLSX)


@role_required("kpi")
def management_word(request):
    data = builders.management_docx(user=request.user.get_full_name() or request.user.username)
    return _file(data, f"analytical_report_{date.today():%Y%m%d}.docx", DOCX)
