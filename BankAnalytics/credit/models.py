"""Таблицы внутренней модели кредитного риска. Создаются миграцией Django в схеме public,
структуру базы bank_ais из ЛР5 (схемы ref, core, mart) модель не меняет."""
from django.db import models


class CreditModelRun(models.Model):
    """Журнал обучения модели PD."""
    created_at = models.DateTimeField(auto_now_add=True)
    user = models.CharField("Кто запустил", max_length=150)
    calc_date = models.DateField("Дата прогноза")
    train_from = models.DateField("Обучающая выборка с")
    train_to = models.DateField("Обучающая выборка по")
    rows = models.IntegerField("Наблюдений (договор × месяц)")
    loans = models.IntegerField("Договоров в выборке")
    positives = models.IntegerField("Наблюдений с последующей просрочкой")
    positive_loans = models.IntegerField("Договоров с просрочкой")
    target_days = models.IntegerField("Порог просрочки, дней")
    horizon = models.IntegerField("Горизонт прогноза, мес.")
    best_algorithm = models.CharField("Лучший алгоритм", max_length=60)
    metrics = models.JSONField("Метрики всех алгоритмов")
    feature_importance = models.JSONField("Важность признаков")
    model_file = models.CharField("Файл модели", max_length=255)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "обучение модели PD"
        verbose_name_plural = "журнал обучения модели PD"


class CreditScore(models.Model):
    """Оценка договора моделью: PD, балл, класс риска и ожидаемые потери."""
    run = models.ForeignKey(CreditModelRun, models.CASCADE, related_name="scores")
    agreement_id = models.IntegerField("Договор")
    calc_date = models.DateField("Дата оценки")
    overdue_days = models.IntegerField("Дней просрочки")
    pd = models.FloatField("PD")
    score = models.IntegerField("Балл")
    grade = models.CharField("Класс риска", max_length=1)
    ead = models.DecimalField("EAD, остаток долга", max_digits=15, decimal_places=2)
    lgd = models.FloatField("LGD")
    el = models.DecimalField("Ожидаемые потери EL", max_digits=15, decimal_places=2)

    class Meta:
        unique_together = [("run", "agreement_id")]
        verbose_name = "оценка договора моделью PD"
