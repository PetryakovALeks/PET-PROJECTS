"""
База продукционных правил: интерпретация прогноза и рекомендации руководству.

Нейросеть и ансамбли деревьев дают числа, но не объясняют, что с ними делать. Этот модуль -
вторая, «экспертная» часть гибридной системы. Из прогнозов вычисляются факты (относительные
показатели: процентная маржа, доля расходов, стоимость риска и т.д.), затем машина вывода
прямой цепочкой применяет правила вида ЕСЛИ <условия> ТО <заключение>, пока появляются новые
заключения. Часть заключений промежуточная («сжатие маржи»), они служат условиями других
правил, остальные - рекомендации с уровнем важности. Ход вывода сохраняется для объяснения.
"""
import operator

import numpy as np

from bank.db import fetch_value

OP_TEXT = {">": ">", "<": "<", ">=": "≥", "<=": "≤"}
OPS = {">": operator.gt, "<": operator.lt, ">=": operator.ge, "<=": operator.le}


class Rule:
    def __init__(self, code, conditions, conclusion, text="", level=None):
        self.code = code
        self.conditions = conditions    # список: ("факт", "оператор", порог) или имя логического факта
        self.conclusion = conclusion    # имя нового логического факта
        self.text = text                # формулировка рекомендации (пусто - промежуточный вывод)
        self.level = level              # high / medium / info для рекомендаций

    def condition_text(self):
        parts = []
        for c in self.conditions:
            if isinstance(c, tuple):
                fact, op, value = c
                shown = f"{value:g}".replace(".", ",").replace("-", "−")
                parts.append(f"{FACT_NAMES.get(fact, fact)} {OP_TEXT[op]} {shown}")
            else:
                parts.append(f"«{CONCLUSION_NAMES.get(c, c)}»")
        return " И ".join(parts)


FACT_NAMES = {
    "profit_yoy": "Изменение прибыли к прошлому году, %", "nim_delta": "Изменение процентной маржи, п.п.",
    "cir": "Доля операционных расходов в доходах (CIR), %", "cor": "Стоимость риска, % годовых",
    "ltd": "Кредиты / средства клиентов (LTD), %", "fee_yoy": "Рост комиссионного дохода к прошлому году, %",
    "funds_growth": "Изменение средств клиентов за горизонт, %", "key_delta": "Изменение ключевой ставки, п.п.",
    "churn_high": "Доля клиентов с высоким риском ухода, %", "max_mape": "Ошибка прогноза прибыли (MAPE), %",
}
CONCLUSION_NAMES = {
    "margin_squeeze": "сжатие процентной маржи", "cost_pressure": "высокая доля операционных расходов",
    "credit_risk_up": "рост кредитного риска", "liquidity_risk": "напряжённость с ликвидностью",
    "profit_down": "риск снижения прибыли", "funds_outflow": "отток средств клиентов",
}

RULES = [
    Rule("П1", [("nim_delta", "<", -0.3)], "margin_squeeze"),
    Rule("П2", ["margin_squeeze", ("key_delta", "<", 0)], "rec_reprice_deposits",
         "Ставка снижается, а маржа сжимается: заранее снижайте ставки по новым вкладам и накопительным "
         "счетам, чтобы стоимость пассивов успевала за доходностью кредитов.", "high"),
    Rule("П3", ["margin_squeeze", ("key_delta", ">=", 0)], "rec_reprice_loans",
         "Пассивы дорожают быстрее кредитов: пересмотрите ставки по новым кредитам и долю дорогих срочных "
         "вкладов в фондировании.", "high"),
    Rule("П4", [("cir", ">", 55)], "cost_pressure"),
    Rule("П5", ["cost_pressure", ("fee_yoy", "<", 5)], "rec_cut_costs",
         "Операционные расходы съедают больше 55 % доходов, а комиссии почти не растут: нужен план "
         "оптимизации затрат (офисы, процессы, автоматизация).", "medium"),
    Rule("П6", [("cor", ">", 1.8)], "credit_risk_up"),
    Rule("П7", ["credit_risk_up"], "rec_credit_policy",
         "Стоимость риска выше 1,8 % годовых: ужесточите требования к заёмщикам и проверьте договоры "
         "с высоким PD в разделе «Модель кредитного риска».", "high"),
    Rule("П8", [("ltd", ">", 85)], "liquidity_risk"),
    Rule("П9", ["liquidity_risk"], "rec_attract_funds",
         "Кредиты растут быстрее средств клиентов (LTD выше 85 %): нужны меры по привлечению вкладов.", "medium"),
    Rule("П10", [("funds_growth", "<", 0)], "funds_outflow"),
    Rule("П11", ["funds_outflow", ("churn_high", ">", 15)], "rec_retention",
         "Средства клиентов по прогнозу снижаются, а доля клиентов с высоким риском ухода больше 15 %: "
         "запустите кампанию удержания по списку «Клиенты в зоне риска».", "high"),
    Rule("П12", [("profit_yoy", "<", -10)], "profit_down"),
    Rule("П13", ["profit_down", "margin_squeeze"], "rec_profit_margin",
         "Прибыль снижается в основном из-за процентной маржи - это главный рычаг восстановления результата.",
         "high"),
    Rule("П14", ["profit_down", "credit_risk_up"], "rec_profit_risk",
         "Прибыль снижается из-за роста отчислений в резервы - приоритет у работы с проблемной задолженностью.",
         "high"),
    Rule("П15", ["profit_down", "cost_pressure"], "rec_profit_costs",
         "Прибыль снижается из-за опережающего роста расходов - приоритет у сокращения затрат.", "medium"),
    Rule("П16", [("profit_yoy", ">", 10)], "rec_profit_up",
         "Прогноз прибыли выше прошлого года более чем на 10 %: условия благоприятны, можно планировать "
         "рост кредитования в пределах лимитов риска.", "info"),
    Rule("П17", [("max_mape", ">", 15)], "rec_low_quality",
         "Ошибка прогноза прибыли на ретро-проверке больше 15 %: используйте прогноз как ориентир и "
         "смотрите на интервал, а не на точное значение.", "info"),
]


def compute_facts(fc):
    """Факты для правил из прогноза лучшими моделями (результат ml.forecast_components)."""
    hist, v = fc["history"], fc["values"]
    h = len(fc["periods"])
    loans_avg_fc = (np.mean(v["LOAN_PORTFOLIO"]) + hist["LOAN_PORTFOLIO"][-1]) / 2
    # прибыль за горизонт против тех же месяцев прошлого года
    same_months_ly = hist["NET_PROFIT"][-12:-12 + h] if h < 12 else hist["NET_PROFIT"][-12:]
    profit_ly = float(np.sum(same_months_ly))
    profit_fc = float(np.sum(v["NET_PROFIT"][:len(same_months_ly)]))
    nim_now = float(np.sum(hist["NII"][-12:])) / float(np.mean(hist["LOAN_PORTFOLIO"][-12:])) * 100
    nim_fc = float(np.sum(v["NII"])) * 12 / h / loans_avg_fc * 100
    fee_ly = float(np.sum(hist["FEE_INCOME"][-12:-12 + h] if h < 12 else hist["FEE_INCOME"][-12:]))
    income_fc = float(np.sum(v["NII"]) + np.sum(v["FEE_INCOME"]))
    churn_high = fetch_value("""
        SELECT 100.0 * avg(CASE WHEN p.risk_level = 'HIGH' THEN 1 ELSE 0 END)
        FROM mart.churn_prediction p JOIN mart.churn_model m USING (model_id)
        WHERE m.is_active AND p.calc_date = (SELECT max(calc_date) FROM mart.churn_prediction)
    """)
    return {
        "profit_yoy": (profit_fc / profit_ly - 1) * 100 if profit_ly > 0 else 0.0,
        "nim_delta": nim_fc - nim_now,
        "cir": float(np.sum(v["OPEX"])) / income_fc * 100 if income_fc > 0 else 100.0,
        "cor": float(np.sum(v["PROVISIONS"])) * 12 / h / loans_avg_fc * 100,
        "ltd": float(v["LOAN_PORTFOLIO"][-1]) / float(v["CLIENT_FUNDS"][-1]) * 100,
        "fee_yoy": (float(np.sum(v["FEE_INCOME"][:len(same_months_ly)])) / fee_ly - 1) * 100 if fee_ly else 0.0,
        "funds_growth": (float(v["CLIENT_FUNDS"][-1]) / float(hist["CLIENT_FUNDS"][-1]) - 1) * 100,
        "key_delta": float(fc["key_path"][-1]) - float(hist["KEY_RATE"][-1]),
        "churn_high": float(churn_high or 0),
        "nim_now": nim_now, "nim_fc": nim_fc,
    }


def infer(facts, quality=None):
    """Прямой логический вывод. Возвращает (рекомендации, выведенные факты, протокол)."""
    facts = dict(facts)
    if quality is not None:
        facts["max_mape"] = quality
    derived, fired, log = set(), set(), []
    changed = True
    while changed:
        changed = False
        for rule in RULES:
            if rule.code in fired:
                continue
            ok = True
            for c in rule.conditions:
                if isinstance(c, tuple):
                    fact, op, value = c
                    if fact not in facts or not OPS[op](facts[fact], value):
                        ok = False
                        break
                elif c not in derived:
                    ok = False
                    break
            if ok:
                fired.add(rule.code)
                derived.add(rule.conclusion)
                changed = True
                log.append({"rule": rule.code, "if": rule.condition_text(),
                            "then": rule.text or CONCLUSION_NAMES.get(rule.conclusion, rule.conclusion),
                            "final": bool(rule.text)})
    recs = [{"rule": r.code, "text": r.text, "level": r.level} for r in RULES
            if r.code in fired and r.text]
    order = {"high": 0, "medium": 1, "info": 2}
    recs.sort(key=lambda r: order[r["level"]])
    return recs, [CONCLUSION_NAMES[d] for d in derived if d in CONCLUSION_NAMES], log
