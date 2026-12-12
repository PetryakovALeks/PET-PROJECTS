"""Автоматические тесты алгоритмов, которые не требуют подключения к базе."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase

from accounts import roles
from bank import charts
from bank.templatetags.bankfmt import money, pct, prob
from churn.ml import HIGH, MEDIUM, risk_level
from credit.calc import add_months, annuity_schedule


class AnnuityTests(SimpleTestCase):
    def test_example_from_lab3(self):
        """Кредит 600 000 руб. под 18 % на 12 мес. - платёж 55 008,00 (пример из ЛР3)."""
        payment, rows = annuity_schedule(600000, 18, 12, date(2026, 10, 15))
        self.assertEqual(payment, Decimal("55008.00"))
        self.assertEqual(rows[0]["interest"], Decimal("9000.00"))
        self.assertEqual(rows[0]["principal"], Decimal("46008.00"))
        self.assertEqual(rows[-1]["rest"], Decimal("0.00"))
        self.assertEqual(rows[-1]["payment"], Decimal("55007.96"))

    def test_principal_sum_equals_amount(self):
        _, rows = annuity_schedule(1320000, Decimal("27.9"), 60, date(2025, 7, 5))
        self.assertEqual(sum(r["principal"] for r in rows), Decimal("1320000"))

    def test_zero_rate(self):
        payment, rows = annuity_schedule(12000, 0, 12, date(2026, 1, 1))
        self.assertEqual(payment, Decimal("1000.00"))

    def test_add_months_end_of_month(self):
        self.assertEqual(add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(add_months(date(2026, 11, 15), 2), date(2027, 1, 15))


class RiskLevelTests(SimpleTestCase):
    def test_thresholds(self):
        self.assertEqual(risk_level(HIGH), "HIGH")
        self.assertEqual(risk_level(HIGH - 0.001), "MEDIUM")
        self.assertEqual(risk_level(MEDIUM), "MEDIUM")
        self.assertEqual(risk_level(0.05), "LOW")


class FormatTests(SimpleTestCase):
    def test_money(self):
        self.assertEqual(money(1234567.891), "1 234 567,89")
        self.assertEqual(money(None), "-")
        self.assertEqual(money(5000, 0), "5 000")

    def test_pct_and_prob(self):
        self.assertEqual(pct(11.428), "11,4 %")
        self.assertEqual(prob(0.885), "88,5 %")


class RolesTests(SimpleTestCase):
    def user(self, groups, superuser=False):
        names = list(groups)
        return SimpleNamespace(is_authenticated=True, is_superuser=superuser,
                               groups=SimpleNamespace(values_list=lambda *a, **k: names))

    def test_manager_cannot_see_credit(self):
        u = self.user([roles.MANAGER])
        self.assertTrue(roles.can_access(u, "churn"))
        self.assertFalse(roles.can_access(u, "credit"))
        self.assertFalse(roles.can_access(u, "churn_model"))

    def test_risk_manager(self):
        u = self.user([roles.RISK])
        self.assertTrue(roles.can_access(u, "credit"))
        self.assertFalse(roles.can_access(u, "customers"))

    def test_superuser_sees_everything(self):
        u = self.user([], superuser=True)
        self.assertTrue(all(roles.can_access(u, s) for s in roles.SECTIONS))


class ChartTests(SimpleTestCase):
    def test_svg_is_embeddable(self):
        svg = charts.bar_chart(["a", "b"], [1, 2])
        self.assertTrue(svg.startswith("<svg"))
        self.assertNotIn('width="', svg.split(">")[0])

    def test_png_for_word(self):
        png = charts.line_chart(["янв", "фев"], {"x": [1, 2]}, fmt="png")
        self.assertEqual(png[:4], b"\x89PNG")


class CreditModelTests(SimpleTestCase):
    """Поведенческая модель PD: восстановление просрочки, целевой признак, шкала баллов."""

    def setUp(self):
        import numpy as np
        from credit import ml
        self.ml, self.np = ml, np

    def arrays(self, sched, pays):
        np = self.np
        return (np.array([d for d, _ in sched], dtype="datetime64[D]"), np.cumsum([a for _, a in sched]),
                np.array([d for d, _ in pays], dtype="datetime64[D]"),
                np.cumsum([a for _, a in pays]) if pays else np.array([]))

    def test_overdue_fifo(self):
        """Платёж 15.01 оплачен, 15.02 и 15.03 нет: на 01.04 просрочка от 15.02 = 45 дней, долг 2 платежа."""
        sched = [(date(2026, 1, 15), 1000), (date(2026, 2, 15), 1000), (date(2026, 3, 15), 1000)]
        a = self.arrays(sched, [(date(2026, 1, 14), 1000)])
        self.assertEqual(self.ml.overdue_on(*a, date(2026, 4, 1)), (45, 2000.0))
        self.assertEqual(self.ml.overdue_on(*a, date(2026, 2, 1)), (0, 0.0))

    def test_partial_payment_and_rounding(self):
        sched = [(date(2026, 1, 15), 1000), (date(2026, 2, 15), 1000)]
        a = self.arrays(sched, [(date(2026, 1, 15), 999.5), (date(2026, 2, 10), 1000)])
        self.assertEqual(self.ml.overdue_on(*a, date(2026, 3, 1))[0], 0)   # недоплата 50 коп. - не просрочка
        b = self.arrays(sched, [(date(2026, 1, 15), 1500)])                 # первый покрыт, второй частично
        self.assertEqual(self.ml.overdue_on(*b, date(2026, 3, 1)), (14, 500.0))

    def test_target_excludes_default_and_open_horizon(self):
        import pandas as pd
        ml = self.ml
        months = ml.month_starts(date(2025, 12, 31), date(2026, 12, 1))
        od = [0, 0, 0, 10, 0, 0, 0, 0, 95, 0, 0, 0]
        panel = pd.DataFrame({"agreement_id": 1, "d": months, "overdue_days": od})
        add = ml.add_target(panel, months[-1])
        y = list(add["y"])
        self.assertEqual(y[0], 1)          # январь: в течение 6 мес. будет просрочка 10 дней
        self.assertEqual(y[4], 1)          # май: впереди дефолт в сентябре
        self.assertTrue(pd.isna(y[8]))          # сентябрь: уже дефолт, в обучение не идёт
        self.assertTrue(pd.isna(y[-1]))          # декабрь: горизонт ещё не закончился
        self.assertEqual(len(add), 12)

    def test_score_scale_and_grades(self):
        ml = self.ml
        self.assertEqual(ml.score_from_pd(1 / 51), 600)                       # шансы 50:1
        self.assertEqual(ml.score_from_pd(1 / 101) - ml.score_from_pd(1 / 51), 40)  # шансы x2 -> +40 (PDO)
        self.assertEqual(ml.score_from_pd(0.99), 300)
        self.assertEqual(ml.grade(0.01), "A")
        self.assertEqual(ml.grade(0.07), "C")
        self.assertEqual(ml.grade(0.5), "E")
        self.assertEqual(ml.grade(0.01, overdue_days=95), "F")


class ForecastTests(SimpleTestCase):
    def test_linear_trend_is_extrapolated(self):
        from dashboard.forecast import fit_forecast
        r = fit_forecast([100, 110, 120, 130, 140, 150, 160, 170], horizon=2)
        self.assertAlmostEqual(r["forecast"][0], 180, delta=3)
        self.assertAlmostEqual(r["forecast"][1], 190, delta=6)

    def test_flat_series_and_interval(self):
        from dashboard.forecast import fit_forecast
        y = [50, 52, 49, 51, 50, 48, 52, 50, 49, 51]
        r = fit_forecast(y)
        self.assertAlmostEqual(r["forecast"][0], 50, delta=1.5)
        self.assertTrue(all(lo < f < hi for lo, f, hi in zip(r["lo"], r["forecast"], r["hi"])))
        self.assertLess(r["hi"][0] - r["lo"][0], r["hi"][2] - r["lo"][2])  # интервал расширяется с горизонтом

    def test_plan_extension_and_probability(self):
        from dashboard.forecast import extend_plan, plan_probability
        self.assertEqual(extend_plan([10, 10, 10]), [10.0, 10.0, 10.0])
        self.assertEqual([round(v) for v in extend_plan([100, 110, 120])], [130, 140, 150])
        self.assertAlmostEqual(plan_probability("ACTIVE_CLIENTS", 100, 100, 5), 0.5)
        self.assertGreater(plan_probability("ACTIVE_CLIENTS", 110, 100, 5), 0.95)
        self.assertGreater(plan_probability("CHURN_RATE", 1.0, 1.5, 0.2), 0.95)  # отток ниже плана - хорошо


class ExplainTests(SimpleTestCase):
    def test_describe_phrases(self):
        from churn.explain import describe
        self.assertEqual(describe("recency_days", 43, 4), "43 дня без операций (обычно 4)")
        self.assertEqual(describe("products_cnt", 1, 2), "1 продукт в банке (обычно 2)")
        self.assertEqual(describe("has_card", 0, 1), "нет карты банка")

    def test_feature_vector(self):
        from churn.explain import feature_vector
        row = {"recency_days": 5, "frequency_90d": 30, "monetary_90d": 1000, "avg_balance": 50, "products_cnt": 2,
               "has_card": True, "is_active": False, "tenure_months": 12, "age": 30, "gender": "M"}
        v = feature_vector(row)
        self.assertEqual((v["has_card"], v["is_active"], v["is_male"]), (1, 0, 1))
        self.assertIsNone(feature_vector({"recency_days": None}))
