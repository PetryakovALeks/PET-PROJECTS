"""
Модели Django для существующей базы bank_ais (схемы ref, core, mart).

Таблицы создаются SQL-скриптами из ЛР5, поэтому у всех моделей managed = False:
Django читает и пишет данные, но не создаёт и не меняет структуру таблиц.
У таблиц-снимков в базе составной первичный ключ (например счёт + дата). Django 5.1
составные ключи не поддерживает, поэтому первичным ключом в модели помечено первое
поле ключа; такие модели используются только для чтения и агрегатов.
"""
from django.db import models


# ------------------------------------------------------------------ справочники (ref)

class Branch(models.Model):
    branch_id = models.SmallAutoField(primary_key=True)
    name = models.CharField("Наименование", max_length=100)
    city = models.CharField("Город", max_length=50)
    opened_on = models.DateField("Дата открытия", null=True)

    class Meta:
        managed = False
        db_table = "branch"
        ordering = ["branch_id"]
        verbose_name = "филиал"
        verbose_name_plural = "филиалы"

    def __str__(self):
        return self.name


class Currency(models.Model):
    currency_code = models.CharField("Код", max_length=3, primary_key=True)
    num_code = models.CharField("Цифровой код", max_length=3)
    name = models.CharField("Наименование", max_length=50)

    class Meta:
        managed = False
        db_table = "currency"
        verbose_name = "валюта"
        verbose_name_plural = "валюты"

    def __str__(self):
        return self.currency_code


class CurrencyRate(models.Model):
    currency = models.ForeignKey(Currency, models.DO_NOTHING, db_column="currency_code", primary_key=True)
    rate_date = models.DateField()
    nominal = models.IntegerField()
    rate = models.DecimalField(max_digits=12, decimal_places=4)

    class Meta:
        managed = False
        db_table = "currency_rate"


class KeyRate(models.Model):
    date_from = models.DateField(primary_key=True)
    rate = models.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        managed = False
        db_table = "key_rate"
        ordering = ["-date_from"]


class Product(models.Model):
    TYPES = [("CURRENT", "Текущий счёт"), ("CARD", "Карта"), ("DEPOSIT", "Вклад"), ("LOAN", "Кредит")]
    product_id = models.AutoField(primary_key=True)
    product_code = models.CharField(max_length=20)
    name = models.CharField("Наименование", max_length=100)
    product_type = models.CharField("Тип", max_length=10, choices=TYPES)
    is_active = models.BooleanField()

    class Meta:
        managed = False
        db_table = "product"
        verbose_name = "продукт"
        verbose_name_plural = "продукты"

    def __str__(self):
        return self.name


class OperationType(models.Model):
    op_type_id = models.SmallAutoField(primary_key=True)
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=100)
    direction = models.CharField(max_length=1)  # D - списание, C - зачисление

    class Meta:
        managed = False
        db_table = "operation_type"

    def __str__(self):
        return self.name


class Segment(models.Model):
    segment_id = models.SmallAutoField(primary_key=True)
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=60)
    description = models.CharField(max_length=255, null=True)

    class Meta:
        managed = False
        db_table = "segment"

    def __str__(self):
        return self.name


class Employee(models.Model):
    employee_id = models.AutoField(primary_key=True)
    last_name = models.CharField(max_length=50)
    first_name = models.CharField(max_length=50)
    middle_name = models.CharField(max_length=50, null=True)
    position = models.CharField(max_length=100)
    branch = models.ForeignKey(Branch, models.DO_NOTHING, db_column="branch_id")
    hired_on = models.DateField()
    is_active = models.BooleanField()

    class Meta:
        managed = False
        db_table = "employee"
        ordering = ["last_name"]

    def __str__(self):
        return f"{self.last_name} {self.first_name[0]}. {(self.middle_name or ' ')[0]}.".strip()


# ------------------------------------------------------------------ операционные данные (core)

class Client(models.Model):
    client_id = models.AutoField(primary_key=True)
    last_name = models.CharField("Фамилия", max_length=50)
    first_name = models.CharField("Имя", max_length=50)
    middle_name = models.CharField("Отчество", max_length=50, null=True)
    birth_date = models.DateField("Дата рождения")
    gender = models.CharField("Пол", max_length=1)
    phone = models.CharField("Телефон", max_length=20, null=True)
    email = models.CharField("E-mail", max_length=100, null=True)
    city = models.CharField("Город", max_length=50)
    branch = models.ForeignKey(Branch, models.DO_NOTHING, db_column="branch_id")
    client_since = models.DateField("Клиент с")

    class Meta:
        managed = False
        db_table = "client"
        ordering = ["last_name", "first_name"]
        verbose_name = "клиент"
        verbose_name_plural = "клиенты"

    def __str__(self):
        return self.full_name

    @property
    def full_name(self):
        return " ".join(x for x in (self.last_name, self.first_name, self.middle_name) if x)


class Account(models.Model):
    account_id = models.AutoField(primary_key=True)
    account_no = models.CharField("Номер счёта", max_length=20)
    client = models.ForeignKey(Client, models.DO_NOTHING, db_column="client_id", related_name="accounts")
    product = models.ForeignKey(Product, models.DO_NOTHING, db_column="product_id")
    currency = models.ForeignKey(Currency, models.DO_NOTHING, db_column="currency_code")
    branch = models.ForeignKey(Branch, models.DO_NOTHING, db_column="branch_id")
    opened_on = models.DateField()
    closed_on = models.DateField(null=True)
    status = models.CharField(max_length=10)

    class Meta:
        managed = False
        db_table = "account"


class AccountBalance(models.Model):
    account = models.ForeignKey(Account, models.DO_NOTHING, db_column="account_id", primary_key=True)
    balance_date = models.DateField()
    balance = models.DecimalField(max_digits=15, decimal_places=2)

    class Meta:
        managed = False
        db_table = "account_balance"


class Operation(models.Model):
    operation_id = models.BigAutoField(primary_key=True)
    account = models.ForeignKey(Account, models.DO_NOTHING, db_column="account_id", related_name="operations")
    op_date = models.DateField()
    doc_no = models.IntegerField()
    op_type = models.ForeignKey(OperationType, models.DO_NOTHING, db_column="op_type_id")
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    counterparty = models.CharField(max_length=160, null=True)
    purpose = models.CharField(max_length=210, null=True)

    class Meta:
        managed = False
        db_table = "operation"
        ordering = ["-op_date", "-operation_id"]


class LoanAgreement(models.Model):
    STATUSES = [("ACTIVE", "Действует"), ("OVERDUE", "Просрочен"), ("CLOSED", "Погашен"), ("WRITTEN_OFF", "Списан")]
    agreement_id = models.AutoField(primary_key=True)
    agreement_no = models.CharField("Номер договора", max_length=20)
    client = models.ForeignKey(Client, models.DO_NOTHING, db_column="client_id", related_name="loans")
    product = models.ForeignKey(Product, models.DO_NOTHING, db_column="product_id")
    currency = models.ForeignKey(Currency, models.DO_NOTHING, db_column="currency_code")
    branch = models.ForeignKey(Branch, models.DO_NOTHING, db_column="branch_id")
    signed_on = models.DateField("Дата заключения")
    amount = models.DecimalField("Сумма", max_digits=15, decimal_places=2)
    rate = models.DecimalField("Ставка, %", max_digits=5, decimal_places=2)
    term_months = models.SmallIntegerField("Срок, мес.")
    status = models.CharField("Статус", max_length=12, choices=STATUSES)
    closed_on = models.DateField(null=True)

    class Meta:
        managed = False
        db_table = "loan_agreement"
        ordering = ["-signed_on"]

    def __str__(self):
        return self.agreement_no


class LoanPayment(models.Model):
    payment_id = models.BigAutoField(primary_key=True)
    agreement = models.ForeignKey(LoanAgreement, models.DO_NOTHING, db_column="agreement_id", related_name="payments")
    pay_date = models.DateField()
    amount = models.DecimalField(max_digits=15, decimal_places=2)

    class Meta:
        managed = False
        db_table = "loan_payment"
        ordering = ["pay_date"]


class LoanSchedule(models.Model):
    """Представление core.v_loan_schedule - плановый график аннуитетных платежей."""
    agreement = models.ForeignKey(LoanAgreement, models.DO_NOTHING, db_column="agreement_id", primary_key=True)
    agreement_no = models.CharField(max_length=20)
    pay_no = models.IntegerField()
    pay_date = models.DateField()
    payment = models.DecimalField(max_digits=15, decimal_places=2)
    interest = models.DecimalField(max_digits=15, decimal_places=2)
    principal = models.DecimalField(max_digits=15, decimal_places=2)
    rest_after = models.DecimalField(max_digits=15, decimal_places=2)

    class Meta:
        managed = False
        db_table = "v_loan_schedule"
        ordering = ["pay_no"]


# ------------------------------------------------------------------ аналитика (mart)

class ClientFeatures(models.Model):
    client = models.ForeignKey(Client, models.DO_NOTHING, db_column="client_id", primary_key=True)
    calc_date = models.DateField()
    recency_days = models.IntegerField()
    frequency_90d = models.IntegerField()
    monetary_90d = models.DecimalField(max_digits=15, decimal_places=2)
    avg_balance = models.DecimalField(max_digits=15, decimal_places=2)
    products_cnt = models.SmallIntegerField()
    has_card = models.BooleanField()
    is_active = models.BooleanField()
    tenure_months = models.SmallIntegerField()
    segment = models.ForeignKey(Segment, models.DO_NOTHING, db_column="segment_id", null=True)

    class Meta:
        managed = False
        db_table = "client_features"


class ChurnModel(models.Model):
    model_id = models.SmallAutoField(primary_key=True)
    name = models.CharField(max_length=50)
    version = models.CharField(max_length=20)
    algorithm = models.CharField(max_length=50)
    trained_on = models.DateField()
    roc_auc = models.DecimalField(max_digits=4, decimal_places=3, null=True)
    is_active = models.BooleanField(default=False)

    class Meta:
        managed = False
        db_table = "churn_model"
        ordering = ["-model_id"]

    def __str__(self):
        return f"{self.name} v{self.version}"


class ChurnPrediction(models.Model):
    LEVELS = [("LOW", "Низкий"), ("MEDIUM", "Средний"), ("HIGH", "Высокий")]
    prediction_id = models.BigAutoField(primary_key=True)
    client = models.ForeignKey(Client, models.DO_NOTHING, db_column="client_id", related_name="predictions")
    model = models.ForeignKey(ChurnModel, models.DO_NOTHING, db_column="model_id")
    calc_date = models.DateField()
    churn_prob = models.DecimalField(max_digits=4, decimal_places=3)
    risk_level = models.CharField(max_length=6, choices=LEVELS)

    class Meta:
        managed = False
        db_table = "churn_prediction"


class RetentionCampaign(models.Model):
    campaign_id = models.AutoField(primary_key=True)
    name = models.CharField("Название", max_length=100)
    start_date = models.DateField("Начало")
    end_date = models.DateField("Окончание")
    offer = models.CharField("Предложение", max_length=255)

    class Meta:
        managed = False
        db_table = "retention_campaign"
        ordering = ["-start_date"]

    def __str__(self):
        return self.name


class RetentionContact(models.Model):
    CHANNELS = [("CALL", "Звонок"), ("SMS", "SMS"), ("EMAIL", "E-mail"), ("OFFICE", "Визит в офис")]
    RESULTS = [("ACCEPTED", "Принял предложение"), ("DECLINED", "Отказался"), ("NO_ANSWER", "Не дозвонились")]
    contact_id = models.BigAutoField(primary_key=True)
    campaign = models.ForeignKey(RetentionCampaign, models.DO_NOTHING, db_column="campaign_id",
                                 verbose_name="Кампания")
    client = models.ForeignKey(Client, models.DO_NOTHING, db_column="client_id", related_name="contacts",
                               verbose_name="Клиент")
    prediction = models.ForeignKey(ChurnPrediction, models.DO_NOTHING, db_column="prediction_id", null=True,
                                   blank=True)
    employee = models.ForeignKey(Employee, models.DO_NOTHING, db_column="employee_id", verbose_name="Сотрудник")
    contact_date = models.DateField("Дата контакта")
    channel = models.CharField("Канал", max_length=6, choices=CHANNELS)
    result = models.CharField("Результат", max_length=10, choices=RESULTS)
    stayed = models.BooleanField("Клиент остался", null=True, blank=True)

    class Meta:
        managed = False
        db_table = "retention_contact"
        ordering = ["-contact_date"]


class CreditRisk(models.Model):
    agreement = models.ForeignKey(LoanAgreement, models.DO_NOTHING, db_column="agreement_id", primary_key=True)
    calc_date = models.DateField()
    score = models.SmallIntegerField()
    pd = models.DecimalField(max_digits=5, decimal_places=4)
    overdue_days = models.IntegerField()
    overdue_amount = models.DecimalField(max_digits=15, decimal_places=2)
    reserve_rate = models.DecimalField(max_digits=5, decimal_places=2)
    reserve_amount = models.DecimalField(max_digits=15, decimal_places=2)

    class Meta:
        managed = False
        db_table = "credit_risk"


class Kpi(models.Model):
    kpi_code = models.CharField(max_length=20, primary_key=True)
    name = models.CharField(max_length=100)
    unit = models.CharField(max_length=10)

    class Meta:
        managed = False
        db_table = "kpi"

    def __str__(self):
        return self.name


class KpiValue(models.Model):
    kpi = models.ForeignKey(Kpi, models.DO_NOTHING, db_column="kpi_code", primary_key=True)
    branch = models.ForeignKey(Branch, models.DO_NOTHING, db_column="branch_id")
    period = models.DateField()
    plan_value = models.DecimalField(max_digits=18, decimal_places=2, null=True)
    fact_value = models.DecimalField(max_digits=18, decimal_places=2)

    class Meta:
        managed = False
        db_table = "kpi_value"


# ------------------------------------------------------------------ таблица Django (схема public)

class TrainingRun(models.Model):
    """Журнал обучения моделей оттока. Таблица создаётся миграцией Django в схеме public."""
    created_at = models.DateTimeField(auto_now_add=True)
    user = models.CharField("Кто запустил", max_length=150)
    train_date = models.DateField("Дата признаков для обучения")
    predict_date = models.DateField("Дата признаков для прогноза")
    rows = models.IntegerField("Строк в выборке")
    churn_share = models.FloatField("Доля ушедших")
    best_algorithm = models.CharField("Лучший алгоритм", max_length=60)
    metrics = models.JSONField("Метрики всех алгоритмов")
    feature_importance = models.JSONField("Важность признаков")
    churn_model_id = models.IntegerField("ID записи в mart.churn_model", null=True)
    model_file = models.CharField("Файл модели", max_length=255)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "обучение модели"
        verbose_name_plural = "журнал обучения моделей"
