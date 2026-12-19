import csv
import io
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import duckdb

from daily_refresh import normalize_actions, official_full, reconcile_verified_split_faces, warning_member_symbols
from import_fyers import import_csv as import_prices
from ranking_history import comparison_dates, generate, movement_rows


class DailyRefreshTests(unittest.TestCase):
    def test_incremental_prices_resume_and_reject_revisions(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "test.duckdb"
            with duckdb.connect(str(db)) as con:
                con.execute("CREATE TABLE prices(date DATE,symbol VARCHAR,series VARCHAR,isin VARCHAR,open DOUBLE,high DOUBLE,low DOUBLE,close DOUBLE,volume BIGINT)")
                con.execute("INSERT INTO prices VALUES ('2026-10-30','ABC','EQ','INE000A01000',10,11,9,10,100)")
            path = Path(folder) / "bars.csv"
            path.write_text("date,symbol,open,high,low,close,volume\n2026-11-02,ABC,10,11,9,10,100\n")
            self.assertEqual(import_prices(path, db_path=db), 1)
            self.assertEqual(import_prices(path, db_path=db), 0)
            with duckdb.connect(str(db), read_only=True) as con:
                self.assertEqual(con.execute("SELECT count(*),min(source) FROM fyers_prices").fetchone(), (1, "FYERS"))
            path.write_text("date,symbol,open,high,low,close,volume\n2026-11-02,ABC,10,11,9,10.5,100\n")
            with self.assertRaisesRegex(ValueError, "reconcile"):
                import_prices(path, db_path=db)
            path.write_text("date,symbol,open,high,low,close,volume\n2026-10-30,ABC,10,11,9,10,100\n")
            with self.assertRaisesRegex(ValueError, "overlap"):
                import_prices(path, db_path=db)

    def test_nse_delivery_dash_is_missing_not_zero(self):
        header = "SYMBOL, SERIES, DATE1, TTL_TRD_QNTY, DELIV_QTY, DELIV_PER\n"
        rows = [f"S{i}, EQ, 02-Nov-2026, 100, 40, 40.00\n" for i in range(1500)]
        rows.append("MISSING, BE, 02-Nov-2026, 100, -, -\n")
        with patch("daily_refresh._request", return_value=(header + "".join(rows)).encode()):
            parsed = official_full(date(2026, 11, 2))
        self.assertEqual(len(parsed), 1500)
        self.assertNotIn("MISSING", {r["symbol"] for r in parsed})

    def test_corporate_action_ratios_and_unverified_notice(self):
        rows = [
            {"SYMBOL": "ABC", "SECURITY": "ABC", "EX_DT": "2026-11-02", "RECORD_DT": "2026-11-03",
             "PURPOSE": "BONUS 1:1", "_source_date": "2026-11-02"},
            {"SYMBOL": "DEF", "SECURITY": "DEF", "EX_DT": "2026-11-03", "RECORD_DT": "2026-11-04",
             "PURPOSE": "FVSPLT FRM RS 10 TO RS 2", "_source_date": "2026-11-03"},
            {"SYMBOL": "OLD", "EX_DT": "", "_source_date": "2026-10-23"},
            {"SYMBOL": "NEW", "EX_DT": "", "_source_date": "2026-11-03"},
        ]
        actions, warnings = normalize_actions(rows, date(2026, 10, 30), date(2026, 11, 3))
        self.assertEqual(actions[0]["ratio_num"], 1)
        self.assertEqual(actions[0]["ratio_den"], 1)
        self.assertEqual(actions[1]["face_value_from"], 10)
        self.assertEqual(actions[1]["face_value_to"], 2)
        self.assertEqual(len(warnings), 1)
        self.assertIn("NEW", warnings[0])

    def test_nse_re_split_notation_and_logged_reconciliation(self):
        notice = {"SYMBOL": "ABC", "SECURITY": "ABC", "EX_DT": "2026-11-05",
                  "RECORD_DT": "2026-11-06", "PURPOSE": "FVSPLT FRM RS 10 TO RE 1",
                  "_source_date": "2026-11-05"}
        actions, warnings = normalize_actions([notice, notice], date(2026, 10, 30),
                                              date(2026, 11, 6))
        self.assertEqual(warnings, [])
        self.assertEqual(len(actions), 1)
        self.assertEqual((actions[0]["face_value_from"], actions[0]["face_value_to"]), (10, 1))
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "test.duckdb"
            with duckdb.connect(str(db)) as con:
                con.execute("""CREATE TABLE export_actions
                    (symbol VARCHAR, ex_date DATE, type VARCHAR, raw_subject VARCHAR,
                     face_value_from DOUBLE, face_value_to DOUBLE, source VARCHAR)""")
                con.execute("INSERT INTO export_actions VALUES ('ABC','2026-11-05','split',?,NULL,NULL,?)",
                            [notice["PURPOSE"], "NSE PR corporate-action archive"])
            self.assertEqual(len(reconcile_verified_split_faces(actions, db)), 1)
            self.assertEqual(reconcile_verified_split_faces(actions, db), [])
            with duckdb.connect(str(db), read_only=True) as con:
                self.assertEqual(con.execute("SELECT face_value_from,face_value_to FROM export_actions").fetchone(),
                                 (10, 1))

    def test_action_warning_checks_stored_membership(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "test.duckdb"
            with duckdb.connect(str(db)) as con:
                con.execute("CREATE TABLE membership(symbol VARCHAR)")
                con.execute("INSERT INTO membership VALUES ('ABC')")
            self.assertEqual(warning_member_symbols(["Missing ex-date in new PR notice for ABC",
                                                      "Unparsed split ratio XYZ 2026-11-05: ..."], db), ["ABC"])

    def test_previous_session_week_and_movement(self):
        self.assertEqual(comparison_dates("2026-11-10", ["2026-10-30", "2026-11-06", "2026-11-09"]),
                         ("2026-11-09", "2026-11-06"))
        current = {"A": {"rank": 1, "score": 90}, "B": {"rank": 30, "score": 60}}
        previous = {"A": {"rank": 22, "score": 70}, "B": {"rank": 18, "score": 65}}
        movement = {r["symbol"]: r for r in movement_rows(current, previous, "2026-11-10",
                                                           "2026-11-09", "previous_session")}
        self.assertEqual(movement["A"]["rank_change"], 21)
        self.assertTrue(movement["A"]["top20_entrant"])
        self.assertTrue(movement["B"]["top20_exit"])
        self.assertTrue(movement["B"]["losing_rank"])

    def test_existing_ranking_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / "data" / "ranking_history" / "2026-11-02"
            target.mkdir(parents=True)
            (target / "all_stocks.parquet").write_bytes(b"preserved")
            self.assertEqual(generate("2026-11-02", root=root)["status"], "existing_immutable")
            self.assertEqual((target / "all_stocks.parquet").read_bytes(), b"preserved")
