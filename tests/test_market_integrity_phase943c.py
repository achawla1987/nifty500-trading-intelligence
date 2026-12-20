"""Phase 9.4.3C synthetic counterexamples; no real security evidence is approved."""

import unittest
from dataclasses import replace
from datetime import date
from decimal import Decimal

from tests.test_market_integrity_resolvers import action, bar, calendar, ev, interval, lineage, notice, request, stamp
from corporate_action_resolver import resolve_actions
from exchange_sessions import consecutive_window
from market_context import CalculationKind, ImpactDisposition, build_market_context, impact_for
from price_basis import PriceBar, PriceBasis
from security_identity import DecisionStatus, IdentityRelationship, IntegrityIssue, resolve_identity

D = Decimal
START, EX, END = date(2025, 1, 7), date(2025, 1, 8), date(2025, 1, 9)


class Source:
    def __init__(self, bars=(), notices=(), intervals=None, cal=None, delivery=None):
        self.bars, self.notices = bars, notices
        self.intervals = intervals or (interval("ACME", "NEW", date(2025, 1, 6)),)
        self.cal = cal or calendar()
        self.delivery = {} if delivery is None else delivery

    def symbol_intervals(self, r): return self.intervals
    def raw_notices(self, r): return self.notices
    def raw_bars(self, r): return self.bars
    def calendar(self, r): return self.cal
    def delivery_by_session(self, r): return self.delivery


class Decisions:
    def __init__(self, actions=(), basis=None, identities=()):
        self.actions = actions
        self.basis = ev("basis") if basis is None else basis
        self.identities = identities

    def identity_decisions(self, r): return self.identities
    def action_decisions(self, r): return self.actions
    def source_basis_evidence(self, r): return None if self.basis is False else self.basis


def context(source, decisions=None, req=None):
    return build_market_context(req or request(), source_repository=source,
                                decision_repository=decisions or Decisions())


def adjusted_bars():
    return tuple(replace(bar(day, "NEW", D(50)), declared_basis=PriceBasis.ADJUSTED_TO,
                         source_target_session=END, source_target_isin="NEW",
                         source_applied_event_ids=("event-1",)) for day in (START, END))


def approved_split():
    return action(pred="NEW", succ="NEW", identity_id=None, notice_isin="NEW")


class Phase943CRegressionTests(unittest.TestCase):
    def test_n1_cross_isin_overlap_and_duplicate_identity_intervals_block(self):
        base = (interval("ACME", "OLD", date(2025, 1, 6), EX),
                interval("ACME", "NEW", EX))
        for extra in (interval("ACME", "OLD", EX, date(2025, 1, 10)),
                      interval("ACME", "NEW", START, END),
                      interval("ACME", "NEW", EX)):
            with self.subTest(extra=extra.source_row_id):
                result = resolve_identity(base + (extra,), (lineage(),),
                                          request=request(day=date(2025, 1, 10)))
                self.assertEqual(result.status, DecisionStatus.UNRESOLVED)
                self.assertIn("OVERLAPPING_IDENTITY_INTERVALS", {i.code for i in result.issues})

    def test_n1_valid_transition_remains_verified(self):
        rows = (interval("ACME", "OLD", date(2025, 1, 6), EX), interval("ACME", "NEW", EX))
        self.assertEqual(resolve_identity(rows, (lineage(),), request=request()).status, DecisionStatus.VERIFIED)

    def test_n2_requires_complete_expected_instrument(self):
        days = (date(2025, 1, 6), START, EX, END)
        raw = tuple(bar(d, "NEW") for d in days)
        expected = ("NSE", "EQ", "ACME", "NEW")
        self.assertFalse(isinstance(consecutive_window(calendar(), raw, end_session=END, length=4,
                                                        expected_instrument=expected), IntegrityIssue))
        price = tuple(PriceBar(b.bar_id, b.date, b.symbol, b.isin, b.open, b.high,
                               b.low, b.close, b.volume) for b in raw)
        for invalid in (price, tuple(replace(b, isin=None) for b in raw),
                        tuple(replace(b, symbol="BETA") for b in raw),
                        tuple(replace(b, series="BE") for b in raw)):
            with self.subTest(invalid=type(invalid[0]).__name__):
                self.assertIsInstance(consecutive_window(calendar(), invalid, end_session=END, length=4,
                                                          expected_instrument=expected), IntegrityIssue)
        no_volume = tuple(replace(b, volume=None) for b in raw)
        self.assertFalse(isinstance(consecutive_window(calendar(), no_volume, end_session=END, length=4,
                                                        expected_instrument=expected), IntegrityIssue))

    def test_n3_adjusted_source_cannot_bypass_unresolved_action(self):
        split = notice(isin="NEW")
        rights = notice("rights", isin="NEW", kind="rights", face_from=None, face_to=None)
        source = Source(adjusted_bars(), (split, rights))
        basis = replace(ev("adjusted-method"), methodology_basis="adjusted_to")
        result = context(source, Decisions((approved_split(),), basis))
        self.assertEqual({a.economic_event_id for a in result.actions.applicable}, {"event-1"})
        self.assertEqual(len(result.actions.unresolved), 1)
        self.assertIsNone(result.comparable_prices)
        self.assertIn("COMPARABLE_PRICE_UNAVAILABLE", {i.code for i in result.issues})

    def test_n3_complete_adjusted_history_remains_comparable(self):
        source = Source(adjusted_bars(), (notice(isin="NEW"),))
        basis = replace(ev("adjusted-method"), methodology_basis="adjusted_to")
        result = context(source, Decisions((approved_split(),), basis))
        self.assertIsNotNone(result.comparable_prices)
        self.assertEqual(result.comparable_prices.bars[0].close, D(50))

    def test_n4_non_price_event_does_not_enter_price_event_ids(self):
        other = notice("demerger", isin="NEW", kind="demerger", face_from=None, face_to=None)
        non_price = action(ids=("demerger",), kind="demerger", pred="NEW", succ="NEW",
                           identity_id=None, factor=None, event_id="event-2", notice_isin="NEW")
        basis = replace(ev("adjusted-method"), methodology_basis="adjusted_to")
        result = context(Source(adjusted_bars(), (notice(isin="NEW"), other)),
                         Decisions((approved_split(), non_price), basis))
        self.assertEqual({a.economic_event_id for a in result.actions.applicable}, {"event-1", "event-2"})
        self.assertIsNotNone(result.comparable_prices)
        self.assertNotIn("ADJUSTED_EVENT_PROVENANCE_INCOMPLETE", {i.code for i in result.issues})

    def test_n5_blocking_precedes_unrelated_reset(self):
        base = context(Source((bar(END, "NEW"),)))
        blocked = replace(base, issues=base.issues + (IntegrityIssue("SOURCE_BAR_NOT_KNOWN", "blocking"),),
                          identity=replace(base.identity, excluded_links=(lineage(
                              relation=IdentityRelationship.UNRELATED_SYMBOL_REUSE),)))
        impact = impact_for(blocked, kind=CalculationKind.FIBONACCI, field_names=("swing",),
                            window_start=START, window_end=END)
        self.assertEqual(impact.disposition, ImpactDisposition.UNAVAILABLE)

    def test_n5_batched_delivery_retains_strictest_disposition(self):
        base = context(Source((bar(END, "NEW"),)))
        for names in (("delivery_trend",), ("accumulation", "delivery_trend")):
            with self.subTest(names=names):
                impact = impact_for(base, kind=CalculationKind.RANKING_FACTOR, field_names=names,
                                    window_start=END, window_end=END)
                self.assertEqual(impact.disposition, ImpactDisposition.UNAVAILABLE)
                self.assertIn("MISSING_DELIVERY", impact.issue_codes)
                self.assertIn("delivery_trend", impact.field_names)

    def test_n5_unknown_basis_does_not_mask_verified_delivery_only(self):
        from market_context import DeliveryObservation
        source = Source((bar(END, "NEW"),), delivery={END: DeliveryObservation(D(45), ev("delivery"))})
        base = context(source, Decisions(basis=False))
        impact = impact_for(base, kind=CalculationKind.INDICATOR, field_names=("delivery_trend",),
                            window_start=END, window_end=END)
        self.assertEqual(impact.disposition, ImpactDisposition.NORMAL)
        blocked = replace(base, issues=base.issues + (IntegrityIssue("IDENTITY_GAP", "blocking"),))
        impact = impact_for(blocked, kind=CalculationKind.INDICATOR, field_names=("delivery_trend",),
                            window_start=END, window_end=END)
        self.assertEqual(impact.disposition, ImpactDisposition.UNAVAILABLE)

    def test_n6_explicit_null_isin_same_security_adjudication(self):
        bonus = notice(isin=None, kind="bonus", face_from=None, face_to=None,
                       ratio_num=D(1), ratio_den=D(1))
        decision = replace(action(kind="bonus", pred="NEW", succ="NEW", identity_id=None),
                           reviewed_notice_identities=((bonus.notice_id, bonus.raw_symbol, None),),
                           adjudicated_notice_ids=(bonus.notice_id,))
        ident = resolve_identity((interval("ACME", "NEW", date(2025, 1, 6)),), (), request=request())
        approved = resolve_actions((bonus,), (decision,), identity=ident, sessions=calendar(), request=request())
        self.assertEqual(len(approved.applicable), 1)
        self.assertEqual(approved.applicable[0].price_factor, D("0.5"))
        self.assertEqual(approved.applicable[0].share_volume_factor, D(2))
        denied = resolve_actions((bonus,), (replace(decision, adjudicated_notice_ids=()),),
                                 identity=ident, sessions=calendar(), request=request())
        self.assertEqual(len(denied.applicable), 0)
        self.assertEqual(len(denied.unresolved), 1)

    def test_n7_late_historical_session_evidence_blocks(self):
        cal = calendar()
        late = replace(cal.sessions[0], evidence=(replace(ev("late-session"),
                                                        published_at=stamp(date(2025, 1, 12))),))
        altered = replace(cal, sessions=(late,) + cal.sessions[1:])
        result = context(Source((bar(date(2025, 1, 6), "NEW"), bar(END, "NEW")), cal=altered))
        self.assertIsNone(result.comparable_prices)
        self.assertIn("HISTORICAL_CALENDAR_NOT_KNOWN", {i.code for i in result.issues})

    def test_n7_delivery_evidence_known_at_and_missing_metadata(self):
        from market_context import DeliveryObservation
        late = replace(ev("late-delivery"), published_at=stamp(date(2025, 1, 10)))
        for payload in (D(45), DeliveryObservation(D(45), late),
                        DeliveryObservation(D(45), replace(ev("unknown"), published_at=None))):
            with self.subTest(payload=type(payload).__name__):
                result = context(Source((bar(END, "NEW"),), delivery={END: payload}))
                self.assertIsNone(result.delivery_by_session.get(END))
                impact = impact_for(result, kind=CalculationKind.INDICATOR,
                                    field_names=("delivery_trend",), window_start=END, window_end=END)
                self.assertEqual(impact.disposition, ImpactDisposition.UNAVAILABLE)
        good = context(Source((bar(END, "NEW"),), delivery={END: DeliveryObservation(D(45), ev("good"))}))
        self.assertEqual(good.delivery_by_session[END], D(45))
        from security_identity import KnowledgeMode
        retrospective = context(Source((bar(END, "NEW"),), delivery={END: D(45)}),
                                req=request(mode=KnowledgeMode.CORRECTED_RESEARCH))
        self.assertEqual(retrospective.delivery_by_session[END], D(45))

    def test_n7_exchange_close_cutoff_rejects_late_same_utc_day(self):
        source = Source((bar(END, "NEW"),))
        at_close = context(source, req=request(known=stamp(END, 10)))
        self.assertNotIn("AFTER_EXCHANGE_CLOSE", {i.code for i in at_close.issues})
        late_request = replace(request(), known_at=stamp(END, 23), information_cutoff=stamp(END, 23))
        late = context(source, req=late_request)
        self.assertIsNone(late.comparable_prices)
        self.assertIn("AFTER_EXCHANGE_CLOSE", {i.code for i in late.issues})
        unknown_close = replace(source.cal, sessions=source.cal.sessions[:-1] +
                                (replace(source.cal.sessions[-1], close_at=None),))
        unknown = context(Source((bar(END, "NEW"),), cal=unknown_close))
        self.assertIn("AFTER_EXCHANGE_CLOSE", {i.code for i in unknown.issues})
        # Synthetic overnight close shows that dated session metadata, rather
        # than UTC calendar-day equality, defines the admissible time.
        next_day_close = stamp(date(2025, 1, 10), 1)
        overnight_cal = replace(source.cal, sessions=source.cal.sessions[:-1] +
                                (replace(source.cal.sessions[-1], close_at=next_day_close),))
        overnight_request = replace(request(), known_at=next_day_close,
                                    information_cutoff=next_day_close)
        overnight = context(Source((bar(END, "NEW"),), cal=overnight_cal), req=overnight_request)
        self.assertNotIn("AFTER_EXCHANGE_CLOSE", {i.code for i in overnight.issues})


if __name__ == "__main__":
    unittest.main()
