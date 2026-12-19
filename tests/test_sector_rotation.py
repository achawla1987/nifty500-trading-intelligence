import unittest
from datetime import date, timedelta

from sector_rotation import calculate_history, classify, load_config, performance
from sector_leaders import (attach_ema_breadth, emerging, leaders, sector_breadth,
                            verified)
from discovery_data import load_sector_history, load_sector_snapshot


CFG = load_config()


def dated_rows(n=135):
    start = date(2025, 1, 1)
    return [("Nifty 50", start + timedelta(days=i), 100 + i * .2)
            for i in range(n)] + [("Nifty Test", start + timedelta(days=i), 100 + i * .4)
                               for i in range(n)]


def stock(symbol, score, day="2026-12-17", **extra):
    row = {"date": day, "symbol": symbol, "sector_index": "Nifty Test",
            "sector_mapping_status": "official_2023_taxonomy_with_reviewed_index_proxy",
            "industry_available_date": "2026-11-01", "overall_rank": 1,
            "overall_score": score, "rs_nifty50_3m": 5.0, "rs_sector_3m": 4.0,
            "daily_trend": "up", "weekly_trend": "up", "momentum_21d_pct": 6.0,
            "momentum_acceleration_pct": 2.0, "factor_accumulation": 55.0}
    row.update(extra)
    return row


class SectorRotationTests(unittest.TestCase):
    def test_performance_and_relative_strength_independent_sample(self):
        rows = [{"date": str(date(2025, 1, 1) + timedelta(days=i)), "close": 100 + i}
                for i in range(130)]
        bench = {r["date"]: 100 + i * .5 for i, r in enumerate(rows)}
        actual = performance(rows, bench, CFG)
        self.assertAlmostEqual(actual["one_month_pct"], 100*((229/208)-1))
        self.assertAlmostEqual(actual["rs_nifty50_3m_pct"],
            100 * ((229/166)/(164.5/133)-1))

    def test_missing_session_invalidates_window(self):
        data = dated_rows()
        missing = data[:135] + [r for r in data[135:] if r[1] != date(2025, 1, 1)+timedelta(days=100)]
        last = calculate_history(missing, CFG, ["Nifty Test"])[-1]
        self.assertIsNone(last["six_month_pct"])
        self.assertEqual(last["quadrant"], "Unavailable")

    def test_no_future_leakage_and_reproducible(self):
        rows = dated_rows()
        earlier = calculate_history([r for r in rows if r[1] <= date(2025, 5, 10)],
                                    CFG, ["Nifty Test"])
        all_rows = calculate_history(rows, CFG, ["Nifty Test"])
        self.assertEqual(earlier[-1]["rs_nifty50_3m_pct"],
                         next(r for r in all_rows if r["date"] == earlier[-1]["date"])["rs_nifty50_3m_pct"])
        self.assertEqual(all_rows, calculate_history(rows, CFG, ["Nifty Test"]))

    def test_classification_and_transition(self):
        self.assertEqual([classify(rs, acc, CFG) for rs, acc in
                          [(1, 1), (1, -1), (-1, -1), (-1, 1), (None, 1)]],
                         ["Leading", "Weakening", "Lagging", "Improving", "Unavailable"])
        history = calculate_history(dated_rows(), CFG, ["Nifty Test"])
        self.assertEqual(history[-1]["daily_previous_quadrant"], history[-2]["quadrant"])
        self.assertEqual(history[-1]["weekly_previous_quadrant"], history[-6]["quadrant"])

    def test_dated_mapping_and_breadth_denominators(self):
        rows = [stock("A", 70), stock("B", 60, momentum_21d_pct=None,
                                      rs_nifty50_3m=None),
                stock("C", 50, sector_mapping_status=""),
                stock("D", 40, industry_available_date="2027-01-01")]
        self.assertFalse(verified(rows[2], "2026-12-17"))
        self.assertFalse(verified(rows[3], "2026-12-17"))
        self.assertFalse(verified(stock("OLD", 60, day="2022-06-30"), "2022-06-30"))
        breadth = attach_ema_breadth(sector_breadth(rows, "2026-12-17"), [
            {"sector": "Nifty Test", "close": 120, "ema20": 100, "ema50": None},
            {"sector": "Nifty Test", "close": 80, "ema20": 100, "ema50": 90}])[0]
        self.assertEqual((breadth["positive_momentum_count"], breadth["positive_momentum_denominator"]), (1, 1))
        self.assertEqual((breadth["above_ema20_count"], breadth["above_ema20_denominator"]), (1, 2))
        self.assertEqual(breadth["above_ema50_denominator"], 1)

    def test_leaders_and_emerging_need_verified_prior(self):
        current = [stock("B", 90), stock("A", 90)]
        self.assertEqual([r["symbol"] for r in leaders(current, "2026-12-17")], ["A", "B"])
        prior = [stock("A", 75, day="2026-12-16", rs_nifty50_3m=1.0,
                       daily_trend="down")]
        self.assertEqual([r["symbol"] for r in emerging(current, prior, "2026-12-17",
                                                         "2026-12-16", CFG)], ["A"])
        self.assertEqual(emerging(current, prior, "2026-12-17", "2026-11-01", CFG), [])

    def test_saved_outputs_are_dated_and_complete(self):
        saved = load_sector_snapshot("2026-12-17")
        if not saved["sector_rotation"]:
            self.skipTest("Local sector output unavailable")
        self.assertEqual(len(saved["sector_rotation"]), 16)
        self.assertTrue(all(str(r["date"]) == "2026-12-17" for group in saved.values()
                            for r in group))
        self.assertTrue(all(str(r["date"]) <= "2026-12-17" for r in
                            load_sector_history("Nifty Pharma", "2026-12-17")))


if __name__ == "__main__":
    unittest.main()
