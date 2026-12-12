"""
Загрузка истории и обучение моделей прогноза финансовых показателей из командной строки.

    python fin_forecast.py load    - сформировать и загрузить историю показателей
    python fin_forecast.py train   - ретро-проверка и обучение моделей по всем показателям
    python fin_forecast.py all     - то и другое

То же самое аналитик может сделать в веб-интерфейсе: «Финансы» → «Модели прогноза».
"""
import os
import sys
import warnings

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()
warnings.filterwarnings("ignore", category=UserWarning)

from finforecast import datagen, ml  # noqa: E402


def main(action):
    if action in ("load", "all"):
        months, rows = datagen.load_history()
        print(f"Загружено: {months} мес., {rows} значений показателей")
    if action in ("train", "all"):
        print("Ретро-проверка и обучение моделей (около минуты)...")
        for run in ml.train_all("fin_forecast.py"):
            best = run.metrics[run.best_model]
            print(f"  {run.indicator.name:<42} {run.best_model:<30} MAPE {best['mape']:6.2f} %")
        print("Готово, прогнозы сохранены.")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("load", "train", "all"):
        print(__doc__)
        sys.exit(1)
    main(sys.argv[1])
