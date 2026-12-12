"""Обучение модели оттока из командной строки: python manage.py train_churn_model"""
from django.core.management.base import BaseCommand

from churn import ml


class Command(BaseCommand):
    help = "Обучить модель прогнозирования оттока и записать прогнозы в mart.churn_prediction"

    def handle(self, *args, **opts):
        run = ml.train(user="manage.py")
        for name, m in run.metrics["results"].items():
            self.stdout.write(f"{name:28s} ROC-AUC={m['roc_auc']:.3f}  F1={m['f1']:.3f}")
        self.stdout.write(self.style.SUCCESS(f"Лучший алгоритм: {run.best_algorithm}, модель {run.model_file}"))
