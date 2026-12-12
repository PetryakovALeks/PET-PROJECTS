-- =====================================================================
--  Дополнение тестовых данных для курсового проекта (выполнять после 01-04)
--  1) Клиенты, которые приняли предложение кампании удержания, после контакта
--     снова начали пользоваться картой: добавляются их операции.
--  2) Пересчитывается витрина признаков на 01.11.2026 и сегменты, удаляются
--     старые прогнозы на эту дату. Новые прогнозы строит модель из приложения
--     (python manage.py train_churn_model или кнопка «Обучить модель»).
--  3) Добавляется кампания удержания «Зима-2026/27» (09.11.2026 – 31.01.2027).
-- =====================================================================
BEGIN;

-- 1. операции «вернувшихся» клиентов: 3-5 покупок после даты контакта.
--    Остаток на 01.11.2026 уменьшается на сумму этих покупок. Повторный запуск
--    ничего не добавит (проверка по номерам документов 9000+).
WITH ins AS (
    INSERT INTO core.operation (account_id, op_date, doc_no, op_type_id, amount, counterparty, purpose)
    SELECT a.account_id,
           least(rc.contact_date + 2 + g * 3, date '2026-10-31'),
           9000 + rc.contact_id * 10 + g,
           (SELECT op_type_id FROM ref.operation_type WHERE code = 'PURCHASE'),
           round((500 + (rc.client_id * 37 + g * 211) % 3500)::numeric, 2),
           (ARRAY['Магнит', 'Пятёрочка', 'OZON', 'Аптека Апрель', 'АЗС Лукойл'])[1 + (rc.client_id + g) % 5],
           'Оплата покупки по карте (кешбэк по кампании удержания)'
    FROM mart.retention_contact rc
    JOIN LATERAL (SELECT x.account_id FROM core.account x
                  JOIN ref.product p USING (product_id)
                  WHERE x.client_id = rc.client_id AND p.product_type = 'CARD'
                  ORDER BY x.account_id LIMIT 1) a ON true
    CROSS JOIN generate_series(0, 2 + rc.client_id % 3) AS g
    WHERE rc.result = 'ACCEPTED'
      AND NOT EXISTS (SELECT 1 FROM core.operation o WHERE o.account_id = a.account_id AND o.doc_no >= 9000)
    RETURNING account_id, amount
)
UPDATE core.account_balance b
SET balance = b.balance - x.s
FROM (SELECT account_id, sum(amount) AS s FROM ins GROUP BY account_id) x
WHERE b.account_id = x.account_id AND b.balance_date = '2026-11-01';

-- 2. пересчёт витрины признаков на 01.11.2026
DELETE FROM mart.churn_prediction WHERE calc_date = '2026-11-01';
DELETE FROM mart.client_features WHERE calc_date = '2026-11-01';

INSERT INTO mart.client_features (client_id, calc_date, recency_days, frequency_90d, monetary_90d,
                                  avg_balance, products_cnt, has_card, is_active, tenure_months)
SELECT c.client_id, d.calc_date,
       coalesce(d.calc_date - max(o.op_date) FILTER (WHERE o.op_date < d.calc_date), 365),
       count(o.operation_id) FILTER (WHERE o.op_date >= d.calc_date - 90 AND o.op_date < d.calc_date),
       coalesce(sum(o.amount) FILTER (WHERE o.op_date >= d.calc_date - 90 AND o.op_date < d.calc_date), 0),
       coalesce((SELECT round(avg(b.balance), 2) FROM core.account_balance b JOIN core.account a2 USING (account_id)
                  WHERE a2.client_id = c.client_id AND b.balance_date BETWEEN d.calc_date - 92 AND d.calc_date - 1), 0),
       (SELECT count(*) FROM core.account a3 WHERE a3.client_id = c.client_id AND a3.opened_on < d.calc_date
          AND (a3.closed_on IS NULL OR a3.closed_on >= d.calc_date))
       + (SELECT count(*) FROM core.loan_agreement l WHERE l.client_id = c.client_id AND l.signed_on < d.calc_date
          AND (l.closed_on IS NULL OR l.closed_on >= d.calc_date)),
       EXISTS (SELECT 1 FROM core.account a4 JOIN ref.product p ON p.product_id = a4.product_id
               WHERE a4.client_id = c.client_id AND p.product_type = 'CARD'),
       count(o.operation_id) FILTER (WHERE o.op_date >= d.calc_date - 30 AND o.op_date < d.calc_date) >= 3,
       ((d.calc_date - c.client_since) / 30)::smallint
FROM core.client c
CROSS JOIN (VALUES (date '2026-11-01')) AS d(calc_date)
LEFT JOIN core.account a ON a.client_id = c.client_id
LEFT JOIN core.operation o ON o.account_id = a.account_id
      AND o.op_type_id NOT IN (SELECT op_type_id FROM ref.operation_type WHERE code IN ('FEE', 'INTEREST'))
WHERE c.client_since < d.calc_date
GROUP BY c.client_id, d.calc_date;

UPDATE mart.client_features f
SET segment_id = (SELECT segment_id FROM ref.segment s WHERE s.code =
        CASE WHEN f.tenure_months < 6                                 THEN 'NEW'
             WHEN f.recency_days > 45 OR f.frequency_90d < 6          THEN 'SLEEPING'
             WHEN f.avg_balance > 300000 OR f.monetary_90d > 900000   THEN 'VIP'
             WHEN f.frequency_90d >= 30                               THEN 'ACTIVE'
             ELSE 'MASS' END)
WHERE f.calc_date = '2026-11-01';

-- 3. новая кампания удержания по прогнозу на 01.11.2026 (осенняя закончилась 31.10.2026).
--    Повторный запуск не создаст дубль.
INSERT INTO mart.retention_campaign (name, start_date, end_date, offer)
SELECT 'Зима-2026/27: удержание клиентов из зоны риска', date '2026-11-09', date '2027-01-31',
       'Кешбэк 7% на покупки в супермаркетах до конца января и бесплатное обслуживание карты на год'
WHERE NOT EXISTS (SELECT 1 FROM mart.retention_campaign WHERE name = 'Зима-2026/27: удержание клиентов из зоны риска');

COMMIT;
