"""
Модуль машинного обучения: прогноз вероятности оттока клиента.

Идея та же, что в дипломной работе: по признакам клиента на дату D (витрина
mart.client_features) предсказать, уйдёт ли он в следующие 30 дней.
Клиент считается ушедшим, если после даты D за 30 дней он не сделал ни одной
операции по своей инициативе (комиссии и проценты банка не считаются).

Обучение: признаки на предпоследнюю дату расчёта + фактический результат за 30 дней.
Прогноз: признаки на последнюю дату расчёта -> записываются в mart.churn_prediction.
"""
from datetime import datetime, timedelta

import joblib
import numpy as np
import pandas as pd
from django.conf import settings
from django.db import connection, transaction
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score, roc_curve
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from bank.db import fetch_all

FEATURES = ["recency_days", "frequency_90d", "monetary_90d", "avg_balance", "products_cnt", "has_card",
            "is_active", "tenure_months", "age", "is_male"]
FEATURE_NAMES = {
    "recency_days": "Дней с последней операции (R)", "frequency_90d": "Операций за 90 дней (F)",
    "monetary_90d": "Оборот за 90 дней (M)", "avg_balance": "Средний остаток", "products_cnt": "Число продуктов",
    "has_card": "Есть карта", "is_active": "Активен в последний месяц", "tenure_months": "Стаж в банке, мес.",
    "age": "Возраст", "is_male": "Пол (мужской)",
}
ALGORITHMS = {
    "Логистическая регрессия": lambda: make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000,
                                                                                          class_weight="balanced")),
    "Случайный лес": lambda: RandomForestClassifier(n_estimators=300, max_depth=5, min_samples_leaf=3,
                                                    class_weight="balanced", random_state=42),
    "Градиентный бустинг": lambda: GradientBoostingClassifier(n_estimators=150, max_depth=2, learning_rate=0.05,
                                                              random_state=42),
}
HIGH, MEDIUM = 0.6, 0.3


def risk_level(p):
    return "HIGH" if p >= HIGH else "MEDIUM" if p >= MEDIUM else "LOW"


def calc_dates():
    return [r["calc_date"] for r in fetch_all("SELECT DISTINCT calc_date FROM mart.client_features ORDER BY 1")]


def load_features(calc_date, with_target=False, horizon_days=30):
    rows = fetch_all("""
        SELECT f.client_id, f.recency_days, f.frequency_90d, f.monetary_90d::float AS monetary_90d,
               f.avg_balance::float AS avg_balance, f.products_cnt, f.has_card::int AS has_card,
               f.is_active::int AS is_active, f.tenure_months,
               date_part('year', age(f.calc_date, c.birth_date))::int AS age,
               (c.gender = 'M')::int AS is_male,
               NOT EXISTS (
                   SELECT 1 FROM core.operation o
                   JOIN core.account a ON a.account_id = o.account_id
                   JOIN ref.operation_type t ON t.op_type_id = o.op_type_id
                   WHERE a.client_id = f.client_id AND t.code NOT IN ('FEE', 'INTEREST')
                     AND o.op_date >= f.calc_date AND o.op_date < f.calc_date + %s
               ) AS churned
        FROM mart.client_features f JOIN core.client c ON c.client_id = f.client_id
        WHERE f.calc_date = %s
    """, [horizon_days, calc_date])
    df = pd.DataFrame(rows)
    if df.empty:
        return df, None
    y = df.pop("churned").astype(int) if with_target else None
    return df, y


def train(user="system"):
    """Обучает три алгоритма, выбирает лучший по ROC-AUC и строит прогноз."""
    from bank.models import TrainingRun

    dates = calc_dates()
    if len(dates) < 2:
        raise ValueError("Нужны признаки минимум на две даты: одна для обучения, другая для прогноза")
    train_date, predict_date = dates[-2], dates[-1]
    if predict_date - train_date < timedelta(days=30):
        raise ValueError("Между датами расчёта признаков должно быть не меньше 30 дней")

    df, y = load_features(train_date, with_target=True)
    X = df[FEATURES].astype(float)
    if y.nunique() < 2:
        raise ValueError("В обучающей выборке только один класс, обучение невозможно")

    folds = min(5, int(y.value_counts().min()))
    cv = StratifiedKFold(n_splits=max(folds, 2), shuffle=True, random_state=42)
    results, curves = {}, {}
    for name, make in ALGORITHMS.items():
        proba = cross_val_predict(make(), X, y, cv=cv, method="predict_proba")[:, 1]
        pred = (proba >= 0.5).astype(int)
        fpr, tpr, _ = roc_curve(y, proba)
        auc = roc_auc_score(y, proba)
        results[name] = {"roc_auc": round(float(auc), 3),
                         "precision": round(float(precision_score(y, pred, zero_division=0)), 3),
                         "recall": round(float(recall_score(y, pred, zero_division=0)), 3),
                         "f1": round(float(f1_score(y, pred, zero_division=0)), 3)}
        curves[name] = ([float(v) for v in fpr], [float(v) for v in tpr], float(auc))

    best = max(results, key=lambda n: results[n]["roc_auc"])
    model = ALGORITHMS[best]()
    model.fit(X, y)

    est = model[-1] if hasattr(model, "steps") else model
    if hasattr(est, "feature_importances_"):
        imp = est.feature_importances_
    else:
        imp = np.abs(est.coef_[0])
        imp = imp / imp.sum()
    importance = sorted(({"feature": FEATURE_NAMES[f], "value": round(float(v), 4)}
                         for f, v in zip(FEATURES, imp)), key=lambda r: -r["value"])

    # сохраняем модель в файл
    settings.ML_MODELS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = settings.ML_MODELS_DIR / f"churn_{stamp}.joblib"
    # медианы признаков - «типичный клиент», с которым сравнивается клиент при объяснении прогноза
    reference = {f: float(v) for f, v in X.median().items()}
    joblib.dump({"model": model, "features": FEATURES, "algorithm": best, "trained": stamp,
                 "reference": reference}, path)

    # прогноз на последнюю дату и запись результатов в mart
    df_new, _ = load_features(predict_date)
    proba_new = model.predict_proba(df_new[FEATURES].astype(float))[:, 1]
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute("UPDATE mart.churn_model SET is_active = false WHERE is_active")
        cur.execute("""
            INSERT INTO mart.churn_model (name, version, algorithm, trained_on, roc_auc, is_active)
            VALUES (%s, %s, %s, %s, %s, true) RETURNING model_id
        """, ["churn_" + {"Логистическая регрессия": "logreg", "Случайный лес": "rf",
                          "Градиентный бустинг": "gb"}[best],
              datetime.now().strftime("%Y.%m.%d-%H%M"), best, datetime.now().date(), results[best]["roc_auc"]])
        model_id = cur.fetchone()[0]
        cur.executemany("""
            INSERT INTO mart.churn_prediction (client_id, model_id, calc_date, churn_prob, risk_level)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (client_id, model_id, calc_date) DO UPDATE
               SET churn_prob = EXCLUDED.churn_prob, risk_level = EXCLUDED.risk_level
        """, [(int(cid), model_id, predict_date, round(float(p), 3), risk_level(p))
              for cid, p in zip(df_new["client_id"], proba_new)])

    run = TrainingRun.objects.create(
        user=user, train_date=train_date, predict_date=predict_date, rows=len(df),
        churn_share=round(float(y.mean()), 3), best_algorithm=best,
        metrics={"results": results, "curves": curves}, feature_importance=importance,
        churn_model_id=model_id, model_file=path.name,
    )
    return run


def load_latest_model():
    from bank.models import TrainingRun
    run = TrainingRun.objects.first()
    if not run:
        return None, None
    path = settings.ML_MODELS_DIR / run.model_file
    if not path.exists():
        return None, run
    return joblib.load(path), run


def predict_one(values):
    """Вероятность оттока для одного набора признаков (сценарий «что если»)."""
    bundle, run = load_latest_model()
    if not bundle:
        return None
    X = pd.DataFrame([[float(values[f]) for f in bundle["features"]]], columns=bundle["features"])
    return float(bundle["model"].predict_proba(X)[0, 1])
