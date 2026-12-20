"""Evidence-gated economic events, independent of security lineage approval."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Sequence

from security_identity import (DecisionStatus, EvidenceRef, IdentityResolution, IntegrityIssue,
                               KnowledgeMode, MarketRequest, _utc_aware, evidence_known, stable_fingerprint)
from exchange_sessions import SessionCalendar, SessionState, session_on


@dataclass(frozen=True)
class RawNotice:
    notice_id: str
    exchange: str
    raw_symbol: str
    raw_isin: str | None
    ex_date: date
    record_date: date | None
    action_type: str
    ratio_num: Decimal | None
    ratio_den: Decimal | None
    face_value_from: Decimal | None
    face_value_to: Decimal | None
    raw_subject: str
    source: EvidenceRef

    def __post_init__(self):
        if not self.notice_id or not self.exchange or not self.raw_symbol:
            raise ValueError("notice identity required")


@dataclass(frozen=True)
class ActionDecision:
    economic_event_id: str
    notice_ids: tuple[str, ...]
    action_type: Literal["split", "bonus", "rights", "demerger", "merger", "other"]
    status: DecisionStatus
    predecessor_isin: str | None
    successor_isin: str | None
    ex_date: date
    effective_session_id: int | None
    identity_decision_id: str | None
    price_factor: Decimal | None
    share_volume_factor: Decimal | None
    available_at: datetime | None
    evidence: tuple[EvidenceRef, ...]
    decision_version: str
    reason: str
    reviewed_notice_identities: tuple[tuple[str, str, str | None], ...] = ()
    adjudicated_notice_ids: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.economic_event_id or not self.notice_ids or not self.decision_version:
            raise ValueError("event ID, notice IDs and decision version required")
        if len(set(self.notice_ids)) != len(self.notice_ids):
            raise ValueError("duplicate notice ID in one event")
        _utc_aware(self.available_at, "action available_at")
        if self.status == DecisionStatus.VERIFIED and not self.evidence:
            raise ValueError("verified action needs evidence")
        if self.price_factor is not None and self.price_factor <= 0:
            raise ValueError("price factor must be positive")
        if self.share_volume_factor is not None and self.share_volume_factor <= 0:
            raise ValueError("volume factor must be positive")

    @property
    def decision_fingerprint(self) -> str:
        return stable_fingerprint(self)


@dataclass(frozen=True)
class ActionResolution:
    applicable: tuple[ActionDecision, ...]
    unresolved: tuple[ActionDecision, ...]
    rejected: tuple[ActionDecision, ...]
    raw_notices: tuple[RawNotice, ...]
    issues: tuple[IntegrityIssue, ...]

    @property
    def fingerprint(self) -> str:
        return stable_fingerprint(self)


def _terms(notice: RawNotice) -> tuple:
    return (notice.ratio_num, notice.ratio_den, notice.face_value_from, notice.face_value_to)


def _notice_factor(notice: RawNotice) -> Decimal | None:
    if notice.action_type == "split" and notice.face_value_from and notice.face_value_to:
        return notice.face_value_to / notice.face_value_from
    if notice.action_type == "bonus" and notice.ratio_num is not None and notice.ratio_den is not None:
        if notice.ratio_num >= 0 and notice.ratio_den > 0:
            return notice.ratio_den / (notice.ratio_num + notice.ratio_den)
    return None


def group_notice_candidates(notices: Sequence[RawNotice], identity: IdentityResolution) -> tuple[tuple[RawNotice, ...], ...]:
    """Group plausible duplicate notices; grouping does not verify an event."""
    aliases = {r.symbol for r in identity.intervals}
    isins = {r.isin for r in identity.intervals if r.isin}
    groups: dict[tuple, list[RawNotice]] = {}
    for notice in notices:
        if notice.raw_symbol not in aliases and notice.raw_isin not in isins:
            continue
        # Same symbol with a different ISIN is not enough for applicability; it is only a candidate.
        key = (notice.exchange, notice.ex_date, notice.action_type, notice.raw_symbol, notice.raw_isin)
        groups.setdefault(key, []).append(notice)
    return tuple(tuple(sorted(group, key=lambda n: n.notice_id)) for _, group in sorted(groups.items(), key=lambda item: str(item[0])))


def _candidate(group: tuple[RawNotice, ...], request: MarketRequest, reason: str) -> ActionDecision:
    first = group[0]
    return ActionDecision("candidate:" + stable_fingerprint(tuple(n.notice_id for n in group))[:24],
                          tuple(n.notice_id for n in group), first.action_type if first.action_type in
                          ("split", "bonus", "rights", "demerger", "merger") else "other",
                          DecisionStatus.UNRESOLVED, first.raw_isin, None, first.ex_date, None, None,
                          None, None, None, (), request.decision_version, reason)


def _identity_allows(decision: ActionDecision, identity: IdentityResolution, group: tuple[RawNotice, ...]) -> bool:
    pred, succ = decision.predecessor_isin, decision.successor_isin
    known = {r.isin for r in identity.intervals if r.isin}
    if pred is None or pred not in known:
        return False
    if not any(r.isin == pred and r.valid_from <= decision.ex_date and
               (r.includes(decision.ex_date) or r.valid_to_exclusive == decision.ex_date)
               for r in identity.intervals):
        return False
    reviewed = {row[0]: row[1:] for row in decision.reviewed_notice_identities}
    if set(reviewed) != set(decision.notice_ids) or any(
        reviewed.get(n.notice_id) != (n.raw_symbol, n.raw_isin) for n in group
    ):
        return False
    for n in group:
        if n.raw_isin not in (None, pred, succ):
            return False
        dated_match = any(r.symbol == n.raw_symbol and r.isin == n.raw_isin and r.includes(n.ex_date)
                          for r in identity.intervals)
        predecessor_match = any(r.symbol == n.raw_symbol and r.isin == n.raw_isin and
                                r.valid_to_exclusive == n.ex_date for r in identity.intervals)
        if not (dated_match or predecessor_match):
            if n.notice_id not in decision.adjudicated_notice_ids:
                return False
            if n.raw_isin is None and succ in (None, pred) and any(
                r.symbol == n.raw_symbol and r.isin == pred and r.includes(n.ex_date)
                for r in identity.intervals
            ):
                continue  # Explicit same-security notice review; no ISIN bridge is inferred.
            if n.raw_isin not in (None, pred) or not decision.identity_decision_id:
                return False
            if not any(link.decision_id == decision.identity_decision_id and
                       link.predecessor_isin == pred and link.predecessor_symbol == n.raw_symbol
                       and link.effective_session == n.ex_date
                       for link in identity.approved_links):
                return False
    if succ is None or succ == pred:
        return True
    return any(link.decision_id == decision.identity_decision_id and link.predecessor_isin == pred
               and link.successor_isin == succ and link.status == DecisionStatus.VERIFIED
               for link in identity.approved_links)


def resolve_actions(notices: Sequence[RawNotice], decisions: Sequence[ActionDecision], *,
                    identity: IdentityResolution, sessions: SessionCalendar,
                    request: MarketRequest) -> ActionResolution:
    """Resolve only visible notices with separately evidenced decisions and ex-date sessions."""
    relevant = [d for d in decisions if d.decision_version == request.decision_version]
    by_event: dict[str, ActionDecision] = {}
    notice_events: dict[str, str] = {}
    for d in relevant:
        prior = by_event.get(d.economic_event_id)
        if prior is not None and prior != d:
            raise ValueError("conflicting duplicate economic event ID")
        by_event[d.economic_event_id] = d
        for notice_id in d.notice_ids:
            if notice_id in notice_events and notice_events[notice_id] != d.economic_event_id:
                raise ValueError("notice assigned to multiple economic events")
            notice_events[notice_id] = d.economic_event_id
    visible = tuple(sorted((n for n in notices if n.exchange == request.exchange and n.ex_date <= request.asof_session
                            and (request.knowledge_mode == KnowledgeMode.CORRECTED_RESEARCH
                                 or evidence_known(n.source, request.known_at))),
                           key=lambda n: (n.ex_date, n.notice_id)))
    groups = group_notice_candidates(visible, identity)
    by_notice: dict[str, list[ActionDecision]] = {}
    for d in relevant:
        if d.decision_version == request.decision_version:
            for notice_id in d.notice_ids:
                by_notice.setdefault(notice_id, []).append(d)
    applicable: list[ActionDecision] = []
    unresolved: list[ActionDecision] = []
    rejected: list[ActionDecision] = []
    issues: list[IntegrityIssue] = []
    seen_events: set[str] = set()
    for group in groups:
        ids = {n.notice_id for n in group}
        found = {d.economic_event_id: d for n in group for d in by_notice.get(n.notice_id, ())}
        conflicting_terms = len({_terms(n) for n in group}) > 1
        if len(found) != 1:
            reason = "conflicting or absent economic-event decision" if found else "no reviewed action decision"
            unresolved.append(_candidate(group, request, reason))
            issues.append(IntegrityIssue("ACTION_DECISION_CONFLICT" if found or conflicting_terms else "ACTION_UNVERIFIED",
                                         "warning", (group[0].ex_date,), tuple(n.source.evidence_id for n in group), reason))
            continue
        decision = next(iter(found.values()))
        reason = None
        if set(decision.notice_ids) != ids:
            reason = "decision does not cover every candidate duplicate notice"
        elif decision.ex_date != group[0].ex_date or decision.action_type != group[0].action_type:
            reason = "decision event fields do not match notices"
        elif request.knowledge_mode == KnowledgeMode.AS_KNOWN and any(not evidence_known(n.source, request.known_at) for n in group):
            reason = "notice availability unknown"
        elif request.knowledge_mode == KnowledgeMode.AS_KNOWN and (decision.available_at is None or decision.available_at > request.known_at):
            reason = "decision unavailable at known-at timestamp"
        elif request.knowledge_mode == KnowledgeMode.AS_KNOWN and any(
            not evidence_known(e, request.known_at) for e in decision.evidence
        ):
            reason = "decision evidence unavailable at known-at timestamp"
        elif decision.status == DecisionStatus.UNRESOLVED:
            reason = decision.reason or "action decision unresolved"
        elif decision.status == DecisionStatus.VERIFIED and not _identity_allows(decision, identity, group):
            reason = "action identity applicability unverified"
        lookup = session_on(sessions, decision.ex_date)
        if decision.status == DecisionStatus.VERIFIED and lookup.state != SessionState.TRADING_SESSION:
            reason = "ex-date is not a verified trading session"
        if (decision.status == DecisionStatus.VERIFIED and request.knowledge_mode == KnowledgeMode.AS_KNOWN
                and any(not evidence_known(e, request.known_at) for e in lookup.evidence)):
            reason = "ex-date calendar evidence unavailable at known-at timestamp"
        if decision.status == DecisionStatus.VERIFIED and reason is None and decision.action_type in ("split", "bonus"):
            factors = {_notice_factor(n) for n in group}
            if decision.price_factor is None or decision.share_volume_factor is None or None in factors:
                reason = "split/bonus factor unavailable"
            elif decision.price_factor not in factors or decision.share_volume_factor != 1 / decision.price_factor:
                reason = "decision factor disagrees with notice terms"
            elif conflicting_terms:
                reason = "conflicting notice terms require explicit resolution"
        if decision.status == DecisionStatus.REJECTED and reason is None:
            rejected.append(decision)
            continue
        if reason is not None:
            unresolved.append(replace(decision, status=DecisionStatus.UNRESOLVED, reason=reason))
            issues.append(IntegrityIssue("ACTION_UNRESOLVED", "warning", (decision.ex_date,),
                                         tuple(e.evidence_id for e in decision.evidence), reason))
            continue
        if decision.economic_event_id in seen_events:
            raise ValueError("duplicate economic event ID")
        seen_events.add(decision.economic_event_id)
        if decision.status == DecisionStatus.VERIFIED:
            assert lookup.session is not None
            if decision.effective_session_id not in (None, lookup.session.session_id):
                raise ValueError("decision effective session does not match ex-date calendar")
            applicable.append(replace(decision, effective_session_id=lookup.session.session_id))
        else:
            unresolved.append(decision)
    return ActionResolution(tuple(applicable), tuple(unresolved), tuple(rejected), visible, tuple(issues))
