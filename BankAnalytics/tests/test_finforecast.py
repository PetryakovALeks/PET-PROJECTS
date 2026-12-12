"""Тесты модуля прогнозирования финансовых показателей (без подключения к базе)."""
import math
from datetime import date

import numpy as np
from django.test import SimpleTestCase
from sklearn.linear_model import Ridge

from finforecast import features, ml, rules


class FeatureTests(SimpleTestCase):
    def test_growth_is_log_difference(self):
        z = features.growth([100, 110, 121])
        self.assertTrue(math.isnan(z[0]))
        self.assertAlmostEqual(z[1], math.log(1.1))
        self.assertAlmostEqual(z[2], math.log(1.1))

    def test_dataset_shape(self):
        n = 40
        y = np.linspace(100, 200, n)
        key = np.full(n, 10.0)
        periods = [date(2020, 1, 1)]
        while len(periods) < n:
            periods.append(features.next_month(periods[-1]))
        X, z = features.build_dataset(y, key, periods)
        self.assertEqual(X.shape, (n - features.MIN_HISTORY, len(features.FEATURES)))
        self.assertEqual(len(z), n - features.MIN_HISTORY)
        self.assertFalse(np.isnan(X).any())

    def test_future_periods_cross_year(self):
        self.assertEqual(features.future_periods(date(2026, 11, 1), 3),
                         [date(2026, 12, 1), date(2027, 1, 1), date(2027, 2, 1)])

    def test_key_rate_scenarios(self):
        self.assertEqual(features.key_rate_path(16.5, 3, "base"), [16.5] * 3)
        self.assertEqual(features.key_rate_path(16.5, 2, "tight"), [18.5, 18.5])
        self.assertEqual(features.key_rate_path(7.75, 3, "soft"), [7.5, 7.5, 7.5])
        self.assertEqual(features.key_rate_path(16.0, 4, "custom", 12.0), [15.0, 14.0, 13.0, 12.0])


class ForecastTests(SimpleTestCase):
    def test_metrics(self):
        m = ml.metrics([100, 200], [110, 180])
        self.assertAlmostEqual(m["mape"], 10.0)
        self.assertAlmostEqual(m["mae"], 15.0)

    def test_recursive_forecast_follows_trend(self):
        """Ряд с постоянным ростом 1 % в месяц: модель должна продолжить рост примерно с тем же темпом."""
        n, h = 60, 6
        y = 1000 * 1.01 ** np.arange(n)
        key = np.full(n + h, 10.0)
        periods = [date(2020, 1, 1)]
        while len(periods) < n + h:
            periods.append(features.next_month(periods[-1]))
        X, z = features.build_dataset(y, key, periods)
        model = Ridge(alpha=1e-3).fit(X, z)
        fc = ml.recursive_forecast(model, y, key, periods, n, h)
        self.assertEqual(len(fc), h)
        self.assertAlmostEqual(fc[-1] / (y[-1] * 1.01 ** h), 1, places=2)

    def test_net_profit_from_components(self):
        comp = {"INT_INCOME": [100.0], "INT_EXPENSE": [40.0], "FEE_INCOME": [20.0], "OPEX": [30.0],
                "PROVISIONS": [10.0]}
        self.assertEqual(float(ml.combine("NII", comp)[0]), 60.0)
        self.assertAlmostEqual(float(ml.combine("NET_PROFIT", comp)[0]), 32.0)  # 40 × (1 − 0,2)
        comp["PROVISIONS"] = [70.0]
        self.assertAlmostEqual(float(ml.combine("NET_PROFIT", comp)[0]), -20.0)  # убыток без налога


class RuleTests(SimpleTestCase):
    BASE = {"profit_yoy": 0, "nim_delta": 0, "cir": 40, "cor": 1, "ltd": 70, "fee_yoy": 10,
            "funds_growth": 2, "key_delta": 0, "churn_high": 5}

    def codes(self, **changes):
        recs, derived, log = rules.infer({**self.BASE, **changes})
        return [r["rule"] for r in recs], log

    def test_no_recommendations_for_normal_state(self):
        recs, _ = self.codes()
        self.assertEqual(recs, [])

    def test_chain_of_rules(self):
        """П12 и П1 дают промежуточные выводы, на них срабатывает П13 и П2."""
        recs, log = self.codes(profit_yoy=-20, nim_delta=-0.5, key_delta=-2)
        self.assertIn("П13", recs)
        self.assertIn("П2", recs)
        self.assertNotIn("П3", recs)
        fired = [s["rule"] for s in log]
        self.assertLess(fired.index("П1"), fired.index("П13"))

    def test_retention_needs_both_conditions(self):
        self.assertNotIn("П11", self.codes(funds_growth=-3)[0])
        self.assertIn("П11", self.codes(funds_growth=-3, churn_high=20)[0])

    def test_high_level_first(self):
        recs, _, _ = rules.infer({**self.BASE, "profit_yoy": 15, "cor": 2.5, "max_mape": 30})
        self.assertEqual(recs[0]["level"], "high")
        self.assertEqual(recs[-1]["level"], "info")
