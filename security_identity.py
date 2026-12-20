"""Dated, evidence-aware security identity resolution. No market-data I/O."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from enum import Enum
from hashlib import sha256
import json
from typing import Literal, Sequence


class DecisionStatus(str, Enum):
    VERIFIED = "verified"
    UNRESOLVED = "unresolved"
    REJECTED = "rejected"


class KnowledgeMode(str, Enum):
    AS_KNOWN = "as_known"
    CORRECTED_RESEARCH = "corrected_research"


class IdentityRelationship(str, Enum):
    SAME_ISIN_SYMBOL_RENAME = "same_isin_symbol_rename"
    SAME_SECURITY_ISIN_TRANSITION = "same_security_isin_transition"
    RESTRUCTURING_SUCCESSOR = "restructuring_successor"
    UNRELATED_SYMBOL_REUSE = "unrelated_symbol_reuse"


def _canonical(value):
    if hasattr(value, "__dataclass_fields__"):
        return _canonical(asdict(value))
    if isinstance(value, dict):
        return {str(k): _canonical(v) for k, v in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [_canonical(v) for v in value]
        return sorted(items, key=lambda v: json.dumps(v, sort_keys=True)) if isinstance(value, (set, frozenset)) else items
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    from decimal import Decimal
    if isinstance(value, Decimal):
        return str(value)
    return value


def stable_fingerprint(value) -> str:
    """Content hash for deterministic decisions, not an evidence approval."""
    return sha256(json.dumps(_canonical(value), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _utc_aware(value: datetime | None, name: str, *, required: bool = False) -> None:
    if value is None:
        if required:
            raise ValueError(f"{name} is required")
        return
    if value.tzinfo is None or value.utcoffset() is None or value.utcoffset().total_seconds() != 0:
        raise ValueError(f"{name} must be timezone-aware UTC")


@dataclass(frozen=True)
class EvidenceRef:
    evidence_id: str
    source: str
    locator: str | None = None
    sha256: str | None = None
    published_at: datetime | None = None
    captured_at: datetime | None = None
    methodology_basis: str | None = None
    effective_from: date | None = None
    effective_to_exclusive: date | None = None

    def __post_init__(self):
        if not self.evidence_id or not self.source:
            raise ValueError("evidence ID and source are required")
        _utc_aware(self.published_at, "published_at")
        _utc_aware(self.captured_at, "captured_at")
        if self.effective_from and self.effective_to_exclusive and self.effective_from >= self.effective_to_exclusive:
            raise ValueError("invalid evidence effective period")


def evidence_known(evidence: EvidenceRef, known_at: datetime) -> bool:
    return (evidence.published_at is not None and evidence.captured_at is not None
            and evidence.published_at <= known_at and evidence.captured_at <= known_at)


@dataclass(frozen=True)
class MarketRequest:
    exchange: str
    symbol: str
    asof_session: date
    known_at: datetime
    knowledge_mode: KnowledgeMode
    decision_version: str
    calendar_version: str
    information_cutoff: datetime | None = None

    def __post_init__(self):
        _utc_aware(self.known_at, "known_at", required=True)
        if not all((self.exchange, self.symbol, self.decision_version, self.calendar_version)):
            raise ValueError("request identifiers and versions are required")
        if not isinstance(self.asof_session, date) or isinstance(self.asof_session, datetime):
            raise ValueError("asof_session must be a date")
        if not isinstance(self.knowledge_mode, KnowledgeMode):
            raise ValueError("knowledge_mode must be explicit")
        if self.knowledge_mode == KnowledgeMode.AS_KNOWN:
            _utc_aware(self.information_cutoff, "information_cutoff", required=True)
            if self.known_at > self.information_cutoff:
                raise ValueError("known_at exceeds explicit information cutoff")


@dataclass(frozen=True)
class IntegrityIssue:
    code: str
    severity: Literal["warning", "blocking"]
    affected_dates: tuple[date, ...] = ()
    evidence_ids: tuple[str, ...] = ()
    detail: str = ""


@dataclass(frozen=True)
class SymbolInterval:
    exchange: str
    symbol: str
    isin: str | None
    valid_from: date
    valid_to_exclusive: date | None
    raw_valid_to: date | None
    source_row_id: str
    evidence: tuple[EvidenceRef, ...] = ()

    def __post_init__(self):
        if not self.exchange or not self.symbol or not self.source_row_id:
            raise ValueError("interval identity/source is required")
        if self.valid_to_exclusive is not None and self.valid_to_exclusive <= self.valid_from:
            raise ValueError("invalid interval")

    def includes(self, day: date) -> bool:
        return self.valid_from <= day and (self.valid_to_exclusive is None or day < self.valid_to_exclusive)


@dataclass(frozen=True)
class LineageDecision:
    decision_id: str
    predecessor_isin: str
    successor_isin: str
    predecessor_symbol: str
    successor_symbol: str
    effective_session: date
    relation: IdentityRelationship
    status: DecisionStatus
    available_at: datetime | None
    evidence: tuple[EvidenceRef, ...]
    decision_version: str
    reason: str

    def __post_init__(self):
        if not self.decision_id or not self.decision_version:
            raise ValueError("identity decision ID/version required")
        _utc_aware(self.available_at, "identity available_at")
        if self.status == DecisionStatus.VERIFIED and not self.evidence:
            raise ValueError("verified identity needs evidence")
        if self.relation == IdentityRelationship.SAME_ISIN_SYMBOL_RENAME and self.predecessor_isin != self.successor_isin:
            raise ValueError("rename requires the same ISIN")
        if self.relation in (IdentityRelationship.SAME_SECURITY_ISIN_TRANSITION, IdentityRelationship.RESTRUCTURING_SUCCESSOR) and self.predecessor_isin == self.successor_isin:
            raise ValueError("cross-ISIN relationship requires different ISINs")


@dataclass(frozen=True)
class IdentityResolution:
    requested_symbol: str
    active_isin: str | None
    intervals: tuple[SymbolInterval, ...]
    approved_links: tuple[LineageDecision, ...]
    excluded_links: tuple[LineageDecision, ...]
    status: DecisionStatus
    comparable_from: date | None
    issues: tuple[IntegrityIssue, ...]

    @property
    def fingerprint(self) -> str:
        return stable_fingerprint(self)


def _visible(decision: LineageDecision, request: MarketRequest) -> bool:
    return request.knowledge_mode == KnowledgeMode.CORRECTED_RESEARCH or (
        decision.available_at is not None and decision.available_at <= request.known_at
        and all(evidence_known(e, request.known_at) for e in decision.evidence)
    )


def _chronological_link(decision: LineageDecision, rows: Sequence[SymbolInterval]) -> bool:
    before = [r for r in rows if (r.symbol, r.isin) == (decision.predecessor_symbol, decision.predecessor_isin)]
    after = [r for r in rows if (r.symbol, r.isin) == (decision.successor_symbol, decision.successor_isin)]
    return any(p.valid_from < decision.effective_session and p.valid_to_exclusive == decision.effective_session
               and s.valid_from == decision.effective_session and s.includes(decision.effective_session)
               for p in before for s in after)


def resolve_identity(
    intervals: Sequence[SymbolInterval], decisions: Sequence[LineageDecision], *, request: MarketRequest
) -> IdentityResolution:
    """Build only evidenced continuity; action notices are not an input."""
    rows = tuple(sorted((r for r in intervals if r.exchange == request.exchange and r.valid_from <= request.asof_session
                         and (request.knowledge_mode == KnowledgeMode.CORRECTED_RESEARCH or
                              (r.evidence and all(evidence_known(e, request.known_at) for e in r.evidence)))),
                        key=lambda r: (r.valid_from, r.symbol, r.isin or "", r.source_row_id)))
    active = [r for r in rows if r.symbol == request.symbol and r.includes(request.asof_session)]
    issues: list[IntegrityIssue] = []
    symbol_rows = [r for r in rows if r.symbol == request.symbol]
    for idx, left in enumerate(symbol_rows):
        for right in symbol_rows[idx + 1:]:
            overlap = max(left.valid_from, right.valid_from)
            if overlap < min(left.valid_to_exclusive or date.max, right.valid_to_exclusive or date.max):
                issues.append(IntegrityIssue("OVERLAPPING_IDENTITY_INTERVALS", "blocking", (overlap,),
                                             detail=f"{left.source_row_id}/{right.source_row_id}"))
    if len(active) != 1 or active[0].isin is None:
        issues.append(IntegrityIssue("ACTIVE_IDENTITY_AMBIGUOUS", "blocking", (request.asof_session,),
                                     detail="Expected one dated, non-NULL active symbol/ISIN interval"))
        return IdentityResolution(request.symbol, None, (), (), (), DecisionStatus.UNRESOLVED, None, tuple(issues))
    current = active[0]
    approved: list[LineageDecision] = []
    excluded: list[LineageDecision] = []
    for decision in sorted(decisions, key=lambda d: (d.effective_session, d.decision_id)):
        if decision.decision_version != request.decision_version or decision.effective_session > request.asof_session:
            continue
        if not any(r.symbol == decision.predecessor_symbol and r.isin == decision.predecessor_isin for r in rows):
            continue
        if not any(r.symbol == decision.successor_symbol and r.isin == decision.successor_isin for r in rows):
            continue
        if decision.status == DecisionStatus.VERIFIED and _visible(decision, request) and _chronological_link(decision, rows):
            if decision.relation == IdentityRelationship.UNRELATED_SYMBOL_REUSE:
                excluded.append(decision)
            else:
                approved.append(decision)
        else:
            excluded.append(decision)
            if decision.status == DecisionStatus.VERIFIED and not _chronological_link(decision, rows):
                issues.append(IntegrityIssue("INVALID_IDENTITY_TRANSITION_CHRONOLOGY", "blocking", (decision.effective_session,)))
            if decision.status != DecisionStatus.REJECTED:
                issues.append(IntegrityIssue("IDENTITY_DECISION_UNRESOLVED" if decision.status != DecisionStatus.VERIFIED
                                             else "IDENTITY_DECISION_NOT_KNOWN", "warning", (decision.effective_session,),
                                             tuple(e.evidence_id for e in decision.evidence), decision.reason))

    # Walk backwards from the active symbol/ISIN pair. A shared ISIN alone does
    # not approve a renamed alias; each cross-symbol edge needs lineage evidence.
    chain_pairs = {(current.symbol, current.isin)}
    changed = True
    while changed:
        changed = False
        for link in approved:
            successor = (link.successor_symbol, link.successor_isin)
            predecessor = (link.predecessor_symbol, link.predecessor_isin)
            if link.relation != IdentityRelationship.UNRELATED_SYMBOL_REUSE and successor in chain_pairs:
                if predecessor not in chain_pairs:
                    chain_pairs.add(predecessor)
                    changed = True
    selected = tuple(r for r in rows if (r.symbol, r.isin) in chain_pairs and r.valid_from <= request.asof_session)
    # Check all dated rows for the relevant symbol/ISIN, including an extra
    # predecessor row that a valid link pair would otherwise conceal.
    selected_symbols = {r.symbol for r in selected}
    relevant = tuple(r for r in rows if r.symbol in selected_symbols or r.isin == current.isin)
    for idx, left in enumerate(relevant):
        for right in relevant[idx + 1:]:
            if (left.symbol == right.symbol == request.symbol or
                    not (left.symbol == right.symbol or left.isin == right.isin or
                         (left in selected and right in selected))):
                continue
            overlap = max(left.valid_from, right.valid_from)
            if overlap < min(left.valid_to_exclusive or date.max, right.valid_to_exclusive or date.max):
                issues.append(IntegrityIssue("OVERLAPPING_IDENTITY_INTERVALS", "blocking", (overlap,),
                                             detail=f"{left.source_row_id}/{right.source_row_id}"))
    previous = [r for r in rows if r.symbol == request.symbol and r.isin and r.isin != current.isin
                and r.valid_from < current.valid_from]
    unbridged = [r for r in previous if (r.symbol, r.isin) not in chain_pairs]
    alias_candidates = [r for r in rows if r.isin == current.isin and r.symbol != current.symbol
                        and r.valid_from < current.valid_from and (r.symbol, r.isin) not in chain_pairs]
    unexplained = [r for r in unbridged if not any(
        d.relation == IdentityRelationship.UNRELATED_SYMBOL_REUSE and d.status == DecisionStatus.VERIFIED
        and _visible(d, request) and d.successor_isin == current.isin and d.predecessor_isin == r.isin
        for d in excluded)]
    if unexplained:
        issues.append(IntegrityIssue("UNVERIFIED_ISIN_TRANSITION", "warning", (current.valid_from,),
                                     detail="Same symbol with different ISIN; no approved identity bridge"))
    if alias_candidates:
        issues.append(IntegrityIssue("UNVERIFIED_SYMBOL_RENAME", "warning", (current.valid_from,),
                                     detail="Same ISIN has earlier symbol without approved rename link"))
    if current.isin is None or any(i.severity == "blocking" for i in issues):
        status = DecisionStatus.UNRESOLVED
    elif unexplained or alias_candidates:
        status = DecisionStatus.UNRESOLVED
    else:
        status = DecisionStatus.VERIFIED
    # An unrelated predecessor is not a reason to include its bars.
    return IdentityResolution(request.symbol, current.isin, selected,
                              tuple(d for d in approved if (d.successor_symbol, d.successor_isin) in chain_pairs), tuple(excluded),
                              status, min((r.valid_from for r in selected), default=current.valid_from), tuple(issues))


def validate_identity_chain(identity: IdentityResolution,
                            bar_dates_and_isins: Sequence[tuple[date, str, str | None]]) -> tuple[IntegrityIssue, ...]:
    issues: list[IntegrityIssue] = []
    seen: set[date] = set()
    for day, symbol, isin in sorted(bar_dates_and_isins, key=lambda x: x[0]):
        if day in seen:
            issues.append(IntegrityIssue("DUPLICATE_IDENTITY_BAR_DATE", "blocking", (day,)))
        seen.add(day)
        if isin is None:
            issues.append(IntegrityIssue("NULL_ISIN_PRICE_BAR", "blocking", (day,)))
        elif not any(r.symbol == symbol and r.isin == isin and r.includes(day) for r in identity.intervals):
            issues.append(IntegrityIssue("BAR_OUTSIDE_IDENTITY_CHAIN", "blocking", (day,)))
    return tuple(issues)
