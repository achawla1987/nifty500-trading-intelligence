"""Pure-Python assembly of one dated market-integrity context for future engines."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Mapping, Protocol, Sequence

from corporate_action_resolver import (ActionDecision, ActionResolution, RawNotice, resolve_actions)
from exchange_sessions import SessionCalendar, SessionState, session_on, volume_issue
from price_basis import (BasisError, PriceBasis, PriceSeries, RawBar, adjust_to_session,
                         adjustment_request_id, applicable_price_event_ids, forward_events_for_indicators,
                         tag_source_bars, validate_comparable_basis)
from security_identity import (EvidenceRef, IdentityRelationship, IdentityResolution, IntegrityIssue,
                               KnowledgeMode, LineageDecision, MarketRequest, SymbolInterval, resolve_identity,
                               evidence_known, stable_fingerprint, validate_identity_chain)


class CalculationKind(str, Enum):
    INDICATOR = "indicator"
    RANKING_FACTOR = "ranking_factor"
    CHART = "chart"
    FIBONACCI = "fibonacci"


class ImpactDisposition(str, Enum):
    NORMAL = "normal"
    WARN = "warn"
    UNAVAILABLE = "unavailable"
    RESET_HISTORY = "reset_history"


@dataclass(frozen=True)
class CalculationImpact:
    kind: CalculationKind
    field_names: tuple[str, ...]
    disposition: ImpactDisposition
    from_session: date | None
    through_session: date | None
    issue_codes: tuple[str, ...]


class ReadOnlyMarketSource(Protocol):
    def symbol_intervals(self, request: MarketRequest) -> Sequence[SymbolInterval]: ...
    def raw_notices(self, request: MarketRequest) -> Sequence[RawNotice]: ...
    def raw_bars(self, request: MarketRequest) -> Sequence[RawBar]: ...
    def calendar(self, request: MarketRequest) -> SessionCalendar: ...
    def delivery_by_session(self, request: MarketRequest) -> Mapping[date, Decimal | None | DeliveryObservation]: ...


class VersionedDecisionSource(Protocol):
    def identity_decisions(self, request: MarketRequest) -> Sequence[LineageDecision]: ...
    def action_decisions(self, request: MarketRequest) -> Sequence[ActionDecision]: ...
    def source_basis_evidence(self, request: MarketRequest) -> EvidenceRef | None: ...


@dataclass(frozen=True)
class DeliveryObservation:
    value: Decimal | None
    evidence: EvidenceRef


def _cutoff_exceeds_close(request: MarketRequest, calendar: SessionCalendar) -> bool:
    if request.knowledge_mode != KnowledgeMode.AS_KNOWN:
        return False
    lookup = session_on(calendar, request.asof_session)
    close = lookup.session.close_at if lookup.session is not None else None
    return close is None or request.known_at > close or request.information_cutoff > close


@dataclass(frozen=True)
class ResolvedMarketContext:
    request: MarketRequest
    identity: IdentityResolution
    actions: ActionResolution
    calendar: SessionCalendar
    raw_prices: PriceSeries
    comparable_prices: PriceSeries | None
    delivery_by_session: Mapping[date, Decimal | None]
    issues: tuple[IntegrityIssue, ...]
    input_fingerprint: str

    def __post_init__(self):
        # A future adapter must use build_market_context. In particular, it
        # cannot construct a seemingly usable AS_KNOWN context after close.
        if _cutoff_exceeds_close(self.request, self.calendar) and (
            self.comparable_prices is not None or not any(
                i.code == "AFTER_EXCHANGE_CLOSE" and i.severity == "blocking" for i in self.issues
            )
        ):
            raise ValueError("AS_KNOWN context bypassed exchange-close validation")


def build_market_context(request: MarketRequest, *, source_repository: ReadOnlyMarketSource,
                         decision_repository: VersionedDecisionSource) -> ResolvedMarketContext:
    """Assemble only provided evidence; no DuckDB adapter, network call, or write."""
    calendar = source_repository.calendar(request)
    if (calendar.exchange, calendar.version) != (request.exchange, request.calendar_version):
        raise ValueError("calendar version/exchange mismatch")
    identity = resolve_identity(source_repository.symbol_intervals(request),
                                decision_repository.identity_decisions(request), request=request)
    relevant_symbols = {r.symbol for r in identity.intervals} | {request.symbol}
    all_bars = tuple(source_repository.raw_bars(request))
    source_bars = tuple(sorted((b for b in all_bars
                                if b.exchange == request.exchange and b.date <= request.asof_session
                                and b.symbol in relevant_symbols and
                                (request.knowledge_mode == KnowledgeMode.CORRECTED_RESEARCH or
                                 evidence_known(b.source, request.known_at))),
                               key=lambda b: (b.date, b.bar_id)))
    aliases = {(r.symbol, r.isin) for r in identity.intervals}
    selected = tuple(b for b in source_bars if (b.symbol, b.isin) in aliases
                     and any(r.symbol == b.symbol and r.isin == b.isin and r.includes(b.date)
                             for r in identity.intervals))
    issues = list(identity.issues)
    if request.knowledge_mode == KnowledgeMode.AS_KNOWN and any(
        b.exchange == request.exchange and b.symbol in relevant_symbols and b.date <= request.asof_session
        and not evidence_known(b.source, request.known_at) for b in all_bars
    ):
        issues.append(IntegrityIssue("SOURCE_BAR_NOT_KNOWN", "blocking"))
    excluded_bars = tuple(b for b in source_bars if b not in selected)
    if excluded_bars:
        issues.append(IntegrityIssue("PRICE_BARS_OUTSIDE_VERIFIED_IDENTITY", "warning",
                                     tuple(b.date for b in excluded_bars)))
        # A NULL/other-ISIN interior bar is a real identity gap. Do not stitch
        # the same ISIN across it merely because excluded rows vanished.
        latest_gap = max(b.date for b in excluded_bars)
        if selected and any(b.date < latest_gap for b in selected):
            selected = tuple(b for b in selected if b.date > latest_gap)
            issues.append(IntegrityIssue("IDENTITY_GAP_RESET", "warning", (latest_gap,)))
    issues.extend(validate_identity_chain(identity, [(b.date, b.symbol, b.isin) for b in selected]))
    notice_rows = source_repository.raw_notices(request)
    actions = resolve_actions(notice_rows, decision_repository.action_decisions(request),
                              identity=identity, sessions=calendar, request=request)
    issues.extend(actions.issues)
    for action in actions.applicable:
        if not any(bar.date == action.ex_date for bar in selected):
            issues.append(IntegrityIssue("MISSING_EX_DATE_STOCK_BAR", "warning", (action.ex_date,),
                                         tuple(e.evidence_id for e in action.evidence),
                                         "Economic effective session is unchanged"))
    basis_evidence = decision_repository.source_basis_evidence(request)
    if (request.knowledge_mode == KnowledgeMode.AS_KNOWN and basis_evidence is not None and
            not evidence_known(basis_evidence, request.known_at)):
        basis_evidence = None
        issues.append(IntegrityIssue("BASIS_METHODOLOGY_NOT_KNOWN", "blocking"))
    raw = tag_source_bars(selected, source_basis_evidence=basis_evidence)
    issues.extend(raw.issues)
    if selected and not any(b.date == request.asof_session for b in selected):
        issues.append(IntegrityIssue("MISSING_CURRENT_STOCK_BAR", "blocking", (request.asof_session,)))
    if selected and any(b.declared_basis == PriceBasis.ADJUSTED_TO for b in selected):
        approved_ids = applicable_price_event_ids(raw, actions, request.asof_session)
        if raw.basis.kind == PriceBasis.UNKNOWN or raw.basis.applied_event_ids != approved_ids:
            issues.append(IntegrityIssue("ADJUSTED_EVENT_PROVENANCE_INCOMPLETE", "blocking"))
    comparable = None
    asof_lookup = session_on(calendar, request.asof_session)
    if asof_lookup.state != SessionState.TRADING_SESSION:
        issues.append(IntegrityIssue("ASOF_SESSION_NOT_VERIFIED", "blocking", (request.asof_session,)))
    elif (request.knowledge_mode == KnowledgeMode.AS_KNOWN and
          any(not evidence_known(e, request.known_at) for e in asof_lookup.evidence)):
        issues.append(IntegrityIssue("ASOF_CALENDAR_NOT_KNOWN", "blocking", (request.asof_session,)))
    if request.knowledge_mode == KnowledgeMode.AS_KNOWN:
        if _cutoff_exceeds_close(request, calendar):
            issues.append(IntegrityIssue("AFTER_EXCHANGE_CLOSE", "blocking", (request.asof_session,),
                                         detail="Missing close metadata or historical cutoff after verified close"))
        first_day = selected[0].date if selected else request.asof_session
        late_sessions = tuple(s.date for s in calendar.sessions if first_day <= s.date <= request.asof_session
                              and (s.close_at is None or not s.evidence or
                                   any(not evidence_known(e, request.known_at) for e in s.evidence)))
        late_closures = tuple(d for d, refs in calendar.verified_closures.items()
                              if first_day <= d <= request.asof_session and
                              any(not evidence_known(e, request.known_at) for e in refs))
        if late_sessions or late_closures:
            issues.append(IntegrityIssue("HISTORICAL_CALENDAR_NOT_KNOWN", "blocking",
                                         tuple(sorted(set(late_sessions + late_closures)))))
    blocked = any(i.severity == "blocking" for i in issues) or identity.status.value != "verified"
    if (not blocked and raw.basis.kind == PriceBasis.ADJUSTED_TO and identity.active_isin and
            (raw.basis.target_session, raw.basis.target_isin) ==
            (request.asof_session, identity.active_isin) and
            asof_lookup.state == SessionState.TRADING_SESSION):
        try:
            validate_comparable_basis(raw, actions, request.asof_session)
            comparable = raw
        except BasisError as exc:
            issues.append(IntegrityIssue("COMPARABLE_PRICE_UNAVAILABLE", "warning", detail=str(exc)))
    elif not blocked and raw.basis.kind == PriceBasis.RAW and identity.active_isin and selected and asof_lookup.state == SessionState.TRADING_SESSION:
        try:
            comparable = adjust_to_session(raw, actions, target_session=request.asof_session,
                                           target_isin=identity.active_isin,
                                           request_id=adjustment_request_id(raw, actions,
                                                                            target_session=request.asof_session,
                                                                            target_isin=identity.active_isin))
        except BasisError as exc:
            issues.append(IntegrityIssue("COMPARABLE_PRICE_UNAVAILABLE", "warning", detail=str(exc)))
    source_delivery = source_repository.delivery_by_session(request)
    delivery = {}
    for day, observation in source_delivery.items():
        if day > request.asof_session:
            continue
        if isinstance(observation, DeliveryObservation):
            if request.knowledge_mode == KnowledgeMode.AS_KNOWN and not evidence_known(observation.evidence, request.known_at):
                issues.append(IntegrityIssue("DELIVERY_EVIDENCE_NOT_KNOWN", "warning", (day,)))
                delivery[day] = None
            else:
                delivery[day] = observation.value
        elif request.knowledge_mode == KnowledgeMode.AS_KNOWN:
            issues.append(IntegrityIssue("DELIVERY_EVIDENCE_NOT_KNOWN", "warning", (day,)))
            delivery[day] = None
        else:
            delivery[day] = observation
    fingerprint = stable_fingerprint((request, identity.fingerprint, actions.fingerprint,
                                      calendar.content_fingerprint, raw.basis.source_fingerprint,
                                      source_delivery, delivery))
    return ResolvedMarketContext(request, identity, actions, calendar, raw, comparable, delivery,
                                 tuple(issues), fingerprint)


def indicator_inputs(context: ResolvedMarketContext) -> tuple[PriceSeries, tuple[ActionDecision, ...], SessionCalendar]:
    if context.identity.status.value != "verified" or any(i.severity == "blocking" for i in context.issues):
        raise BasisError("market integrity context is not verified for indicator inputs")
    return context.raw_prices, forward_events_for_indicators(context.raw_prices, context.actions), context.calendar


def comparable_inputs(context: ResolvedMarketContext) -> PriceSeries | IntegrityIssue:
    blocking = next((i for i in context.issues if i.severity == "blocking"), None)
    if blocking:
        return blocking
    if context.comparable_prices is None:
        return IntegrityIssue("COMPARABLE_PRICE_UNAVAILABLE", "blocking", detail="No verified comparable basis")
    return context.comparable_prices


_PRICE_INDICATORS = {"ema20", "ema50", "ema200", "rsi14", "atr14", "adr5", "adr10", "adr20",
                     "nr4", "nr7", "bb_width", "bb_squeeze", "relative_volume", "volume_expansion"}
_DELIVERY = {"delivery_pct", "delivery_trend", "delivery_quantity"}
_VOLUME = {"relative_volume", "volume_expansion"}
_RANKING_PRICE = {"trend", "momentum", "volatility", "relative_strength", "price_performance"}
_RANKING_MIXED = {"accumulation"}
_PRICE_BASIS_ONLY_BLOCKERS = {"UNKNOWN_SOURCE_PRICE_BASIS", "BASIS_METHODOLOGY_NOT_KNOWN",
                              "ADJUSTED_EVENT_PROVENANCE_INCOMPLETE"}


def _affected(kind: CalculationKind, names: tuple[str, ...]) -> tuple[str, ...]:
    if kind == CalculationKind.INDICATOR:
        return tuple(n for n in names if n in _PRICE_INDICATORS or n not in _DELIVERY)
    if kind == CalculationKind.RANKING_FACTOR:
        return tuple(n for n in names if n in _RANKING_PRICE or n in _RANKING_MIXED or n not in _DELIVERY)
    if kind == CalculationKind.FIBONACCI:
        return names
    # Raw chart display remains available, but adjusted overlays do not.
    return tuple(n for n in names if n.lower() != "raw_ohlcv")


def impact_for(context: ResolvedMarketContext, *, kind: CalculationKind,
               field_names: Sequence[str], window_start: date, window_end: date) -> CalculationImpact:
    if window_start > window_end or window_end > context.request.asof_session:
        raise ValueError("impact window outside request")
    names = tuple(field_names)
    affected = _affected(kind, names)
    disposition = ImpactDisposition.NORMAL
    codes: list[str] = []
    from_day = None
    delivery_only = bool(names) and all(n in _DELIVERY for n in names)
    blocking = tuple(i.code for i in context.issues if i.severity == "blocking" and
                     not (delivery_only and i.code in _PRICE_BASIS_ONLY_BLOCKERS))
    if blocking and names:
        disposition = ImpactDisposition.UNAVAILABLE
        codes.extend(blocking)
        affected = names
    if context.identity.status.value != "verified" and names:
        disposition = ImpactDisposition.UNAVAILABLE
        codes.append("IDENTITY_UNRESOLVED")
        affected = names
    if any(n in _VOLUME or n in _RANKING_MIXED for n in names):
        missing_volume = volume_issue(tuple(b for b in context.raw_prices.bars if window_start <= b.date <= window_end))
        if missing_volume:
            codes.append(missing_volume.code)
            disposition = ImpactDisposition.UNAVAILABLE
    if any(n in _DELIVERY or n in _RANKING_MIXED for n in names):
        # The caller's window includes warm-up sessions when needed. Delivery
        # is independently sourced, so price-bar presence is not its gate.
        required_delivery_dates = tuple(s.date for s in context.calendar.sessions
                                        if window_start <= s.date <= window_end and
                                        session_on(context.calendar, s.date).state == SessionState.TRADING_SESSION)
        if not required_delivery_dates or any(context.delivery_by_session.get(d) is None
                                              for d in required_delivery_dates):
            codes.append("MISSING_DELIVERY")
            affected = tuple(n for n in names if n in affected or n in _DELIVERY)
            if any(n in _DELIVERY for n in names):
                disposition = ImpactDisposition.UNAVAILABLE
            elif disposition == ImpactDisposition.NORMAL:
                disposition = ImpactDisposition.WARN
    for link in context.identity.excluded_links:
        if (link.relation == IdentityRelationship.UNRELATED_SYMBOL_REUSE and
                window_start < link.effective_session <= window_end):
            if disposition != ImpactDisposition.UNAVAILABLE:
                disposition = ImpactDisposition.RESET_HISTORY
            affected = names
            codes.append("UNRELATED_SECURITY_BOUNDARY")
            from_day = link.effective_session
    for action in context.actions.unresolved:
        if not (window_start < action.ex_date <= window_end) or not affected:
            continue
        codes.append("UNRESOLVED_" + action.action_type.upper())
        from_day = action.ex_date if from_day is None else min(from_day, action.ex_date)
        if kind == CalculationKind.CHART:
            if disposition == ImpactDisposition.NORMAL:
                disposition = ImpactDisposition.WARN
        elif disposition != ImpactDisposition.RESET_HISTORY:
            disposition = ImpactDisposition.UNAVAILABLE
    # Unknown source basis blocks adjusted price analytics, but not sourced delivery percentages or raw chart bars.
    if context.raw_prices.basis.kind == PriceBasis.UNKNOWN and affected and kind != CalculationKind.CHART:
        codes.append("UNKNOWN_SOURCE_PRICE_BASIS")
        if disposition != ImpactDisposition.RESET_HISTORY:
            disposition = ImpactDisposition.UNAVAILABLE
    if kind == CalculationKind.CHART and context.raw_prices.basis.kind == PriceBasis.UNKNOWN and affected:
        codes.append("UNKNOWN_SOURCE_PRICE_BASIS")
        if disposition == ImpactDisposition.NORMAL:
            disposition = ImpactDisposition.WARN
    return CalculationImpact(kind, affected if codes else (), disposition, from_day,
                             window_end if codes else None, tuple(dict.fromkeys(codes)))
