-- =====================================================================
--  Представления (views) БД bank_ais
--  Суммы, которые в ЛР3 были отнесены к расчётным показателям,
--  в таблицах не хранятся, а вычисляются представлениями.
-- =====================================================================

-- 1. График платежей по кредиту (аннуитет). Формулы (4)-(9) из ЛР3:
--    j = r/1200;  П = S*j*(1+j)^N / ((1+j)^N - 1)
--    ПР(m) = ОЗ(m-1)*j;  ОДг(m) = П - ПР(m);  ОЗ(m) = ОЗ(m-1) - ОДг(m)
CREATE OR REPLACE VIEW core.v_loan_schedule AS
WITH RECURSIVE base AS (
    SELECT a.agreement_id,
           a.agreement_no,
           a.signed_on,
           a.amount,
           a.term_months,
           a.rate / 1200.0 AS j,
           round(a.amount * (a.rate / 1200.0) * power(1 + a.rate / 1200.0, a.term_months)
                 / (power(1 + a.rate / 1200.0, a.term_months) - 1), 2) AS annuity
    FROM core.loan_agreement a
),
sched AS (
    -- первый платёж
    SELECT b.agreement_id, 1 AS pay_no,
           round(b.amount * b.j, 2)::numeric                 AS interest,
           CASE WHEN b.term_months = 1 THEN b.amount::numeric
                ELSE b.annuity - round(b.amount * b.j, 2) END AS principal,
           b.amount::numeric                                 AS rest_before
    FROM base b
    UNION ALL
    -- следующие платежи: остаток уменьшается на погашенный основной долг
    SELECT s.agreement_id, s.pay_no + 1,
           round((s.rest_before - s.principal) * b.j, 2),
           CASE WHEN s.pay_no + 1 = b.term_months
                THEN s.rest_before - s.principal                 -- последний платёж закрывает остаток
                ELSE b.annuity - round((s.rest_before - s.principal) * b.j, 2) END,
           s.rest_before - s.principal
    FROM sched s
    JOIN base b ON b.agreement_id = s.agreement_id
    WHERE s.pay_no < b.term_months
)
SELECT b.agreement_id,
       b.agreement_no,
       s.pay_no,
       (b.signed_on + make_interval(months => s.pay_no))::date AS pay_date,
       s.interest + s.principal                                 AS payment,
       s.interest,
       s.principal,
       s.rest_before - s.principal                              AS rest_after
FROM sched s
JOIN base b ON b.agreement_id = s.agreement_id;

COMMENT ON VIEW core.v_loan_schedule IS 'График аннуитетных платежей, рассчитанный по условиям договора';

-- 2. Выписка по счёту: операции с разнесением сумм на дебет и кредит (как в документе ЛР3)
CREATE OR REPLACE VIEW core.v_account_statement AS
SELECT ac.account_no,
       o.op_date,
       o.doc_no,
       t.name                                                 AS op_type,
       o.counterparty,
       CASE WHEN t.direction = 'D' THEN o.amount END          AS debit,
       CASE WHEN t.direction = 'C' THEN o.amount END          AS credit
FROM core.operation o
JOIN core.account ac       ON ac.account_id = o.account_id
JOIN ref.operation_type t  ON t.op_type_id  = o.op_type_id;

COMMENT ON VIEW core.v_account_statement IS 'Строки выписки по счёту (дебет / кредит)';

-- 3. Список клиентов в зоне риска оттока для менеджеров (процесс А3-4)
CREATE OR REPLACE VIEW mart.v_churn_risk_list AS
WITH last_pred AS (
    SELECT DISTINCT ON (p.client_id)
           p.client_id, p.calc_date, p.churn_prob, p.risk_level, p.prediction_id
    FROM mart.churn_prediction p
    JOIN mart.churn_model m ON m.model_id = p.model_id AND m.is_active
    ORDER BY p.client_id, p.calc_date DESC
)
SELECT c.client_id,
       c.last_name || ' ' || c.first_name || coalesce(' ' || c.middle_name, '') AS client_name,
       c.phone,
       br.name                     AS branch,
       sg.name                     AS segment,
       lp.calc_date,
       lp.churn_prob,
       lp.risk_level
FROM last_pred lp
JOIN core.client c   ON c.client_id = lp.client_id
JOIN ref.branch br   ON br.branch_id = c.branch_id
LEFT JOIN mart.client_features f
       ON f.client_id = lp.client_id AND f.calc_date = lp.calc_date
LEFT JOIN ref.segment sg ON sg.segment_id = f.segment_id
WHERE lp.risk_level = 'HIGH';

COMMENT ON VIEW mart.v_churn_risk_list IS 'Клиенты с высоким риском оттока по последнему прогнозу активной модели';
