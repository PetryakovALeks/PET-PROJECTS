"""Кредитный портфель: качество, просрочка, резервы, договоры и калькулятор."""
from datetime import date
from decimal import Decimal, InvalidOperation
from itertools import accumulate

from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render

from accounts.roles import role_required
from bank import charts, queries
from bank.db import fetch_all, last_risk_date
from bank.models import Branch, LoanAgreement, LoanPayment, LoanSchedule

from . import ml
from .calc import annuity_schedule
from .models import CreditModelRun


def model_quality(auc):
    """Словесная оценка качества модели по ROC-AUC (Gini = 2·AUC − 1)."""
    if auc is None:
        return ""
    if auc >= 0.8:
        return "высокое"
    if auc >= 0.7:
        return "хорошее"
    if auc >= 0.6:
        return "удовлетворительное"
    return "слабое"


def latest_scores():
    """Оценки договоров последней обученной моделью PD: (запуск, {agreement_id: оценка})."""
    run = CreditModelRun.objects.first()
    if not run:
        return None, {}
    return run, {s.agreement_id: s for s in run.scores.all()}


@role_required("credit")
def portfolio(request):
    s = queries.summary()
    rdate = s["risk_date"]
    buckets = queries.overdue_buckets(rdate)
    by_product = queries.portfolio_by("product", rdate)
    scores = [r["score"] for r in fetch_all("SELECT score FROM mart.credit_risk WHERE calc_date = %s", [rdate])]
    problem = fetch_all(f"""
        WITH r AS ({queries.LOAN_REST_SQL})
        SELECT r.agreement_id, r.agreement_no, c.last_name || ' ' || c.first_name AS client, b.name AS branch,
               r.rest, cr.overdue_days, cr.overdue_amount, cr.score, cr.pd, cr.reserve_rate, cr.reserve_amount
        FROM r JOIN mart.credit_risk cr ON cr.agreement_id = r.agreement_id AND cr.calc_date = %(d)s
        JOIN core.client c ON c.client_id = r.client_id JOIN ref.branch b ON b.branch_id = r.branch_id
        WHERE cr.overdue_days > 0 ORDER BY cr.overdue_days DESC
    """, {"d": rdate})
    run, sc = latest_scores()
    for r in problem:
        r["model"] = sc.get(r["agreement_id"])
    el = sum((x.el for x in sc.values()), Decimal(0)) if sc else None
    # ранние сигналы: сейчас просрочки нет, но модель видит повышенный риск (класс C и хуже)
    early = sorted((x for x in sc.values() if x.overdue_days == 0 and x.grade in "CDE"), key=lambda x: -x.pd)
    loans_by_id = LoanAgreement.objects.select_related("client").in_bulk([x.agreement_id for x in early])
    ctx = {
        "s": s, "buckets": buckets, "by_product": by_product, "problem": problem,
        "run": run, "el": el, "el_share": float(el) * 100 / float(s["portfolio"]) if el and s["portfolio"] else None,
        "early": [(x, loans_by_id.get(x.agreement_id)) for x in early[:8]],
        "chart_buckets": charts.bar_chart(["нет", "1-30", "31-60", "61-90", "90+"], [b["cnt"] for b in buckets],
                                          colors=[charts.OLIVE, charts.OCHRE, "#9a5a1f", charts.BRICK, "#6e2018"],
                                          size=(4.5, 3.2)),
        "chart_product": charts.bar_chart([r["name"] for r in by_product], [float(r["rest"]) for r in by_product],
                                          money=True, horizontal=True, size=(4.5, 2.2)),
        "chart_scores": charts.histogram(scores, bins=12, color=charts.NAVY, xlabel="Скоринговый балл",
                                         size=(4.5, 3.2)) if scores else "",
    }
    return render(request, "credit/portfolio.html", ctx)


@role_required("credit")
def loans(request):
    qs = LoanAgreement.objects.select_related("client", "product", "branch")
    st = request.GET.get("status")
    if st:
        qs = qs.filter(status=st)
    br = request.GET.get("branch")
    if br:
        qs = qs.filter(branch_id=br)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(agreement_no__icontains=q) | qs.filter(client__last_name__icontains=q)
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    risk = {r["agreement_id"]: r for r in fetch_all(
        "SELECT * FROM mart.credit_risk WHERE calc_date = %s", [last_risk_date()])}
    rows = [(l, risk.get(l.agreement_id, {})) for l in page]
    return render(request, "credit/loans.html", {"page": page, "rows": rows, "status": st, "branch": br, "q": q,
                                                 "branches": Branch.objects.all(),
                                                 "statuses": LoanAgreement.STATUSES})


@role_required("credit")
def loan(request, pk):
    l = get_object_or_404(LoanAgreement.objects.select_related("client", "product", "branch"), pk=pk)
    sched = list(LoanSchedule.objects.filter(agreement_id=pk).order_by("pay_no"))
    pays = list(LoanPayment.objects.filter(agreement_id=pk).order_by("pay_date"))
    risk = fetch_all("SELECT * FROM mart.credit_risk WHERE agreement_id = %s ORDER BY calc_date DESC", [pk])
    plan_cum = list(accumulate(float(s.payment) for s in sched))
    fact_cum = list(accumulate(float(p.amount) for p in pays))
    total_paid = sum((p.amount for p in pays), Decimal(0))
    rdate = last_risk_date()
    due = sum((s.payment for s in sched if s.pay_date < rdate), Decimal(0))
    run, sc = latest_scores()
    hist = ml.loan_history(pk) if run else []
    return render(request, "credit/loan.html", {
        "model_run": run, "model_score": sc.get(pk),
        "grade_name": ml.GRADE_NAMES.get(sc[pk].grade) if pk in sc else None,
        "chart_pd": charts.pd_history([h["d"] for h in hist], [h["pd"] * 100 for h in hist],
                                      [h["overdue_days"] for h in hist]) if len(hist) > 1 else "",
        "l": l, "sched": sched, "pays": pays, "risk": risk[0] if risk else None, "total_paid": total_paid,
        "due": due, "rdate": rdate, "annuity": sched[0].payment if sched else None,
        "overpay": sum((s.interest for s in sched), Decimal(0)),
        "chart": charts.schedule_vs_fact([s.pay_date for s in sched], plan_cum,
                                         [p.pay_date for p in pays], fact_cum, size=(13, 3)) if sched else "",
    })


@role_required("credit")
def calculator(request):
    ctx = {"amount": request.GET.get("amount", "600000"), "rate": request.GET.get("rate", "18"),
           "term": request.GET.get("term", "12"), "start": request.GET.get("start", date.today().isoformat())}
    # считаем сразу, в том числе при первом открытии страницы со значениями по умолчанию:
    # кнопки «Рассчитать» нет, расчёт обновляется при изменении любого поля
    try:
        amount = Decimal(ctx["amount"].replace(" ", "").replace(",", "."))
        rate = Decimal(ctx["rate"].replace(",", "."))
        term = int(ctx["term"])
        start = date.fromisoformat(ctx["start"])
        if amount <= 0 or rate < 0 or not 1 <= term <= 360:
            raise ValueError
        payment, rows = annuity_schedule(amount, rate, term, start)
        total = sum(r["payment"] for r in rows)
        ctx.update(payment=payment, rows=rows, total=total, overpay=total - amount,
                   key_rate=fetch_all("SELECT rate, date_from FROM ref.key_rate ORDER BY date_from DESC LIMIT 1"),
                   chart=charts.grouped_bar([str(r["n"]) for r in rows],
                                            {"Проценты": [float(r["interest"]) for r in rows],
                                             "Основной долг": [float(r["principal"]) for r in rows]},
                                            money=True, size=(13, 3.2)))
    except (ValueError, InvalidOperation):
        ctx["error"] = "Проверьте введённые значения: сумма > 0, ставка ≥ 0, срок от 1 до 360 месяцев"
    return render(request, "credit/calculator.html", ctx)


@role_required("credit_model")
def model(request):
    if request.method == "POST":
        try:
            run = ml.train(user=request.user.username)
            m = run.metrics["results"][run.best_algorithm]
            messages.success(request, f"Модель PD обучена. Лучший алгоритм: {run.best_algorithm}, "
                                      f"ROC-AUC = {m['roc_auc']}, Gini = {m['gini']}")
        except ValueError as e:
            messages.error(request, str(e))
        return redirect("credit:model")
    run, sc = latest_scores()
    ctx = {"run": run, "runs": CreditModelRun.objects.all()[:10], "target_days": ml.TARGET_DAYS,
           "horizon": ml.HORIZON, "lgd": ml.LGD, "lgd_default": ml.LGD_DEFAULT}
    if run:
        best = run.metrics["results"][run.best_algorithm]
        ctx.update(results=run.metrics["results"], best=best, quality=model_quality(best["roc_auc"]),
                   chart_roc=charts.roc_curves({k: tuple(v) for k, v in run.metrics["curves"].items()},
                                               ylabel="Доля найденных просрочек (TPR)"),
                   chart_imp=charts.bar_chart([r["feature"] for r in run.feature_importance],
                                              [round(r["value"], 3) for r in run.feature_importance],
                                              horizontal=True, color=charts.NAVY, size=(6, 4.4)))
        # распределение по классам риска
        lower = 0.0
        grades = []
        for g, upper, name in ml.GRADES + [("F", None, "дефолт")]:
            items = [x for x in sc.values() if x.grade == g]
            grades.append({"grade": g, "name": name, "lower": lower, "upper": upper, "n": len(items),
                           "ead": sum((x.ead for x in items), Decimal(0)),
                           "el": sum((x.el for x in items), Decimal(0)),
                           "avg_pd": sum(x.pd for x in items) / len(items) if items else None})
            lower = upper
        ctx["grades"] = grades
        ctx["chart_grades"] = charts.bar_chart([f"{g['grade']}" for g in grades], [g["n"] for g in grades],
                                               colors=[charts.OLIVE, "#7d9a6f", charts.OCHRE, "#9a5a1f",
                                                       charts.BRICK, "#6e2018"], size=(4.5, 2.8))
        # ожидаемые потери по модели против сформированных резервов (mart.credit_risk)
        reserves = {r["agreement_id"]: r["reserve_amount"] for r in fetch_all(
            "SELECT agreement_id, reserve_amount FROM mart.credit_risk WHERE calc_date = %s", [run.calc_date])}
        prod = {l.agreement_id: l.product.name for l in
                LoanAgreement.objects.select_related("product").filter(agreement_id__in=list(sc))}
        by_prod = {}
        for x in sc.values():
            p = by_prod.setdefault(prod.get(x.agreement_id, "-"), {"name": prod.get(x.agreement_id, "-"), "n": 0,
                                                                  "ead": Decimal(0), "el": Decimal(0),
                                                                  "reserve": Decimal(0), "lgd": x.lgd})
            p["n"] += 1
            p["ead"] += x.ead
            p["el"] += x.el
            p["reserve"] += reserves.get(x.agreement_id) or 0
        ctx["by_prod"] = sorted(by_prod.values(), key=lambda p: -p["ead"])
        ctx["tot"] = {k: sum((p[k] for p in by_prod.values()), Decimal(0)) for k in ("ead", "el", "reserve")}
    return render(request, "credit/model.html", ctx)
