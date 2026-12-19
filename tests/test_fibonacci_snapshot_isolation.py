"""Regression tests for fibonacci_engine._snapshot_inputs SQL isolation (SQLite-backed)."""
from __future__ import annotations

import sqlite3
import unittest

import fibonacci_engine as fe


def _make_db() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.execute("""CREATE TABLE symbol_history (
        symbol TEXT, isin TEXT, valid_from TEXT, valid_to TEXT)""")
    con.execute("""CREATE TABLE latest_prices (
        symbol TEXT, isin TEXT, series TEXT, date TEXT,
        open REAL, high REAL, low REAL, close REAL, volume REAL, source TEXT)""")
    con.execute("""CREATE TABLE latest_actions (
        symbol TEXT, isin TEXT, ex_date TEXT, type TEXT,
        ratio_num REAL, ratio_den REAL, face_value_from REAL, face_value_to REAL, source TEXT)""")
    con.execute("""CREATE TABLE market_indices (
        index_name TEXT, date TEXT, close REAL)""")
    return con


def _add_bar(con, symbol, isin, day, price, series="EQ", source="tej"):
    con.execute(
        "INSERT INTO latest_prices VALUES (?,?,?,?,?,?,?,?,?,?)",
        (symbol, isin, series, day, price, price + 1, price - 1, price, 1000.0, source),
    )


class TestFibonacciSnapshotInputsIsolation(unittest.TestCase):
    def test_unrelated_stocks_with_overlapping_null_isin_bars_stay_isolated(self):
        con = _make_db()
        # ALPHA (ISIN_A): clean on d1, d3; NULL on d2
        _add_bar(con, "ALPHA", "ISIN_A", "2025-01-01", 100.0)
        _add_bar(con, "ALPHA", None, "2025-01-02", 9999.0)
        _add_bar(con, "ALPHA", "ISIN_A", "2025-01-03", 105.0)
        # BETA (ISIN_B): clean on d1, d2, d3 (NO NULL on BETA)
        _add_bar(con, "BETA", "ISIN_B", "2025-01-01", 200.0)
        _add_bar(con, "BETA", "ISIN_B", "2025-01-02", 202.0)
        _add_bar(con, "BETA", "ISIN_B", "2025-01-03", 204.0)
        # GAMMA (ISIN_C): NULL on d1, d2 (overlapping ALPHA's NULL), clean on d3
        _add_bar(con, "GAMMA", None, "2025-01-01", 7777.0)
        _add_bar(con, "GAMMA", None, "2025-01-02", 8888.0)
        _add_bar(con, "GAMMA", "ISIN_C", "2025-01-03", 300.0)
        # UNLISTED_OTHER: NULL on d2 (not in wanted at all)
        _add_bar(con, "OTHER", None, "2025-01-02", 5555.0)

        selected = [
            {"symbol": "ALPHA", "isin": "ISIN_A", "eligible": True},
            {"symbol": "BETA", "isin": "ISIN_B", "eligible": True},
            {"symbol": "GAMMA", "isin": "ISIN_C", "eligible": True},
        ]
        prices, _, _ = fe._snapshot_inputs("2025-01-03", selected, con)

        # ALPHA resets after its own NULL on d2 -> only d3 retained
        self.assertEqual([(r["symbol"], r["isin"], r["date"]) for r in prices["ALPHA"]],
                         [("ALPHA", "ISIN_A", "2025-01-03")])
        # BETA is completely unaffected by ALPHA/GAMMA/OTHER NULL bars on d2
        self.assertEqual([(r["symbol"], r["isin"], r["date"]) for r in prices["BETA"]],
                         [("BETA", "ISIN_B", "2025-01-01"),
                          ("BETA", "ISIN_B", "2025-01-02"),
                          ("BETA", "ISIN_B", "2025-01-03")])
        # GAMMA excludes its own leading NULLs -> only d3 retained
        self.assertEqual([(r["symbol"], r["isin"], r["date"]) for r in prices["GAMMA"]],
                         [("GAMMA", "ISIN_C", "2025-01-03")])

    def test_different_isin_sandwich_resets_and_never_blends(self):
        con = _make_db()
        _add_bar(con, "SAND", "ISIN_A", "2025-01-01", 100.0)
        _add_bar(con, "SAND", "ISIN_OTHER", "2025-01-02", 500.0)
        _add_bar(con, "SAND", "ISIN_A", "2025-01-03", 110.0)

        prices, _, _ = fe._snapshot_inputs(
            "2025-01-03", [{"symbol": "SAND", "isin": "ISIN_A", "eligible": True}], con
        )
        self.assertEqual([(r["isin"], r["date"]) for r in prices["SAND"]], [("ISIN_A", "2025-01-03")])

    def test_legitimate_renamed_symbol_continuity_and_overlapping_intervals(self):
        con = _make_db()
        # Two overlapping intervals for OLDCO -> should not cause duplicate_alias_date
        con.execute("INSERT INTO symbol_history VALUES ('OLDCO','ISIN_R','2024-01-01','2025-01-02')")
        con.execute("INSERT INTO symbol_history VALUES ('OLDCO','ISIN_R','2025-01-01','2025-01-02')")
        _add_bar(con, "OLDCO", "ISIN_R", "2025-01-01", 100.0)
        _add_bar(con, "OLDCO", "ISIN_R", "2025-01-02", 102.0)
        _add_bar(con, "NEWCO", "ISIN_R", "2025-01-03", 104.0)
        # Actions: valid matching ISIN, NULL ISIN (must be excluded), wrong ISIN (must be excluded)
        con.execute("INSERT INTO latest_actions VALUES ('OLDCO','ISIN_R','2025-01-02','split',NULL,NULL,10,5,'nse')")
        con.execute("INSERT INTO latest_actions VALUES ('NEWCO',NULL,'2025-01-03','bonus',1,1,NULL,NULL,'nse')")
        con.execute("INSERT INTO latest_actions VALUES ('NEWCO','ISIN_X','2025-01-03','split',NULL,NULL,10,5,'nse')")

        selected = [{"symbol": "NEWCO", "isin": "ISIN_R", "history_symbols": "NEWCO | OLDCO", "eligible": True}]
        prices, actions, _ = fe._snapshot_inputs("2025-01-03", selected, con)
        self.assertEqual([(r["symbol"], r["date"]) for r in prices["NEWCO"]],
                         [("OLDCO", "2025-01-01"), ("OLDCO", "2025-01-02"), ("NEWCO", "2025-01-03")])
        self.assertEqual(len(actions["NEWCO"]), 1)
        self.assertEqual(actions["NEWCO"][0]["ex_date"], "2025-01-02")

    def test_renamed_symbol_with_interior_null_resets(self):
        con = _make_db()
        con.execute("INSERT INTO symbol_history VALUES ('OLDCO','ISIN_R','2024-01-01','2025-01-02')")
        _add_bar(con, "OLDCO", "ISIN_R", "2025-01-01", 100.0)
        _add_bar(con, "OLDCO", None, "2025-01-02", 500.0)
        _add_bar(con, "NEWCO", "ISIN_R", "2025-01-03", 104.0)

        selected = [{"symbol": "NEWCO", "isin": "ISIN_R", "history_symbols": "NEWCO | OLDCO", "eligible": True}]
        prices, _, _ = fe._snapshot_inputs("2025-01-03", selected, con)
        self.assertEqual([(r["symbol"], r["date"]) for r in prices["NEWCO"]], [("NEWCO", "2025-01-03")])

    def test_duplicate_alias_date_preserved_for_build_snapshot(self):
        con = _make_db()
        con.execute("INSERT INTO symbol_history VALUES ('OLDCO','ISIN_R','2024-01-01','2025-01-05')")
        _add_bar(con, "OLDCO", "ISIN_R", "2025-01-02", 100.0)
        _add_bar(con, "NEWCO", "ISIN_R", "2025-01-02", 100.0)

        selected = [{"symbol": "NEWCO", "isin": "ISIN_R", "history_symbols": "NEWCO | OLDCO", "eligible": True}]
        prices, _, _ = fe._snapshot_inputs("2025-01-02", selected, con)
        self.assertEqual(len(prices["NEWCO"]), 2)
        self.assertNotEqual(len({r["date"] for r in prices["NEWCO"]}), len(prices["NEWCO"]))

    def test_null_isin_target_never_matches_null_isin_symbol_history(self):
        con = _make_db()
        con.execute("INSERT INTO symbol_history VALUES ('ALIAS',NULL,'2024-01-01','2025-01-05')")
        _add_bar(con, "ALIAS", None, "2025-01-01", 100.0)
        _add_bar(con, "TGT", None, "2025-01-02", 200.0)

        selected = [{"symbol": "TGT", "isin": None, "history_symbols": "ALIAS | TGT", "eligible": True}]
        prices, _, _ = fe._snapshot_inputs("2025-01-02", selected, con)
        self.assertEqual(prices["TGT"], [])


if __name__ == "__main__":
    unittest.main()
