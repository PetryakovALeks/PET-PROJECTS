"""
Обучение поведенческой модели кредитного риска (PD) и оценка текущего портфеля.
Запуск: python manage.py train_credit_model
"""
from django.core.management.base import BaseCommand

from credit import ml


class Command(BaseCommand):
    help = "Обучить модель PD и оценить кредитный портфель"

    def handle(self, *args, **opts):
        run = ml.train(user="manage.py")
        for name, m in run.metrics["results"].items():
            mark = " <- лучший" if name == run.best_algorithm else ""
            self.stdout.write(f"{name}: ROC-AUC={m['roc_auc']} Gini={m['gini']} KS={m['ks']} Brier={m['brier']}{mark}")
        self.stdout.write(f"Наблюдений: {run.rows}, случаев просрочки: {run.positives} ({run.positive_loans} договоров)")
        self.stdout.write(self.style.SUCCESS(f"Оценено договоров: {run.scores.count()} на {run.calc_date:%d.%m.%Y}"))
