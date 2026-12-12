-- =====================================================================
--  Расширение тестовых данных до ~1300 клиентов (выполнять после 01-05)
--
--  Существующие 150 клиентов не меняются. Новые клиенты строятся по образцу
--  существующих: для каждого нового клиента выбирается клиент-образец, и у нового
--  клиента появляются такие же по устройству счета, операции, остатки, кредиты с
--  платежами, контакты кампаний удержания и оценка риска - со сдвигом дат на
--  несколько дней, другим масштабом сумм и случайным пропуском части операций.
--  Так сохраняются распределения исходных данных (доли сегментов, активность,
--  отток, просрочка), а модели получают в 8-9 раз больше примеров.
--
--  Клиенты-образцы с проблемными кредитами выбираются реже (вес 0,35), чтобы доля
--  договоров с просрочкой была ближе к реальной (около 10-15 %, а не 30 %).
--
--  Скрипт воспроизводим (setseed) и выполняется от имени владельца базы (postgres):
--  у пользователя приложения bank_app нет прав на запись в схему core.
--  Повторный запуск ничего не добавит: если клиентов уже 1000 и больше, скрипт
--  останавливается с сообщением.
--
--  После выполнения нужно переобучить модели (см. expand_data.bat):
--    python manage.py train_churn_model
--    python manage.py train_credit_model
-- =====================================================================
\set ON_ERROR_STOP on
BEGIN;

DO $$
BEGIN
    IF (SELECT count(*) FROM core.client) >= 1000 THEN
        RAISE EXCEPTION 'Данные уже расширены: клиентов %', (SELECT count(*) FROM core.client);
    END IF;
END $$;

SELECT setseed(0.2026);

-- ---------------------------------------------------------------- параметры
CREATE TEMP TABLE p ON COMMIT DROP AS
SELECT 1150                                              AS n_new,      -- сколько клиентов добавить
       (SELECT max(client_id) FROM core.client)           AS max_client,
       (SELECT max(account_id) FROM core.account)         AS max_account,
       (SELECT max(agreement_id) FROM core.loan_agreement) AS max_loan,
       date '2025-11-01'                                  AS data_from,
       date '2026-10-31'                                  AS data_to;

-- ---------------------------------------------------------------- выбор образцов
-- вес образца: 1, у клиентов с просроченными договорами - 0,35
CREATE TEMP TABLE tpl ON COMMIT DROP AS
SELECT c.client_id,
       CASE WHEN EXISTS (SELECT 1 FROM core.loan_agreement l WHERE l.client_id = c.client_id
                         AND l.status = 'OVERDUE') THEN 0.35 ELSE 1.0 END AS w
FROM core.client c;

CREATE TEMP TABLE tpl_cum ON COMMIT DROP AS
SELECT client_id, sum(w) OVER (ORDER BY client_id) - w AS lo, sum(w) OVER (ORDER BY client_id) AS hi,
       sum(w) OVER () AS total
FROM tpl;

-- карта: новый клиент -> образец, сдвиг дат (-5..5 дней), масштаб сумм (0,6..1,6),
-- доля пропущенных операций (0..25 %), разброс даты рождения
CREATE TEMP TABLE m ON COMMIT DROP AS
WITH r AS (
    SELECT g, random() * (SELECT max(total) FROM tpl_cum) AS x
    FROM generate_series(1, (SELECT n_new FROM p)) AS g
)
SELECT (SELECT max_client FROM p) + r.g                  AS new_id,
       t.client_id                                       AS tpl_id,
       (floor(random() * 11) - 5)::int                   AS d,
       round((0.6 + random())::numeric, 3)               AS k,
       random() * 0.25                                   AS drop_p,
       (floor(random() * 3001) - 1500)::int              AS birth_shift,
       random()                                          AS r1,
       random()                                          AS r2,
       random()                                          AS r3
FROM r JOIN tpl_cum t ON r.x >= t.lo AND r.x < t.hi;

-- ---------------------------------------------------------------- клиенты
CREATE TEMP TABLE names ON COMMIT DROP AS
SELECT ARRAY['Иванов','Смирнов','Кузнецов','Попов','Васильев','Петров','Соколов','Михайлов','Новиков','Фёдоров',
             'Морозов','Волков','Алексеев','Лебедев','Семёнов','Егоров','Павлов','Козлов','Степанов','Николаев',
             'Орлов','Андреев','Макаров','Никитин','Захаров','Зайцев','Соловьёв','Борисов','Яковлев','Григорьев',
             'Романов','Воробьёв','Сергеев','Кузьмин','Фролов','Александров','Дмитриев','Королёв','Гусев','Киселёв',
             'Ильин','Максимов','Поляков','Сорокин','Виноградов','Ковалёв','Белов','Медведев','Антонов','Тарасов',
             'Жуков','Баранов','Филиппов','Комаров','Давыдов','Беляев','Герасимов','Богданов','Осипов','Сидоров',
             'Матвеев','Титов','Марков','Миронов','Крылов','Куликов','Карпов','Власов','Мельников','Денисов',
             'Гаврилов','Тихонов','Казаков','Афанасьев','Данилов','Савельев','Тимофеев','Фомин','Чернов','Абрамов'] AS last_m,
       ARRAY['Александр','Дмитрий','Максим','Сергей','Андрей','Алексей','Артём','Илья','Кирилл','Михаил',
             'Никита','Матвей','Роман','Егор','Арсений','Иван','Денис','Евгений','Даниил','Тимофей',
             'Владимир','Павел','Константин','Олег','Виктор','Николай','Юрий','Григорий','Антон','Степан'] AS first_m,
       ARRAY['Анастасия','Мария','Анна','Виктория','Екатерина','Наталья','Марина','Полина','Дарья','Алина',
             'Ксения','Елена','Ольга','Татьяна','Ирина','Юлия','Светлана','Вероника','Софья','Валерия',
             'Людмила','Галина','Надежда','Алёна','Кристина','Евгения','Арина','Варвара','Диана','Василиса'] AS first_f,
       ARRAY['Александров','Дмитриев','Сергеев','Андреев','Алексеев','Михайлов','Иванов','Николаев','Владимиров',
             'Павлов','Викторов','Олегов','Юрьев','Евгеньев','Константинов','Романов','Петров','Игорев','Борисов',
             'Анатольев'] AS mid_base;

INSERT INTO core.client (client_id, last_name, first_name, middle_name, birth_date, gender, phone, email, city,
                         branch_id, client_since)
SELECT m.new_id,
       n.last_m[1 + floor(m.r1 * array_length(n.last_m, 1))::int] || CASE WHEN c.gender = 'F' THEN 'а' ELSE '' END,
       CASE WHEN c.gender = 'F' THEN n.first_f[1 + floor(m.r2 * array_length(n.first_f, 1))::int]
            ELSE n.first_m[1 + floor(m.r2 * array_length(n.first_m, 1))::int] END,
       n.mid_base[1 + floor(m.r3 * array_length(n.mid_base, 1))::int]
           || CASE WHEN c.gender = 'F' THEN 'на' ELSE 'ич' END,
       least(c.birth_date + m.birth_shift, (c.client_since + m.d) - interval '18 years')::date,
       c.gender,
       '+7 9' || lpad((floor(random() * 100))::text, 2, '0') || ' ' || lpad((floor(random() * 1000))::text, 3, '0')
           || '-' || lpad((floor(random() * 100))::text, 2, '0') || '-' || lpad((floor(random() * 100))::text, 2, '0'),
       NULL,
       c.city,
       c.branch_id,
       c.client_since + m.d
FROM m JOIN core.client c ON c.client_id = m.tpl_id CROSS JOIN names n;

-- ---------------------------------------------------------------- счета
CREATE TEMP TABLE am ON COMMIT DROP AS
SELECT (SELECT max_account FROM p) + row_number() OVER (ORDER BY m.new_id, a.account_id) AS new_acc,
       a.account_id AS tpl_acc, m.*
FROM m JOIN core.account a ON a.client_id = m.tpl_id;

INSERT INTO core.account (account_id, account_no, client_id, product_id, currency_code, branch_id, opened_on,
                          closed_on, status)
SELECT am.new_acc,
       left(a.account_no, 8) || '9' || lpad(am.new_acc::text, 11, '0'),
       am.new_id, a.product_id, a.currency_code, a.branch_id,
       a.opened_on + am.d, a.closed_on + am.d, a.status
FROM am JOIN core.account a ON a.account_id = am.tpl_acc;

-- остатки на первые числа месяцев (масштаб сумм клиента)
INSERT INTO core.account_balance (account_id, balance_date, balance)
SELECT am.new_acc, b.balance_date, round(b.balance * am.k, 2)
FROM am JOIN core.account_balance b ON b.account_id = am.tpl_acc;

-- операции: сдвиг дат, масштаб сумм, часть операций пропускается
INSERT INTO core.operation (account_id, op_date, doc_no, op_type_id, amount, counterparty, purpose)
SELECT am.new_acc, o.op_date + am.d, o.doc_no, o.op_type_id, greatest(round(o.amount * am.k, 2), 1.00),
       o.counterparty, o.purpose
FROM am JOIN core.operation o ON o.account_id = am.tpl_acc
WHERE o.op_date + am.d BETWEEN (SELECT data_from FROM p) AND (SELECT data_to FROM p)
  AND random() >= am.drop_p;

-- ---------------------------------------------------------------- кредиты
CREATE TEMP TABLE lm ON COMMIT DROP AS
SELECT (SELECT max_loan FROM p) + row_number() OVER (ORDER BY m.new_id, l.agreement_id) AS new_loan,
       l.agreement_id AS tpl_loan,
       least(greatest(round(l.amount * m.k / 1000) * 1000, 10000), 50000000) AS new_amount,
       m.*
FROM m JOIN core.loan_agreement l ON l.client_id = m.tpl_id;

INSERT INTO core.loan_agreement (agreement_id, agreement_no, client_id, product_id, currency_code, branch_id,
                                 signed_on, amount, rate, term_months, status, closed_on)
SELECT lm.new_loan, 'КД-' || lpad(lm.new_loan::text, 5, '0'), lm.new_id, l.product_id, l.currency_code,
       l.branch_id, l.signed_on + lm.d, lm.new_amount, l.rate, l.term_months, l.status, l.closed_on + lm.d
FROM lm JOIN core.loan_agreement l ON l.agreement_id = lm.tpl_loan;

-- платежи в том же масштабе, что и сумма кредита; округление вверх и +1 коп., чтобы
-- из-за копеек не возникала ложная просрочка
INSERT INTO core.loan_payment (agreement_id, pay_date, amount)
SELECT lm.new_loan, lp.pay_date + lm.d,
       ceil(lp.amount * lm.new_amount / l.amount * 100) / 100 + 0.01
FROM lm JOIN core.loan_agreement l ON l.agreement_id = lm.tpl_loan
JOIN core.loan_payment lp ON lp.agreement_id = lm.tpl_loan;

-- оценка риска на дату расчёта: как у образца, суммы - в масштабе кредита
INSERT INTO mart.credit_risk (agreement_id, calc_date, score, pd, overdue_days, overdue_amount, reserve_rate,
                              reserve_amount)
SELECT lm.new_loan, r.calc_date,
       least(greatest(r.score + (floor(random() * 21) - 10)::int, 300), 850),
       r.pd, r.overdue_days,
       round(r.overdue_amount * lm.new_amount / l.amount, 2), r.reserve_rate,
       round(r.reserve_amount * lm.new_amount / l.amount, 2)
FROM lm JOIN core.loan_agreement l ON l.agreement_id = lm.tpl_loan
JOIN mart.credit_risk r ON r.agreement_id = lm.tpl_loan;

-- ---------------------------------------------------------------- кампании удержания
INSERT INTO mart.retention_contact (campaign_id, client_id, prediction_id, employee_id, contact_date, channel,
                                    result, stayed)
SELECT rc.campaign_id, m.new_id, NULL, rc.employee_id,
       least(greatest(rc.contact_date + m.d, cp.start_date), cp.end_date),
       rc.channel, rc.result, rc.stayed
FROM m JOIN mart.retention_contact rc ON rc.client_id = m.tpl_id
JOIN mart.retention_campaign cp ON cp.campaign_id = rc.campaign_id;

-- ---------------------------------------------------------------- витрина признаков
-- тот же расчёт, что в 05_coursework_update.sql, на обе даты расчёта и только для новых клиентов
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
       EXISTS (SELECT 1 FROM core.account a4 JOIN ref.product pr ON pr.product_id = a4.product_id
               WHERE a4.client_id = c.client_id AND pr.product_type = 'CARD'),
       count(o.operation_id) FILTER (WHERE o.op_date >= d.calc_date - 30 AND o.op_date < d.calc_date) >= 3,
       ((d.calc_date - c.client_since) / 30)::smallint
FROM core.client c
CROSS JOIN (SELECT DISTINCT calc_date FROM mart.client_features) AS d
LEFT JOIN core.account a ON a.client_id = c.client_id
LEFT JOIN core.operation o ON o.account_id = a.account_id
      AND o.op_type_id NOT IN (SELECT op_type_id FROM ref.operation_type WHERE code IN ('FEE', 'INTEREST'))
WHERE c.client_id > (SELECT max_client FROM p) AND c.client_since < d.calc_date
GROUP BY c.client_id, d.calc_date;

UPDATE mart.client_features f
SET segment_id = (SELECT segment_id FROM ref.segment s WHERE s.code =
        CASE WHEN f.tenure_months < 6                                 THEN 'NEW'
             WHEN f.recency_days > 45 OR f.frequency_90d < 6          THEN 'SLEEPING'
             WHEN f.avg_balance > 300000 OR f.monetary_90d > 900000   THEN 'VIP'
             WHEN f.frequency_90d >= 30                               THEN 'ACTIVE'
             ELSE 'MASS' END)
WHERE f.client_id > (SELECT max_client FROM p);

-- ---------------------------------------------------------------- KPI филиалов
-- клиентов в филиалах стало больше: количественные и денежные KPI (план и факт) растут
-- в той же пропорции, доли (%) не меняются, поэтому выполнение плана остаётся прежним
UPDATE mart.kpi_value v
SET plan_value = round(v.plan_value * f.factor, 2), fact_value = round(v.fact_value * f.factor, 2)
FROM (SELECT branch_id, count(*)::numeric / nullif(count(*) FILTER (WHERE client_id <= (SELECT max_client FROM p)), 0)
             AS factor
      FROM core.client GROUP BY branch_id) f, mart.kpi k
WHERE f.branch_id = v.branch_id AND k.kpi_code = v.kpi_code AND k.unit <> '%' AND f.factor IS NOT NULL;

-- ---------------------------------------------------------------- счётчики
SELECT setval('core.client_client_id_seq', (SELECT max(client_id) FROM core.client));
SELECT setval('core.account_account_id_seq', (SELECT max(account_id) FROM core.account));
SELECT setval('core.operation_operation_id_seq', (SELECT max(operation_id) FROM core.operation));
SELECT setval('core.loan_agreement_agreement_id_seq', (SELECT max(agreement_id) FROM core.loan_agreement));
SELECT setval('core.loan_payment_payment_id_seq', (SELECT max(payment_id) FROM core.loan_payment));
SELECT setval('mart.retention_contact_contact_id_seq', (SELECT max(contact_id) FROM mart.retention_contact));

-- итог
SELECT (SELECT count(*) FROM core.client) AS clients, (SELECT count(*) FROM core.account) AS accounts,
       (SELECT count(*) FROM core.operation) AS operations, (SELECT count(*) FROM core.loan_agreement) AS loans,
       (SELECT count(*) FROM mart.credit_risk WHERE calc_date = (SELECT max(calc_date) FROM mart.credit_risk)
          AND overdue_days >= 5) AS overdue_5plus;

COMMIT;
