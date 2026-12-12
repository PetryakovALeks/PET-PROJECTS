-- =====================================================================
--  Проверочные запросы к БД bank_ais
-- =====================================================================

-- 1. Выписка по счёту 40817810300000012345 за октябрь 2026 с итогами
--    (сверка с примером документа из ЛР3: О1 = 85 000,00; О2 = 131 891,60)
SELECT b.balance                                   AS "Входящий остаток",
       sum(s.debit)                                AS "Обороты по дебету",
       sum(s.credit)                               AS "Обороты по кредиту",
       b.balance + coalesce(sum(s.credit), 0) - coalesce(sum(s.debit), 0) AS "Исходящий остаток"
FROM core.account a
JOIN core.account_balance b ON b.account_id = a.account_id AND b.balance_date = '2026-10-01'
JOIN core.v_account_statement s ON s.account_no = a.account_no
                               AND s.op_date BETWEEN '2026-10-01' AND '2026-10-31'
WHERE a.account_no = '40817810300000012345'
GROUP BY b.balance;

-- 2. График платежей по договору КД-0457 (должен совпасть с графиком из ЛР3)
SELECT pay_no, pay_date, payment, interest, principal, rest_after
FROM core.v_loan_schedule
WHERE agreement_no = 'КД-0457'
ORDER BY pay_no;

-- 3. Клиенты в зоне риска оттока (выгрузка для менеджеров)
SELECT * FROM mart.v_churn_risk_list ORDER BY churn_prob DESC;

-- 4. Распределение клиентов по сегментам и средняя вероятность оттока на 01.11.2026
SELECT s.name                         AS segment,
       count(*)                       AS clients,
       round(avg(p.churn_prob), 3)    AS avg_churn_prob,
       count(*) FILTER (WHERE p.risk_level = 'HIGH') AS high_risk
FROM mart.client_features f
JOIN ref.segment s           ON s.segment_id = f.segment_id
JOIN mart.churn_prediction p ON p.client_id = f.client_id AND p.calc_date = f.calc_date
JOIN mart.churn_model m      ON m.model_id = p.model_id AND m.is_active
WHERE f.calc_date = '2026-11-01'
GROUP BY s.name
ORDER BY avg_churn_prob DESC;

-- 5. Кредитный портфель и резервы по филиалам на 01.11.2026
SELECT br.name                                             AS branch,
       count(*)                                            AS loans,
       sum(l.amount)                                       AS issued,
       count(*) FILTER (WHERE r.overdue_days > 90)         AS npl_90,
       sum(r.overdue_amount)                               AS overdue_amount,
       sum(r.reserve_amount)                               AS reserves
FROM mart.credit_risk r
JOIN core.loan_agreement l ON l.agreement_id = r.agreement_id
JOIN ref.branch br         ON br.branch_id = l.branch_id
WHERE r.calc_date = '2026-11-01'
GROUP BY br.name
ORDER BY reserves DESC;

-- 6. Выполнение плана по KPI за октябрь 2026
SELECT br.name AS branch, k.name AS kpi, v.plan_value, v.fact_value,
       round(100.0 * v.fact_value / nullif(v.plan_value, 0), 1) AS pct
FROM mart.kpi_value v
JOIN mart.kpi k   ON k.kpi_code = v.kpi_code
JOIN ref.branch br ON br.branch_id = v.branch_id
WHERE v.period = '2026-10-01'
ORDER BY br.branch_id, k.kpi_code;

-- 7. Результаты кампании удержания
SELECT c.name AS campaign, rc.result, rc.channel, count(*) AS contacts
FROM mart.retention_contact rc
JOIN mart.retention_campaign c ON c.campaign_id = rc.campaign_id
GROUP BY c.name, rc.result, rc.channel
ORDER BY rc.result, rc.channel;
