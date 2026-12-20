"""Isolated resolver tests. Fixture evidence is never real-market verification."""

import unittest
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal

from security_identity import (DecisionStatus, EvidenceRef, IdentityRelationship,
                               KnowledgeMode, LineageDecision, MarketRequest, SymbolInterval,
                               resolve_identity, stable_fingerprint, validate_identity_chain)
from exchange_sessions import (CalendarStatus, ExchangeSession, SessionCalendar, SessionState,
                               consecutive_window, reconcile_calendar, session_on)
from corporate_action_resolver import (ActionDecision, ActionResolution, RawNotice,
                                       group_notice_candidates, resolve_actions)
from price_basis import (BasisError, BasisReplayError, PriceBasis, RawBar, UnknownBasisError,
                         adjust_to_session, adjustment_request_id, forward_events_for_indicators, tag_source_bars,
                         transform_basis_explicitly)
from market_context import (CalculationKind, ImpactDisposition, build_market_context, impact_for)


D = Decimal
UTC = timezone.utc


def stamp(day, hour=10):
    return datetime(day.year, day.month, day.day, hour, tzinfo=UTC)


def ev(label="fixture", day=date(2025, 1, 2)):
    return EvidenceRef(label, "synthetic-test-fixture", label, None, stamp(day), stamp(day),
                       methodology_basis="raw", effective_from=date(2020, 1, 1))


def request(symbol="ACME", day=date(2025, 1, 9), known=None, mode=KnowledgeMode.AS_KNOWN):
    return MarketRequest("NSE", symbol, day, known or stamp(day, 10), mode, "v1", "cal1", stamp(day, 10))


def interval(symbol, isin, start, end=None):
    return SymbolInterval("NSE", symbol, isin, start, end, None, f"{symbol}:{isin}:{start}", (ev(),))


def lineage(old="OLD", new="NEW", relation=IdentityRelationship.SAME_SECURITY_ISIN_TRANSITION,
            status=DecisionStatus.VERIFIED, available=date(2025, 1, 7), symbol="ACME"):
    return LineageDecision("lineage-1", old, new, symbol, symbol, date(2025, 1, 8),
                           relation, status, stamp(available), (ev(),), "v1", "fixture decision")


def calendar(days=(date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8), date(2025, 1, 9)),
             closed=()):
    return SessionCalendar("NSE", "cal1", max(days),
                           tuple(ExchangeSession("NSE", d, i + 1, "regular", CalendarStatus.VERIFIED, (ev(),), stamp(d, 10))
                                 for i, d in enumerate(days)),
                           {d: (ev(),) for d in closed}, (), "fixture-calendar-hash")


def notice(notice_id="notice-1", *, symbol="ACME", isin="OLD", day=date(2025, 1, 8),
           kind="split", face_from=D(10), face_to=D(5), ratio_num=None, ratio_den=None,
           published=date(2025, 1, 7)):
    source = EvidenceRef(notice_id, "synthetic-test-fixture", notice_id, None,
                         stamp(published) if published else None, stamp(date(2025, 1, 7)))
    return RawNotice(notice_id, "NSE", symbol, isin, day, None, kind,
                     ratio_num, ratio_den, face_from, face_to, kind, source)


def action(ids=("notice-1",), *, kind="split", day=date(2025, 1, 8), pred="OLD", succ="NEW",
           identity_id="lineage-1", factor=D("0.5"), status=DecisionStatus.VERIFIED,
           available=date(2025, 1, 7), event_id="event-1", symbol="ACME", notice_isin=None,
           adjudicated=()):
    return ActionDecision(event_id, tuple(ids), kind, status, pred, succ, day, None,
                          identity_id, factor, D(1) / factor if factor else None,
                          stamp(available), (ev("approved-action"),), "v1", "fixture approval",
                          tuple((notice_id, symbol, pred if notice_isin is None else notice_isin)
                                for notice_id in ids), tuple(adjudicated))


def bar(day, isin="OLD", price=D(100), volume=D(100), symbol="ACME"):
    return RawBar(f"{symbol}:{day}", "NSE", "EQ", symbol, isin, day,
                  price, price + 1, price - 1, price, volume, ev("bar-source"), PriceBasis.RAW)


def chain(day=date(2025, 1, 9), decision=None):
    intervals = (interval("ACME", "OLD", date(2025, 1, 6), date(2025, 1, 8)),
                 interval("ACME", "NEW", date(2025, 1, 8)))
    return resolve_identity(intervals, (decision,) if decision else (), request=request(day=day))


class IdentityTests(unittest.TestCase):
    def test_same_isin_rename_and_overlap(self):
        rows = (interval("OLDCO", "ISIN1", date(2025, 1, 6), date(2025, 1, 8)),
                interval("NEWCO", "ISIN1", date(2025, 1, 8)))
        rename = LineageDecision("rename-1", "ISIN1", "ISIN1", "OLDCO", "NEWCO",
                                 date(2025, 1, 8), IdentityRelationship.SAME_ISIN_SYMBOL_RENAME,
                                 DecisionStatus.VERIFIED, stamp(date(2025, 1, 7)), (ev(),), "v1", "fixture rename")
        self.assertEqual(resolve_identity(rows, (), request=request("NEWCO")).status,
                         DecisionStatus.UNRESOLVED)
        result = resolve_identity(rows, (rename,), request=request("NEWCO"))
        self.assertEqual(result.status, DecisionStatus.VERIFIED)
        self.assertEqual([r.symbol for r in result.intervals], ["OLDCO", "NEWCO"])
        overlap = (rows[0], replace(rows[1], valid_from=date(2025, 1, 7)))
        self.assertEqual(resolve_identity(overlap, (rename,), request=request("NEWCO")).status,
                         DecisionStatus.UNRESOLVED)

    def test_cross_isin_requires_identity_decision_not_action(self):
        self.assertEqual(chain().status, DecisionStatus.UNRESOLVED)
        approved = chain(decision=lineage())
        self.assertEqual(approved.status, DecisionStatus.VERIFIED)
        self.assertEqual({r.isin for r in approved.intervals}, {"OLD", "NEW"})
        self.assertEqual([d.decision_id for d in approved.approved_links], ["lineage-1"])

    def test_restructuring_successor_and_unrelated_symbol_reuse(self):
        successor = chain(decision=lineage(relation=IdentityRelationship.RESTRUCTURING_SUCCESSOR))
        self.assertEqual({r.isin for r in successor.intervals}, {"OLD", "NEW"})
        unrelated = chain(decision=lineage(relation=IdentityRelationship.UNRELATED_SYMBOL_REUSE))
        self.assertEqual({r.isin for r in unrelated.intervals}, {"NEW"})
        self.assertEqual(unrelated.status, DecisionStatus.VERIFIED)

    def test_known_at_and_null_bar(self):
        rows = (interval("ACME", "OLD", date(2025, 1, 6), date(2025, 1, 8)),
                interval("ACME", "NEW", date(2025, 1, 8)))
        early = resolve_identity(rows, (lineage(available=date(2025, 1, 10)),),
                                 request=request(known=stamp(date(2025, 1, 9))))
        self.assertEqual(early.status, DecisionStatus.UNRESOLVED)
        self.assertEqual({r.isin for r in early.intervals}, {"NEW"})
        corrected = resolve_identity(rows, (lineage(available=date(2025, 1, 10)),),
                                     request=request(mode=KnowledgeMode.CORRECTED_RESEARCH))
        self.assertEqual({r.isin for r in corrected.intervals}, {"OLD", "NEW"})
        self.assertEqual(validate_identity_chain(corrected, [(date(2025, 1, 8), "ACME", None)])[0].code,
                         "NULL_ISIN_PRICE_BAR")

    def test_other_stocks_identity_decision_cannot_bridge(self):
        rows = (interval("BETA", "OLD", date(2025, 1, 6), date(2025, 1, 8)),
                interval("BETA", "NEW", date(2025, 1, 8)))
        result = resolve_identity(rows, (lineage(symbol="ACME"),), request=request("BETA"))
        self.assertEqual(result.status, DecisionStatus.UNRESOLVED)
        self.assertEqual({r.isin for r in result.intervals}, {"NEW"})

    def test_deterministic_identity_fingerprint(self):
        self.assertEqual(chain(decision=lineage()).fingerprint, chain(decision=lineage()).fingerprint)


class ActionTests(unittest.TestCase):
    def test_duplicate_notices_one_approved_event(self):
        identity = chain(decision=lineage())
        notices = (notice(), notice("notice-2"))
        self.assertEqual(len(group_notice_candidates(notices, identity)), 1)
        result = resolve_actions(notices, (action(("notice-1", "notice-2")),),
                                 identity=identity, sessions=calendar(), request=request())
        self.assertEqual(len(result.applicable), 1)
        self.assertEqual(set(result.applicable[0].notice_ids), {"notice-1", "notice-2"})
        self.assertEqual(result.applicable[0].price_factor, D("0.5"))
        self.assertEqual(result.applicable[0].effective_session_id, 3)
        self.assertEqual(result.fingerprint, resolve_actions(notices, (action(("notice-1", "notice-2")),),
                                                             identity=identity, sessions=calendar(), request=request()).fingerprint)

    def test_conflicting_factors_unresolved(self):
        result = resolve_actions((notice(), notice("notice-2", face_to=D(2))),
                                 (action(("notice-1", "notice-2")),),
                                 identity=chain(decision=lineage()), sessions=calendar(), request=request())
        self.assertFalse(result.applicable)
        self.assertEqual(len(result.unresolved), 1)
        self.assertIn("conflicting", result.unresolved[0].reason)

    def test_missing_isin_and_predecessor_isin_need_explicit_decision(self):
        identity = chain(decision=lineage())
        missing = notice(isin=None, symbol="ACME", kind="bonus", face_from=None, face_to=None,
                         ratio_num=D(1), ratio_den=D(1))
        self.assertEqual(len(resolve_actions((missing,), (), identity=identity,
                                             sessions=calendar(), request=request()).unresolved), 1)
        verified = action(kind="bonus", notice_isin="", adjudicated=("notice-1",))
        verified = replace(verified, reviewed_notice_identities=(("notice-1", "ACME", None),))
        result = resolve_actions((missing,), (verified,), identity=identity,
                                 sessions=calendar(), request=request())
        self.assertEqual(len(result.applicable), 1)
        without_bridge = resolve_actions((notice(),), (action(),), identity=chain(),
                                         sessions=calendar(), request=request())
        self.assertFalse(without_bridge.applicable)
        self.assertTrue(without_bridge.unresolved)

    def test_rights_and_demerger_not_synthetic_split(self):
        identity = chain(decision=lineage())
        rights = notice(kind="rights", face_from=None, face_to=None)
        result = resolve_actions((rights,), (), identity=identity, sessions=calendar(), request=request())
        self.assertIsNone(result.unresolved[0].price_factor)
        demerger = notice(kind="demerger", face_from=None, face_to=None)
        self.assertIsNone(resolve_actions((demerger,), (), identity=identity,
                                          sessions=calendar(), request=request()).unresolved[0].price_factor)

    def test_known_at_notice_and_decision_leakage(self):
        identity = chain(decision=lineage())
        future_notice = notice(published=date(2025, 1, 10))
        self.assertFalse(resolve_actions((future_notice,), (action(),), identity=identity,
                                         sessions=calendar(), request=request()).raw_notices)
        late_decision = action(available=date(2025, 1, 10))
        result = resolve_actions((notice(),), (late_decision,), identity=identity,
                                 sessions=calendar(), request=request())
        self.assertFalse(result.applicable)
        self.assertTrue(result.unresolved)

    def test_missing_ex_date_stock_bar_keeps_economic_session(self):
        identity = chain(decision=lineage())
        result = resolve_actions((notice(),), (action(),), identity=identity,
                                 sessions=calendar(), request=request())
        self.assertEqual(result.applicable[0].ex_date, date(2025, 1, 8))
        self.assertEqual(result.applicable[0].effective_session_id, 3)

    def test_bonus_factor_and_unknown_ex_date_calendar(self):
        bonus = notice(kind="bonus", face_from=None, face_to=None,
                       ratio_num=D(1), ratio_den=D(1))
        approved = action(kind="bonus")
        result = resolve_actions((bonus,), (approved,), identity=chain(decision=lineage()),
                                 sessions=calendar(), request=request())
        self.assertEqual(result.applicable[0].price_factor, D("0.5"))
        missing_calendar = calendar((date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 9)))
        blocked = resolve_actions((bonus,), (approved,), identity=chain(decision=lineage()),
                                  sessions=missing_calendar, request=request())
        self.assertFalse(blocked.applicable)
        self.assertTrue(blocked.unresolved)

    def test_rejected_decision_is_retained_without_adjustment(self):
        decision = replace(action(), status=DecisionStatus.REJECTED, reason="not this security")
        result = resolve_actions((notice(),), (decision,), identity=chain(decision=lineage()),
                                 sessions=calendar(), request=request())
        self.assertFalse(result.applicable)
        self.assertEqual(result.rejected[0].economic_event_id, "event-1")


class CalendarTests(unittest.TestCase):
    def test_three_states_weekend_and_special(self):
        days = (date(2025, 1, 3), date(2025, 1, 6), date(2025, 1, 7))
        cal = calendar(days, (date(2025, 1, 4), date(2025, 1, 5)))
        self.assertEqual(session_on(cal, date(2025, 1, 3)).state, SessionState.TRADING_SESSION)
        self.assertEqual(session_on(cal, date(2025, 1, 4)).state, SessionState.VERIFIED_CLOSED)
        self.assertEqual(session_on(cal, date(2025, 1, 8)).state, SessionState.UNKNOWN)
        special = ExchangeSession("NSE", date(2025, 1, 4), 2, "special", CalendarStatus.VERIFIED, (ev(),))
        with_special = SessionCalendar("NSE", "cal1", date(2025, 1, 7),
                                       (cal.sessions[0], special,
                                        replace(cal.sessions[1], session_id=3), replace(cal.sessions[2], session_id=4)),
                                       {date(2025, 1, 5): (ev(),)}, (), "special-calendar")
        self.assertEqual(session_on(with_special, date(2025, 1, 4)).state, SessionState.TRADING_SESSION)

    def test_consecutive_window_missing_bar_and_unknown_gap(self):
        days = (date(2025, 1, 3), date(2025, 1, 6), date(2025, 1, 7), date(2025, 1, 8))
        cal = calendar(days, (date(2025, 1, 4), date(2025, 1, 5)))
        bars = tuple(bar(d) for d in days)
        expected = ("NSE", "EQ", "ACME", "OLD")
        self.assertEqual(consecutive_window(cal, bars, end_session=days[-1], length=4,
                                            expected_instrument=expected).required_ids,
                         (1, 2, 3, 4))
        self.assertEqual(consecutive_window(cal, bars[:-2] + bars[-1:], end_session=days[-1], length=4,
                                            expected_instrument=expected).code,
                         "MISSING_OR_DUPLICATE_STOCK_BAR")
        unknown = replace(cal, unknown_intervals=((date(2025, 1, 5), date(2025, 1, 5)),))
        self.assertEqual(consecutive_window(unknown, bars, end_session=days[-1], length=4,
                                            expected_instrument=expected).code,
                         "UNKNOWN_CALENDAR_IN_WINDOW")
        unverified_weekend = calendar(days)
        self.assertEqual(consecutive_window(unverified_weekend, bars, end_session=days[-1], length=4,
                                            expected_instrument=expected).code,
                         "UNKNOWN_CALENDAR_IN_WINDOW")

    def test_reconcile_does_not_invent_official_sessions(self):
        days = (date(2025, 1, 6), date(2025, 1, 7))
        official = calendar(days).sessions
        cal = reconcile_calendar(days, days, official, {}, exchange="NSE", through=days[-1])
        self.assertEqual(session_on(cal, days[0]).state, SessionState.TRADING_SESSION)
        no_official = reconcile_calendar(days, days, (), {}, exchange="NSE", through=days[-1])
        self.assertEqual(session_on(no_official, days[0]).state, SessionState.UNKNOWN)


class BasisTests(unittest.TestCase):
    def setUp(self):
        self.identity = chain(decision=lineage())
        self.actions = resolve_actions((notice(),), (action(),), identity=self.identity,
                                       sessions=calendar(), request=request())
        self.raw = tag_source_bars((bar(date(2025, 1, 7)), bar(date(2025, 1, 9), "NEW", D(50), D(200))),
                                   source_basis_evidence=ev("source-basis"))

    def first_id(self):
        return adjustment_request_id(self.raw, self.actions, target_session=date(2025, 1, 9), target_isin="NEW")

    def test_first_adjustment_repeat_and_replay(self):
        adjusted = adjust_to_session(self.raw, self.actions, target_session=date(2025, 1, 9),
                                     target_isin="NEW", request_id=self.first_id())
        self.assertEqual(adjusted.bars[0].close, D(50))
        self.assertEqual(adjusted.bars[0].volume, D(200))
        self.assertEqual(adjusted.bars[1].close, D(50))
        self.assertIs(adjust_to_session(adjusted, self.actions, target_session=date(2025, 1, 9),
                                        target_isin="NEW", request_id=self.first_id()), adjusted)
        with self.assertRaises(BasisReplayError):
            adjust_to_session(adjusted, self.actions, target_session=date(2025, 1, 9),
                              target_isin="NEW", request_id="another-path")
        self.assertEqual(adjusted.basis.applied_event_ids, frozenset({"event-1"}))
        self.assertEqual(len(adjusted.basis.transformation_history), 1)
        changed_decision = replace(self.actions,
                                   applicable=(replace(self.actions.applicable[0], reason="new evidence version"),))
        with self.assertRaises(BasisError):
            adjust_to_session(adjusted, changed_decision, target_session=date(2025, 1, 9),
                              target_isin="NEW", request_id=self.first_id())

    def test_unknown_basis_and_adjusted_forward_event_rejected(self):
        unknown = tag_source_bars((bar(date(2025, 1, 7)),), source_basis_evidence=None)
        with self.assertRaises(UnknownBasisError):
            adjust_to_session(unknown, self.actions, target_session=date(2025, 1, 9),
                              target_isin="NEW", request_id="x")
        adjusted = adjust_to_session(self.raw, self.actions, target_session=date(2025, 1, 9),
                                     target_isin="NEW", request_id=self.first_id())
        with self.assertRaises(BasisReplayError):
            forward_events_for_indicators(adjusted, self.actions)

    def test_explicit_retarget(self):
        first = adjust_to_session(self.raw, self.actions, target_session=date(2025, 1, 9),
                                  target_isin="NEW", request_id=self.first_id())
        later = action(ids=("notice-later",), day=date(2025, 1, 10), pred="NEW", succ="NEW",
                       identity_id=None, event_id="event-later")
        combined = replace(self.actions, applicable=self.actions.applicable + (later,))
        advanced = transform_basis_explicitly(first, combined, new_target_session=date(2025, 1, 10),
                                              new_target_isin="NEW",
                                              request_id=adjustment_request_id(first, combined,
                                                                               target_session=date(2025, 1, 10),
                                                                               target_isin="NEW", explicit=True))
        self.assertEqual(advanced.bars[0].close, D(25))
        self.assertEqual(len(advanced.basis.transformation_history), 2)
        self.assertIs(transform_basis_explicitly(advanced, combined,
                                                  new_target_session=date(2025, 1, 10),
                                                  new_target_isin="NEW",
                                                  request_id=advanced.basis.transformation_history[-1].request_id), advanced)
        with self.assertRaises(BasisError):
            adjust_to_session(first, combined, target_session=date(2025, 1, 10),
                              target_isin="NEW",
                              request_id=adjustment_request_id(first, combined,
                                                               target_session=date(2025, 1, 10), target_isin="NEW"))

    def test_request_id_binds_source_fingerprint(self):
        original_id = self.first_id()
        changed = tag_source_bars((bar(date(2025, 1, 7), price=D(101)),
                                   bar(date(2025, 1, 9), "NEW", D(50), D(200))),
                                  source_basis_evidence=ev("source-basis"))
        with self.assertRaises(BasisError):
            adjust_to_session(changed, self.actions, target_session=date(2025, 1, 9),
                              target_isin="NEW", request_id=original_id)

    def test_adjusted_source_requires_provenance_and_blocks_replay(self):
        adjusted_bar = replace(bar(date(2025, 1, 7), price=D(50)),
                               declared_basis=PriceBasis.ADJUSTED_TO,
                               source_target_session=date(2025, 1, 9), source_target_isin="NEW",
                               source_applied_event_ids=("event-1",))
        tagged = tag_source_bars((adjusted_bar,), source_basis_evidence=replace(ev("source-adjusted-method"),
                                                                                methodology_basis="adjusted_to"))
        self.assertEqual(tagged.basis.kind, PriceBasis.ADJUSTED_TO)
        self.assertEqual(tagged.basis.applied_event_ids, frozenset({"event-1"}))
        with self.assertRaises(BasisReplayError):
            adjust_to_session(tagged, self.actions, target_session=date(2025, 1, 9),
                              target_isin="NEW", request_id="other-path")
        unproved = tag_source_bars((replace(adjusted_bar, source_applied_event_ids=None),),
                                   source_basis_evidence=replace(ev("source-adjusted-method"),
                                                                 methodology_basis="adjusted_to"))
        self.assertEqual(unproved.basis.kind, PriceBasis.UNKNOWN)


class ContextTests(unittest.TestCase):
    def _repositories(self, *, source_basis=True, with_action=True, symbol="ACME"):
        class Source:
            def symbol_intervals(self, req):
                return (interval(symbol, "OLD", date(2025, 1, 6), date(2025, 1, 8)),
                        interval(symbol, "NEW", date(2025, 1, 8)))
            def raw_notices(self, req):
                return (notice(symbol=symbol),) if with_action else ()
            def raw_bars(self, req):
                return (bar(date(2025, 1, 7), symbol=symbol),
                        bar(date(2025, 1, 9), "NEW", D(50), D(200), symbol=symbol))
            def calendar(self, req):
                return calendar()
            def delivery_by_session(self, req):
                return {date(2025, 1, 9): D(48)}
        class Decisions:
            def identity_decisions(self, req):
                return (lineage(symbol=symbol),)
            def action_decisions(self, req):
                return (action(),) if with_action else ()
            def source_basis_evidence(self, req):
                return ev("basis") if source_basis else None
        return Source(), Decisions()

    def test_context_missing_ex_date_bar_and_determinism(self):
        source, decisions = self._repositories()
        one = build_market_context(request(), source_repository=source, decision_repository=decisions)
        two = build_market_context(request(), source_repository=source, decision_repository=decisions)
        self.assertIn("MISSING_EX_DATE_STOCK_BAR", {i.code for i in one.issues})
        self.assertEqual(one.actions.applicable[0].effective_session_id, 3)
        self.assertEqual(one.comparable_prices.bars[0].close, D(50))
        self.assertEqual(one.input_fingerprint, two.input_fingerprint)

    def test_calculation_specific_unresolved_impacts(self):
        source, decisions = self._repositories(with_action=False)
        context = build_market_context(request(), source_repository=source, decision_repository=decisions)
        unresolved_bonus = replace(action(kind="bonus"), status=DecisionStatus.UNRESOLVED,
                                   price_factor=None, share_volume_factor=None)
        context = replace(context, actions=replace(context.actions, unresolved=(unresolved_bonus,)))
        start, end = date(2025, 1, 7), date(2025, 1, 9)
        price = impact_for(context, kind=CalculationKind.INDICATOR,
                           field_names=("ema20", "delivery_trend"), window_start=start, window_end=end)
        self.assertEqual(price.disposition, ImpactDisposition.UNAVAILABLE)
        # Delivery history is missing within this window as well as the
        # unresolved price action; both requested fields are affected.
        self.assertEqual(price.field_names, ("ema20", "delivery_trend"))
        delivery = impact_for(context, kind=CalculationKind.RANKING_FACTOR,
                              field_names=("delivery_trend",), window_start=start, window_end=end)
        self.assertEqual(delivery.disposition, ImpactDisposition.UNAVAILABLE)
        self.assertIn("MISSING_DELIVERY", delivery.issue_codes)
        chart = impact_for(context, kind=CalculationKind.CHART,
                           field_names=("raw_ohlcv", "adjusted_overlay"), window_start=start, window_end=end)
        self.assertEqual(chart.disposition, ImpactDisposition.WARN)
        fib = impact_for(context, kind=CalculationKind.FIBONACCI,
                         field_names=("swing",), window_start=start, window_end=end)
        self.assertEqual(fib.disposition, ImpactDisposition.UNAVAILABLE)
        rights = replace(unresolved_bonus, action_type="rights")
        rights_context = replace(context, actions=replace(context.actions, unresolved=(rights,)))
        rights_price = impact_for(rights_context, kind=CalculationKind.INDICATOR,
                                  field_names=("atr14",), window_start=start, window_end=end)
        self.assertEqual(rights_price.disposition, ImpactDisposition.UNAVAILABLE)
        self.assertIn("UNRESOLVED_RIGHTS", rights_price.issue_codes)
        unrelated = lineage(relation=IdentityRelationship.UNRELATED_SYMBOL_REUSE)
        reset = replace(context, identity=replace(context.identity, excluded_links=(unrelated,)))
        self.assertEqual(impact_for(reset, kind=CalculationKind.FIBONACCI,
                                    field_names=("swing",), window_start=start, window_end=end).disposition,
                         ImpactDisposition.RESET_HISTORY)

    def test_cross_stock_isolation(self):
        one_source, one_decisions = self._repositories(symbol="ACME")
        two_source, two_decisions = self._repositories(symbol="BETA")
        one = build_market_context(request("ACME"), source_repository=one_source, decision_repository=one_decisions)
        two = build_market_context(request("BETA"), source_repository=two_source, decision_repository=two_decisions)
        self.assertEqual(len(one.raw_prices.bars), 2)
        self.assertEqual(len(two.raw_prices.bars), 2)
        self.assertNotEqual(one.input_fingerprint, two.input_fingerprint)

    def test_null_isin_interior_bar_resets_comparable_history(self):
        class Source:
            def symbol_intervals(self, req):
                return (interval("ACME", "ONE", date(2025, 1, 6)),)
            def raw_notices(self, req):
                return ()
            def raw_bars(self, req):
                return (bar(date(2025, 1, 6), "ONE"),
                        bar(date(2025, 1, 7), None, D(999)),
                        bar(date(2025, 1, 8), "ONE", D(101)))
            def calendar(self, req):
                return calendar()
            def delivery_by_session(self, req):
                return {}
        class Decisions:
            def identity_decisions(self, req):
                return ()
            def action_decisions(self, req):
                return ()
            def source_basis_evidence(self, req):
                return ev("basis")
        context = build_market_context(request(day=date(2025, 1, 8)),
                                       source_repository=Source(), decision_repository=Decisions())
        self.assertEqual([b.date for b in context.raw_prices.bars], [date(2025, 1, 8)])
        self.assertIn("IDENTITY_GAP_RESET", {i.code for i in context.issues})


if __name__ == "__main__":
    unittest.main()
