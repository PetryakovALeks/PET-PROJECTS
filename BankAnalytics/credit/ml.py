"""
Поведенческая модель кредитного риска (PD).

Задача: по истории обслуживания кредита на начало месяца D оценить вероятность того,
что в ближайшие HORIZON месяцев по договору возникнет просрочка TARGET_DAYS дней и больше.
Договор с просрочкой 90+ дней уже находится в дефолте: PD = 100 %, модель для него не нужна.

Откуда берутся данные. Просрочка на любую прошлую дату восстанавливается из графика
платежей (core.v_loan_schedule) и фактических платежей (core.loan_payment): платежи
гасят график по порядку (FIFO), дни просрочки считаются от самого раннего непогашенного
планового платежа. На 01.11.2026 этот расчёт совпадает с mart.credit_risk.overdue_days.
По каждому договору строится помесячная история («панель»), на ней модель и обучается.

Проверка качества: перекрёстная проверка с разбиением по договорам (GroupKFold).
Наблюдения одного договора за разные месяцы похожи друг на друга, и если бы они попали
одновременно в обучение и в проверку, качество модели оказалось бы завышенным.

Результат: PD, скоринговый балл, класс риска и ожидаемые потери EL = PD × LGD × EAD
по каждому договору текущего портфеля (таблица credit_creditscore).
"""
import math
from datetime import date, datetime

import joblib
import numpy as np
import pandas as pd
from django.conf import settings
from django.db import transaction
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score, roc_curve
from sklearn.model_selection import GroupKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from bank.db import fetch_all, last_risk_date

TARGET_DAYS = 5    # целевое событие: просрочка от 5 дней (технические задержки на 1-4 дня не считаются)
HORIZON = 6        # горизонт прогноза, месяцев
DEFAULT_DAYS = 90  # просрочка 90+ - дефолт

# LGD - доля потерь при дефолте. Принятые допущения: ипотека обеспечена залогом недвижимости,
# автокредит - залогом автомобиля, потребительский кредит без обеспечения.
LGD = {"LOAN_MORT": 0.25, "LOAN_CAR": 0.45}
LGD_DEFAULT = 0.65

FEATURES = ["overdue_days", "missed_payments", "max_overdue_12m", "late_months_12m", "mob", "term_share",
            "rate", "amount_log", "term_months", "is_mortgage", "is_car", "age", "is_male", "tenure_years"]
FEATURE_NAMES = {
    "overdue_days": "Дней просрочки сейчас", "missed_payments": "Пропущено платежей (в аннуитетах)",
    "max_overdue_12m": "Макс. просрочка за 12 мес.", "late_months_12m": "Месяцев с просрочкой за 12 мес.",
    "mob": "Месяцев с выдачи", "term_share": "Доля прошедшего срока", "rate": "Ставка, %",
    "amount_log": "Сумма кредита (логарифм)", "term_months": "Срок, мес.", "is_mortgage": "Ипотека",
    "is_car": "Автокредит", "age": "Возраст заёмщика", "is_male": "Пол (мужской)",
    "tenure_years": "Стаж в банке, лет",
}
# Без балансировки классов: модель должна выдавать вероятность, а не только ранжировать заёмщиков
ALGORITHMS = {
    "Логистическая регрессия": lambda: make_pipeline(StandardScaler(), LogisticRegression(C=0.5, max_iter=2000)),
    "Случайный лес": lambda: RandomForestClassifier(n_estimators=300, max_depth=4, min_samples_leaf=5,
                                                    random_state=42),
    "Градиентный бустинг": lambda: GradientBoostingClassifier(n_estimators=120, max_depth=2, learning_rate=0.05,
                                                              subsample=0.8, random_state=42),
}

# Классы риска по PD (верхняя граница не включается)
GRADES = [("A", 0.02, "минимальный"), ("B", 0.05, "низкий"), ("C", 0.10, "умеренный"),
          ("D", 0.25, "повышенный"), ("E", 1.01, "высокий")]
GRADE_NAMES = {g: n for g, _, n in GRADES} | {"F": "дефолт"}

# Шкала балла: 600 баллов при шансах 50:1 (PD ≈ 2 %), каждые 40 баллов шансы удваиваются (PDO = 40)
BASE_SCORE, BASE_ODDS, PDO = 600, 50, 40


def score_from_pd(pd_):
    p = min(max(pd_, 0.0005), 0.9995)
    s = BASE_SCORE + PDO / math.log(2) * math.log((1 - p) / p / BASE_ODDS)
    return int(round(min(max(s, 300), 850)))


def grade(pd_, overdue_days=0):
    if overdue_days >= DEFAULT_DAYS:
        return "F"
    for g, upper, _ in GRADES:
        if pd_ < upper:
            return g
    return "E"


def month_starts(first, last):
    """Первые числа месяцев от месяца после first до last включительно."""
    y, m = first.year, first.month
    out = []
    while True:
        m += 1
        if m > 12:
            y, m = y + 1, 1
        d = date(y, m, 1)
        if d > last:
            return out
        out.append(d)


# ------------------------------------------------------------------ панель «договор × месяц»

def _load(agreement_id=None):
    where = "WHERE l.agreement_id = %(a)s" if agreement_id else ""
    params = {"a": agreement_id}
    loans = fetch_all(f"""
        SELECT l.agreement_id, l.signed_on, l.closed_on, l.amount::float AS amount, l.rate::float AS rate,
               l.term_months, p.product_code, c.birth_date, c.gender, c.client_since
        FROM core.loan_agreement l JOIN ref.product p USING (product_id) JOIN core.client c USING (client_id)
        {where} ORDER BY l.agreement_id
    """, params)
    sched = fetch_all(f"""
        SELECT s.agreement_id, s.pay_date, s.payment::float AS payment FROM core.v_loan_schedule s
        {where.replace('l.', 's.')} ORDER BY s.agreement_id, s.pay_no
    """, params)
    pays = fetch_all(f"""
        SELECT p.agreement_id, p.pay_date, p.amount::float AS amount FROM core.loan_payment p
        {where.replace('l.', 'p.')} ORDER BY p.agreement_id, p.pay_date
    """, params)
    return loans, sched, pays


def overdue_on(sched_dates, sched_cum, pay_dates, pay_cum, d):
    """Дни просрочки и недоплата на дату d. Платежи гасят график по порядку (FIFO)."""
    k = np.searchsorted(sched_dates, np.datetime64(d), side="left")  # плановые платежи строго до d
    due = sched_cum[k - 1] if k else 0.0
    j = np.searchsorted(pay_dates, np.datetime64(d), side="left")
    paid = pay_cum[j - 1] if j else 0.0
    short = due - paid
    if short <= 1:  # копеечные расхождения от округления не считаем просрочкой
        return 0, 0.0
    i = int(np.argmax(sched_cum[:k] > paid + 1))  # первый не покрытый оплатой плановый платёж
    return int((np.datetime64(d) - sched_dates[i]).astype(int)), float(short)


def build_panel(last=None, agreement_id=None):
    """Помесячная история договоров: признаки на первое число каждого месяца."""
    last = last or last_risk_date()
    loans, sched, pays = _load(agreement_id)
    by_s, by_p = {}, {}
    for r in sched:
        by_s.setdefault(r["agreement_id"], []).append(r)
    for r in pays:
        by_p.setdefault(r["agreement_id"], []).append(r)
    rows = []
    for l in loans:
        aid = l["agreement_id"]
        s = by_s.get(aid, [])
        if not s:
            continue
        sd = np.array([r["pay_date"] for r in s], dtype="datetime64[D]")
        sc = np.cumsum([r["payment"] for r in s])
        p = by_p.get(aid, [])
        pd_ = np.array([r["pay_date"] for r in p], dtype="datetime64[D]")
        pc = np.cumsum([r["amount"] for r in p]) if p else np.array([])
        annuity = s[0]["payment"]
        hist = []  # просрочки по предыдущим месяцам этого договора
        for d in month_starts(l["signed_on"], last):
            if l["closed_on"] and l["closed_on"] < d:
                break
            od, short = overdue_on(sd, sc, pd_, pc, d)
            hist.append(od)
            last12 = hist[-12:]
            mob = (d.year - l["signed_on"].year) * 12 + d.month - l["signed_on"].month
            age = d.year - l["birth_date"].year - ((d.month, d.day) < (l["birth_date"].month, l["birth_date"].day))
            rows.append({
                "agreement_id": aid, "d": d, "overdue_days": od, "missed_payments": round(short / annuity, 3),
                "max_overdue_12m": max(last12), "late_months_12m": sum(1 for x in last12 if x > 0),
                "mob": mob, "term_share": round(mob / l["term_months"], 3), "rate": l["rate"],
                "amount_log": round(math.log(l["amount"]), 4), "term_months": l["term_months"],
                "is_mortgage": int(l["product_code"] == "LOAN_MORT"), "is_car": int(l["product_code"] == "LOAN_CAR"),
                "age": age, "is_male": int(l["gender"] == "M"),
                "tenure_years": round((d - l["client_since"]).days / 365.25, 2),
                "product_code": l["product_code"],
            })
    return pd.DataFrame(rows)


def add_target(panel, last):
    """Целевой признак: была ли просрочка TARGET_DAYS+ в следующие HORIZON месяцев.
    Наблюдения, для которых горизонт ещё не закончился, и договоры в дефолте исключаются."""
    if panel.empty:
        return panel.assign(y=[])
    months = sorted(panel["d"].unique())
    pos = {d: i for i, d in enumerate(months)}
    last_i = pos.get(last, len(months) - 1)
    panel = panel.assign(i=panel["d"].map(pos)).sort_values(["agreement_id", "i"])
    ys = []
    for _aid, g in panel.groupby("agreement_id"):
        od = dict(zip(g["i"], g["overdue_days"]))
        for i in g["i"]:
            if od[i] >= DEFAULT_DAYS or i + HORIZON > last_i:
                ys.append(None)
                continue
            ys.append(int(any(od.get(k, 0) >= TARGET_DAYS for k in range(i + 1, i + HORIZON + 1))))
    panel["y"] = ys
    return panel


# ------------------------------------------------------------------ обучение и прогноз

def _metrics(y, proba):
    fpr, tpr, _ = roc_curve(y, proba)
    auc = roc_auc_score(y, proba)
    return ({"roc_auc": round(float(auc), 3), "gini": round(float(2 * auc - 1), 3),
             "ks": round(float(np.max(tpr - fpr)), 3), "brier": round(float(brier_score_loss(y, proba)), 4)},
            ([float(v) for v in fpr], [float(v) for v in tpr], float(auc)))


def _importance(model):
    est = model[-1] if hasattr(model, "steps") else model
    if hasattr(est, "feature_importances_"):
        imp = est.feature_importances_
    else:
        imp = np.abs(est.coef_[0])
        imp = imp / imp.sum()
    return sorted(({"feature": FEATURE_NAMES[f], "value": round(float(v), 4)} for f, v in zip(FEATURES, imp)),
                  key=lambda r: -r["value"])


def train(user="system"):
    from bank.queries import LOAN_REST_SQL

    from .models import CreditModelRun, CreditScore

    calc_date = last_risk_date()
    if not calc_date:
        raise ValueError("Не найдена дата расчёта кредитного риска (mart.credit_risk пуста)")
    panel = add_target(build_panel(calc_date), calc_date)
    data = panel[panel["y"].notna()]
    y = data["y"].astype(int)
    groups = data["agreement_id"]
    pos_groups = data.loc[y == 1, "agreement_id"].nunique()
    if pos_groups < 2 or y.nunique() < 2:
        raise ValueError("В истории слишком мало случаев просрочки, чтобы обучить модель")
    X = data[FEATURES].astype(float)

    cv = GroupKFold(n_splits=min(5, pos_groups))
    results, curves = {}, {}
    for name, make in ALGORITHMS.items():
        proba = cross_val_predict(make(), X, y, cv=cv, groups=groups, method="predict_proba")[:, 1]
        results[name], curves[name] = _metrics(y, proba)
    best = max(results, key=lambda n: (results[n]["roc_auc"], -results[n]["brier"]))
    model = ALGORITHMS[best]()
    model.fit(X, y)

    settings.ML_MODELS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = settings.ML_MODELS_DIR / f"credit_pd_{stamp}.joblib"
    joblib.dump({"model": model, "features": FEATURES, "algorithm": best, "trained": stamp}, path)

    # прогноз по текущему портфелю на дату расчёта
    now = panel[panel["d"] == calc_date].set_index("agreement_id")
    rest = {r["agreement_id"]: float(r["rest"]) for r in fetch_all(LOAN_REST_SQL, {"d": calc_date})}
    ids = [a for a in rest if a in now.index]
    proba = model.predict_proba(now.loc[ids, FEATURES].astype(float))[:, 1] if ids else []

    with transaction.atomic():
        run = CreditModelRun.objects.create(
            user=user, calc_date=calc_date, train_from=data["d"].min(), train_to=data["d"].max(),
            rows=len(data), loans=int(groups.nunique()), positives=int(y.sum()), positive_loans=int(pos_groups),
            target_days=TARGET_DAYS, horizon=HORIZON, best_algorithm=best,
            metrics={"results": results, "curves": curves}, feature_importance=_importance(model),
            model_file=path.name,
        )
        scores = []
        for aid, p in zip(ids, proba):
            od = int(now.at[aid, "overdue_days"])
            p = 1.0 if od >= DEFAULT_DAYS else float(p)
            lgd = LGD.get(now.at[aid, "product_code"], LGD_DEFAULT)
            scores.append(CreditScore(run=run, agreement_id=aid, calc_date=calc_date, overdue_days=od,
                                      pd=round(p, 4), score=score_from_pd(p), grade=grade(p, od),
                                      ead=round(rest[aid], 2), lgd=lgd, el=round(p * lgd * rest[aid], 2)))
        CreditScore.objects.bulk_create(scores)
    return run


def load_model():
    from .models import CreditModelRun
    run = CreditModelRun.objects.first()
    if not run:
        return None, None
    path = settings.ML_MODELS_DIR / run.model_file
    return (joblib.load(path) if path.exists() else None), run


def loan_history(agreement_id):
    """PD договора по месяцам за всю историю - как модель оценила бы его на каждую дату."""
    bundle, run = load_model()
    if not bundle:
        return []
    panel = build_panel(run.calc_date, agreement_id=agreement_id)
    if panel.empty:
        return []
    proba = bundle["model"].predict_proba(panel[bundle["features"]].astype(float))[:, 1]
    return [{"d": d, "pd": 1.0 if od >= DEFAULT_DAYS else float(p), "overdue_days": int(od)}
            for d, p, od in zip(panel["d"], proba, panel["overdue_days"])]
