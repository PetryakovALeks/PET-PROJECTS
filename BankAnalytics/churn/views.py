"""Анализ оттока клиентов: обзор, риск-лист, кампании удержания, модель и сценарий «что если»."""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from accounts.roles import can_access as roles_access, role_required
from bank import charts, clientfilter, queries
from bank.db import active_model_id, fetch_all, last_features_date
from bank.models import ChurnModel, ChurnPrediction, Client, TrainingRun

from . import explain, ml
from .forms import ContactForm, WhatIfForm


@role_required("churn")
def index(request):
    fdate = last_features_date()
    model_id = active_model_id()
    probs = [float(r["churn_prob"]) for r in fetch_all(
        "SELECT churn_prob FROM mart.churn_prediction WHERE model_id = %s AND calc_date = %s", [model_id, fdate])]
    by_segment = fetch_all("""
        SELECT s.name, count(*) AS n, avg(p.churn_prob)::float AS avg_prob,
               count(*) FILTER (WHERE p.risk_level = 'HIGH') AS high
        FROM mart.client_features f JOIN ref.segment s USING (segment_id)
        JOIN mart.churn_prediction p ON p.client_id = f.client_id AND p.calc_date = f.calc_date AND p.model_id = %s
        WHERE f.calc_date = %s GROUP BY s.name ORDER BY avg_prob DESC
    """, [model_id, fdate])
    by_branch = fetch_all("""
        SELECT b.name, count(*) AS n, avg(p.churn_prob)::float AS avg_prob,
               count(*) FILTER (WHERE p.risk_level = 'HIGH') AS high
        FROM mart.churn_prediction p JOIN core.client c USING (client_id) JOIN ref.branch b USING (branch_id)
        WHERE p.model_id = %s AND p.calc_date = %s GROUP BY b.name ORDER BY avg_prob DESC
    """, [model_id, fdate])

    # RFM-матрица: давность последней операции x частота операций
    r_lab = ["0-7 дн.", "8-30 дн.", "31-60 дн.", "более 60 дн."]
    f_lab = ["0-5", "6-20", "21-50", "более 50"]
    rfm = fetch_all("""
        SELECT CASE WHEN recency_days <= 7 THEN 0 WHEN recency_days <= 30 THEN 1
                    WHEN recency_days <= 60 THEN 2 ELSE 3 END AS r,
               CASE WHEN frequency_90d <= 5 THEN 0 WHEN frequency_90d <= 20 THEN 1
                    WHEN frequency_90d <= 50 THEN 2 ELSE 3 END AS f,
               count(*) AS n
        FROM mart.client_features WHERE calc_date = %s GROUP BY 1, 2
    """, [fdate])
    rfm_m = [[0] * 4 for _ in range(4)]
    for r in rfm:
        rfm_m[r["r"]][r["f"]] = r["n"]

    # Когорты по году прихода в банк: доля клиентов, активных в каждом месяце
    cohort = fetch_all("""
        WITH c AS (
            SELECT client_id, CASE WHEN client_since < '2019-01-01' THEN 'до 2019'
                                   WHEN client_since < '2022-01-01' THEN '2019-2021'
                                   WHEN client_since < '2025-01-01' THEN '2022-2024'
                                   ELSE to_char(client_since, 'YYYY') END AS cohort
            FROM core.client),
        months AS (SELECT DISTINCT date_trunc('month', op_date)::date AS m FROM core.operation),
        act AS (
            SELECT DISTINCT a.client_id, date_trunc('month', o.op_date)::date AS m
            FROM core.operation o JOIN core.account a USING (account_id) JOIN ref.operation_type t USING (op_type_id)
            WHERE t.code NOT IN ('FEE', 'INTEREST'))
        SELECT c.cohort, months.m,
               round(100.0 * count(act.client_id) / count(*), 1) AS pct
        FROM c CROSS JOIN months
        JOIN core.client cl ON cl.client_id = c.client_id AND cl.client_since < months.m + interval '1 month'
        LEFT JOIN act ON act.client_id = c.client_id AND act.m = months.m
        GROUP BY c.cohort, months.m ORDER BY c.cohort, months.m
    """)
    cohorts = sorted({r["cohort"] for r in cohort}, key=lambda x: (x != "до 2019", x))
    months = sorted({r["m"] for r in cohort})
    val = {(r["cohort"], r["m"]): float(r["pct"]) for r in cohort}
    cohort_m = [[val.get((c, m), float("nan")) for m in months] for c in cohorts]

    ctx = {
        "fdate": fdate, "model": ChurnModel.objects.filter(is_active=True).first(),
        "total": len(probs), "high": sum(p >= ml.HIGH for p in probs),
        "medium": sum(ml.MEDIUM <= p < ml.HIGH for p in probs),
        "avg": sum(probs) / len(probs) if probs else 0,
        "by_segment": by_segment, "by_branch": by_branch,
        "chart_hist": charts.histogram(probs, bins=20, xlabel="Вероятность оттока",
                                       thresholds=(ml.MEDIUM, ml.HIGH)) if probs else "",
        "chart_segment": charts.bar_chart([r["name"] for r in by_segment],
                                          [round(r["avg_prob"] * 100, 1) for r in by_segment],
                                          color=charts.CORAL, size=(7, 3)),
        "chart_rfm": charts.heatmap(rfm_m, r_lab, f_lab, xlabel="Операций за 90 дней (F)",
                                    ylabel="Давность (R)", size=(6.5, 3.2)),
        "chart_cohort": charts.heatmap(cohort_m, cohorts, [queries.month_label(m) for m in months],
                                       fmt_value="{:.0f}", cmap="YlGnBu", size=(14, 3.2), vmin=0, vmax=100),
    }
    return render(request, "churn/index.html", ctx)


RISK_OPTIONS = [("HIGH", "Высокий"), ("MEDIUM", "Средний"), ("HIGH_MEDIUM", "Высокий и средний"),
                ("LOW", "Низкий"), ("ALL", "все клиенты с прогнозом")]


@role_required("churn")
def risk_list(request):
    get = request.GET.copy()
    if "level" in get and "risk" not in get:  # старые ссылки вида ?level=HIGH
        get["risk"] = get["level"]
    v = clientfilter.parse(get, default_risk="HIGH", default_sort="-prob")
    rows = clientfilter.query(v, only_with_prediction=True)
    explain.top_reasons(rows)  # главные причины риска по каждому клиенту
    ctx = clientfilter.form_context(v)
    ctx.update(total=len(rows), risk_options=RISK_OPTIONS)
    if v["group"]:
        ctx["group_title"], ctx["groups"] = clientfilter.group_rows(rows, v["group"])
    else:
        ctx["groups"] = [{"rows": rows}] if rows else []
    if request.user and roles_access(request.user, "reports"):
        # выгрузка в Excel получает те же условия фильтра, что и таблица на странице
        q = get.copy()
        q.pop("page", None)
        ctx["extra_url"] = reverse("reports:risk_excel") + "?" + q.urlencode()
        ctx["extra_label"] = "Выгрузить в Excel"
    return render(request, "churn/risk_list.html", ctx)


@role_required("churn")
def contact_new(request):
    client = get_object_or_404(Client, pk=request.GET.get("client") or request.POST.get("client"))
    pred = ChurnPrediction.objects.filter(client=client, model__is_active=True).order_by("-calc_date").first()
    form = ContactForm(request.POST or None, client=client)
    if request.method == "POST" and form.is_valid():
        contact = form.save(commit=False)
        contact.client = client
        contact.prediction = pred
        contact.save()
        messages.success(request, f"Контакт с клиентом {client.full_name} сохранён")
        return redirect("churn:risk_list")
    return render(request, "churn/contact_form.html", {"form": form, "client": client, "pred": pred})


@role_required("churn")
def campaigns(request):
    rows = fetch_all("""
        SELECT c.campaign_id, c.name, c.start_date, c.end_date, c.offer, count(rc.*) AS contacts,
               count(*) FILTER (WHERE rc.result = 'ACCEPTED') AS accepted,
               count(*) FILTER (WHERE rc.result = 'DECLINED') AS declined,
               count(*) FILTER (WHERE rc.result = 'NO_ANSWER') AS no_answer
        FROM mart.retention_campaign c LEFT JOIN mart.retention_contact rc USING (campaign_id)
        GROUP BY c.campaign_id ORDER BY c.start_date DESC
    """)
    # активность клиента в 14 дней после контакта в зависимости от результата контакта
    effect = fetch_all("""
        SELECT rc.result, count(*) AS clients,
               count(*) FILTER (WHERE EXISTS (
                   SELECT 1 FROM core.operation o JOIN core.account a USING (account_id)
                   JOIN ref.operation_type t USING (op_type_id)
                   WHERE a.client_id = rc.client_id AND t.code NOT IN ('FEE', 'INTEREST')
                     AND o.op_date > rc.contact_date AND o.op_date <= rc.contact_date + 14)) AS active_after
        FROM mart.retention_contact rc GROUP BY rc.result ORDER BY rc.result
    """)
    names = {"ACCEPTED": "Принял предложение", "DECLINED": "Отказался", "NO_ANSWER": "Не дозвонились"}
    for e in effect:
        e["name"] = names.get(e["result"], e["result"])
        e["pct"] = 100.0 * e["active_after"] / e["clients"] if e["clients"] else 0
    channels = fetch_all("""
        SELECT channel, count(*) AS n, count(*) FILTER (WHERE result = 'ACCEPTED') AS ok
        FROM mart.retention_contact GROUP BY channel ORDER BY n DESC
    """)
    ch_names = {"CALL": "Звонок", "SMS": "SMS", "EMAIL": "E-mail", "OFFICE": "Офис"}
    return render(request, "churn/campaigns.html", {
        "rows": rows, "effect": effect, "channels": channels,
        "chart_effect": charts.bar_chart([e["name"] for e in effect], [round(e["pct"], 1) for e in effect],
                                         colors=[charts.TEAL, charts.CORAL, charts.GREY][:len(effect)],
                                         size=(8, 3)) if effect else "",
        "chart_channels": charts.grouped_bar([ch_names.get(c["channel"], c["channel"]) for c in channels],
                                             {"Всего контактов": [c["n"] for c in channels],
                                              "Приняли предложение": [c["ok"] for c in channels]},
                                             size=(8, 3)) if channels else "",
    })


@role_required("churn_model")
def model(request):
    if request.method == "POST":
        try:
            run = ml.train(user=request.user.username)
            messages.success(request, f"Модель обучена. Лучший алгоритм: {run.best_algorithm}, "
                                      f"ROC-AUC = {run.metrics['results'][run.best_algorithm]['roc_auc']}")
        except ValueError as e:
            messages.error(request, str(e))
        return redirect("churn:model")
    run = TrainingRun.objects.first()
    ctx = {"run": run, "runs": TrainingRun.objects.all()[:10], "models": ChurnModel.objects.all()[:10]}
    if run:
        curves = {k: tuple(v) for k, v in run.metrics["curves"].items()}
        ctx["results"] = run.metrics["results"]
        ctx["chart_roc"] = charts.roc_curves(curves)
        imp = run.feature_importance
        ctx["chart_imp"] = charts.bar_chart([r["feature"] for r in imp], [round(r["value"], 3) for r in imp],
                                            horizontal=True, color=charts.NAVY, size=(6, 3.8))
    return render(request, "churn/model.html", ctx)


@role_required("churn_model")
def whatif(request):
    form = WhatIfForm(request.POST or None)
    result = None
    bundle, run = ml.load_latest_model()
    if request.method == "POST" and form.is_valid():
        if not bundle:
            messages.error(request, "Сначала обучите модель на странице «Модель прогноза»")
        else:
            values = {k: float(v) for k, v in form.cleaned_data.items()}
            p = ml.predict_one(values)
            e = explain.explain(values)
            result = {"prob": p, "level": ml.risk_level(p), "expl": e, "tips": explain.tips(e),
                      "chart": charts.contributions([f["name"] for f in e["factors"]],
                                                    [f["effect"] * 100 for f in e["factors"]]) if e["factors"] else ""}
    return render(request, "churn/whatif.html", {"form": form, "result": result, "run": run})
