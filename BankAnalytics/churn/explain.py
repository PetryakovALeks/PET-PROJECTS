"""
Объяснение прогноза оттока по конкретному клиенту: почему модель дала такую вероятность.

Метод (замена признака на типичное значение). Для каждого признака считаем, какой была бы
вероятность ухода, если бы этот признак у клиента был таким же, как у типичного клиента банка
(медиана по обучающей выборке), а остальные остались прежними:

    вклад признака = p(клиент) − p(клиент, у которого признак заменён на типичный)

Положительный вклад - признак повышает риск ухода, отрицательный - удерживает клиента.
Метод не зависит от алгоритма (работает и с логистической регрессией, и с деревьями),
а результат легко объяснить менеджеру: «из-за 63 дней без операций риск выше на 25 п.п.».
"""
import pandas as pd

from bank.templatetags.bankfmt import money

from . import ml

_reference_cache = {}

# Что предложить клиенту, если признак повышает риск ухода
TIPS = {
    "recency_days": "напомнить о себе: персональное предложение с кешбэком за покупки по карте",
    "frequency_90d": "предложить повышенный кешбэк в любимых категориях, чтобы чаще пользовался картой",
    "monetary_90d": "предложить перевести зарплату или регулярные платежи в банк",
    "avg_balance": "предложить накопительный счёт или вклад с повышенной ставкой",
    "products_cnt": "предложить второй продукт: карту, вклад или накопительный счёт",
    "has_card": "предложить оформить дебетовую карту с бесплатным обслуживанием",
    "is_active": "связаться в ближайшие дни: в последний месяц клиент почти не пользовался счётом",
}


def _num(v):
    return f"{v:.0f}" if abs(v - round(v)) < 1e-9 else f"{v:.1f}".replace(".", ",")


def _plural(n, one, few, many):
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def describe(feature, value, ref):
    """Понятная фраза о значении признака у клиента и у типичного клиента."""
    v, r = float(value), float(ref)
    if feature == "recency_days":
        return f"{_num(v)} {_plural(v, 'день', 'дня', 'дней')} без операций (обычно {_num(r)})"
    if feature == "frequency_90d":
        return f"{_num(v)} {_plural(v, 'операция', 'операции', 'операций')} за 90 дней (обычно {_num(r)})"
    if feature == "monetary_90d":
        return f"оборот {money(v, 0)} ₽ за 90 дней (обычно {money(r, 0)} ₽)"
    if feature == "avg_balance":
        return f"средний остаток {money(v, 0)} ₽ (обычно {money(r, 0)} ₽)"
    if feature == "products_cnt":
        return f"{_num(v)} {_plural(v, 'продукт', 'продукта', 'продуктов')} в банке (обычно {_num(r)})"
    if feature == "has_card":
        return "есть карта банка" if v else "нет карты банка"
    if feature == "is_active":
        return "активно пользовался счётом в последний месяц" if v else "почти не пользовался счётом в последний месяц"
    if feature == "tenure_months":
        return f"клиент банка {_num(v)} мес. (обычно {_num(r)})"
    if feature == "age":
        return f"возраст {_num(v)} {_plural(v, 'год', 'года', 'лет')} (обычно {_num(r)})"
    if feature == "is_male":
        return "мужчина" if v else "женщина"
    return f"{ml.FEATURE_NAMES.get(feature, feature)}: {_num(v)}"


def _reference(bundle, run):
    """Типичный клиент: медианы признаков обучающей выборки (сохраняются вместе с моделью;
    для моделей, обученных раньше, считаются по признакам на дату обучения)."""
    if "reference" in bundle:
        return bundle["reference"]
    if run.model_file not in _reference_cache:
        df, _ = ml.load_features(run.train_date)
        _reference_cache[run.model_file] = df[bundle["features"]].astype(float).median().to_dict()
    return _reference_cache[run.model_file]


def feature_vector(row):
    """Признаки модели из строки клиента (витрина признаков + анкетные данные).
    Возвращает None, если признаки на дату расчёта у клиента не рассчитаны."""
    if row.get("recency_days") is None:
        return None
    is_male = row["is_male"] if "is_male" in row else int(row.get("gender") == "M")
    return {"recency_days": row["recency_days"], "frequency_90d": row["frequency_90d"],
            "monetary_90d": row["monetary_90d"], "avg_balance": row["avg_balance"],
            "products_cnt": row["products_cnt"], "has_card": int(bool(row["has_card"])),
            "is_active": int(bool(row["is_active"])), "tenure_months": row["tenure_months"],
            "age": row["age"], "is_male": int(is_male)}


def explain_many(vectors, min_effect=0.005):
    """Вклады признаков для списка клиентов одним расчётом.
    vectors - список словарей признаков (None пропускается). Возвращает список того же размера:
    для каждого клиента {"prob": ..., "factors": [...]} или None."""
    bundle, run = ml.load_latest_model()
    if not bundle:
        return [None] * len(vectors)
    feats = bundle["features"]
    ref = _reference(bundle, run)
    idx = [i for i, v in enumerate(vectors) if v]
    if not idx:
        return [None] * len(vectors)
    base_rows, alt_rows = [], []
    for i in idx:
        x = [float(vectors[i][f]) for f in feats]
        base_rows.append(x)
        for j, f in enumerate(feats):
            alt = list(x)
            alt[j] = float(ref[f])
            alt_rows.append(alt)
    model = bundle["model"]
    base = model.predict_proba(pd.DataFrame(base_rows, columns=feats))[:, 1]
    alt = model.predict_proba(pd.DataFrame(alt_rows, columns=feats))[:, 1].reshape(len(idx), len(feats))
    out = [None] * len(vectors)
    for n, i in enumerate(idx):
        factors = []
        for j, f in enumerate(feats):
            eff = float(base[n] - alt[n, j])
            if abs(eff) < min_effect:
                continue
            factors.append({"feature": f, "name": ml.FEATURE_NAMES[f], "effect": eff, "profile": f in PROFILE,
                            "text": describe(f, vectors[i][f], ref[f]),
                            "short": describe(f, vectors[i][f], ref[f]).split(" (обычно")[0],
                            "tip": TIPS.get(f) if eff > 0 else None})
        factors.sort(key=lambda x: -abs(x["effect"]))
        out[i] = {"prob": float(base[n]), "factors": factors,
                  "up": [x for x in factors if x["effect"] > 0], "down": [x for x in factors if x["effect"] < 0]}
    return out


def explain(vector):
    return explain_many([vector])[0]


# Анкетные признаки: влияют на прогноз, но повлиять на них нельзя, поэтому в кратком списке
# причин (риск-лист) они не показываются, а в карточке клиента выводятся отдельно.
PROFILE = {"age", "is_male", "tenure_months"}


def tips(expl, k=3):
    """Рекомендации менеджеру по главным причинам риска (без повторов)."""
    out = []
    for f in expl["up"] if expl else []:
        if f["tip"] and f["tip"] not in out:
            out.append(f["tip"])
    return out[:k]


def top_reasons(rows, k=2):
    """Для списка клиентов (строки clientfilter) добавляет поле reasons - k главных
    поведенческих причин риска."""
    res = explain_many([feature_vector(r) for r in rows])
    for r, e in zip(rows, res):
        r["reasons"] = [f for f in e["up"] if f["feature"] not in PROFILE][:k] if e else []
    return rows
