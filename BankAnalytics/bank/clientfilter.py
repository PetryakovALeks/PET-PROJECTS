"""Расширенный фильтр, сортировка и группировка списка клиентов.

Используется на страницах «Клиентская база» и «Клиенты в зоне риска», а также при выгрузке
риск-листа в Excel. Все условия собираются из заранее описанного набора полей (белый список),
значения передаются в SQL только параметрами.
"""
from datetime import date

from bank.db import fetch_all, last_features_date
from bank.models import Branch, Segment

RISK_NAMES = {"HIGH": "Высокий", "MEDIUM": "Средний", "LOW": "Низкий"}
YES_NO = [("1", "да"), ("0", "нет")]

# Общая выборка: клиент + признаки на последнюю дату + последний прогноз активной модели + контакты.
BASE_SQL = """
WITH lp AS (
    SELECT DISTINCT ON (p.client_id) p.client_id, p.calc_date, p.churn_prob, p.risk_level
    FROM mart.churn_prediction p JOIN mart.churn_model m ON m.model_id = p.model_id AND m.is_active
    ORDER BY p.client_id, p.calc_date DESC
), lc AS (
    SELECT client_id, max(contact_date) AS last_contact, count(*) AS contacts
    FROM mart.retention_contact GROUP BY client_id
)
SELECT * FROM (
    SELECT c.client_id,
           c.last_name || ' ' || c.first_name || coalesce(' ' || c.middle_name, '') AS name,
           c.phone, c.gender, c.city, c.branch_id, br.name AS branch, c.client_since,
           date_part('year', age(%(fdate)s::date, c.birth_date))::int AS age,
           f.segment_id, sg.name AS segment, f.recency_days, f.frequency_90d, f.monetary_90d,
           f.avg_balance, f.products_cnt, f.has_card, f.is_active, f.tenure_months,
           lp.churn_prob, lp.risk_level, lc.last_contact, coalesce(lc.contacts, 0) AS contacts
    FROM core.client c
    JOIN ref.branch br ON br.branch_id = c.branch_id
    LEFT JOIN mart.client_features f ON f.client_id = c.client_id AND f.calc_date = %(fdate)s
    LEFT JOIN ref.segment sg ON sg.segment_id = f.segment_id
    LEFT JOIN lp ON lp.client_id = c.client_id
    LEFT JOIN lc ON lc.client_id = c.client_id
) x
WHERE {where}
ORDER BY {order}
"""

# Поля-диапазоны: имя параметра -> (подпись, колонка SQL, тип поля ввода, множитель значения)
RANGES = [
    ("age", "Возраст, лет", "age", "number", 1),
    ("since", "Клиент банка с", "client_since", "date", None),
    ("tenure", "Стаж, мес.", "tenure_months", "number", 1),
    ("products", "Продуктов", "products_cnt", "number", 1),
    ("balance", "Средний остаток, ₽", "avg_balance", "number", 1),
    ("monetary", "Оборот за 90 дней, ₽", "monetary_90d", "number", 1),
    ("recency", "Дней без операций", "recency_days", "number", 1),
    ("frequency", "Операций за 90 дней", "frequency_90d", "number", 1),
    ("prob", "Вероятность оттока, %", "churn_prob", "number", 0.01),
]

def _band(value, bounds, labels):
    if value is None:
        return "нет данных"
    for b, lab in zip(bounds, labels):
        if value < b:
            return lab
    return labels[-1]


# Группировки: ключ -> (подпись, функция строка -> название группы, порядок групп или None)
GROUPS = {
    "activity": ("Активность клиента", lambda r: "нет данных" if r["is_active"] is None else
                 ("Активные" if r["is_active"] else "Неактивные (отток)"), ["Активные", "Неактивные (отток)"]),
    "risk": ("Уровень риска оттока", lambda r: RISK_NAMES.get(r["risk_level"], "нет прогноза"),
             ["Высокий", "Средний", "Низкий"]),
    "segment": ("Сегмент", lambda r: r["segment"] or "нет данных", None),
    "branch": ("Филиал", lambda r: r["branch"], None),
    "city": ("Город", lambda r: r["city"], None),
    "gender": ("Пол", lambda r: "Мужчины" if r["gender"] == "M" else "Женщины", None),
    "age": ("Возраст", lambda r: _band(r["age"], [25, 35, 45, 55], ["до 25", "25-34", "35-44", "45-54", "55 и старше"]),
            ["до 25", "25-34", "35-44", "45-54", "55 и старше"]),
    "tenure": ("Стаж в банке", lambda r: _band(r["tenure_months"], [12, 36, 60, 120],
                                               ["до 1 года", "1-3 года", "3-5 лет", "5-10 лет", "больше 10 лет"]),
               ["до 1 года", "1-3 года", "3-5 лет", "5-10 лет", "больше 10 лет"]),
    "products": ("Число продуктов", lambda r: "нет данных" if r["products_cnt"] is None else str(r["products_cnt"]),
                 None),
    "balance": ("Средний остаток", lambda r: _band(r["avg_balance"], [10_000, 50_000, 100_000, 300_000],
                                                   ["до 10 тыс.", "10-50 тыс.", "50-100 тыс.", "100-300 тыс.",
                                                    "300 тыс. и больше"]),
                ["до 10 тыс.", "10-50 тыс.", "50-100 тыс.", "100-300 тыс.", "300 тыс. и больше"]),
    "recency": ("Дней без операций", lambda r: _band(r["recency_days"], [8, 31, 61],
                                                     ["до недели", "8-30 дней", "31-60 дней", "больше 60 дней"]),
                ["до недели", "8-30 дней", "31-60 дней", "больше 60 дней"]),
    "card": ("Есть карта", lambda r: "нет данных" if r["has_card"] is None else ("с картой" if r["has_card"] else
                                                                                   "без карты"), None),
    "contacted": ("Контакт по удержанию", lambda r: "был контакт" if r["contacts"] else "контакта не было", None),
}

# Колонки, по которым можно сортировать (параметр sort, «-» в начале - по убыванию)
SORTS = {"name": "name", "branch": "branch", "since": "client_since", "segment": "segment", "age": "age",
         "products": "products_cnt", "balance": "avg_balance", "recency": "recency_days",
         "frequency": "frequency_90d", "prob": "churn_prob", "contact": "last_contact", "city": "city"}


def _num(v):
    try:
        return float(str(v).replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return None


def _date(v):
    try:
        return date.fromisoformat(v)
    except (TypeError, ValueError):
        return None


def parse(get, default_risk="", default_sort="name"):
    """Разбирает GET-параметры в словарь значений фильтра (для формы и для запроса)."""
    v = {k: (get.get(k) or "").strip() for k in
         ("q", "branch", "segment", "gender", "city", "activity", "card", "contacted", "group", "sort")}
    v["risk"] = get.get("risk", default_risk)
    if v["group"] not in GROUPS:
        v["group"] = ""
    if v["sort"].lstrip("-") not in SORTS:
        v["sort"] = default_sort
    for key, *_ in RANGES:
        v[f"{key}_min"] = (get.get(f"{key}_min") or "").strip()
        v[f"{key}_max"] = (get.get(f"{key}_max") or "").strip()
    return v


def advanced_count(v):
    """Сколько условий задано в блоке «Расширенный фильтр» (чтобы открыть его и показать число)."""
    keys = ["gender", "city", "activity", "card", "contacted"]
    keys += [f"{k}_{s}" for k, *_ in RANGES for s in ("min", "max")]
    return sum(1 for k in keys if v.get(k))


def query(v, only_with_prediction=False):
    """Строит и выполняет запрос по значениям фильтра. Возвращает список строк-словарей."""
    fdate = last_features_date()
    where, params = ["true"], {"fdate": fdate}
    if only_with_prediction:
        where.append("churn_prob IS NOT NULL")
    if v["q"]:
        params["q"] = f"%{v['q']}%"
        where.append("(name ILIKE %(q)s OR phone ILIKE %(q)s OR client_id IN "
                     "(SELECT client_id FROM core.account WHERE account_no LIKE %(q)s))")
    if v["branch"].isdigit():
        params["branch"] = int(v["branch"])
        where.append("branch_id = %(branch)s")
    if v["segment"].isdigit():
        params["segment"] = int(v["segment"])
        where.append("segment_id = %(segment)s")
    risk = v["risk"]
    if risk == "HIGH_MEDIUM":
        where.append("risk_level IN ('HIGH', 'MEDIUM')")
    elif risk in RISK_NAMES:
        params["risk"] = risk
        where.append("risk_level = %(risk)s")
    if v["gender"] in ("M", "F"):
        params["gender"] = v["gender"]
        where.append("gender = %(gender)s")
    if v["city"]:
        params["city"] = v["city"]
        where.append("city = %(city)s")
    for key, col in (("activity", "is_active"), ("card", "has_card")):
        if v[key] in ("1", "0"):
            where.append(f"{col} IS {'TRUE' if v[key] == '1' else 'FALSE'}")
    if v["contacted"] in ("1", "0"):
        where.append("contacts > 0" if v["contacted"] == "1" else "contacts = 0")
    for key, _label, col, kind, mult in RANGES:
        for side, op in (("min", ">="), ("max", "<=")):
            raw = v[f"{key}_{side}"]
            val = _date(raw) if kind == "date" else _num(raw)
            if val is None:
                continue
            if mult and mult != 1:
                val = val * mult
            params[f"{key}_{side}"] = val
            where.append(f"{col} {op} %({key}_{side})s")
    s = v["sort"]
    col = SORTS[s.lstrip("-")]
    order = f"{col} {'DESC' if s.startswith('-') else 'ASC'} NULLS LAST, name"
    return fetch_all(BASE_SQL.format(where=" AND ".join(where), order=order), params)


def group_rows(rows, key):
    """Разбивает строки на группы и считает по каждой итоги."""
    title, fn, order = GROUPS[key]
    buckets = {}
    for r in rows:
        buckets.setdefault(fn(r), []).append(r)
    names = list(buckets)
    if order:
        names.sort(key=lambda n: order.index(n) if n in order else len(order))
    else:
        names.sort(key=lambda n: (-len(buckets[n]), n))
    total = len(rows) or 1
    groups = []
    for n in names:
        items = buckets[n]
        probs = [float(r["churn_prob"]) for r in items if r["churn_prob"] is not None]
        bal = [float(r["avg_balance"]) for r in items if r["avg_balance"] is not None]
        act = [r for r in items if r["is_active"] is not None]
        groups.append({
            "name": n, "rows": items, "count": len(items), "share": len(items) * 100 / total,
            "avg_prob": sum(probs) / len(probs) if probs else None,
            "high": sum(1 for r in items if r["risk_level"] == "HIGH"),
            "avg_balance": sum(bal) / len(bal) if bal else None,
            "active_share": (sum(1 for r in act if r["is_active"]) * 100 / len(act)) if act else None,
        })
    return title, groups


def form_context(v):
    """Справочники и описание полей для шаблона формы фильтра."""
    cities = sorted({r["city"] for r in fetch_all("SELECT DISTINCT city FROM core.client")})
    return {
        "f": v, "branches": Branch.objects.all(), "segments": Segment.objects.all(), "cities": cities,
        "ranges": [(k, label, kind, v[f"{k}_min"], v[f"{k}_max"]) for k, label, _c, kind, _m in RANGES],
        "group_options": [(k, g[0]) for k, g in GROUPS.items()],
        "adv_count": advanced_count(v),
    }
