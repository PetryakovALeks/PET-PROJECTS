"""
Таблицы модуля прогнозирования финансовых показателей банка.

Создаются миграцией Django в схеме public, как и таблицы модели кредитного риска.
Структуру базы bank_ais из ЛР5 (схемы ref, core, mart) модуль не меняет, только читает.
"""
from django.db import models


class FinIndicator(models.Model):
    """Справочник финансовых показателей (строки управленческой отчётности)."""
    KIND_FLOW = "flow"     # поток за месяц: доходы, расходы, прибыль
    KIND_STOCK = "stock"   # остаток на конец месяца: портфель, средства клиентов
    KIND_RATE = "rate"     # процентная ставка
    KIND_CHOICES = [(KIND_FLOW, "Поток за месяц"), (KIND_STOCK, "Остаток на конец месяца"), (KIND_RATE, "Ставка")]

    code = models.CharField("Код", max_length=20, primary_key=True)
    name = models.CharField("Наименование", max_length=120)
    unit = models.CharField("Единица", max_length=20, default="тыс. руб.")
    kind = models.CharField("Тип", max_length=5, choices=KIND_CHOICES)
    group = models.CharField("Группа", max_length=40)
    # прогнозируемые моделями показатели; производные (ЧПД, прибыль) считаются из прогнозов слагаемых
    is_target = models.BooleanField("Прогнозируется моделью", default=True)
    formula = models.CharField("Формула расчёта", max_length=120, blank=True)
    higher_is_better = models.BooleanField("Рост - хорошо", default=True)
    order = models.PositiveSmallIntegerField("Порядок", default=0)

    class Meta:
        ordering = ["order"]
        verbose_name = "финансовый показатель"
        verbose_name_plural = "финансовые показатели"

    def __str__(self):
        return self.name


class FinValue(models.Model):
    """Значение показателя за месяц (первое число месяца - отчётный период)."""
    indicator = models.ForeignKey(FinIndicator, models.CASCADE, related_name="values")
    period = models.DateField("Период")
    value = models.DecimalField("Значение", max_digits=16, decimal_places=2)
    source = models.CharField("Источник", max_length=40, default="отчётность")

    class Meta:
        unique_together = [("indicator", "period")]
        ordering = ["indicator", "period"]
        verbose_name = "значение показателя"
        verbose_name_plural = "значения показателей"


class ForecastRun(models.Model):
    """Журнал обучения моделей прогноза: одна запись на показатель и запуск обучения."""
    created_at = models.DateTimeField(auto_now_add=True)
    user = models.CharField("Кто запустил", max_length=150)
    indicator = models.ForeignKey(FinIndicator, models.CASCADE, related_name="runs")
    train_from = models.DateField("История с")
    train_to = models.DateField("История по")
    observations = models.IntegerField("Обучающих примеров")
    horizon = models.IntegerField("Горизонт проверки, мес.")
    best_model = models.CharField("Лучшая модель", max_length=60)
    metrics = models.JSONField("Метрики всех моделей на ретро-проверке")
    importance = models.JSONField("Важность признаков", default=dict)
    loss_curve = models.JSONField("Кривая обучения нейросети", default=list)
    backtest = models.JSONField("Прогнозы ретро-проверки", default=dict)
    model_file = models.CharField("Файл моделей", max_length=255)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "обучение модели прогноза"
        verbose_name_plural = "журнал обучения моделей прогноза"


class ForecastPoint(models.Model):
    """Прогноз показателя на месяц базового сценария, сохранённый при обучении."""
    run = models.ForeignKey(ForecastRun, models.CASCADE, related_name="points")
    period = models.DateField("Период")
    model = models.CharField("Модель", max_length=60)
    value = models.FloatField("Прогноз")
    lo = models.FloatField("Нижняя граница 95 %")
    hi = models.FloatField("Верхняя граница 95 %")

    class Meta:
        ordering = ["run", "model", "period"]
        verbose_name = "точка прогноза"
        verbose_name_plural = "точки прогноза"
