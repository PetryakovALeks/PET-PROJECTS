-- =====================================================================
--  БД аналитической информационной системы банка (bank_ais)
--  ЛР5 «Разработка датологической и реляционной модели данных»
--  Петряков А.А., 23-КБ-ПИ1
--
--  Скрипт выполняется в Query Tool pgAdmin 4, подключившись к базе bank_ais.
--  Таблицы разнесены по трём схемам:
--    ref  - справочники (валюты, филиалы, продукты, сотрудники ...)
--    core - операционные данные, загружаемые из АБС (клиенты, счета, кредиты)
--    mart - аналитика (признаки клиентов, прогнозы оттока, риски, KPI)
-- =====================================================================

DROP SCHEMA IF EXISTS mart CASCADE;
DROP SCHEMA IF EXISTS core CASCADE;
DROP SCHEMA IF EXISTS ref  CASCADE;

CREATE SCHEMA ref;
CREATE SCHEMA core;
CREATE SCHEMA mart;

COMMENT ON SCHEMA ref  IS 'Справочники';
COMMENT ON SCHEMA core IS 'Операционные данные, загружаемые из АБС';
COMMENT ON SCHEMA mart IS 'Аналитические витрины: отток, кредитный риск, KPI';

-- ---------------------------------------------------------------------
--  СПРАВОЧНИКИ
-- ---------------------------------------------------------------------

CREATE TABLE ref.currency (
    currency_code  char(3)      PRIMARY KEY,               -- RUB, USD ...
    num_code       char(3)      NOT NULL UNIQUE,           -- 643, 840 ...
    name           varchar(50)  NOT NULL
);
COMMENT ON TABLE ref.currency IS 'Валюты (ОКВ)';

CREATE TABLE ref.currency_rate (
    currency_code  char(3)       NOT NULL REFERENCES ref.currency (currency_code),
    rate_date      date          NOT NULL,
    nominal        integer       NOT NULL DEFAULT 1 CHECK (nominal > 0),
    rate           numeric(12,4) NOT NULL CHECK (rate > 0),
    PRIMARY KEY (currency_code, rate_date)
);
COMMENT ON TABLE ref.currency_rate IS 'Официальные курсы валют ЦБ РФ';

CREATE TABLE ref.key_rate (
    date_from      date         PRIMARY KEY,
    rate           numeric(5,2) NOT NULL CHECK (rate >= 0)
);
COMMENT ON TABLE ref.key_rate IS 'Ключевая ставка ЦБ РФ (действует с даты date_from)';

CREATE TABLE ref.branch (
    branch_id      smallserial  PRIMARY KEY,
    name           varchar(100) NOT NULL UNIQUE,
    city           varchar(50)  NOT NULL,
    opened_on      date
);
COMMENT ON TABLE ref.branch IS 'Филиалы и дополнительные офисы банка';

CREATE TABLE ref.product (
    product_id     serial       PRIMARY KEY,
    product_code   varchar(20)  NOT NULL UNIQUE,
    name           varchar(100) NOT NULL,
    product_type   varchar(10)  NOT NULL
                   CHECK (product_type IN ('CURRENT', 'CARD', 'DEPOSIT', 'LOAN')),
    is_active      boolean      NOT NULL DEFAULT true
);
COMMENT ON TABLE ref.product IS 'Банковские продукты (тарифы)';

CREATE TABLE ref.operation_type (
    op_type_id     smallserial  PRIMARY KEY,
    code           varchar(20)  NOT NULL UNIQUE,
    name           varchar(100) NOT NULL,
    direction      char(1)      NOT NULL CHECK (direction IN ('D', 'C'))  -- D - списание, C - зачисление
);
COMMENT ON TABLE ref.operation_type IS 'Виды операций по счёту';

CREATE TABLE ref.segment (
    segment_id     smallserial  PRIMARY KEY,
    code           varchar(20)  NOT NULL UNIQUE,
    name           varchar(60)  NOT NULL,
    description    varchar(255)
);
COMMENT ON TABLE ref.segment IS 'Сегменты клиентов (по RFM-анализу)';

CREATE TABLE ref.employee (
    employee_id    serial       PRIMARY KEY,
    last_name      varchar(50)  NOT NULL,
    first_name     varchar(50)  NOT NULL,
    middle_name    varchar(50),
    position       varchar(100) NOT NULL,
    branch_id      smallint     NOT NULL REFERENCES ref.branch (branch_id),
    hired_on       date         NOT NULL,
    is_active      boolean      NOT NULL DEFAULT true
);
COMMENT ON TABLE ref.employee IS 'Сотрудники (менеджеры по работе с клиентами, аналитики)';

-- ---------------------------------------------------------------------
--  ОПЕРАЦИОННЫЕ ДАННЫЕ (загружаются из АБС)
-- ---------------------------------------------------------------------

CREATE TABLE core.client (
    client_id      serial       PRIMARY KEY,
    last_name      varchar(50)  NOT NULL,
    first_name     varchar(50)  NOT NULL,
    middle_name    varchar(50),
    birth_date     date         NOT NULL,
    gender         char(1)      NOT NULL CHECK (gender IN ('M', 'F')),
    phone          varchar(20),
    email          varchar(100),
    city           varchar(50)  NOT NULL,
    branch_id      smallint     NOT NULL REFERENCES ref.branch (branch_id),
    client_since   date         NOT NULL,
    CHECK (client_since > birth_date)
);
COMMENT ON TABLE core.client IS 'Клиенты - физические лица';

CREATE TABLE core.account (
    account_id     serial       PRIMARY KEY,
    account_no     char(20)     NOT NULL UNIQUE CHECK (account_no ~ '^[0-9]{20}$'),
    client_id      integer      NOT NULL REFERENCES core.client (client_id),
    product_id     integer      NOT NULL REFERENCES ref.product (product_id),
    currency_code  char(3)      NOT NULL REFERENCES ref.currency (currency_code),
    branch_id      smallint     NOT NULL REFERENCES ref.branch (branch_id),
    opened_on      date         NOT NULL,
    closed_on      date,
    status         varchar(10)  NOT NULL DEFAULT 'OPEN'
                   CHECK (status IN ('OPEN', 'CLOSED', 'BLOCKED')),
    CHECK (closed_on IS NULL OR closed_on >= opened_on)
);
COMMENT ON TABLE core.account IS 'Счета клиентов';
CREATE INDEX ix_account_client ON core.account (client_id);

CREATE TABLE core.account_balance (
    account_id     integer       NOT NULL REFERENCES core.account (account_id) ON DELETE CASCADE,
    balance_date   date          NOT NULL,
    balance        numeric(15,2) NOT NULL,
    PRIMARY KEY (account_id, balance_date)
);
COMMENT ON TABLE core.account_balance IS 'Остаток на счёте на начало дня (входящий остаток)';

CREATE TABLE core.operation (
    operation_id   bigserial     PRIMARY KEY,
    account_id     integer       NOT NULL REFERENCES core.account (account_id),
    op_date        date          NOT NULL,
    doc_no         integer       NOT NULL CHECK (doc_no > 0),
    op_type_id     smallint      NOT NULL REFERENCES ref.operation_type (op_type_id),
    amount         numeric(15,2) NOT NULL CHECK (amount > 0),
    counterparty   varchar(160),
    purpose        varchar(210),
    UNIQUE (account_id, op_date, doc_no)
);
COMMENT ON TABLE core.operation IS 'Операции по счетам (строки выписки)';
CREATE INDEX ix_operation_account_date ON core.operation (account_id, op_date);

CREATE TABLE core.loan_agreement (
    agreement_id   serial        PRIMARY KEY,
    agreement_no   varchar(20)   NOT NULL UNIQUE,
    client_id      integer       NOT NULL REFERENCES core.client (client_id),
    product_id     integer       NOT NULL REFERENCES ref.product (product_id),
    currency_code  char(3)       NOT NULL DEFAULT 'RUB' REFERENCES ref.currency (currency_code),
    branch_id      smallint      NOT NULL REFERENCES ref.branch (branch_id),
    signed_on      date          NOT NULL,
    amount         numeric(15,2) NOT NULL CHECK (amount BETWEEN 10000 AND 50000000),
    rate           numeric(5,2)  NOT NULL CHECK (rate > 0 AND rate <= 100),
    term_months    smallint      NOT NULL CHECK (term_months BETWEEN 1 AND 360),
    status         varchar(12)   NOT NULL DEFAULT 'ACTIVE'
                   CHECK (status IN ('ACTIVE', 'OVERDUE', 'CLOSED', 'WRITTEN_OFF')),
    closed_on      date,
    CHECK (closed_on IS NULL OR closed_on >= signed_on)
);
COMMENT ON TABLE core.loan_agreement IS 'Кредитные договоры (условия кредита)';
CREATE INDEX ix_loan_client ON core.loan_agreement (client_id);

CREATE TABLE core.loan_payment (
    payment_id     bigserial     PRIMARY KEY,
    agreement_id   integer       NOT NULL REFERENCES core.loan_agreement (agreement_id),
    pay_date       date          NOT NULL,
    amount         numeric(15,2) NOT NULL CHECK (amount > 0)
);
COMMENT ON TABLE core.loan_payment IS 'Фактически внесённые платежи по кредиту';
CREATE INDEX ix_loan_payment_agr ON core.loan_payment (agreement_id, pay_date);

-- ---------------------------------------------------------------------
--  АНАЛИТИКА
-- ---------------------------------------------------------------------

CREATE TABLE mart.client_features (
    client_id      integer       NOT NULL REFERENCES core.client (client_id) ON DELETE CASCADE,
    calc_date      date          NOT NULL,
    recency_days   integer       NOT NULL CHECK (recency_days >= 0),   -- R: дней с последней операции
    frequency_90d  integer       NOT NULL CHECK (frequency_90d >= 0),  -- F: операций за 90 дней
    monetary_90d   numeric(15,2) NOT NULL CHECK (monetary_90d >= 0),   -- M: оборот за 90 дней
    avg_balance    numeric(15,2) NOT NULL,
    products_cnt   smallint      NOT NULL CHECK (products_cnt >= 0),
    has_card       boolean       NOT NULL,
    is_active      boolean       NOT NULL,
    tenure_months  smallint      NOT NULL CHECK (tenure_months >= 0),
    segment_id     smallint      REFERENCES ref.segment (segment_id),
    PRIMARY KEY (client_id, calc_date)
);
COMMENT ON TABLE mart.client_features IS 'Витрина признаков клиента на дату расчёта';

CREATE TABLE mart.churn_model (
    model_id       smallserial   PRIMARY KEY,
    name           varchar(50)   NOT NULL,
    version        varchar(20)   NOT NULL,
    algorithm      varchar(50)   NOT NULL,
    trained_on     date          NOT NULL,
    roc_auc        numeric(4,3)  CHECK (roc_auc BETWEEN 0 AND 1),
    is_active      boolean       NOT NULL DEFAULT false,
    UNIQUE (name, version)
);
COMMENT ON TABLE mart.churn_model IS 'Версии моделей прогнозирования оттока';

CREATE TABLE mart.churn_prediction (
    prediction_id  bigserial     PRIMARY KEY,
    client_id      integer       NOT NULL REFERENCES core.client (client_id) ON DELETE CASCADE,
    model_id       smallint      NOT NULL REFERENCES mart.churn_model (model_id),
    calc_date      date          NOT NULL,
    churn_prob     numeric(4,3)  NOT NULL CHECK (churn_prob BETWEEN 0 AND 1),
    risk_level     varchar(6)    NOT NULL CHECK (risk_level IN ('LOW', 'MEDIUM', 'HIGH')),
    UNIQUE (client_id, model_id, calc_date)
);
COMMENT ON TABLE mart.churn_prediction IS 'Прогноз вероятности оттока клиента';

CREATE TABLE mart.retention_campaign (
    campaign_id    serial        PRIMARY KEY,
    name           varchar(100)  NOT NULL,
    start_date     date          NOT NULL,
    end_date       date          NOT NULL,
    offer          varchar(255)  NOT NULL,
    CHECK (end_date >= start_date)
);
COMMENT ON TABLE mart.retention_campaign IS 'Кампании по удержанию клиентов';

CREATE TABLE mart.retention_contact (
    contact_id     bigserial     PRIMARY KEY,
    campaign_id    integer       NOT NULL REFERENCES mart.retention_campaign (campaign_id),
    client_id      integer       NOT NULL REFERENCES core.client (client_id),
    prediction_id  bigint        REFERENCES mart.churn_prediction (prediction_id),
    employee_id    integer       NOT NULL REFERENCES ref.employee (employee_id),
    contact_date   date          NOT NULL,
    channel        varchar(6)    NOT NULL CHECK (channel IN ('CALL', 'SMS', 'EMAIL', 'OFFICE')),
    result         varchar(10)   NOT NULL CHECK (result IN ('ACCEPTED', 'DECLINED', 'NO_ANSWER')),
    stayed         boolean,      -- остался ли клиент через 3 мес. (NULL - ещё неизвестно)
    UNIQUE (campaign_id, client_id)
);
COMMENT ON TABLE mart.retention_contact IS 'Контакты с клиентами в рамках кампаний удержания';

CREATE TABLE mart.credit_risk (
    agreement_id   integer       NOT NULL REFERENCES core.loan_agreement (agreement_id) ON DELETE CASCADE,
    calc_date      date          NOT NULL,
    score          smallint      NOT NULL CHECK (score BETWEEN 300 AND 850),
    pd             numeric(5,4)  NOT NULL CHECK (pd BETWEEN 0 AND 1),
    overdue_days   integer       NOT NULL DEFAULT 0 CHECK (overdue_days >= 0),
    overdue_amount numeric(15,2) NOT NULL DEFAULT 0 CHECK (overdue_amount >= 0),
    reserve_rate   numeric(5,2)  NOT NULL CHECK (reserve_rate BETWEEN 0 AND 100),
    reserve_amount numeric(15,2) NOT NULL CHECK (reserve_amount >= 0),
    PRIMARY KEY (agreement_id, calc_date)
);
COMMENT ON TABLE mart.credit_risk IS 'Оценка кредитного риска по договору на дату';

CREATE TABLE mart.kpi (
    kpi_code       varchar(20)   PRIMARY KEY,
    name           varchar(100)  NOT NULL,
    unit           varchar(10)   NOT NULL
);
COMMENT ON TABLE mart.kpi IS 'Справочник ключевых показателей (KPI)';

CREATE TABLE mart.kpi_value (
    kpi_code       varchar(20)   NOT NULL REFERENCES mart.kpi (kpi_code),
    branch_id      smallint      NOT NULL REFERENCES ref.branch (branch_id),
    period         date          NOT NULL CHECK (extract(day FROM period) = 1),  -- первое число месяца
    plan_value     numeric(18,2),
    fact_value     numeric(18,2) NOT NULL,
    PRIMARY KEY (kpi_code, branch_id, period)
);
COMMENT ON TABLE mart.kpi_value IS 'Плановые и фактические значения KPI по филиалам и месяцам';
