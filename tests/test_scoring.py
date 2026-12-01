"""Unit tests for the scoring engine and analytics. Run: python -m unittest discover tests"""
import unittest
from datetime import date

import numpy as np
import pandas as pd

from pipeline import calendar_scrape
from pipeline.analytics import forecast_series
from pipeline.common import weather_label
from pipeline.registry import Indicator
from pipeline.scoring import (ciss, components, ewma_correlations, global_score, hysteresis_bands,
                              indicator_stress, to_score)

UP = Indicator("t_up", "test", "fred", "X", "credit", "up", "diff", "%")
DOWN = Indicator("t_dn", "test", "fred", "X", "equities", "down", "pct", "index")
ABS = Indicator("t_abs", "test", "fred", "X", "bonds", "abs", "diff", "%")
SEGS = ["liquidity", "bonds", "credit", "equities", "fx", "commodities"]


def series(values, start="2015-01-01"):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype=float)


class WeatherBands(unittest.TestCase):
    def test_bands(self):
        cases = {0: "Clear", 20: "Clear", 21: "Cloudy", 40: "Cloudy", 41: "Rain", 60: "Rain", 61: "Storm Watch",
                 75: "Storm Watch", 76: "Severe Storm", 90: "Severe Storm", 91: "Hurricane", 100: "Hurricane"}
        for score, label in cases.items():
            self.assertEqual(weather_label(score), label, score)
        self.assertEqual(weather_label(None), "No data")

    def test_percentile_mapping_hits_band_edges(self):
        self.assertEqual(list(to_score([50, 75, 90, 95, 99])), [20, 40, 60, 75, 90])

    def test_hysteresis_needs_margin(self):
        s = pd.Series([38, 41, 41.5, 39, 42.5, 43])
        self.assertEqual(list(hysteresis_bands(s)), ["Cloudy", "Cloudy", "Cloudy", "Cloudy", "Rain", "Rain"])


class IndicatorStress(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(7)
        self.calm = rng.normal(0, 0.02, 1500).cumsum() + 4

    def test_spread_blowout_is_high_stress(self):
        v = self.calm.copy()
        v[-20:] += np.linspace(0, 3, 20)
        self.assertGreater(indicator_stress(series(v), UP).iloc[-1], 95)

    def test_equity_drawdown_scores_high_and_rally_low(self):
        base = 100 + self.calm * 10
        crash, rally = base.copy(), base.copy()
        crash[-20:] -= np.linspace(0, 40, 20)
        rally[-20:] += np.linspace(0, 30, 20)
        self.assertGreater(indicator_stress(series(crash), DOWN).iloc[-1], 90)
        self.assertLess(indicator_stress(series(rally), DOWN).iloc[-1], 60)

    def test_abs_scores_large_moves_either_way(self):
        up, dn = self.calm.copy(), self.calm.copy()
        up[-20:] += np.linspace(0, 1.5, 20)
        dn[-20:] -= np.linspace(0, 1.5, 20)
        su, sd = indicator_stress(series(up), ABS).iloc[-1], indicator_stress(series(dn), ABS).iloc[-1]
        self.assertGreater(su, 85)
        self.assertAlmostEqual(su, sd, delta=10)

    def test_no_look_ahead(self):
        v = self.calm.copy()
        a = indicator_stress(series(v), UP)
        v2 = np.concatenate([v, v[-200:] + 5])   # a future spike must not change past scores
        b = indicator_stress(series(v2), UP).iloc[: len(v)]
        pd.testing.assert_series_equal(a, b, check_names=False)

    def test_short_history_gives_no_score(self):
        self.assertTrue(indicator_stress(series(self.calm[:50]), UP).isna().all())

    def test_display_components_still_computed(self):
        c = components(series(self.calm), UP).iloc[-1]
        self.assertTrue(0 <= c["P"] <= 100)


class Composite(unittest.TestCase):
    def frame(self, rows):
        return pd.DataFrame(rows, columns=SEGS, index=pd.bdate_range("2015-01-01", periods=len(rows)))

    def test_correlated_stress_scores_higher_than_scattered(self):
        rng = np.random.default_rng(1)
        n = 600
        common = rng.uniform(10, 90, n)
        together = self.frame(np.column_stack([common] * 6))
        apart = self.frame(rng.uniform(10, 90, (n, 6)))
        last_same = together.iloc[-1:].copy()
        last_same.iloc[0] = 85.0
        t = ciss(pd.concat([together.iloc[:-1], last_same]))["ciss"].iloc[-1]
        a = ciss(pd.concat([apart.iloc[:-1], last_same.set_axis(apart.index[-1:])]))["ciss"].iloc[-1]
        self.assertGreater(t, a)

    def test_ciss_bounded_and_contributions_add_up(self):
        rng = np.random.default_rng(2)
        f = self.frame(rng.uniform(0, 100, (400, 6)))
        c = ciss(f)
        self.assertTrue(((c["ciss"] >= 0) & (c["ciss"] <= 1)).all())
        contrib = c[[f"contrib_{k}" for k in SEGS]].sum(axis=1)
        np.testing.assert_allclose(contrib.values, c["ciss"].values, rtol=1e-9)

    def test_correlation_matrix_is_valid(self):
        rng = np.random.default_rng(3)
        C = ewma_correlations(self.frame(rng.uniform(0, 100, (300, 6))))[-1]
        np.testing.assert_allclose(np.diag(C), 1.0, atol=1e-6)
        self.assertTrue(np.all(np.linalg.eigvalsh(C) > -1e-9))

    def test_global_score_in_range(self):
        rng = np.random.default_rng(4)
        g = global_score(self.frame(rng.uniform(0, 100, (900, 6))))
        x = g["global"].dropna()
        self.assertTrue(((x >= 0) & (x <= 100)).all())


class Forecast(unittest.TestCase):
    def test_bands_ordered_and_backtest_present(self):
        rng = np.random.default_rng(5)
        x = np.clip(50 + np.cumsum(rng.normal(0, 1.5, 1600)) * 0.3, 1, 99)
        f = forecast_series(series(x, "2012-01-02"), refit_every=250)
        self.assertTrue(f["available"])
        for h in ("1w", "1m"):
            self.assertLessEqual(f[h]["low"], f[h]["mean"])
            self.assertLessEqual(f[h]["mean"], f[h]["high"])
        self.assertIn("coverage_80", f["1w"]["backtest"])


class Calendar(unittest.TestCase):
    def test_fed_parser_handles_two_day_and_notation_rows(self):
        page = ('<h4>2027 FOMC Meetings</h4>'
                '<div class="fomc-meeting__month x"><strong>January</strong></div><div class="fomc-meeting__date y">26-27</div>'
                '<div class="fomc-meeting__month x"><strong>Apr/May</strong></div><div class="fomc-meeting__date y">30-1*</div>'
                '<div class="fomc-meeting__month x"><strong>August</strong></div><div class="fomc-meeting__date y">22 (notation vote)</div>')
        got = calendar_scrape.fed(page)
        self.assertEqual([g["date"] for g in got], ["2027-01-27", "2027-05-01"])
        self.assertTrue(got[1]["projections"])

    def test_rbi_dates_take_last_day(self):
        got = calendar_scrape._rbi_dates("April 6, 7 and 8, 2026 June 3, 4 and 5, 2026")
        self.assertEqual([g["date"] for g in got], ["2026-04-08", "2026-06-05"])

    def test_validation_rejects_missing_known_dates(self):
        today = date(2026, 12, 1)
        stored = ["2026-12-17", "2027-02-04", "2027-03-18"]
        self.assertIsNotNone(calendar_scrape.validate("Bank of England", ["2027-06-17"], stored, today))
        self.assertIsNone(calendar_scrape.validate("Bank of England", stored + ["2027-04-29"], stored, today))


if __name__ == "__main__":
    unittest.main()
