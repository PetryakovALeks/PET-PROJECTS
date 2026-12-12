"""Клиентская база: список с фильтрами и карточка клиента (профиль 360°)."""
from datetime import date

from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render

from accounts.roles import role_required
from bank import charts, clientfilter, queries
from bank.db import fetch_all
from bank.models import Client
from churn import explain


RISK_OPTIONS = [("", "любой"), ("HIGH", "Высокий"), ("MEDIUM", "Средний"), ("HIGH_MEDIUM", "Высокий и средний"),
                ("LOW", "Низкий")]


@role_required("customers")
def client_list(request):
    v = clientfilter.parse(request.GET)
    rows = clientfilter.query(v)
    ctx = clientfilter.form_context(v)
    ctx.update(total=len(rows), risk_options=RISK_OPTIONS, page=None)
    if v["group"]:
        ctx["group_title"], ctx["groups"] = clientfilter.group_rows(rows, v["group"])
    else:
        # без группировки список длинный - показываем по 25 клиентов на странице
        page = Paginator(rows, 25).get_page(request.GET.get("page"))
        ctx["page"] = page
        ctx["groups"] = [{"rows": list(page)}] if rows else []
    return render(request, "customers/list.html", ctx)


@role_required("customers")
def client_detail(request, pk):
    c = get_object_or_404(Client.objects.select_related("branch"), pk=pk)
    accounts = fetch_all("""
        SELECT a.account_id, a.account_no, p.name AS product, a.currency_code, a.opened_on, a.status,
               (SELECT balance FROM core.account_balance b WHERE b.account_id = a.account_id
                ORDER BY balance_date DESC LIMIT 1) AS balance
        FROM core.account a JOIN ref.product p USING (product_id)
        WHERE a.client_id = %s ORDER BY a.opened_on
    """, [pk])
    balance_hist = fetch_all("""
        SELECT b.balance_date AS d, sum(b.balance) AS total
        FROM core.account_balance b JOIN core.account a USING (account_id)
        WHERE a.client_id = %s AND a.currency_code = 'RUB' GROUP BY 1 ORDER BY 1
    """, [pk])
    ops = fetch_all("""
        SELECT o.op_date, a.account_no, t.name AS op_type, t.direction, o.amount, o.counterparty
        FROM core.operation o JOIN core.account a USING (account_id) JOIN ref.operation_type t USING (op_type_id)
        WHERE a.client_id = %s ORDER BY o.op_date DESC, o.operation_id DESC LIMIT 15
    """, [pk])
    month_ops = fetch_all("""
        SELECT date_trunc('month', o.op_date)::date AS m, count(*) AS n
        FROM core.operation o JOIN core.account a USING (account_id) JOIN ref.operation_type t USING (op_type_id)
        WHERE a.client_id = %s AND t.code NOT IN ('FEE', 'INTEREST') GROUP BY 1 ORDER BY 1
    """, [pk])
    loans = fetch_all("""
        SELECT l.agreement_id, l.agreement_no, p.name AS product, l.amount, l.rate, l.term_months, l.signed_on,
               l.status, r.overdue_days, r.score
        FROM core.loan_agreement l JOIN ref.product p USING (product_id)
        LEFT JOIN mart.credit_risk r ON r.agreement_id = l.agreement_id
             AND r.calc_date = (SELECT max(calc_date) FROM mart.credit_risk)
        WHERE l.client_id = %s ORDER BY l.signed_on DESC
    """, [pk])
    features = fetch_all("""
        SELECT f.*, s.name AS segment, p.churn_prob, p.risk_level
        FROM mart.client_features f LEFT JOIN ref.segment s USING (segment_id)
        LEFT JOIN (SELECT p.* FROM mart.churn_prediction p JOIN mart.churn_model m USING (model_id)
                   WHERE m.is_active) p ON p.client_id = f.client_id AND p.calc_date = f.calc_date
        WHERE f.client_id = %s ORDER BY f.calc_date DESC
    """, [pk])
    contacts = fetch_all("""
        SELECT rc.contact_date, cmp.name AS campaign, rc.channel, rc.result,
               e.last_name || ' ' || left(e.first_name, 1) || '.' AS employee
        FROM mart.retention_contact rc JOIN mart.retention_campaign cmp USING (campaign_id)
        JOIN ref.employee e USING (employee_id) WHERE rc.client_id = %s ORDER BY rc.contact_date DESC
    """, [pk])
    today = features[0]["calc_date"] if features else date.today()
    age = today.year - c.birth_date.year - ((today.month, today.day) < (c.birth_date.month, c.birth_date.day))
    # почему модель дала такой прогноз: вклад каждого признака в вероятность ухода
    expl = None
    if features and features[0]["churn_prob"] is not None:
        expl = explain.explain(explain.feature_vector({**features[0], "age": age, "gender": c.gender}))
    return render(request, "customers/detail.html", {
        "expl": expl, "tips": explain.tips(expl),
        "chart_expl": charts.contributions([x["name"] for x in expl["factors"]],
                                           [x["effect"] * 100 for x in expl["factors"]]) if expl and expl["factors"] else "",
        "c": c, "age": age, "accounts": accounts, "ops": ops, "loans": loans, "features": features,
        "f": features[0] if features else None, "contacts": contacts,
        "chart_balance": charts.line_chart([queries.month_label(r["d"]) for r in balance_hist],
                                           {"Остаток на счетах": [float(r["total"]) for r in balance_hist]},
                                           size=(8, 3)) if balance_hist else "",
        "chart_ops": charts.bar_chart([queries.month_label(r["m"]) for r in month_ops], [r["n"] for r in month_ops],
                                      color=charts.NAVY, size=(8, 3)) if month_ops else "",
    })
