"""Phase 9.4.3B counterexamples. All evidence and prices are synthetic fixtures."""

import unittest
from dataclasses import replace
from datetime import date
from decimal import Decimal

from tests.test_market_integrity_resolvers import action, bar, calendar, chain, ev, interval, lineage, notice, request, stamp
from security_identity import DecisionStatus, IntegrityIssue, KnowledgeMode, resolve_identity
from corporate_action_resolver import group_notice_candidates, resolve_actions
from exchange_sessions import SessionCalendar, SessionState, consecutive_window
from market_context import CalculationKind, ImpactDisposition, build_market_context, impact_for, comparable_inputs
from price_basis import PriceBasis, tag_source_bars


class RemediationRegressionTests(unittest.TestCase):
    def test_foreign_notice_identity_never_applies_or_merges(self):
        ident = chain(decision=lineage())
        good = notice()
        foreign_isin = notice("foreign", isin="UNRELATED")
        foreign_symbol = notice("foreign-symbol", symbol="OTHER", isin="OLD")
        groups = group_notice_candidates((good, foreign_isin, foreign_symbol), ident)
        self.assertFalse(any(len(g) > 1 for g in groups))
        for bad in (foreign_isin, foreign_symbol):
            decision = action(ids=(bad.notice_id,))
            resolved = resolve_actions((bad,), (decision,), identity=ident,
                                       sessions=calendar(), request=request())
            self.assertFalse(resolved.applicable)
            self.assertTrue(resolved.unresolved)

    def test_duplicate_event_and_multi_event_notice_fail_in_both_orders(self):
        verified = action()
        rejected = replace(verified, status=DecisionStatus.REJECTED, reason="contradiction")
        for pair in ((verified, rejected), (rejected, verified)):
            with self.subTest(order=pair[0].status):
                with self.assertRaises(ValueError):
                    resolve_actions((notice(),), pair, identity=chain(decision=lineage()),
                                    sessions=calendar(), request=request())
        second = replace(verified, economic_event_id="other-event")
        with self.assertRaises(ValueError):
            resolve_actions((notice(),), (verified, second), identity=chain(decision=lineage()),
                            sessions=calendar(), request=request())

    def test_impossible_identity_transition_fails_closed(self):
        rows = (interval("ACME", "OLD", date(2025, 1, 9), date(2025, 1, 10)),
                interval("ACME", "NEW", date(2025, 1, 8)))
        result = resolve_identity(rows, (lineage(),), request=request(day=date(2025, 1, 10)))
        self.assertEqual(result.status, DecisionStatus.UNRESOLVED)
        self.assertEqual({r.isin for r in result.intervals}, {"NEW"})
        self.assertTrue(any("TRANSITION" in i.code for i in result.issues))

    def test_future_known_at_and_late_evidence_do_not_approve(self):
        with self.assertRaises(ValueError):
            request(day=date(2025, 1, 9), known=stamp(date(2025, 1, 10)))
        late = replace(ev("late"), published_at=stamp(date(2025, 1, 12)))
        ident = resolve_identity((interval("ACME", "OLD", date(2025, 1, 6), date(2025, 1, 8)),
                                  interval("ACME", "NEW", date(2025, 1, 8))),
                                 (replace(lineage(), evidence=(late,)),), request=request())
        self.assertEqual(ident.status, DecisionStatus.UNRESOLVED)
        approved_ident = chain(decision=lineage())
        resolved = resolve_actions((notice(),), (replace(action(), evidence=(late,)),),
                                   identity=approved_ident, sessions=calendar(), request=request())
        self.assertFalse(resolved.applicable)

    def test_wrong_methodology_and_incomplete_adjusted_events_block(self):
        wrong = replace(ev("method"), source="OTHER_PROVIDER")
        tagged = tag_source_bars((bar(date(2025, 1, 7)),), source_basis_evidence=wrong)
        self.assertEqual(tagged.basis.kind, PriceBasis.UNKNOWN)
        adjusted_bar = replace(bar(date(2025, 1, 7), "NEW", Decimal(50)),
                               declared_basis=PriceBasis.ADJUSTED_TO,
                               source_target_session=date(2025, 1, 9),
                               source_target_isin="NEW", source_applied_event_ids=())
        class Source:
            def symbol_intervals(self, r): return (interval("ACME", "NEW", date(2025, 1, 6)),)
            def raw_notices(self, r): return (notice(isin="NEW"),)
            def raw_bars(self, r): return (adjusted_bar,)
            def calendar(self, r): return calendar()
            def delivery_by_session(self, r): return {}
        class Decisions:
            def identity_decisions(self, r): return ()
            def action_decisions(self, r): return (action(pred="NEW", succ="NEW", identity_id=None),)
            def source_basis_evidence(self, r): return ev("method")
        context = build_market_context(request(), source_repository=Source(), decision_repository=Decisions())
        self.assertIsNone(context.comparable_prices)
        self.assertIn("ADJUSTED_EVENT_PROVENANCE_INCOMPLETE", {i.code for i in context.issues})

    def test_blocking_calendar_and_missing_current_bar_gate_impact(self):
        class Source:
            def symbol_intervals(self, r): return (interval("ACME", "NEW", date(2025, 1, 6)),)
            def raw_notices(self, r): return ()
            def raw_bars(self, r): return (bar(date(2025, 1, 7), "NEW"),)
            def calendar(self, r): return calendar((date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8)))
            def delivery_by_session(self, r): return {}
        class Decisions:
            def identity_decisions(self, r): return ()
            def action_decisions(self, r): return ()
            def source_basis_evidence(self, r): return ev("basis")
        ctx = build_market_context(request(), source_repository=Source(), decision_repository=Decisions())
        self.assertIn("MISSING_CURRENT_STOCK_BAR", {i.code for i in ctx.issues})
        result = impact_for(ctx, kind=CalculationKind.INDICATOR, field_names=("ema20",),
                            window_start=date(2025, 1, 7), window_end=date(2025, 1, 9))
        self.assertNotEqual(result.disposition, ImpactDisposition.NORMAL)
        self.assertIsInstance(comparable_inputs(ctx), IntegrityIssue)

    def test_mixed_stock_window_rejected_and_missing_volume_allowed_for_nr(self):
        days = (date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8), date(2025, 1, 9))
        mixed = tuple(bar(d, symbol="ACME" if i % 2 == 0 else "BETA") for i, d in enumerate(days))
        expected = ("NSE", "EQ", "ACME", "OLD")
        self.assertIsInstance(consecutive_window(calendar(), mixed, end_session=days[-1], length=4,
                                                  expected_instrument=expected), IntegrityIssue)
        no_volume = tuple(bar(d, volume=None if i == 1 else Decimal(100)) for i, d in enumerate(days))
        self.assertFalse(isinstance(consecutive_window(calendar(), no_volume,
                                                       end_session=days[-1], length=4,
                                                       expected_instrument=expected), IntegrityIssue))

    def test_changed_calendar_content_changes_context_fingerprint(self):
        original = calendar()
        changed = SessionCalendar("NSE", "cal1", date(2025, 1, 9),
                                  original.sessions[:-2] + (replace(original.sessions[-1], session_id=3),),
                                  original.verified_closures, (), original.source_fingerprint)
        class Source:
            def __init__(self, cal): self.cal = cal
            def symbol_intervals(self, r): return (interval("ACME", "NEW", date(2025, 1, 6)),)
            def raw_notices(self, r): return ()
            def raw_bars(self, r): return (bar(date(2025, 1, 9), "NEW"),)
            def calendar(self, r): return self.cal
            def delivery_by_session(self, r): return {}
        class Decisions:
            def identity_decisions(self, r): return ()
            def action_decisions(self, r): return ()
            def source_basis_evidence(self, r): return ev("basis")
        a = build_market_context(request(), source_repository=Source(original), decision_repository=Decisions())
        b = build_market_context(request(), source_repository=Source(changed), decision_repository=Decisions())
        self.assertNotEqual(a.input_fingerprint, b.input_fingerprint)

    def test_late_source_bar_cannot_enter_as_known_context(self):
        late_bar = replace(bar(date(2025, 1, 9), "NEW"),
                           source=replace(ev("late-bar"), published_at=stamp(date(2025, 1, 10))))
        class Source:
            def symbol_intervals(self, r): return (interval("ACME", "NEW", date(2025, 1, 6)),)
            def raw_notices(self, r): return ()
            def raw_bars(self, r): return (late_bar,)
            def calendar(self, r): return calendar()
            def delivery_by_session(self, r): return {}
        class Decisions:
            def identity_decisions(self, r): return ()
            def action_decisions(self, r): return ()
            def source_basis_evidence(self, r): return ev("basis")
        result = build_market_context(request(), source_repository=Source(), decision_repository=Decisions())
        self.assertEqual(result.raw_prices.bars, ())
        self.assertIn("SOURCE_BAR_NOT_KNOWN", {i.code for i in result.issues})

    def test_volume_and_delivery_gates_are_component_specific(self):
        class Source:
            def symbol_intervals(self, r): return (interval("ACME", "NEW", date(2025, 1, 6)),)
            def raw_notices(self, r): return ()
            def raw_bars(self, r): return (bar(date(2025, 1, 9), "NEW", volume=None),)
            def calendar(self, r): return calendar()
            def delivery_by_session(self, r): return {}
        class Decisions:
            def identity_decisions(self, r): return ()
            def action_decisions(self, r): return ()
            def source_basis_evidence(self, r): return ev("basis")
        ctx = build_market_context(request(), source_repository=Source(), decision_repository=Decisions())
        start = end = date(2025, 1, 9)
        ema = impact_for(ctx, kind=CalculationKind.INDICATOR, field_names=("ema20",),
                         window_start=start, window_end=end)
        self.assertEqual(ema.disposition, ImpactDisposition.NORMAL)
        rv = impact_for(ctx, kind=CalculationKind.INDICATOR, field_names=("relative_volume",),
                        window_start=start, window_end=end)
        self.assertEqual(rv.disposition, ImpactDisposition.UNAVAILABLE)
        self.assertIn("MISSING_OR_INVALID_VOLUME", rv.issue_codes)
        delivery = impact_for(ctx, kind=CalculationKind.INDICATOR, field_names=("delivery_trend",),
                              window_start=start, window_end=end)
        self.assertEqual(delivery.disposition, ImpactDisposition.UNAVAILABLE)
        accumulation = impact_for(ctx, kind=CalculationKind.RANKING_FACTOR, field_names=("accumulation",),
                                  window_start=start, window_end=end)
        self.assertIn("MISSING_DELIVERY", accumulation.issue_codes)


if __name__ == "__main__":
    unittest.main()
