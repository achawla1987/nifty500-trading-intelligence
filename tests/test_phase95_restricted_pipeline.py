import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from exchange_sessions import (CalendarStatus, ExchangeSession, SessionCalendar,
                               consecutive_window, session_on, SessionState)
from security_identity import EvidenceRef, IntegrityIssue
from indicators import calculate
from fibonacci_engine import valid_bar
from phase944_working.market_integrity_adapter import ReadOnlyDuckDBMarketSource, VersionedDecisionSidecar
from phase95_staging.v1 import restricted_pipeline as rp


class RestrictedPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.adapter = ReadOnlyDuckDBMarketSource(rp.DB)
        cls.decisions = rp.RestrictedDecisions(VersionedDecisionSidecar(rp.DECISIONS))
        cls.cfg = json.loads((rp.ROOT / "ranking_config.json").read_text())
        cls.day = date(2026, 10, 30)
        cls.calendar = rp.build_calendar(cls.adapter, cls.day)
        cls.benchmarks = rp.benchmark_history(cls.adapter, cls.day)

    @classmethod
    def tearDownClass(cls):
        cls.adapter.close()

    def test_real_source_basis_is_scoped_and_original_provenance_retained(self):
        request = rp.MarketRequest("NSE", "TCS", self.day, rp.datetime(2026, 12, 20, tzinfo=rp.timezone.utc),
                                   rp.KnowledgeMode.CORRECTED_RESEARCH, self.decisions.base.version,
                                   rp.CALENDAR_VERSION)
        source = rp.RestrictedSource(self.adapter, request, self.calendar)
        bars = source.raw_bars(request)
        self.assertTrue(bars)
        self.assertTrue(all(b.declared_basis == rp.PriceBasis.RAW for b in bars))
        self.assertTrue(all("original_source=" in b.source.locator for b in bars))
        context = rp.build_market_context(request, source_repository=source, decision_repository=self.decisions)
        self.assertIsNotNone(context.comparable_prices)
        self.assertEqual(context.comparable_prices.basis.applied_event_ids, frozenset())

    def test_january_exception_and_missing_muhurat_data(self):
        calendar = rp.build_calendar(self.adapter, date(2026, 12, 16))
        self.assertEqual(session_on(calendar, date(2026, 1, 15)).state, SessionState.VERIFIED_CLOSED)
        self.assertEqual(session_on(calendar, date(2026, 11, 8)).state, SessionState.UNKNOWN)

    def test_unapproved_isin_history_resets_and_warmup_is_real(self):
        result, errors = rp.evaluate("ANGELONE", self.day, self.adapter, self.decisions,
                                     self.calendar, self.cfg, self.benchmarks)
        self.assertEqual(result["segment_start"], "2026-02-26")
        self.assertIsNone(result["ranking"])
        self.assertIsNone(result["indicators"]["ema200"])
        self.assertIn("UNAPPROVED_PREDECESSOR_EXCLUDED", {e["issue_code"] for e in errors})
        self.assertEqual(result["applied_event_ids"], [])

    def test_missing_volume_keeps_price_indicators_and_suppresses_volume(self):
        start = date(2025, 1, 1)
        rows = [(start + timedelta(days=i), 100.0 + i, 101.0 + i, 99.0 + i,
                 100.0 + i, None if i == 209 else 1000.0, None) for i in range(210)]
        last = list(calculate(rows))[-1]
        self.assertIsNotNone(last["ema200"])
        self.assertIsNotNone(last["rsi14"])
        self.assertIsNotNone(last["atr14"])
        self.assertIsNotNone(last["nr7"])
        self.assertIsNone(last["relative_volume"])
        self.assertIsNone(last["volume_expansion"])
        self.assertTrue(valid_bar({"open": 100, "high": 101, "low": 99, "close": 100, "volume": None}))

    def test_nr_requires_exact_sessions_but_not_volume(self):
        dates = [date(2025, 1, x) for x in (6, 7, 9, 10)]
        ev = EvidenceRef("calendar-test", "fixture")
        sessions = tuple(ExchangeSession("NSE", d, i+1, "regular", CalendarStatus.VERIFIED, (ev,))
                         for i, d in enumerate(dates))
        cal = SessionCalendar("NSE", "test", dates[-1], sessions, {date(2025, 1, 8): (ev,)}, (), "fixture")
        bars = [SimpleNamespace(bar_id=str(i), date=d, exchange="NSE", series="EQ", symbol="X", isin="IX",
                                open=100, high=101, low=99, close=100, volume=None)
                for i, d in enumerate(dates)]
        key = ("NSE", "EQ", "X", "IX")
        self.assertTrue(hasattr(consecutive_window(cal, bars, end_session=dates[-1], length=4,
                                                   expected_instrument=key), "required_ids"))
        issue = consecutive_window(cal, bars[:-2] + bars[-1:], end_session=dates[-1], length=4,
                                   expected_instrument=key)
        self.assertEqual(issue.code, "MISSING_OR_DUPLICATE_STOCK_BAR")

    def test_event_once_arithmetic_uses_adjusted_bars_without_replay(self):
        start = date(2025, 1, 1)
        raw = [(start + timedelta(days=i), *([100, 101, 99, 100, 1000] if i < 210 else [50, 51, 49, 50, 2000]), None)
               for i in range(220)]
        split = (start + timedelta(days=210), "split", None, None, 10, 5)
        adjusted = [(d, o/2 if i < 210 else o, h/2 if i < 210 else h,
                     l/2 if i < 210 else l, c/2 if i < 210 else c,
                     v*2 if i < 210 else v, delivery)
                    for i, (d, o, h, l, c, v, delivery) in enumerate(raw)]
        expected = list(calculate(raw, (split,)))[-1]
        actual = list(calculate(adjusted))[-1]
        for name in ("ema20", "ema50", "ema200", "rsi14", "atr14", "relative_volume"):
            self.assertAlmostEqual(expected[name], actual[name], places=8)

    def test_ranking_consumes_restricted_daily_indicator(self):
        original = rp.calculate
        baseline, _ = rp.evaluate("TCS", self.day, self.adapter, self.decisions,
                                   self.calendar, self.cfg, self.benchmarks)
        self.assertIsNotNone(baseline["ranking"])

        def changed(rows):
            values = list(original(rows))
            values[-1] = {**values[-1], "rsi14": 0.0}
            return iter(values)

        with mock.patch.object(rp, "calculate", side_effect=changed):
            altered, _ = rp.evaluate("TCS", self.day, self.adapter, self.decisions,
                                      self.calendar, self.cfg, self.benchmarks)
        self.assertNotEqual(baseline["ranking"]["overall_score"], altered["ranking"]["overall_score"])

    def test_fibonacci_cannot_bypass_blocked_context(self):
        blocked = SimpleNamespace(comparable_prices=None, issues=(IntegrityIssue("UNKNOWN_SOURCE_PRICE_BASIS", "blocking"),),
                                  input_fingerprint="blocked")
        with mock.patch.object(rp, "build_market_context", return_value=blocked):
            result, errors = rp.evaluate("TCS", self.day, self.adapter, self.decisions,
                                         self.calendar, self.cfg, self.benchmarks)
        self.assertIsNone(result["fibonacci"])
        self.assertEqual(result["status"], "skipped")
        self.assertIn("UNKNOWN_SOURCE_PRICE_BASIS", {e["issue_code"] for e in errors})

    def test_context_fingerprint_is_deterministic(self):
        a, _ = rp.evaluate("TCS", self.day, self.adapter, self.decisions,
                            self.calendar, self.cfg, self.benchmarks)
        b, _ = rp.evaluate("TCS", self.day, self.adapter, self.decisions,
                            self.calendar, self.cfg, self.benchmarks)
        self.assertEqual(a["context_fingerprint"], b["context_fingerprint"])

    def test_stock_exception_does_not_abort_other_stock(self):
        with tempfile.TemporaryDirectory() as folder:
            def faulty(symbol, *args):
                if symbol == "TCS":
                    raise RuntimeError("synthetic stock failure")
                return {"symbol": symbol, "date": "2026-10-30", "status": "ok",
                        "indicators": {"ema20": 1}, "ranking": None, "fibonacci": None}, []
            with mock.patch.object(rp, "HERE", Path(folder)), mock.patch.object(
                    rp, "production_fingerprint", return_value={"file_count": 0, "sha256_of_paths_and_file_hashes": "test"}), mock.patch.object(
                    rp, "evaluate", side_effect=faulty):
                manifest = rp.run_pilot(days=(self.day,), symbols=("TCS", "INFY"))
            self.assertEqual(manifest["counts"]["evaluations"], 2)
            self.assertEqual(manifest["counts"]["exceptions"], 1)
            self.assertEqual(json.loads((Path(folder)/"pilot_results.json").read_text())[1]["symbol"], "INFY")


if __name__ == "__main__":
    unittest.main()
