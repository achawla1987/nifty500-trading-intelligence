"""Independent arithmetic and as-of checks for Fibonacci research."""
import hashlib
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from fibonacci_engine import (analyze, build_snapshot, confluence, detect_pivots,
                              levels, load_config, nearest, select_swing, _adjust,
                              _write_dataset)
from multi_timeframe import adjusted_bars
from discovery_ui import fibonacci_anchor_text, fibonacci_level_rows
from discovery_data import load_fibonacci_snapshot


CFG = load_config()


def bars(count=130):
    base = date(2025, 1, 1)
    output = []
    for i in range(count):
        center = 100 + i * .1
        output.append({"date": base+timedelta(days=i), "open": center,
                       "high": center+2, "low": center-2, "close": center+1,
                       "volume": 1000})
    return output


class FibonacciTests(unittest.TestCase):
    def test_bullish_bearish_retracements_and_extensions(self):
        anchor = {"low": {"price": 100, "index": 1}, "high": {"price": 200, "index": 5},
                  "span": 100, "direction": "bullish"}
        actual = levels(anchor, 150, CFG)
        self.assertAlmostEqual(actual[0]["price"], 176.4)
        self.assertAlmostEqual(next(r for r in actual if r["ratio"] == 1.618)["price"], 261.8)
        anchor["direction"] = "bearish"
        actual = levels(anchor, 150, CFG)
        self.assertAlmostEqual(actual[0]["price"], 123.6)
        self.assertAlmostEqual(next(r for r in actual if r["ratio"] == 1.618)["price"], 38.2)
        self.assertAlmostEqual(actual[0]["distance_pct"], 100*(150/123.6-1))

    def test_pivot_confirmation_and_asof(self):
        sample = bars(10)
        sample[3]["high"] = 120
        sample[3]["close"] = 110
        sample[6]["low"] = 80
        sample[6]["open"] = 90
        sample[6]["close"] = 90
        early = detect_pivots(sample[:5], 2, 2)
        self.assertEqual([p["kind"] for p in early], [])
        later = detect_pivots(sample[:6], 2, 2)
        self.assertEqual(next(p for p in later if p["kind"] == "high")["confirmation_date"],
                         str(sample[5]["date"]))
        confirmed = detect_pivots(sample, 2, 2)
        low = next(p for p in confirmed if p["kind"] == "low" and p["index"] == 6)
        self.assertEqual(low["confirmation_date"], str(sample[8]["date"]))
        self.assertIsNone(select_swing(confirmed, sample, str(sample[7]["date"]), 10, 2))

    def test_weekly_availability_is_later_than_confirming_candle(self):
        sample = bars(7)
        sample[2]["high"] = 130
        mapping = {sample[4]["date"]: sample[5]["date"]}
        pivots = detect_pivots(sample, 2, 2, mapping)
        high = next(p for p in pivots if p["kind"] == "high")
        self.assertEqual(high["available_date"], str(sample[5]["date"]))
        self.assertNotEqual(high["confirmation_date"], high["available_date"])

    def test_completed_weekly_analysis_uses_confirmed_prior_weeks(self):
        monday = date(2025, 1, 6)
        daily = []
        for week in range(25):
            for weekday in range(5):
                high = 130 if week == 10 and weekday == 2 else 105
                low = 70 if week == 15 and weekday == 2 else 95
                daily.append({"date": monday + timedelta(days=week*7+weekday),
                              "open": 100, "high": high, "low": low,
                              "close": 100, "volume": 1000})
        asof = str(monday + timedelta(weeks=24))
        result = analyze(daily, asof)
        weekly = result["timeframes"]["weekly"]["short"]
        self.assertEqual(weekly["status"], "available")
        self.assertEqual(weekly["direction"], "bearish")
        self.assertGreater(weekly["low"]["available_date"], weekly["low"]["confirmation_date"])
        self.assertLessEqual(weekly["low"]["available_date"], asof)

    def test_no_future_candles_or_fabricated_missing_price(self):
        sample = bars()
        asof = str(sample[-2]["date"])
        first = analyze(sample[:-1], asof)
        self.assertEqual(first, analyze(sample, asof))
        self.assertEqual(analyze(sample[:-1], str(sample[-1]["date"]))["status"],
                         "missing_current_price")
        missing = sample[:]
        missing.pop(-3)
        sessions = [str(r["date"]) for r in sample]
        self.assertTrue(analyze(missing, str(sample[-1]["date"]), market_sessions=sessions)["gap_reset"])
        invalid = sample[:]
        invalid[-1] = {**invalid[-1], "volume": None}
        self.assertEqual(analyze(invalid, str(sample[-1]["date"]))["status"], "invalid_price")

    def test_split_bonus_adjustment_uses_existing_rules(self):
        sample = bars(25)
        sample[10]["open"] *= 2
        sample[10]["high"] *= 2
        sample[10]["low"] *= 2
        sample[10]["close"] *= 2
        actions = [{"ex_date": sample[10]["date"], "type": "split",
                    "face_value_from": 10, "face_value_to": 5}]
        adjusted, unknown = adjusted_bars(sample, actions)
        self.assertEqual(unknown, [])
        self.assertAlmostEqual(adjusted[0]["close"], sample[0]["close"]*.5)
        bonus = [{"ex_date": sample[15]["date"], "type": "bonus", "ratio_num": 1,
                  "ratio_den": 1}]
        adjusted, unknown = adjusted_bars(sample, bonus)
        self.assertAlmostEqual(adjusted[0]["close"], sample[0]["close"]*.5)

    def test_unresolved_action_cuts_comparable_history(self):
        sample = bars(30)
        adjusted, quality = _adjust(sample, [{"ex_date": sample[20]["date"],
                                              "type": "demerger"}], str(sample[-1]["date"]))
        self.assertEqual(adjusted[0]["date"], sample[20]["date"])
        self.assertEqual(quality["last_unresolved_action"], str(sample[20]["date"]))
        self.assertEqual(analyze(adjusted, str(sample[-1]["date"]))["status"], "no_confirmed_swing")

    def test_confluence_and_nearest_reference(self):
        references = [{"price": 100.0, "timeframe": "daily", "horizon": "short",
                       "kind": "retracement", "ratio": .5, "distance_pct": 1},
                      {"price": 100.3, "timeframe": "weekly", "horizon": "medium",
                       "kind": "extension", "ratio": 1.272, "distance_pct": .7},
                      {"price": 105, "timeframe": "daily", "horizon": "long",
                       "kind": "retracement", "ratio": .236, "distance_pct": -4}]
        zones = confluence(references, CFG)
        self.assertEqual(len(zones), 1)
        self.assertTrue(zones[0]["daily_weekly"])
        chosen = nearest(references, 102)
        self.assertEqual(chosen["potential_support"]["price"], 100.3)
        self.assertEqual(chosen["potential_resistance"]["price"], 105)
        repeated = [{**references[0], "anchor_key": "same"},
                    {**references[1], "anchor_key": "same"}]
        self.assertEqual(confluence(repeated, CFG), [])

    def test_ui_rows_preserve_measured_levels_and_dates(self):
        item = {"status": "available", "direction": "bullish",
                "low": {"price": 100, "pivot_date": "2026-12-01",
                        "confirmation_date": "2026-12-03", "available_date": "2026-12-03"},
                "high": {"price": 120, "pivot_date": "2026-12-08",
                         "confirmation_date": "2026-12-10", "available_date": "2026-12-15"},
                "levels": [{"kind": "retracement", "ratio": .5, "price": 110,
                            "distance_pct": 2.5}]}
        self.assertIn("15 Dec 2026", fibonacci_anchor_text(item))
        self.assertEqual(fibonacci_level_rows({"short": item}, "short")[0]["Price ₹"], 110)

    def test_saved_snapshot_is_incremental_and_immutable(self):
        path = Path(__file__).resolve().parents[1] / "data/fibonacci/2026-12-17/analysis.parquet"
        if not path.is_file():
            self.skipTest("Local Fibonacci output unavailable")
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        result = build_snapshot("2026-12-17")
        self.assertEqual(result["status"], "existing")
        self.assertEqual(before, hashlib.sha256(path.read_bytes()).hexdigest())

    def test_dataset_writer_commits_manifest_last(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "2026-12-17"
            _write_dataset([{"date": "2026-12-17", "symbol": "ABC", "status": "available"}],
                           folder, CFG)
            self.assertTrue((folder / "analysis.parquet").is_file())
            self.assertEqual(json.loads((folder / "manifest.json").read_text())["records"], 1)
            self.assertFalse(any(p.name.endswith(".tmp") for p in folder.iterdir()))

    def test_persisted_2020_analysis_is_date_capped(self):
        result = load_fibonacci_snapshot("RELIANCE", "2020-08-03")
        if result is None:
            self.skipTest("Local 2020 spot check unavailable")
        self.assertEqual(result["date"], "2020-08-03")
        for frame in result.get("timeframes", {}).values():
            for item in frame.values():
                if item.get("status") == "available":
                    self.assertLessEqual(item["high"]["available_date"], "2020-08-03")
                    self.assertLessEqual(item["low"]["available_date"], "2020-08-03")


if __name__ == "__main__":
    unittest.main()
