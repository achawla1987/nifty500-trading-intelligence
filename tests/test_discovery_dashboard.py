"""Basic read-only dashboard data and chart checks."""
import csv
import io
import unittest
from datetime import date, timedelta
from pathlib import Path

from discovery_data import (available_snapshots, csv_bytes, filter_rankings, freshness,
                            load_rankings, ranked_only, stock_detail)


class DashboardTests(unittest.TestCase):
    def test_filters_sort_and_csv_exclude_unranked(self):
        rows = [
            dict(date=date(2026, 10, 30), symbol="AAA", company_name="Alpha Ltd", overall_rank=2,
                 overall_score=70, sector="Financial Services", categories="Strong Trend | Breakout Candidate",
                 daily_trend="up", weekly_trend="up", momentum_21d_pct=10, rs_nifty500_3m=8),
            dict(date=date(2026, 10, 30), symbol="BBB", company_name="Beta Ltd", overall_rank=1,
                 overall_score=85, sector="Healthcare", categories="Strong Trend", daily_trend="up",
                 weekly_trend="up", momentum_21d_pct=None, rs_nifty500_3m=12),
            dict(date=date(2026, 10, 30), symbol="CCC", company_name="Gamma Ltd", overall_rank=None,
                 overall_score=None, sector="Healthcare", categories="", daily_trend=None,
                 weekly_trend=None, momentum_21d_pct=None, rs_nifty500_3m=None),
        ]
        self.assertEqual([r["symbol"] for r in ranked_only(rows)], ["BBB", "AAA"])
        self.assertEqual([r["symbol"] for r in filter_rankings(rows, sort_by="Momentum 21d")], ["AAA", "BBB"])
        self.assertEqual([r["symbol"] for r in filter_rankings(rows, "alp", ["Financial Services"],
                                                            ["Breakout Candidate"], ["up"])], ["AAA"])
        self.assertEqual([r["symbol"] for r in filter_rankings(rows, sort_by="Relative strength 3m")], ["BBB", "AAA"])
        export = list(csv.DictReader(io.StringIO(csv_bytes(filter_rankings(rows)).decode("utf-8-sig"))))
        self.assertEqual([r["Symbol"] for r in export], ["BBB", "AAA"])

    def test_local_snapshot_and_charts_are_date_capped(self):
        snapshots = available_snapshots()
        if not snapshots:
            self.skipTest("Local Phase 6.2 snapshot unavailable")
        day = snapshots[0]
        rows = ranked_only(load_rankings(day))
        self.assertTrue(rows)
        dates = freshness(day)
        self.assertEqual(dates["ranking"], day)
        row = rows[0]
        detail = stock_detail(row["symbol"], day, row)
        self.assertTrue(detail["daily"])
        self.assertEqual(detail["daily"][-1]["date"], date.fromisoformat(day))
        self.assertTrue(all(r["date"] <= date.fromisoformat(day) for r in detail["daily"]))
        self.assertTrue(all(r["date"].isocalendar()[:2] < date.fromisoformat(day).isocalendar()[:2]
                            for r in detail["weekly"]))
        self.assertTrue(all(r["date"] <= date.fromisoformat(day) for r in detail["relative_strength"]))
        with self.assertRaises(ValueError):
            stock_detail(row["symbol"], str(date.fromisoformat(day) + timedelta(days=1)), row)

    def test_plotly_figures_use_real_series(self):
        try:
            from discovery_charts import daily_figure, weekly_figure, relative_strength_figure
        except ImportError:
            self.skipTest("Plotly not installed")
        sample = [{"date": date(2026, 10, 29), "open": 100, "high": 103, "low": 99,
                   "close": 102, "volume": 1000, "delivery_pct": None, "rsi14": 55,
                   "ema20": 101, "ema50": 100, "ema200": None, "ema10": 100, "ema40": None}]
        daily = daily_figure(sample)
        weekly = weekly_figure(sample)
        relative = relative_strength_figure([{"date": sample[0]["date"], "nifty50": 2.0,
                                              "sector": None}], None)
        self.assertEqual(daily.data[0].type, "candlestick")
        self.assertIsNone(daily.data[-1].y[0])
        self.assertEqual(weekly.data[0].type, "candlestick")
        self.assertEqual(len(relative.data), 1)

    def test_streamlit_navigation_renders_all_screens(self):
        if not available_snapshots():
            self.skipTest("Local Phase 6.2 snapshot unavailable")
        try:
            from streamlit.testing.v1 import AppTest
        except ImportError:
            self.skipTest("Streamlit not installed")
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                default_timeout=45).run()
        self.assertFalse(app.exception)
        self.assertIn("**Top 20 stocks**", [item.value for item in app.markdown])
        next(b for b in app.button if b.label == "Stock Screener").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.subheader[0].value, "Stock screener")
        next(b for b in app.button if b.label == "Stock Details").click().run()
        self.assertFalse(app.exception)
        self.assertTrue(app.subheader[0].value)
        self.assertEqual(len(app.get("plotly_chart")), 4)
        if "2022-06-30" in available_snapshots():
            next(x for x in app.selectbox if x.label == "Saved ranking date").set_value("2022-06-30").run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.get("plotly_chart")), 4)


if __name__ == "__main__":
    unittest.main()
