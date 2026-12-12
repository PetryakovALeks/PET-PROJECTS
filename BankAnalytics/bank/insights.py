"""
Короткие выводы по данным для страниц.

- «Главное»: две-четыре фразы над графиками, которые говорят словами то, что видно на графиках
  (что выросло, что упало, где отставание). Фразы собираются из тех же данных, что и графики.
- Лента событий: последние контакты с клиентами, выдачи кредитов, новые просрочки и клиенты,
  у которых упала активность при высоком риске оттока.
- Метки свежести: «данные на дату» и «обновлено N минут назад».

Функции здесь не обращаются к базе: им передаются уже выбранные строки. Так их можно
проверить тестами без PostgreSQL (tests/test_insights.py).
"""
from datetime import date, datetime

MONTHS_NOM = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
              "ноябрь", "декабрь"]
MONTHS_PREP = ["январе", "феврале", "марте", "апреле", "мае", "июне", "июле", "августе", "сентябре", "октябре",
               "ноябре", "декабре"]

# изменение меньше этого порога (в процентах) считаем «на прежнем уровне»
FLAT_PCT = 0.5
# порог доли проблемных кредитов, выше которого NPL попадает в «Главное»
NPL_ALERT = 5.0


# ---------------------------------------------------------------- слова и числа

def plural(n, one, few, many):
    """Форма слова для числа: 1 клиент, 2 клиента, 5 клиентов."""
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def num(v, digits=0):
    """12345.6 -> «12 346», с неразрывными пробелами между разрядами."""
    s = f"{float(v):,.{digits}f}".replace(",", " ").replace(".", ",")
    return s


def short_money(v):
    """Сумма в рублях коротко: 845 тыс. ₽, 12,3 млн ₽, 1,2 млрд ₽."""
    v = float(v or 0)
    a = abs(v)
    if a >= 1e9:
        return f"{num(v / 1e9, 1)} млрд ₽"
    if a >= 1e6:
        return f"{num(v / 1e6, 1)} млн ₽"
    if a >= 1e3:
        return f"{num(v / 1e3, 0)} тыс. ₽"
    return f"{num(v, 0)} ₽"


def pct_change(cur, prev):
    """Изменение в процентах или None, если сравнивать не с чем."""
    if prev in (None, 0) or cur is None:
        return None
    return (float(cur) / float(prev) - 1) * 100


def change_words(cur, prev, more="больше", less="меньше"):
    """«на 8 % больше», «на 3 % меньше» или «столько же». Возвращает (текст, тон)."""
    d = pct_change(cur, prev)
    if d is None:
        return "", "neutral"
    if abs(d) < FLAT_PCT:
        return "столько же", "neutral"
    word = more if d > 0 else less
    return f"на {num(abs(d), 0 if abs(d) >= 10 else 1)} % {word}", ("up" if d > 0 else "down")


def ago(seconds):
    """Сколько прошло времени, по-русски: «только что», «5 минут назад», «2 часа назад»."""
    s = max(0, int(seconds))
    if s < 60:
        return "только что"
    m = s // 60
    if m < 60:
        return f"{m} {plural(m, 'минуту', 'минуты', 'минут')} назад"
    h = m // 60
    if h < 24:
        return f"{h} {plural(h, 'час', 'часа', 'часов')} назад"
    d = h // 24
    return f"{d} {plural(d, 'день', 'дня', 'дней')} назад"


def short_name(full):
    """«Иванов Иван Петрович» -> «Иванов И. П.»"""
    parts = (full or "").split()
    if not parts:
        return ""
    return " ".join([parts[0]] + [p[0] + "." for p in parts[1:]])


# ---------------------------------------------------------------- «Главное» на сводной панели

def dashboard_headlines(turnover, active, summary, high_uncontacted=None):
    """Фразы для сводной панели.

    turnover - строки {m, credit, debit} по месяцам (по возрастанию),
    active - строки {m, active}, summary - словарь queries.summary(),
    high_uncontacted - сколько клиентов с высоким риском ещё ни разу не получали звонок/SMS.
    Возвращает список {text, tone}, где tone: up (хорошо), down (плохо), neutral."""
    out = []
    if len(turnover) >= 2:
        cur, prev = turnover[-1], turnover[-2]
        words, tone = change_words(cur["credit"], prev["credit"])
        m = cur["m"]
        text = f"В {MONTHS_PREP[m.month - 1]} клиенты зачислили на счета {short_money(cur['credit'])}"
        prev_mon = MONTHS_PREP[prev["m"].month - 1]
        if words == "столько же":
            text += f" — столько же, сколько в {prev_mon}"
        elif words:
            text += f" — {words}, чем в {prev_mon}"
        out.append({"text": text + ".", "tone": tone})
    if len(active) >= 2:
        cur, prev = int(active[-1]["active"]), int(active[-2]["active"])
        diff = cur - prev
        text = f"Активных клиентов за месяц — {cur}"
        if diff:
            text += (f", на {abs(diff)} {'больше' if diff > 0 else 'меньше'}, чем месяцем раньше")
            tone = "up" if diff > 0 else "down"
        else:
            text += ", как и месяцем раньше"
            tone = "neutral"
        out.append({"text": text + ".", "tone": tone})
    high = int(summary.get("high_risk") or 0)
    if high:
        text = f"Высокий риск оттока у {high} {plural(high, 'клиента', 'клиентов', 'клиентов')}"
        tone = "neutral"
        if high_uncontacted:
            text += f", с {high_uncontacted} из них ещё не связывались"
            tone = "down"
        elif high_uncontacted == 0:
            text += ", со всеми уже связались"
            tone = "up"
        out.append({"text": text + ".", "tone": tone})
    npl = float(summary.get("npl_share") or 0)
    if npl >= NPL_ALERT:
        out.append({"text": f"Доля проблемных кредитов (NPL 90+) — {num(npl, 1)} %, выше порога {num(NPL_ALERT, 0)} %.",
                    "tone": "down"})
    return out


# ---------------------------------------------------------------- «Главное» на странице KPI

SHORT_KPI = {"Количество активных клиентов": "активные клиенты", "Новые клиенты за месяц": "новые клиенты",
             "Доля ушедших клиентов за месяц": "отток", "Кредитный портфель (остаток ссудной задолженности)":
             "кредитный портфель", "Доля проблемных кредитов (NPL 90+)": "NPL 90+",
             "Остатки на счетах и вкладах клиентов": "остатки клиентов"}


def _branch(name):
    return (name or "").replace("Филиал в г. ", "")


def kpi_headlines(rows, period, warns=None):
    """Фразы для страницы KPI.

    rows - строки queries.kpi_table(period) {branch, kpi, pct}, warns - прогноз forecast.warnings()."""
    out = []
    rows = [r for r in rows if r.get("pct") is not None]
    if rows and period:
        by_branch = {}
        for r in rows:
            by_branch.setdefault(r["branch"], []).append(float(r["pct"]))
        full = sum(1 for v in by_branch.values() if min(v) >= 100)
        n = len(by_branch)
        mon = MONTHS_PREP[period.month - 1]
        if full == n:
            out.append({"text": f"В {mon} все {n} {plural(n, 'филиал', 'филиала', 'филиалов')} выполнили план "
                                f"по всем показателям.", "tone": "up"})
        else:
            out.append({"text": f"В {mon} план по всем показателям выполнили {full} из {n} "
                                f"{plural(n, 'филиала', 'филиалов', 'филиалов')}.",
                        "tone": "up" if full * 2 >= n else "down"})
        worst = min(rows, key=lambda r: float(r["pct"]))
        if float(worst["pct"]) < 100:
            out.append({"text": f"Сильнее всего отстаёт {_branch(worst['branch'])}: "
                                f"{SHORT_KPI.get(worst['kpi'], worst['kpi'].lower())} — {num(worst['pct'], 0)} % плана.",
                        "tone": "down"})
        best = max(rows, key=lambda r: float(r["pct"]))
        if float(best["pct"]) > 100:
            out.append({"text": f"Лучший результат — {_branch(best['branch'])}: "
                                f"{SHORT_KPI.get(best['kpi'], best['kpi'].lower())} — {num(best['pct'], 0)} % плана.",
                        "tone": "up"})
    if warns:
        high = [w for w in warns if w.get("level") == "HIGH"]
        m = warns[0]["period"]
        if high:
            out.append({"text": f"По прогнозу на {MONTHS_NOM[m.month - 1]} план под угрозой в {len(high)} "
                                f"{plural(len(high), 'паре', 'парах', 'парах')} «филиал × показатель».",
                        "tone": "down"})
        else:
            out.append({"text": f"По прогнозу на {MONTHS_NOM[m.month - 1]} высокого риска невыполнения плана нет.",
                        "tone": "up"})
    return out


# ---------------------------------------------------------------- лента событий

CHANNELS = {"CALL": "Звонок", "SMS": "SMS", "OFFICE": "Встреча в офисе", "EMAIL": "Письмо"}
RESULTS = {"ACCEPTED": ("принял предложение", "up"), "DECLINED": ("отказался", "down"),
           "NO_ANSWER": ("не ответил", "neutral")}
# при одной дате события выше в ленте то, что требует действий
KIND_ORDER = {"overdue": 0, "risk": 1, "contact": 2, "loan": 3}


def build_feed(contacts=(), loans=(), risk=(), overdue=(), limit=8, max_per_kind=3):
    """Собирает ленту из строк разных таблиц.

    contacts: {contact_date, client_id, name, channel, result}
    loans:    {signed_on, agreement_id, agreement_no, client_id, name, amount, product}
    risk:     {calc_date, client_id, name, churn_prob, freq_prev, freq_now}
    overdue:  {calc_date, agreement_id, agreement_no, name, overdue_days, overdue_amount}
    Возвращает события {date, kind, title, text, tone, link: (имя url, id)} от новых к старым,
    не больше max_per_kind событий одного вида."""
    ev = []
    for c in contacts:
        res, tone = RESULTS.get(c["result"], ((c["result"] or "").lower(), "neutral"))
        ev.append({"date": c["contact_date"], "kind": "contact", "tone": tone,
                   "title": f"{CHANNELS.get(c['channel'], c['channel'])}: {short_name(c['name'])}",
                   "text": f"Клиент {res}", "link": ("customers:detail", c["client_id"])})
    for l in loans:
        text = l.get("product") or "Кредитный договор"
        if l.get("agreement_no"):
            text += f", № {l['agreement_no']}"
        ev.append({"date": l["signed_on"], "kind": "loan", "tone": "neutral",
                   "title": f"Выдан кредит {short_money(l['amount'])}: {short_name(l['name'])}",
                   "text": text, "link": ("credit:loan", l["agreement_id"])})
    for r in risk:
        ev.append({"date": r["calc_date"], "kind": "risk", "tone": "down",
                   "title": f"Риск оттока {num(float(r['churn_prob']) * 100, 0)} %: {short_name(r['name'])}",
                   "text": f"Операций за 90 дней: {r['freq_prev']} → {r['freq_now']}",
                   "link": ("customers:detail", r["client_id"])})
    for o in overdue:
        d = int(o["overdue_days"])
        ev.append({"date": o["calc_date"], "kind": "overdue", "tone": "down",
                   "title": f"Просрочка {d} {plural(d, 'день', 'дня', 'дней')}: {short_name(o['name'])}",
                   "text": f"Договор № {o['agreement_no']}, не внесено {short_money(o['overdue_amount'])}",
                   "link": ("credit:loan", o["agreement_id"])})
    ev.sort(key=lambda e: (-_ord(e["date"]), KIND_ORDER[e["kind"]]))
    # не больше max_per_kind событий одного вида, чтобы десяток просрочек не вытеснил всё остальное
    out, seen = [], {}
    for e in ev:
        if seen.get(e["kind"], 0) < max_per_kind:
            seen[e["kind"]] = seen.get(e["kind"], 0) + 1
            out.append(e)
    return out[:limit]


def _ord(d):
    if isinstance(d, datetime):
        d = d.date()
    return d.toordinal() if isinstance(d, date) else 0
