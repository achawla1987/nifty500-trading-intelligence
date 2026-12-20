"""Regression tests for Phase 9.1 (V5) critical data and ranking integrity fixes."""
from __future__ import annotations

import csv
import inspect
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import build_indicators as bi
import discovery_data as dd
import discovery_ui as ui
import fibonacci_engine as fe
import indicators as ind
import multi_timeframe as mt
import ranking_history as rh
import ranking_quality as rq
import stock_ranking as sr


def _bar(day: date, price: float, volume: float = 1000.0, delivery: float | None = 50.0):
    return (day, price, price + 1.0, price - 1.0, price, volume, delivery)


def _bar_dict(day: date, price: float, isin: str | None, volume: float = 1000.0, symbol: str = "SYM"):
    return {"symbol": symbol, "date": day, "open": price, "high": price + 1.0, "low": price - 1.0,
            "close": price, "volume": volume, "delivery_pct": 50.0, "isin": isin}


class TestCorporateActions(unittest.TestCase):
    def test_split_on_missing_ex_date_applied_once_on_first_subsequent_bar(self):
        start = date(2026, 1, 1)
        rows = [_bar(start + timedelta(days=i), 100.0, 1000.0) for i in range(25)]
        ex_date = start + timedelta(days=25)
        rows.append(_bar(start + timedelta(days=26), 50.0, 2000.0))
        rows.append(_bar(start + timedelta(days=27), 50.0, 2000.0))

        out = list(ind.calculate(rows, [(ex_date, "split", None, None, 10, 5)]))
        self.assertAlmostEqual(out[24]["ema20"], 100.0, places=6)
        self.assertAlmostEqual(out[25]["ema20"], 50.0, places=6)
        self.assertAlmostEqual(out[25]["relative_volume"], 1.0, places=6)
        self.assertAlmostEqual(out[26]["ema20"], 50.0, places=6)
        self.assertFalse(out[26]["unresolved_action"])

    def test_bonus_on_missing_ex_date(self):
        start = date(2026, 2, 1)
        rows = [_bar(start + timedelta(days=i), 200.0, 1000.0) for i in range(20)]
        ex_date = start + timedelta(days=20)
        rows.append(_bar(start + timedelta(days=22), 100.0, 2000.0))
        out = list(ind.calculate(rows, [(ex_date, "bonus", 1, 1, None, None)]))
        self.assertAlmostEqual(out[19]["ema20"], 200.0, places=6)
        self.assertAlmostEqual(out[20]["ema20"], 100.0, places=6)

    def test_multiple_unsorted_actions_across_missing_days(self):
        start = date(2026, 3, 1)
        rows = [_bar(start + timedelta(days=i), 400.0, 1000.0) for i in range(20)]
        rows.append(_bar(start + timedelta(days=23), 100.0, 4000.0))
        actions = [
            (start + timedelta(days=21), "bonus", 1, 1, None, None),
            (start + timedelta(days=20), "split", None, None, 10, 5),
        ]
        out = list(ind.calculate(rows, actions))
        self.assertAlmostEqual(out[-1]["ema20"], 100.0, places=6)

    def test_action_strictly_before_first_bar_is_ignored(self):
        start = date(2026, 4, 10)
        rows = [_bar(start + timedelta(days=i), 100.0) for i in range(5)]
        out = list(ind.calculate(rows, [(date(2026, 4, 1), "demerger", None, None, None, None)]))
        self.assertFalse(any(r["unresolved_action"] for r in out))

    def test_unresolved_action_on_missing_bar_flags_subsequent_bar(self):
        start = date(2026, 5, 1)
        rows = [_bar(start, 100.0), _bar(start + timedelta(days=3), 100.0)]
        out = list(ind.calculate(rows, [(start + timedelta(days=1), "demerger", None, None, None, None)]))
        self.assertFalse(out[0]["unresolved_action"])
        self.assertTrue(out[1]["unresolved_action"])

    def test_matches_multi_timeframe_adjusted_bars(self):
        start = date(2026, 6, 1)
        raw_dicts = [{"date": start + timedelta(days=i), "open": 100.0 + i, "high": 102.0 + i,
                      "low": 99.0 + i, "close": 101.0 + i, "volume": 1000.0} for i in range(22)]
        ex_date = start + timedelta(days=22)
        raw_dicts.append({"date": start + timedelta(days=24), "open": 62.0, "high": 64.0,
                          "low": 61.0, "close": 63.0, "volume": 2000.0})
        adjusted, _ = mt.adjusted_bars(raw_dicts, [{"ex_date": ex_date, "type": "split",
                                                    "face_value_from": 10, "face_value_to": 5}])
        adj_ema = mt.ema_series([r["close"] for r in adjusted], 20)[-1]
        ind_rows = [(r["date"], r["open"], r["high"], r["low"], r["close"], r["volume"], None) for r in raw_dicts]
        ind_ema = list(ind.calculate(ind_rows, [(ex_date, "split", None, None, 10, 5)]))[-1]["ema20"]
        self.assertAlmostEqual(ind_ema, adj_ema, places=6)


class TestStrictIsinResetAndQuarantine(unittest.TestCase):
    def test_single_null_bar_between_same_isin_resets_all_indicators(self):
        start = date(2024, 1, 1)
        rows = [_bar(start + timedelta(days=i), 100.0 + (i % 5), 1000.0, 50.0) + ("ISIN_A",) for i in range(210)]
        rows.append(_bar(start + timedelta(days=210), 9999.0, 5000.0, 80.0) + (None,))
        rows.append(_bar(start + timedelta(days=211), 102.0, 1000.0, 50.0) + ("ISIN_A",))

        review = []
        out = list(bi.calculate_by_isin(rows, review_flags=review, symbol="ONEGAP"))
        self.assertEqual(len(out), 211)
        after = out[210]
        self.assertEqual(after["history_count"], 1)
        for field in ("ema20", "ema50", "ema200", "rsi14", "atr14", "adr5", "adr10", "adr20",
                      "nr4", "nr7", "bb_width", "bb_squeeze", "relative_volume",
                      "volume_expansion", "delivery_trend"):
            self.assertIsNone(after[field], f"Expected {field} to reset to None")

    def test_nr4_and_nr7_rewarm_independently_after_null_gap(self):
        start = date(2025, 1, 1)
        rows = (
            [(start + timedelta(days=i), 100.0, 120.0, 80.0, 100.0, 1000.0, 50.0, "ISIN_A") for i in range(10)]
            + [_bar(start + timedelta(days=10), 100.0) + (None,)]
            + [_bar(start + timedelta(days=11 + j), 100.0) + ("ISIN_A",) for j in range(7)]
        )
        resumed = list(bi.calculate_by_isin(rows, symbol="NRCHECK"))[10:]
        for idx in (0, 1, 2):
            self.assertIsNone(resumed[idx]["nr4"])
            self.assertIsNone(resumed[idx]["nr7"])
        self.assertIsNotNone(resumed[3]["nr4"])
        self.assertIsNone(resumed[5]["nr7"])
        self.assertIsNotNone(resumed[6]["nr7"])

    def test_single_and_multi_isin_null_actions_uniformly_quarantined(self):
        start = date(2025, 5, 1)
        rows = [_bar(start + timedelta(days=i), 100.0) + ("ISIN_ONLY",) for i in range(20)]
        rows.append(_bar(start + timedelta(days=22), 50.0) + ("ISIN_ONLY",))
        actions = [(start + timedelta(days=21), "split", None, None, 10, 5, None)]
        quarantine = []
        out = list(bi.calculate_by_isin(rows, actions=actions, quarantine_log=quarantine, symbol="SINGLE"))
        self.assertGreater(out[-1]["ema20"], 90.0)
        self.assertEqual(quarantine, [{
            "symbol": "SINGLE",
            "ex_date": start + timedelta(days=21),
            "action_type": "split",
            "reason": "null_isin_corporate_action_quarantined",
        }])


class TestV4AndV5Fixes(unittest.TestCase):
    def test_persistent_audit_csv_and_checkpoint_crash_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            manifest_path = out_dir / "manifest.json"
            manifest = {}
            review_flags = [
                {"symbol": "SYM_A", "date": "2025-01-01", "record_type": "price_bar",
                 "reason": "excluded_null_isin_bar", "detail": "null"},
            ]
            quarantine_log = [
                {"symbol": "SYM_A", "ex_date": "2025-01-02", "action_type": "split",
                 "reason": "null_isin_corporate_action_quarantined"},
            ]
            processed = {"SYM_A"}
            manifest["SYM_A"] = "digest_a_v1"

            # Checkpoint flush writes audit CSVs BEFORE manifest.json and clears buffers
            bi._flush_checkpoint(out_dir, manifest_path, manifest, review_flags, quarantine_log, processed)
            self.assertEqual(review_flags, [])
            self.assertEqual(quarantine_log, [])
            self.assertEqual(processed, set())
            self.assertEqual(json.loads(manifest_path.read_text(encoding="utf8")), {"SYM_A": "digest_a_v1"})

            # Simulate crash while processing SYM_B (before next checkpoint): buffers lost, manifest only has SYM_A
            # Resume run: SYM_A is skipped (in manifest), SYM_B is processed cleanly with its own quarantine row
            resumed_manifest = json.loads(manifest_path.read_text(encoding="utf8"))
            resumed_manifest["SYM_B"] = "digest_b_v1"
            resumed_q = [
                {"symbol": "SYM_B", "ex_date": "2025-02-01", "action_type": "bonus",
                 "reason": "null_isin_corporate_action_quarantined"},
                {"symbol": "SYM_B", "ex_date": "2025-02-01", "action_type": "bonus",
                 "reason": "null_isin_corporate_action_quarantined"},
            ]
            bi._flush_checkpoint(out_dir, manifest_path, resumed_manifest, [], resumed_q, {"SYM_B"})

            with (out_dir / "quarantined_null_isin_actions.csv").open(encoding="utf8") as f:
                rows = list(csv.DictReader(f))
            # SYM_A preserved across crash, SYM_B added and deduplicated
            self.assertEqual([r["symbol"] for r in rows], ["SYM_A", "SYM_B"])

            # Subsequent correction of SYM_A clears SYM_A's row while keeping SYM_B
            bi._flush_checkpoint(out_dir, manifest_path, resumed_manifest, [], [], {"SYM_A"})
            with (out_dir / "quarantined_null_isin_actions.csv").open(encoding="utf8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([r["symbol"] for r in rows], ["SYM_B"])

    def test_stock_details_isin_sandwich_and_null_isin_warning(self):
        start = date(2025, 6, 1)
        # Intervening ISIN_B between ISIN_A segments
        raw = [
            _bar_dict(start, 100.0, "ISIN_A", symbol="SAND"),
            _bar_dict(start + timedelta(days=1), 500.0, "ISIN_B", symbol="SAND"),
            _bar_dict(start + timedelta(days=2), 110.0, "ISIN_A", symbol="SAND"),
        ]
        clean_raw, _, _, _ = dd.filter_chart_inputs(raw, [], "ISIN_A", symbol="SAND")
        self.assertEqual([r["date"] for r in clean_raw], [start + timedelta(days=2)])

        # Verify SQL in stock_detail no longer hides intervening different ISINs
        src = inspect.getsource(dd.stock_detail)
        self.assertNotIn("AND (p.isin=? OR p.isin IS NULL)", src)
        self.assertIn("review_flags=bridge_review", src)

    def test_fibonacci_snapshot_inputs_excludes_null_and_resets_on_gap(self):
        class FakeCursor:
            def __init__(self, cols, rows):
                self.description = [(c,) for c in cols]
                self._rows = list(rows)
                self._idx = 0
            def fetchall(self):
                return self._rows
            def fetchmany(self, n):
                if self._idx >= len(self._rows):
                    return []
                chunk = self._rows[self._idx:self._idx + n]
                self._idx += n
                return chunk

        d1, d2, d3 = date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3)

        class FakeCon:
            def __init__(self):
                self.wanted = []
            def execute(self, sql, params=None):
                s = " ".join(sql.split())
                if "FROM symbol_history" in s:
                    return FakeCursor(["symbol", "isin", "valid_from", "valid_to"], [])
                if "FROM wanted w JOIN latest_prices" in s:
                    return FakeCursor(
                        ["target", "symbol", "isin", "date", "open", "high", "low", "close", "volume", "source"],
                        [
                            ("SYM", "SYM", "ISIN_A", d1, 100, 101, 99, 100, 1000, "src"),
                            ("SYM", "SYM", None, d2, 999, 1000, 998, 999, 1000, "src"),
                            ("SYM", "SYM", "ISIN_A", d3, 105, 106, 104, 105, 1000, "src"),
                        ],
                    )
                if "FROM wanted w JOIN latest_actions" in s:
                    return FakeCursor(["target", "ex_date", "type", "ratio_num", "ratio_den", "face_value_from", "face_value_to", "source"], [])
                if "FROM market_indices" in s or "UNION SELECT date" in s:
                    return FakeCursor(["date"], [(d1,), (d2,), (d3,)])
                return FakeCursor([], [])
            def executemany(self, sql, rows):
                self.wanted.extend(rows)

        prices, actions, _ = fe._snapshot_inputs("2025-01-03", [{"symbol": "SYM", "isin": "ISIN_A", "eligible": True}], FakeCon())
        # NULL bar on d2 excluded and triggers reset -> only d3 retained
        self.assertEqual([r["date"] for r in prices["SYM"]], [d3])
        self.assertTrue(all(r["isin"] == "ISIN_A" for r in prices["SYM"]))

    def test_fibonacci_analyze_asof_uses_select_isin_segment_and_quarantine(self):
        src_asof = inspect.getsource(fe.analyze_asof)
        src_snap = inspect.getsource(fe._snapshot_inputs)
        self.assertIn("select_isin_segment", src_asof)
        self.assertIn("quarantine_null_isin_actions", src_asof)
        self.assertIn("select_isin_segment", src_snap)
        self.assertNotIn("OR a.isin IS NULL", src_snap)

    def test_recompute_status_labels_and_backward_compatibility(self):
        start = date(2025, 1, 1)
        short_raw = [{"date": start + timedelta(days=i), "open": 100.0, "high": 101.0,
                      "low": 99.0, "close": 100.0, "volume": 1000.0} for i in range(10)]
        stored = {"close": 100.0, "ema200": 95.0, "unresolved_action": False}

        # Default (recompute_reason=None) preserves backward-compatible isin_bridge_* label
        _, u_def, q_def = rq.prepare_stock(short_raw, [], stored, start + timedelta(days=9), force_recompute=True)
        self.assertIsNone(u_def)
        self.assertEqual(q_def["status"], "isin_bridge_insufficient_warmup")

        # Action quarantine / ISIN filter / integrity filter use distinct labels
        _, _, q_aq = rq.prepare_stock(short_raw, [], stored, start + timedelta(days=9),
                                      force_recompute=True, recompute_reason="action_quarantine")
        self.assertEqual(q_aq["status"], "action_quarantine_insufficient_warmup")

        _, _, q_if = rq.prepare_stock(short_raw, [], stored, start + timedelta(days=9),
                                      force_recompute=True, recompute_reason="isin_filter")
        self.assertEqual(q_if["status"], "isin_filter_insufficient_warmup")

        # Sufficient 300-bar history -> *_recomputed
        long_raw = [{"date": start + timedelta(days=i), "open": 100.0 + i * 0.1, "high": 101.0 + i * 0.1,
                     "low": 99.0 + i * 0.1, "close": 100.0 + i * 0.1, "volume": 1000.0} for i in range(300)]
        _, u_ok, q_ok = rq.prepare_stock(long_raw, [], stored, start + timedelta(days=299),
                                         min_clean_bars=253, min_complete_weeks=40,
                                         force_recompute=True, recompute_reason="action_quarantine")
        self.assertIsNotNone(u_ok)
        self.assertEqual(q_ok["status"], "action_quarantine_recomputed")

    def test_isin_history_bridge_detects_interior_null_gap(self):
        class FakeCursor:
            def __init__(self, rows):
                self._rows = rows
                self.description = [(c,) for c in ("symbol", "isin", "date", "open", "high", "low", "close", "volume", "delivery_pct")]
            def fetchall(self):
                return self._rows

        class FakeCon:
            def __init__(self, rows):
                self._rows = rows
            def execute(self, sql, params):
                return FakeCursor(self._rows)

        d1, d2, d3 = date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3)
        clean_rows = [
            ("OLD", "ISIN_A", d1, 100, 101, 99, 100, 1000, 50.0),
            ("NEW", "ISIN_A", d2, 101, 102, 100, 101, 1000, 50.0),
        ]
        bridged, aliases = sr.isin_history_bridge(FakeCon(clean_rows), "ISIN_A", "NEW", "2025-01-02")
        self.assertEqual(len(bridged), 2)
        self.assertEqual(aliases, ["NEW", "OLD"])

        gap_rows = [
            ("OLD", "ISIN_A", d1, 100, 101, 99, 100, 1000, 50.0),
            ("OLD", None, d2, 500, 501, 499, 500, 1000, 50.0),
            ("NEW", "ISIN_A", d3, 102, 103, 101, 102, 1000, 50.0),
        ]
        review = []
        bridged_gap, aliases_gap = sr.isin_history_bridge(FakeCon(gap_rows), "ISIN_A", "NEW", "2025-01-03", review_flags=review)
        self.assertEqual(bridged_gap, [])
        self.assertEqual(aliases_gap, [])
        self.assertIn("null_isin_gap_full_reset", [r["reason"] for r in review])

    def test_rank_stocks_forces_recompute_and_flags_unranked_on_quarantine(self):
        d1 = date(2025, 1, 1)
        class FakeCursor:
            def __init__(self, cols, rows):
                self.description = [(c,) for c in cols]
                self._rows = list(rows)
                self._idx = 0
            def fetchone(self):
                return self._rows[0] if self._rows else None
            def fetchall(self):
                return self._rows
            def fetchmany(self, n):
                if self._idx >= len(self._rows):
                    return []
                chunk = self._rows[self._idx:self._idx + n]
                self._idx += n
                return chunk

        class FakeCon:
            def execute(self, sql, params=None):
                s = " ".join(sql.split())
                if s.startswith("SELECT 1 FROM latest_prices"):
                    return FakeCursor(["x"], [(1,)])
                if "FROM membership" in s and "latest_prices" not in s:
                    return FakeCursor(["symbol"], [("SYM1",)])
                if "JOIN indicator_history" in s:
                    return FakeCursor(["symbol", "isin", "date", "close", "ema200", "unresolved_action"],
                                      [("SYM1", "ISIN_1", d1, 100.0, 95.0, False)])
                if "LEFT JOIN latest_delivery" in s:
                    return FakeCursor(["symbol", "isin", "date", "open", "high", "low", "close", "volume", "delivery_pct"],
                                      [("SYM1", "ISIN_1", d1, 100.0, 101.0, 99.0, 100.0, 1000.0, 50.0)])
                if "FROM latest_actions" in s:
                    return FakeCursor(["symbol", "isin", "ex_date", "type", "ratio_num", "ratio_den", "face_value_from", "face_value_to"],
                                      [("SYM1", None, d1, "split", None, None, 10, 5)])
                if "FROM market_indices" in s or "FROM industry_snapshots" in s:
                    return FakeCursor(["a", "b", "c"], [])
                return FakeCursor([], [])

        seen = []
        def fake_prepare(raw, actions, stored, asof, min_bars, min_weeks, force_recompute=False, recompute_reason=None):
            seen.append((force_recompute, recompute_reason))
            return raw, None, {"status": f"{recompute_reason}_insufficient_warmup", "last_unresolved_action": None,
                               "clean_sessions": len(raw), "clean_complete_weeks": 0}

        qlog = []
        with mock.patch.object(sr, "load_mapping", return_value={}), \
             mock.patch.object(sr, "prepare_stock", side_effect=fake_prepare):
            res = sr.rank_stocks("2025-01-01", FakeCon(), {"minimum_clean_sessions": 253, "minimum_completed_weeks": 40}, quarantine_log=qlog, universe_query="membership")

        self.assertEqual(seen, [(True, "action_quarantine")])
        self.assertEqual(len(qlog), 1)
        self.assertIn("quarantined 1 NULL-ISIN corporate actions; review required", res[0]["quality_flags"])
        self.assertEqual(res[0]["unranked_reason"], "action_quarantine_insufficient_warmup")


class TestRankingMovement(unittest.TestCase):
    def test_new_fields_appended_at_end_of_csv_schema(self):
        src = inspect.getsource(rh._write_movement)
        self.assertIn('"consistently_strong", "newly_emerging",\n              "newly_ranked", "no_comparison"', src)

    def test_missing_comparison_snapshot_marks_no_comparison(self):
        cur = {f"S{i}": {"rank": i, "score": 100.0 - i} for i in range(1, 26)}
        rows = rh.movement_rows(cur, {}, "2026-12-17", None, "previous_session")
        self.assertTrue(all(r["no_comparison"] for r in rows))
        self.assertFalse(any(r["top20_entrant"] for r in rows))
        groups = ui.movement_groups(rows)
        self.assertFalse(groups["comparison_available"])
        self.assertEqual(groups["entrants"], [])

    def test_distinguishes_entrants_newly_ranked_and_decliners(self):
        cur = {"CLIMBER": {"rank": 15, "score": 80.0}, "IPO_NEW": {"rank": 10, "score": 85.0},
               "STEADY": {"rank": 5, "score": 90.0}, "BERGEPAINT": {"rank": 459, "score": 20.0},
               "DROPPED": {"rank": 25, "score": 70.0}}
        prev = {"CLIMBER": {"rank": 28, "score": 72.0}, "STEADY": {"rank": 6, "score": 89.0},
                "BERGEPAINT": {"rank": 337, "score": 40.0}, "DROPPED": {"rank": 18, "score": 78.0}}
        rows = rh.movement_rows(cur, prev, "2026-12-17", "2026-12-16", "previous_session")
        by_sym = {r["symbol"]: r for r in rows}
        self.assertTrue(by_sym["CLIMBER"]["top20_entrant"])
        self.assertTrue(by_sym["IPO_NEW"]["newly_ranked"])
        self.assertEqual(by_sym["BERGEPAINT"]["rank_change"], -122)
        groups = ui.movement_groups(rows)
        self.assertEqual([r["symbol"] for r in groups["entrants"]], ["CLIMBER"])
        self.assertEqual([r["symbol"] for r in groups["newly_ranked"]], ["IPO_NEW"])


if __name__ == "__main__":
    unittest.main()
