"""Phase 9.4.3D synthetic hygiene regressions; no market evidence adjudication."""

import unittest
from dataclasses import replace
from datetime import date
from decimal import Decimal

from tests.test_market_integrity_resolvers import bar, calendar, ev, interval, request, stamp
from tests.test_market_integrity_phase943c import Decisions, Source, context
from market_context import CalculationKind, DeliveryObservation, ImpactDisposition, impact_for
from security_identity import (DecisionStatus, IdentityRelationship, LineageDecision,
                               resolve_identity)


RENAME = date(2025, 1, 8)
ASOF = date(2025, 1, 9)


def rename_decision():
    return LineageDecision("rename", "ISIN1", "ISIN1", "OLDCO", "NEWCO", RENAME,
                           IdentityRelationship.SAME_ISIN_SYMBOL_RENAME,
                           DecisionStatus.VERIFIED, stamp(date(2025, 1, 7)),
                           (ev("rename-evidence"),), "v1", "synthetic rename")


class Phase943DHygieneTests(unittest.TestCase):
    def test_c1_probe_1b_predecessor_symbol_cross_isin_overlap_blocks(self):
        rows = (interval("OLDCO", "ISIN1", date(2025, 1, 6), RENAME),
                interval("NEWCO", "ISIN1", RENAME),
                interval("OLDCO", "ISIN2", date(2025, 1, 7), ASOF))
        result = resolve_identity(rows, (rename_decision(),), request=request("NEWCO"))
        self.assertEqual(result.status, DecisionStatus.UNRESOLVED)
        self.assertIn("OVERLAPPING_IDENTITY_INTERVALS", {i.code for i in result.issues})
        self.assertTrue(any(i.severity == "blocking" for i in result.issues))

    def test_c1_valid_rename_and_nonoverlapping_symbol_reuse_remain_valid(self):
        base = (interval("OLDCO", "ISIN1", date(2025, 1, 6), RENAME),
                interval("NEWCO", "ISIN1", RENAME))
        for extra in ((), (interval("OLDCO", "ISIN2", date(2025, 1, 2), date(2025, 1, 6)),),
                      (interval("OTHER", "ISIN2", date(2025, 1, 7), ASOF),)):
            with self.subTest(extra=extra):
                result = resolve_identity(base + extra, (rename_decision(),), request=request("NEWCO"))
                self.assertEqual(result.status, DecisionStatus.VERIFIED)
                self.assertEqual({r.isin for r in result.intervals}, {"ISIN1"})
                self.assertFalse(any(i.severity == "blocking" for i in result.issues))

    def test_c2_empty_prices_and_delivery_cannot_return_normal(self):
        result = context(Source(bars=(), delivery={}), Decisions(basis=False))
        impact = impact_for(result, kind=CalculationKind.INDICATOR,
                            field_names=("delivery_trend",), window_start=ASOF, window_end=ASOF)
        self.assertEqual(impact.disposition, ImpactDisposition.UNAVAILABLE)
        self.assertIn("MISSING_DELIVERY", impact.issue_codes)
        self.assertIn("delivery_trend", impact.field_names)

    def test_c2_delivery_window_coverage_and_independent_evidence(self):
        observations = {ASOF: DeliveryObservation(Decimal(45), ev("delivery"))}
        no_prices = context(Source(bars=(), delivery=observations), Decisions(basis=False))
        valid = impact_for(no_prices, kind=CalculationKind.INDICATOR,
                           field_names=("delivery_trend",), window_start=ASOF, window_end=ASOF)
        self.assertEqual(valid.disposition, ImpactDisposition.NORMAL)
        prices = context(Source(bars=(bar(ASOF, "NEW"),), delivery=observations))
        incomplete = impact_for(prices, kind=CalculationKind.INDICATOR,
                                field_names=("delivery_trend",),
                                window_start=date(2025, 1, 7), window_end=ASOF)
        self.assertEqual(incomplete.disposition, ImpactDisposition.UNAVAILABLE)
        self.assertIn("MISSING_DELIVERY", incomplete.issue_codes)

    def test_c3_context_construction_cannot_bypass_exchange_close(self):
        valid = context(Source(bars=(bar(ASOF, "NEW"),)))
        late = replace(request(), known_at=stamp(date(2025, 1, 10), 1),
                       information_cutoff=stamp(date(2025, 1, 10), 1))
        blocked = context(Source(bars=(bar(ASOF, "NEW"),)), req=late)
        self.assertIsNone(blocked.comparable_prices)
        self.assertIn("AFTER_EXCHANGE_CLOSE", {i.code for i in blocked.issues})
        with self.assertRaises(ValueError):
            replace(valid, request=late)  # Simulates an adapter bypassing build_market_context.


if __name__ == "__main__":
    unittest.main()
