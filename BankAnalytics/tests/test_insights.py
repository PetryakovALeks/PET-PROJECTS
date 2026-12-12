"""Тесты коротких выводов («Главное»), ленты событий и меток свежести. База не нужна."""
from datetime import date

from django.test import SimpleTestCase

from bank import insights as ins


class WordsTests(SimpleTestCase):
    def test_plural(self):
        forms = ("клиент", "клиента", "клиентов")
        self.assertEqual([ins.plural(n, *forms) for n in (1, 2, 5, 11, 12, 21, 22, 25, 111)],
                         ["клиент", "клиента", "клиентов", "клиентов", "клиентов", "клиент", "клиента", "клиентов",
                          "клиентов"])

    def test_short_money(self):
        self.assertEqual(ins.short_money(12_345_678), "12,3 млн ₽")
        self.assertEqual(ins.short_money(845_000), "845 тыс. ₽")
        self.assertEqual(ins.short_money(1_200_000_000), "1,2 млрд ₽")
        self.assertEqual(ins.short_money(None), "0 ₽")

    def test_change_words(self):
        self.assertEqual(ins.change_words(108, 100), ("на 8,0 % больше", "up"))
        self.assertEqual(ins.change_words(70, 100), ("на 30 % меньше", "down"))
        self.assertEqual(ins.change_words(100.2, 100), ("столько же", "neutral"))
        self.assertEqual(ins.change_words(5, 0), ("", "neutral"))

    def test_short_name(self):
        self.assertEqual(ins.short_name("Иванов Иван Петрович"), "Иванов И. П.")
        self.assertEqual(ins.short_name(""), "")


class DashboardHeadlinesTests(SimpleTestCase):
    turnover = [{"m": date(2026, 9, 1), "credit": 10_000_000, "debit": 1},
                {"m": date(2026, 10, 1), "credit": 11_000_000, "debit": 1}]
    active = [{"m": date(2026, 9, 1), "active": 100}, {"m": date(2026, 10, 1), "active": 96}]

    def test_turnover_and_active(self):
        h = ins.dashboard_headlines(self.turnover, self.active, {"high_risk": 0, "npl_share": 1})
        self.assertEqual(len(h), 2)
        self.assertEqual(h[0]["text"], "В октябре клиенты зачислили на счета 11,0 млн ₽ — на 10 % больше, "
                                       "чем в сентябре.")
        self.assertEqual(h[0]["tone"], "up")
        self.assertEqual(h[1]["text"], "Активных клиентов за месяц — 96, на 4 меньше, чем месяцем раньше.")
        self.assertEqual(h[1]["tone"], "down")

    def test_churn_and_npl(self):
        h = ins.dashboard_headlines([], [], {"high_risk": 12, "npl_share": 6.25}, high_uncontacted=9)
        self.assertEqual(h[0]["text"], "Высокий риск оттока у 12 клиентов, с 9 из них ещё не связывались.")
        self.assertEqual(h[0]["tone"], "down")
        self.assertIn("6,2 %", h[1]["text"])
        h = ins.dashboard_headlines([], [], {"high_risk": 1, "npl_share": 0}, high_uncontacted=0)
        self.assertEqual(h[0]["text"], "Высокий риск оттока у 1 клиента, со всеми уже связались.")

    def test_empty(self):
        self.assertEqual(ins.dashboard_headlines([], [], {}), [])


class KpiHeadlinesTests(SimpleTestCase):
    rows = [
        {"branch": "Филиал в г. Краснодар", "kpi": "Новые клиенты за месяц", "pct": 131},
        {"branch": "Филиал в г. Краснодар", "kpi": "Доля ушедших клиентов за месяц", "pct": 104},
        {"branch": "Филиал в г. Сочи", "kpi": "Новые клиенты за месяц", "pct": 99},
        {"branch": "Филиал в г. Сочи", "kpi": "Доля ушедших клиентов за месяц", "pct": 82},
        {"branch": "Филиал в г. Сочи", "kpi": "Остатки на счетах и вкладах клиентов", "pct": None},
    ]

    def test_plan_worst_best(self):
        h = ins.kpi_headlines(self.rows, date(2026, 10, 1))
        self.assertEqual([x["text"] for x in h], [
            "В октябре план по всем показателям выполнили 1 из 2 филиалов.",
            "Сильнее всего отстаёт Сочи: отток — 82 % плана.",
            "Лучший результат — Краснодар: новые клиенты — 131 % плана.",
        ])

    def test_all_done_and_forecast(self):
        rows = [r for r in self.rows if r["branch"].endswith("Краснодар")]
        warns = [{"period": date(2026, 11, 1), "level": "HIGH"}, {"period": date(2026, 11, 1), "level": "HIGH"},
                 {"period": date(2026, 11, 1), "level": "LOW"}]
        h = ins.kpi_headlines(rows, date(2026, 10, 1), warns)
        self.assertEqual(h[0]["text"], "В октябре все 1 филиал выполнили план по всем показателям.")
        self.assertEqual(h[-1]["text"], "По прогнозу на ноябрь план под угрозой в 2 парах «филиал × показатель».")


class FeedTests(SimpleTestCase):
    def test_order_texts_and_cap(self):
        contacts = [{"contact_date": date(2026, 10, 22), "client_id": 7, "name": "Иванов Иван Петрович",
                     "channel": "CALL", "result": "ACCEPTED"}]
        loans = [{"signed_on": date(2026, 10, 15), "agreement_id": 3, "agreement_no": "КД-15", "client_id": 9,
                  "name": "Петрова Анна", "amount": 450000, "product": "Потребительский кредит"}]
        risk = [{"calc_date": date(2026, 11, 1), "client_id": 5, "name": "Сидоров Олег", "churn_prob": 0.78,
                 "freq_prev": 24, "freq_now": 3}]
        overdue = [{"calc_date": date(2026, 11, 1), "agreement_id": i, "agreement_no": f"КД-{i}", "name": "Орлов Пётр",
                    "overdue_days": 12, "overdue_amount": 15400} for i in range(5)]
        feed = ins.build_feed(contacts, loans, risk, overdue, limit=10, max_per_kind=2)
        self.assertEqual([e["kind"] for e in feed], ["overdue", "overdue", "risk", "contact", "loan"])
        self.assertEqual(feed[0]["title"], "Просрочка 12 дней: Орлов П.")
        self.assertEqual(feed[2]["text"], "Операций за 90 дней: 24 → 3")
        self.assertEqual(feed[3]["title"], "Звонок: Иванов И. П.")
        self.assertEqual(feed[3]["tone"], "up")
        self.assertEqual(feed[4]["title"], "Выдан кредит 450\u00a0тыс.\u00a0₽: Петрова А.")
        self.assertEqual(feed[4]["link"], ("credit:loan", 3))

    def test_limit(self):
        loans = [{"signed_on": date(2026, 1, i), "agreement_id": i, "agreement_no": "", "client_id": 1, "name": "А Б",
                  "amount": 1000, "product": None} for i in range(1, 10)]
        feed = ins.build_feed(loans=loans, limit=4, max_per_kind=10)
        self.assertEqual([e["link"][1] for e in feed], [9, 8, 7, 6])


class FreshnessTests(SimpleTestCase):
    def test_ago(self):
        self.assertEqual(ins.ago(30), "только что")
        self.assertEqual(ins.ago(60), "1 минуту назад")
        self.assertEqual(ins.ago(3 * 60), "3 минуты назад")
        self.assertEqual(ins.ago(25 * 60), "25 минут назад")
        self.assertEqual(ins.ago(21 * 3600), "21 час назад")
        self.assertEqual(ins.ago(2 * 86400), "2 дня назад")
        self.assertEqual(ins.ago(-5), "только что")

    def test_tags(self):
        from datetime import timedelta

        from django.utils import timezone

        from bank.templatetags.bankfmt import asof, fresh
        self.assertEqual(asof(date(2026, 11, 1)), '<span class="asof" title="Данные на 01.11.2026">на 01.11</span>')
        self.assertEqual(asof(None), "")
        html = fresh(date(2026, 11, 1), timezone.now() - timedelta(minutes=5))
        self.assertIn("данные на <b>01.11.2026</b>", html)
        self.assertIn("обновлено 5 минут назад", html)
