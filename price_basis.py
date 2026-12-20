"""Explicit price/share-basis transformations with event replay protection."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Sequence

from corporate_action_resolver import ActionDecision, ActionResolution
from security_identity import EvidenceRef, IntegrityIssue, stable_fingerprint


class PriceBasis(str, Enum):
    RAW = "raw"
    ADJUSTED_TO = "adjusted_to"
    UNKNOWN = "unknown"


class BasisError(ValueError):
    pass


class UnknownBasisError(BasisError):
    pass


class BasisReplayError(BasisError):
    pass


class BasisProvenanceError(BasisError):
    pass


@dataclass(frozen=True)
class RawBar:
    bar_id: str
    exchange: str
    series: str
    symbol: str
    isin: str | None
    date: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal | None
    source: EvidenceRef
    declared_basis: PriceBasis
    source_target_session: date | None = None
    source_target_isin: str | None = None
    source_applied_event_ids: tuple[str, ...] | None = None

    def __post_init__(self):
        if not self.bar_id or not self.exchange or not self.symbol:
            raise ValueError("bar identity required")
        if self.declared_basis == PriceBasis.RAW and (self.source_target_session is not None or
                                                     self.source_target_isin is not None or
                                                     self.source_applied_event_ids not in (None, ())):
            raise ValueError("raw bar cannot declare prior adjustment")
        if self.low <= 0 or self.low > min(self.open, self.close) or max(self.open, self.close) > self.high:
            raise ValueError("invalid OHLC")
        if self.volume is not None and self.volume < 0:
            raise ValueError("invalid volume")


@dataclass(frozen=True)
class PriceBar:
    origin_bar_id: str
    date: date
    symbol: str
    isin: str | None
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal | None


@dataclass(frozen=True)
class TransformationRecord:
    request_id: str
    input_fingerprint: str
    output_fingerprint: str
    action_resolution_fingerprint: str
    event_ids: tuple[str, ...]
    from_basis: PriceBasis
    to_basis: PriceBasis
    target_session: date
    target_isin: str


@dataclass(frozen=True)
class BasisMetadata:
    kind: PriceBasis
    target_session: date | None
    target_isin: str | None
    applied_event_ids: frozenset[str]
    source_fingerprint: str
    decision_version: str
    calendar_version: str
    transformation_history: tuple[TransformationRecord, ...]


@dataclass(frozen=True)
class PriceSeries:
    bars: tuple[PriceBar, ...]
    basis: BasisMetadata
    issues: tuple[IntegrityIssue, ...]


def tag_source_bars(bars: Sequence[RawBar], *, source_basis_evidence: EvidenceRef | None) -> PriceSeries:
    """Tag source bars only from explicit methodology evidence; never infer Tej/FYERS basis."""
    ordered = tuple(sorted(bars, key=lambda b: (b.date, b.bar_id)))
    if len({b.bar_id for b in ordered}) != len(ordered):
        raise BasisProvenanceError("duplicate source bar ID")
    if len({b.date for b in ordered}) != len(ordered):
        raise BasisProvenanceError("duplicate source date")
    kind = ordered[0].declared_basis if ordered else PriceBasis.UNKNOWN
    if any(b.declared_basis != kind for b in ordered):
        kind = PriceBasis.UNKNOWN
    if (source_basis_evidence is None or source_basis_evidence.methodology_basis != kind.value
            or source_basis_evidence.effective_from is None
            or any(source_basis_evidence.source != b.source.source
                   or b.date < source_basis_evidence.effective_from
                   or (source_basis_evidence.effective_to_exclusive is not None
                       and b.date >= source_basis_evidence.effective_to_exclusive)
                   for b in ordered)):
        kind = PriceBasis.UNKNOWN
    target_session = ordered[0].source_target_session if ordered else None
    target_isin = ordered[0].source_target_isin if ordered else None
    source_events = ordered[0].source_applied_event_ids if ordered else None
    if kind == PriceBasis.ADJUSTED_TO and (target_session is None or target_isin is None or
                                         not source_events or len(set(source_events)) != len(source_events) or
                                         any((b.source_target_session, b.source_target_isin,
                                              b.source_applied_event_ids) != (target_session, target_isin, source_events)
                                             for b in ordered)):
        kind = PriceBasis.UNKNOWN
    if kind == PriceBasis.RAW:
        target_session, target_isin = None, None
    output = tuple(PriceBar(b.bar_id, b.date, b.symbol, b.isin, b.open, b.high, b.low, b.close, b.volume)
                   for b in ordered)
    digest = stable_fingerprint((ordered, source_basis_evidence))
    issues = () if kind != PriceBasis.UNKNOWN else (IntegrityIssue("UNKNOWN_SOURCE_PRICE_BASIS", "blocking"),)
    applied = frozenset(source_events or ()) if kind == PriceBasis.ADJUSTED_TO else frozenset()
    return PriceSeries(output, BasisMetadata(kind, target_session, target_isin, applied, digest,
                                             "source", "source", ()), issues)


def _events_through(actions: ActionResolution, target: date) -> tuple[ActionDecision, ...]:
    events = tuple(sorted((a for a in actions.applicable if a.ex_date <= target and a.price_factor is not None),
                          key=lambda a: (a.ex_date, a.economic_event_id)))
    ids = [a.economic_event_id for a in events]
    if len(set(ids)) != len(ids):
        raise BasisReplayError("duplicate economic event ID")
    return events


def applicable_price_event_ids(series: PriceSeries, actions: ActionResolution, target: date) -> frozenset[str]:
    """Only approved price-factor events crossing this series' actual bar history."""
    return frozenset(a.economic_event_id for a in _events_through(actions, target)
                     if any(bar.date < a.ex_date for bar in series.bars))


def adjustment_request_id(series: PriceSeries, actions: ActionResolution, *, target_session: date,
                          target_isin: str, explicit: bool = False) -> str:
    """Canonical request ID binds source, action decisions, prior and target bases."""
    events = _events_through(actions, target_session)
    return stable_fingerprint(("explicit" if explicit else "initial", series.basis.source_fingerprint,
                               series.basis.decision_version, series.basis.calendar_version,
                               series.basis.target_session if explicit else None,
                               series.basis.target_isin if explicit else None,
                               tuple((a.economic_event_id, a.decision_fingerprint) for a in events),
                               target_session, target_isin))


def _check_unresolved(series: PriceSeries, actions: ActionResolution, target: date) -> None:
    if not series.bars:
        return
    first = series.bars[0].date
    if any(first < a.ex_date <= target for a in actions.unresolved):
        raise BasisError("unresolved action crosses comparable price history")


def _check_adjusted_source_events(series: PriceSeries, actions: ActionResolution) -> None:
    if series.basis.kind != PriceBasis.ADJUSTED_TO or series.basis.transformation_history:
        return
    target = series.basis.target_session
    if target is None:
        raise BasisProvenanceError("adjusted source has no target")
    expected = applicable_price_event_ids(series, actions, target)
    if series.basis.applied_event_ids != expected:
        raise BasisProvenanceError("adjusted source event IDs differ from approved actions")


def validate_comparable_basis(series: PriceSeries, actions: ActionResolution, target: date) -> None:
    """Shared action gate for RAW adjustment and adjusted-source passthrough."""
    _check_unresolved(series, actions, target)
    _check_adjusted_source_events(series, actions)


def _apply_events(series: PriceSeries, events: tuple[ActionDecision, ...], *, target_session: date,
                  target_isin: str, request_id: str, action_resolution_fingerprint: str) -> PriceSeries:
    converted = []
    for bar in series.bars:
        factor = Decimal(1)
        volume_factor = Decimal(1)
        for action in events:
            if bar.date < action.ex_date:
                assert action.price_factor is not None and action.share_volume_factor is not None
                factor *= action.price_factor
                volume_factor *= action.share_volume_factor
        converted.append(replace(bar, open=bar.open * factor, high=bar.high * factor,
                                 low=bar.low * factor, close=bar.close * factor,
                                 volume=bar.volume * volume_factor if bar.volume is not None else None))
    output = tuple(converted)
    event_ids = tuple(a.economic_event_id for a in events)
    history = series.basis.transformation_history
    record = TransformationRecord(request_id, stable_fingerprint(series.bars), stable_fingerprint(output),
                                  action_resolution_fingerprint, event_ids, series.basis.kind, PriceBasis.ADJUSTED_TO,
                                  target_session, target_isin)
    basis = replace(series.basis, kind=PriceBasis.ADJUSTED_TO, target_session=target_session,
                    target_isin=target_isin, applied_event_ids=series.basis.applied_event_ids | frozenset(event_ids),
                    transformation_history=history + (record,))
    return PriceSeries(output, basis, series.issues)


def adjust_to_session(series: PriceSeries, actions: ActionResolution, *, target_session: date,
                      target_isin: str, request_id: str) -> PriceSeries:
    if not request_id or not target_isin:
        raise ValueError("request ID and target ISIN required")
    if any(bar.date > target_session for bar in series.bars):
        raise BasisError("price series contains a future bar beyond target")
    if series.basis.kind == PriceBasis.UNKNOWN:
        raise UnknownBasisError("original price basis unknown")
    validate_comparable_basis(series, actions, target_session)
    events = tuple(a for a in _events_through(actions, target_session)
                   if any(bar.date < a.ex_date for bar in series.bars))
    selected_ids = tuple(a.economic_event_id for a in events)
    prior = next((r for r in series.basis.transformation_history if r.request_id == request_id), None)
    if prior is not None:
        if ((prior.target_session, prior.target_isin, prior.event_ids, prior.action_resolution_fingerprint) !=
                (target_session, target_isin, selected_ids, actions.fingerprint)):
            raise BasisProvenanceError("request ID reused with different target or events")
        if series.basis.source_fingerprint == "" or stable_fingerprint(series.bars) != prior.output_fingerprint:
            raise BasisProvenanceError("request ID reused with changed source/output")
        return series
    if series.basis.applied_event_ids & frozenset(selected_ids):
        raise BasisReplayError("event replayed through another path")
    expected_id = adjustment_request_id(series, actions, target_session=target_session, target_isin=target_isin)
    if request_id != expected_id:
        raise BasisProvenanceError("request ID does not match source, events and target")
    if series.bars and series.bars[-1].isin != target_isin and not any(a.successor_isin == target_isin for a in events):
        raise BasisError("target ISIN is not evidenced by bars or approved action")
    if series.basis.kind != PriceBasis.RAW:
        raise BasisError("target change requires explicit transformation")
    if any(a.share_volume_factor is None for a in events):
        raise BasisError("share-volume factor unavailable")
    return _apply_events(series, events, target_session=target_session,
                         target_isin=target_isin, request_id=request_id,
                         action_resolution_fingerprint=actions.fingerprint)


def transform_basis_explicitly(series: PriceSeries, actions: ActionResolution, *,
                               new_target_session: date, new_target_isin: str, request_id: str) -> PriceSeries:
    if series.basis.kind == PriceBasis.UNKNOWN:
        raise UnknownBasisError("original price basis unknown")
    validate_comparable_basis(series, actions, new_target_session)
    prior = next((r for r in series.basis.transformation_history if r.request_id == request_id), None)
    if prior is not None:
        if ((prior.target_session, prior.target_isin, prior.action_resolution_fingerprint) !=
                (new_target_session, new_target_isin, actions.fingerprint) or
                stable_fingerprint(series.bars) != prior.output_fingerprint):
            raise BasisProvenanceError("explicit transform request changed")
        return series
    if series.basis.kind == PriceBasis.RAW:
        return adjust_to_session(series, actions, target_session=new_target_session,
                                 target_isin=new_target_isin, request_id=request_id)
    if request_id != adjustment_request_id(series, actions, target_session=new_target_session,
                                          target_isin=new_target_isin, explicit=True):
        raise BasisProvenanceError("explicit request ID does not match source, events and target")
    old = series.basis.target_session
    assert old is not None
    if new_target_session < old:
        raise BasisError("backward retarget requires original raw series")
    if new_target_session == old and new_target_isin != series.basis.target_isin:
        raise BasisError("same-date ISIN retarget needs a verified transition")
    _check_unresolved(series, actions, new_target_session)
    all_events = _events_through(actions, new_target_session)
    new_events = tuple(a for a in all_events if old < a.ex_date <= new_target_session)
    if new_target_isin != series.basis.target_isin and not any(a.successor_isin == new_target_isin for a in new_events):
        raise BasisError("new target ISIN has no verified action transition")
    if series.basis.applied_event_ids & {a.economic_event_id for a in new_events}:
        raise BasisReplayError("event already applied")
    if any(a.share_volume_factor is None for a in new_events):
        raise BasisError("share-volume factor unavailable")
    return _apply_events(series, new_events, target_session=new_target_session,
                         target_isin=new_target_isin, request_id=request_id,
                         action_resolution_fingerprint=actions.fingerprint)


def forward_events_for_indicators(series: PriceSeries, actions: ActionResolution) -> tuple[ActionDecision, ...]:
    if series.basis.kind == PriceBasis.UNKNOWN:
        raise UnknownBasisError("original price basis unknown")
    if series.basis.kind != PriceBasis.RAW or series.basis.applied_event_ids:
        raise BasisReplayError("forward indicators require raw unadjusted bars")
    _check_unresolved(series, actions, series.bars[-1].date if series.bars else date.min)
    return tuple(a for a in actions.applicable if a.price_factor is not None)
