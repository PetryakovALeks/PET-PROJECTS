"""
Аналитические запросы, общие для страниц, отчётов и REST API.
Все суммы приводятся к рублям по последнему курсу ЦБ из ref.currency_rate.
"""
from .db import fetch_all, fetch_one, fetch_value, last_features_date, last_risk_date

MONTHS = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]

# операции, которые клиент совершает сам (комиссии и проценты начисляет банк)
CLIENT_OPS = "('FEE', 'INTEREST')"

# Остаток ссудной задолженности по договору на дату: остаток после последнего
# планового платежа до даты плюс просроченная (не внесённая) часть платежей.
LOAN_REST_SQL = """
WITH plan AS (
    SELECT s.agreement_id,
           sum(s.payment)                                   AS due,
           min(s.rest_after)                                AS rest_plan
    FROM core.v_loan_schedule s
    WHERE s.pay_date < %(d)s
    GROUP BY s.agreement_id
),
paid AS (
    SELECT agreement_id, sum(amount) AS paid
    FROM core.loan_payment WHERE pay_date < %(d)s GROUP BY agreement_id
)
SELECT l.agreement_id, l.agreement_no, l.client_id, l.branch_id, l.product_id, l.amount, l.rate,
       l.term_months, l.signed_on, l.status,
       coalesce(p.rest_plan, l.amount)
         + greatest(coalesce(p.due, 0) - coalesce(f.paid, 0), 0)    AS rest
FROM core.loan_agreement l
LEFT JOIN plan p ON p.agreement_id = l.agreement_id
LEFT JOIN paid f ON f.agreement_id = l.agreement_id
WHERE l.status <> 'CLOSED' AND l.signed_on < %(d)s
"""


def month_label(d):
    return f"{MONTHS[d.month - 1]} {str(d.year)[2:]}"


def summary():
    """Ключевые показатели для сводной панели."""
    fdate = last_features_date()
    rdate = last_risk_date()
    s = fetch_one("""
        SELECT (SELECT count(*) FROM core.client)                                         AS clients,
               (SELECT count(*) FROM mart.client_features
                 WHERE calc_date = %(f)s AND is_active)                                   AS active_clients,
               (SELECT count(*) FROM core.client
                 WHERE client_since >= %(f)s::date - interval '90 day')                   AS new_clients,
               (SELECT count(*) FROM core.account WHERE status = 'OPEN')                  AS accounts
    """, {"f": fdate})
    s["balances"] = fetch_value("""
        SELECT sum(b.balance * coalesce(r.rate / r.nominal, 1))
        FROM core.account_balance b
        JOIN core.account a ON a.account_id = b.account_id
        LEFT JOIN LATERAL (SELECT rate, nominal FROM ref.currency_rate cr
                           WHERE cr.currency_code = a.currency_code
                           ORDER BY rate_date DESC LIMIT 1) r ON a.currency_code <> 'RUB'
        WHERE b.balance_date = (SELECT max(balance_date) FROM core.account_balance)
    """) or 0
    loans = fetch_one(f"""
        WITH r AS ({LOAN_REST_SQL})
        SELECT count(*) AS loans, sum(rest) AS portfolio FROM r
    """, {"d": rdate})
    s.update(loans)
    risk = fetch_one("""
        SELECT sum(reserve_amount) AS reserves,
               count(*) FILTER (WHERE overdue_days > 90) AS npl_cnt,
               count(*) FILTER (WHERE overdue_days > 0) AS overdue_cnt,
               sum(overdue_amount) AS overdue_sum
        FROM mart.credit_risk WHERE calc_date = %s
    """, [rdate])
    s.update(risk)
    s["npl_share"] = (risk["npl_cnt"] or 0) * 100.0 / (loans["loans"] or 1)
    s["high_risk"] = fetch_value("""
        SELECT count(*) FROM mart.churn_prediction p JOIN mart.churn_model m USING (model_id)
        WHERE m.is_active AND p.calc_date = %s AND p.risk_level = 'HIGH'
    """, [fdate]) or 0
    s["features_date"] = fdate
    s["risk_date"] = rdate
    return s


def high_risk_uncontacted(calc_date=None):
    """Сколько клиентов с высоким риском оттока (последний прогноз) ещё ни разу не получали контакт удержания."""
    calc_date = calc_date or last_features_date()
    return fetch_value("""
        SELECT count(*) FROM mart.churn_prediction p JOIN mart.churn_model m USING (model_id)
        WHERE m.is_active AND p.calc_date = %s AND p.risk_level = 'HIGH'
          AND NOT EXISTS (SELECT 1 FROM mart.retention_contact rc WHERE rc.client_id = p.client_id)
    """, [calc_date]) or 0


CLIENT_NAME = "c.last_name || ' ' || c.first_name || coalesce(' ' || c.middle_name, '')"


def recent_events(limit=8, per_kind=5):
    """Лента последних событий для сводной панели (см. bank.insights.build_feed)."""
    from .insights import build_feed
    contacts = fetch_all(f"""
        SELECT rc.contact_date, rc.client_id, {CLIENT_NAME} AS name, rc.channel, rc.result
        FROM mart.retention_contact rc JOIN core.client c USING (client_id)
        ORDER BY rc.contact_date DESC, rc.contact_id DESC LIMIT %s
    """, [per_kind])
    loans = fetch_all(f"""
        SELECT l.signed_on, l.agreement_id, l.agreement_no, l.client_id, {CLIENT_NAME} AS name, l.amount,
               p.name AS product
        FROM core.loan_agreement l JOIN core.client c USING (client_id)
        LEFT JOIN ref.product p ON p.product_id = l.product_id
        ORDER BY l.signed_on DESC, l.agreement_id DESC LIMIT %s
    """, [per_kind])
    # клиенты с высоким риском оттока, у которых число операций за 90 дней упало хотя бы вдвое
    risk = fetch_all(f"""
        WITH d AS (SELECT max(calc_date) AS cur,
                          (SELECT max(calc_date) FROM mart.client_features
                            WHERE calc_date < (SELECT max(calc_date) FROM mart.client_features)) AS prev
                   FROM mart.client_features)
        SELECT p.calc_date, p.client_id, {CLIENT_NAME} AS name, p.churn_prob,
               fp.frequency_90d AS freq_prev, fc.frequency_90d AS freq_now
        FROM d
        JOIN mart.churn_prediction p ON p.calc_date = d.cur AND p.risk_level = 'HIGH'
        JOIN mart.churn_model m ON m.model_id = p.model_id AND m.is_active
        JOIN mart.client_features fc ON fc.client_id = p.client_id AND fc.calc_date = d.cur
        JOIN mart.client_features fp ON fp.client_id = p.client_id AND fp.calc_date = d.prev
        JOIN core.client c ON c.client_id = p.client_id
        WHERE fp.frequency_90d > 0 AND fc.frequency_90d * 2 <= fp.frequency_90d
        ORDER BY p.churn_prob DESC LIMIT %s
    """, [per_kind])
    # новые просрочки: от 1 до 30 дней на последнюю дату расчёта риска
    overdue = fetch_all(f"""
        SELECT r.calc_date, r.agreement_id, l.agreement_no, {CLIENT_NAME} AS name, r.overdue_days, r.overdue_amount
        FROM mart.credit_risk r JOIN core.loan_agreement l USING (agreement_id) JOIN core.client c USING (client_id)
        WHERE r.calc_date = (SELECT max(calc_date) FROM mart.credit_risk) AND r.overdue_days BETWEEN 1 AND 30
        ORDER BY r.overdue_amount DESC LIMIT %s
    """, [per_kind])
    return build_feed(contacts, loans, risk, overdue, limit=limit)


def monthly_turnover(months=12):
    rows = fetch_all(f"""
        SELECT date_trunc('month', o.op_date)::date AS m,
               sum(o.amount) FILTER (WHERE t.direction = 'C') AS credit,
               sum(o.amount) FILTER (WHERE t.direction = 'D') AS debit,
               count(*) AS ops
        FROM core.operation o JOIN ref.operation_type t USING (op_type_id)
        GROUP BY 1 ORDER BY 1 DESC LIMIT {int(months)}
    """)
    return list(reversed(rows))


def monthly_active_clients(months=12):
    rows = fetch_all(f"""
        SELECT m, count(*) AS active FROM (
            SELECT a.client_id, date_trunc('month', o.op_date)::date AS m, count(*) AS n
            FROM core.operation o
            JOIN core.account a USING (account_id)
            JOIN ref.operation_type t USING (op_type_id)
            WHERE t.code NOT IN {CLIENT_OPS}
            GROUP BY 1, 2) x
        WHERE n >= 3
        GROUP BY m ORDER BY m DESC LIMIT {int(months)}
    """)
    return list(reversed(rows))


def segments(calc_date=None):
    calc_date = calc_date or last_features_date()
    return fetch_all("""
        SELECT s.name, s.code, count(*) AS clients
        FROM mart.client_features f JOIN ref.segment s USING (segment_id)
        WHERE f.calc_date = %s GROUP BY s.name, s.code ORDER BY clients DESC
    """, [calc_date])


def portfolio_by(field, d=None):
    """Портфель в разрезе филиала (branch) или продукта (product)."""
    d = d or last_risk_date()
    join, name = {"branch": ("ref.branch g ON g.branch_id = r.branch_id", "g.name"),
                  "product": ("ref.product g ON g.product_id = r.product_id", "g.name")}[field]
    return fetch_all(f"""
        WITH r AS ({LOAN_REST_SQL})
        SELECT {name} AS name, count(*) AS loans, sum(r.rest) AS rest, sum(r.amount) AS issued
        FROM r JOIN {join}
        GROUP BY {name} ORDER BY rest DESC
    """, {"d": d})


def overdue_buckets(d=None):
    d = d or last_risk_date()
    return fetch_all("""
        SELECT b.bucket, coalesce(x.cnt, 0) AS cnt, coalesce(x.amount, 0) AS amount FROM (VALUES
            (1, 'Без просрочки'), (2, '1-30 дней'), (3, '31-60 дней'), (4, '61-90 дней'), (5, 'Более 90 дней')
        ) AS b(n, bucket)
        LEFT JOIN (
            SELECT CASE WHEN overdue_days = 0 THEN 1 WHEN overdue_days <= 30 THEN 2
                        WHEN overdue_days <= 60 THEN 3 WHEN overdue_days <= 90 THEN 4 ELSE 5 END AS n,
                   count(*) AS cnt, sum(overdue_amount) AS amount
            FROM mart.credit_risk WHERE calc_date = %s GROUP BY 1
        ) x ON x.n = b.n ORDER BY b.n
    """, [d])


def kpi_periods():
    return [r["period"] for r in fetch_all("SELECT DISTINCT period FROM mart.kpi_value ORDER BY period DESC")]


def kpi_table(period):
    """План/факт всех KPI по филиалам за месяц."""
    return fetch_all("""
        SELECT b.branch_id, b.name AS branch, k.kpi_code, k.name AS kpi, k.unit,
               v.plan_value, v.fact_value,
               CASE WHEN v.plan_value > 0 THEN
                   CASE WHEN k.kpi_code IN ('CHURN_RATE', 'NPL_SHARE')       -- для этих KPI меньше = лучше
                        THEN round(100.0 * v.plan_value / nullif(v.fact_value, 0), 1)
                        ELSE round(100.0 * v.fact_value / v.plan_value, 1) END
               END AS pct
        FROM mart.kpi_value v
        JOIN mart.kpi k USING (kpi_code)
        JOIN ref.branch b USING (branch_id)
        WHERE v.period = %s
        ORDER BY b.branch_id, k.kpi_code
    """, [period])


def kpi_dynamics(kpi_code):
    return fetch_all("""
        SELECT v.period,
               CASE WHEN k.unit = '%%' THEN avg(v.plan_value) ELSE sum(v.plan_value) END AS plan,
               CASE WHEN k.unit = '%%' THEN avg(v.fact_value) ELSE sum(v.fact_value) END AS fact
        FROM mart.kpi_value v JOIN mart.kpi k USING (kpi_code)
        WHERE v.kpi_code = %s GROUP BY v.period, k.unit ORDER BY v.period
    """, [kpi_code])


def churn_risk_list(level="HIGH", branch_id=None):
    """Клиенты по уровню риска оттока из последнего прогноза активной модели."""
    params = {"level": level, "branch": branch_id}
    return fetch_all("""
        WITH last_pred AS (
            SELECT DISTINCT ON (p.client_id) p.*
            FROM mart.churn_prediction p JOIN mart.churn_model m ON m.model_id = p.model_id AND m.is_active
            ORDER BY p.client_id, p.calc_date DESC
        )
        SELECT c.client_id, c.last_name || ' ' || c.first_name || coalesce(' ' || c.middle_name, '') AS name,
               c.phone, br.name AS branch, sg.name AS segment, lp.prediction_id, lp.calc_date,
               lp.churn_prob, lp.risk_level, f.recency_days, f.frequency_90d, f.avg_balance, f.products_cnt,
               (SELECT max(contact_date) FROM mart.retention_contact rc WHERE rc.client_id = c.client_id)
                   AS last_contact
        FROM last_pred lp
        JOIN core.client c ON c.client_id = lp.client_id
        JOIN ref.branch br ON br.branch_id = c.branch_id
        LEFT JOIN mart.client_features f ON f.client_id = lp.client_id AND f.calc_date = lp.calc_date
        LEFT JOIN ref.segment sg ON sg.segment_id = f.segment_id
        WHERE (%(level)s = 'ALL' OR lp.risk_level = %(level)s)
          AND (%(branch)s::int IS NULL OR c.branch_id = %(branch)s::int)
        ORDER BY lp.churn_prob DESC
    """, params)
