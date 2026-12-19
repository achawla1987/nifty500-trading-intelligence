"""UI shaping checks; all inputs are saved-report values, never synthetic market bars."""
import tempfile
import unittest
from pathlib import Path

from discovery_data import refresh_metadata
from discovery_ui import (movement_display_rows, movement_groups, pipeline_label,
                          quality_summary, rank_change_text, ranking_display_rows,
                          readable_date, refresh_time_ist)


class DiscoveryUiTests(unittest.TestCase):
    def test_freshness_and_status_labels(self):
        self.assertEqual(readable_date("2026-12-17"), "17 Dec 2026")
        self.assertEqual(readable_date(None), "Unavailable")
        self.assertEqual(refresh_time_ist("2026-12-18T13:21:54+00:00"),
                         "18 Dec 2026, 18:51 IST")
        self.assertEqual(refresh_time_ist(None), "Unavailable")
        self.assertEqual(pipeline_label("complete"), "Complete")
        self.assertEqual(pipeline_label("complete_with_warnings"), "Complete with Warnings")
        self.assertEqual(pipeline_label("failed"), "Failed")
        self.assertEqual(pipeline_label("failed", running=True), "Running")

    def test_compact_table_keeps_score_and_signed_movement(self):
        row = {"overall_rank": 1, "symbol": "ABC", "company_name": "Alpha Ltd",
               "overall_score": 90.876, "sector": "Healthcare",
               "categories": "Strong Trend | Breakout Candidate | Accumulation Candidate",
               "daily_rank_change": 13, "weekly_rank_change": -2}
        display = ranking_display_rows([row])[0]
        self.assertEqual(display["Score"], 90.88)
        self.assertEqual(display["Category"], "Strong Trend +2")
        self.assertEqual(display["Day Δ"], "↑ 13")
        self.assertEqual(display["Week Δ"], "↓ 2")
        self.assertEqual(rank_change_text(None), "—")
        self.assertEqual(ranking_display_rows([{**row,
                         "sector": "Automobile and Auto Components"}])[0]["Sector"],
                         "Auto & Components")

    def test_daily_weekly_movement_groups(self):
        records = [
            {"symbol": "A", "comparison_date": "2026-12-16", "current_rank": 3,
             "previous_rank": 24, "rank_change": 21, "top20_entrant": True,
             "top20_exit": False, "consistently_strong": False},
            {"symbol": "B", "comparison_date": "2026-12-16", "current_rank": 4,
             "previous_rank": 2, "rank_change": -2, "top20_entrant": False,
             "top20_exit": False, "consistently_strong": True},
            {"symbol": "C", "comparison_date": "2026-12-16", "current_rank": 25,
             "previous_rank": 9, "rank_change": -16, "top20_entrant": False,
             "top20_exit": True, "consistently_strong": False},
        ]
        for kind in ("daily", "weekly"):
            groups = movement_groups(records)
            self.assertEqual(groups["comparison_date"], "2026-12-16")
            self.assertEqual([r["symbol"] for r in groups["entrants"]], ["A"])
            self.assertEqual([r["symbol"] for r in groups["exits"]], ["C"])
            self.assertEqual([r["symbol"] for r in groups["strong"]], ["B"])
            self.assertEqual([r["symbol"] for r in groups["improvers"]], ["A"])
            self.assertEqual([r["symbol"] for r in groups["decliners"]], ["C", "B"])
            self.assertEqual(movement_display_rows(groups["improvers"])[0],
                             {"Symbol": "A", "Previous": 24, "Current": 3, "Change": "↑ 21"})

    def test_quality_gaps_and_historical_date_do_not_zero_fill(self):
        rows = [{"symbol": "A", "overall_rank": 1, "last_unresolved_action": None},
                {"symbol": "B", "overall_rank": None, "unranked_reason": "insufficient_warmup",
                 "quality_flags": "pre-reset unresolved action"}]
        refresh = {"coverage": {"ohlcv": {"latest": "2026-12-17"},
                                "latest_membership_coverage": {"stored_members": 2,
                                                               "eq_price": 1, "delivery": 0},
                                "isin_changes_after_base": 1},
                   "last_run": {"warnings": ["missing ex-date"], "issues": ["price gap"]},
                   "missing_symbols": [{"date": "2026-12-17", "symbol": "B", "reason": "no price row"}],
                   "isin_changes": [{"date": "2026-12-10", "symbol": "A"}]}
        current = quality_summary(rows, refresh, "2026-12-17")
        self.assertEqual((current["missing_prices"], current["missing_delivery"]), (1, 1))
        self.assertEqual(current["unresolved_actions"], 1)
        self.assertEqual(len(current["unranked"]), 1)
        self.assertEqual(len(current["warnings"]), 2)
        self.assertEqual(len(current["missing_symbols"]), 1)
        historical = quality_summary(rows, refresh, "2026-10-30")
        self.assertIsNone(historical["missing_prices"])
        self.assertIsNone(historical["missing_delivery"])
        self.assertIsNone(historical["isin_changes"])

    def test_refresh_metadata_reads_existing_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder) / "data" / "refresh"
            base.mkdir(parents=True)
            (base / "missing_symbols.csv").write_text("date,symbol,reason\n2026-12-17,A,no price row\n")
            (base / "isin_changes.csv").write_text("date,symbol\n2026-12-10,B\n")
            metadata = refresh_metadata(Path(folder))
            self.assertEqual(metadata["missing_symbols"][0]["symbol"], "A")
            self.assertEqual(metadata["isin_changes"][0]["symbol"], "B")
            self.assertFalse(metadata["running"])


if __name__ == "__main__":
    unittest.main()
