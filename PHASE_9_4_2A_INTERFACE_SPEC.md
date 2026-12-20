# Phase 9.4.2A — Market Integrity interface specification

**Design only.** The signatures below are proposed contracts, not implemented imports. They refine [Phase 9.4.2](PHASE_9_4_2_ARCHITECTURE.md) against the current code and [Phase 9.4.1](PHASE_9_4_1_REMEDIATION_PLAN.md). Production and Phase 9.3 data remain untouched.

## Observed compatibility constraints

`latest_prices` exposes `(date, symbol, series, isin, open, high, low, close, volume, source)`; `latest_delivery` has separate `(date, symbol, series, volume, delivery_qty, delivery_pct, source)`. `latest_actions` has exchange, symbol, ISIN, company, ex/record dates, type, ratio/face fields, raw subject and source, but **no stable notice ID, publication timestamp or successor ISIN**. `symbol_history` has `(exchange, isin, symbol, valid_from, valid_to, trading_days)`, without verified lineage. `market_indices` includes index/date/OHLC/source URL/hash/quality. `membership` uses dated symbol intervals (`valid_to` is exclusive in `stock_ranking.py`). `indicator_history` is a Parquet-backed view keyed by symbol/date with indicator fields, `unresolved_action` and `history_count`; it has no basis or resolution version. The existing `phase93_migration.py` attaches source views read-only and writes to `data/phase93_staging` with policy `phase93-exact-isin-v1`. These shapes require adapters, not an assumed common schema.

All dates below are `datetime.date`; all timestamps are timezone-aware UTC `datetime`. Enforce `known_at` explicitly. `asof_session` limits market data by exchange session; `known_at` limits information availability. A corrected retrospective research run and a historical *as-known* simulation may therefore differ, and must use distinct `knowledge_mode`/version labels.

## Shared value types

Proposed frozen dataclasses and enums (the owning module may be `market_context.py` or a small shared `market_types.py`; choose one before coding to avoid circular imports):

```python
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Literal, Mapping, Sequence

class DecisionStatus(str, Enum):
    VERIFIED = "verified"
    UNRESOLVED = "unresolved"
    REJECTED = "rejected"

class KnowledgeMode(str, Enum):
    AS_KNOWN = "as_known"
    CORRECTED_RESEARCH = "corrected_research"

class PriceBasis(str, Enum):
    RAW = "raw"
    ADJUSTED_TO = "adjusted_to"
    UNKNOWN = "unknown"

class CalendarStatus(str, Enum):
    VERIFIED = "verified"
    PROVISIONAL = "provisional"
    UNKNOWN = "unknown"

class SessionState(str, Enum):
    TRADING_SESSION = "trading_session"
    VERIFIED_CLOSED = "verified_closed"
    UNKNOWN = "unknown"

class IdentityRelationship(str, Enum):
    SAME_ISIN_SYMBOL_RENAME = "same_isin_symbol_rename"
    SAME_SECURITY_ISIN_TRANSITION = "same_security_isin_transition"
    RESTRUCTURING_SUCCESSOR = "restructuring_successor"
    UNRELATED_SYMBOL_REUSE = "unrelated_symbol_reuse"

@dataclass(frozen=True)
class EvidenceRef:
    evidence_id: str
    source: str
    locator: str | None
    sha256: str | None
    published_at: datetime | None
    captured_at: datetime | None

@dataclass(frozen=True)
class MarketRequest:
    exchange: str                  # NSE for current application
    symbol: str
    asof_session: date
    known_at: datetime             # required, timezone-aware UTC
    knowledge_mode: KnowledgeMode
    decision_version: str
    calendar_version: str

@dataclass(frozen=True)
class IntegrityIssue:
    code: str
    severity: Literal["warning", "blocking"]
    affected_dates: tuple[date, ...]
    evidence_ids: tuple[str, ...]
    detail: str
```

No `None` value may be silently interpreted as `VERIFIED`, `RAW`, or a nontrading day. Dates and ISINs remain source values until explicitly normalized by a validated adapter. Preserve the original source fields and locator alongside normalized fields.

## A. `security_identity.py`

```python
@dataclass(frozen=True)
class SymbolInterval:
    exchange: str
    symbol: str
    isin: str | None
    valid_from: date
    valid_to_exclusive: date | None
    raw_valid_to: date | None       # source may use inclusive end
    source_row_id: str
    evidence: tuple[EvidenceRef, ...]

@dataclass(frozen=True)
class LineageDecision:
    decision_id: str
    predecessor_isin: str
    successor_isin: str
    predecessor_symbol: str
    successor_symbol: str
    effective_session: date
    relation: IdentityRelationship # security relationship, never action type
    status: DecisionStatus
    available_at: datetime | None
    evidence: tuple[EvidenceRef, ...]
    decision_version: str
    reason: str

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

def resolve_identity(
    intervals: Sequence[SymbolInterval],
    decisions: Sequence[LineageDecision],
    *, request: MarketRequest,
) -> IdentityResolution: ...

def validate_identity_chain(identity: IdentityResolution, bar_dates_and_isins: Sequence[tuple[date, str | None]]) -> tuple[IntegrityIssue, ...]: ...
```

Same-ISIN rename may join dated, nonambiguous intervals with different symbols, with **no share factor**. An overlapping alias or duplicate bar date is unresolved; do not choose one by row order. Cross-ISIN joining requires a `VERIFIED` lineage decision effective on or before the requested session, with evidence available by `known_at` in `AS_KNOWN` mode. A reused symbol is not a bridge. A NULL-ISIN bar is retained in raw history but cannot be assigned to a chain merely from its symbol; it creates a comparability boundary unless independently verified. `REJECTED` means documented evidence says the proposed link is invalid, never “missing data.”

Identity approval is independent of action approval. A split/bonus notice or corroborating price ratio can prompt an identity investigation, but **cannot** create a `SAME_SECURITY_ISIN_TRANSITION` or `RESTRUCTURING_SUCCESSOR` link. A verified action with an unverified cross-ISIN link remains unable to bridge the price histories. `UNRELATED_SYMBOL_REUSE` is an explicit no-bridge decision, distinct from a missing decision.

## B. `corporate_action_resolver.py`

```python
@dataclass(frozen=True)
class RawNotice:
    notice_id: str                 # stable source ID, else hash of immutable raw row + locator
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

@dataclass(frozen=True)
class ActionDecision:
    economic_event_id: str        # adjudicated ID, not symbol/date alone
    notice_ids: tuple[str, ...]
    action_type: Literal["split", "bonus", "rights", "demerger", "merger", "other"]
    status: DecisionStatus
    predecessor_isin: str | None
    successor_isin: str | None
    ex_date: date
    effective_session_id: int | None # calendar ID for ex_date; not next stock bar
    identity_decision_id: str | None # required to apply across different ISINs
    price_factor: Decimal | None  # old-share price -> new-share price
    share_volume_factor: Decimal | None
    available_at: datetime | None
    evidence: tuple[EvidenceRef, ...]
    decision_version: str
    reason: str

@dataclass(frozen=True)
class ActionResolution:
    applicable: tuple[ActionDecision, ...]
    unresolved: tuple[ActionDecision, ...]
    rejected: tuple[ActionDecision, ...]
    raw_notices: tuple[RawNotice, ...]
    issues: tuple[IntegrityIssue, ...]

def group_notice_candidates(notices: Sequence[RawNotice], identity: IdentityResolution) -> tuple[tuple[RawNotice, ...], ...]: ...
def resolve_actions(
    notices: Sequence[RawNotice], decisions: Sequence[ActionDecision],
    *, identity: IdentityResolution, sessions: "SessionCalendar", request: MarketRequest,
) -> ActionResolution: ...
```

Candidate grouping is **not approval**. Notices sharing an explicit exchange event reference may group; otherwise compare exchange, verified identity chain, event type, ex-date, and stated terms, retain every raw notice ID, and flag conflicts. Never deduplicate solely on symbol/date or apply both a split and its duplicate notice. A verified split factor is `face_value_to / face_value_from`; a verified `num:den` bonus factor is `den / (num + den)`. Use `Decimal` for event arithmetic and convert to floating values only at the existing numeric engine boundary. Rights/demergers/mergers have no automatic generic factor: require an explicit, sourced decision or return `UNRESOLVED`. `REJECTED` notices are retained for audit but not applied.

The **ex-date is the economic effective date**. For a verified trading ex-date, `effective_session_id` is that date's exchange session ID, even if this stock has no bar that day. Apply the factor to prior indicator state **before processing the first available eligible stock bar on or after that session**; record the missing ex-date stock bar as a quality issue. Never move the economic date or choose the next observed stock row as the effective date. If the calendar says `UNKNOWN` or verified closed on a claimed ex-date, leave the event unresolved pending source review. A cross-ISIN action also requires the separate verified `identity_decision_id`; action evidence cannot approve it. If publication time is unknown, as-known resolution must not treat the event as historically known; retain an issue and unresolved state. In corrected-research mode, a later verified decision may restate history, with its version and availability recorded, never silently overwrite an as-known result.

## C. `exchange_sessions.py`

```python
@dataclass(frozen=True)
class ExchangeSession:
    exchange: str
    date: date
    session_id: int               # consecutive only within one calendar version
    kind: Literal["regular", "special"]
    status: CalendarStatus
    evidence: tuple[EvidenceRef, ...]

@dataclass(frozen=True)
class SessionCalendar:
    exchange: str
    version: str
    through: date
    sessions: tuple[ExchangeSession, ...]
    verified_closures: Mapping[date, tuple[EvidenceRef, ...]]
    unknown_intervals: tuple[tuple[date, date], ...]
    source_fingerprint: str

@dataclass(frozen=True)
class SessionLookup:
    date: date
    state: SessionState
    session: ExchangeSession | None # present only for TRADING_SESSION
    evidence: tuple[EvidenceRef, ...]
    reason: str

@dataclass(frozen=True)
class SessionWindow:
    end_session: ExchangeSession
    required_ids: tuple[int, ...]
    bar_ids: tuple[str, ...]       # exact one valid bar per required ID

def reconcile_calendar(
    eq_dates: Sequence[date], benchmark_dates: Sequence[date],
    official_sessions: Sequence[ExchangeSession],
    verified_closures: Mapping[date, tuple[EvidenceRef, ...]],
    *, exchange: str, through: date,
) -> SessionCalendar: ...
def session_on(calendar: SessionCalendar, day: date) -> SessionLookup: ...
def consecutive_window(
    calendar: SessionCalendar, bars: Sequence["RawBar"],
    *, end_session: date, length: int,
) -> SessionWindow | IntegrityIssue: ...
```

`SessionLookup.state` is always one of `TRADING_SESSION`, `VERIFIED_CLOSED`, or `UNKNOWN`. `VERIFIED_CLOSED` requires an approved calendar rule/evidence (including weekends) or an official holiday record. Missing calendar data, a disputed closure, or an unverified special session is `UNKNOWN`, never a holiday. Special sessions carry IDs when verified. A missing valid stock bar on a trading session, duplicate bars, invalid OHLCV, or calendar disagreement returns a blocking issue. NR4/NR7 must receive a `SessionWindow` of length 4/7, never just the last 4/7 observed rows; `UNKNOWN` cannot be skipped. Session IDs must not be extrapolated past `through` or across unknown intervals. The existing NIFTY 50/EQ date match is a provisional cross-check until official closure/special-session evidence is reviewed.

## D. `price_basis.py`

```python
@dataclass(frozen=True)
class RawBar:
    bar_id: str                    # stable exchange/series/symbol/date/source identity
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
    declared_basis: PriceBasis   # RAW only when source methodology supports it

@dataclass(frozen=True)
class PriceBar:
    origin_bar_id: str             # links to immutable RawBar
    date: date
    symbol: str
    isin: str | None
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal | None

@dataclass(frozen=True)
class BasisMetadata:
    kind: PriceBasis
    target_session: date | None
    target_isin: str | None
    applied_event_ids: frozenset[str]
    source_fingerprint: str
    decision_version: str
    calendar_version: str
    transformation_history: tuple["TransformationRecord", ...]

@dataclass(frozen=True)
class TransformationRecord:
    request_id: str               # canonical hash of input fingerprint, events and target
    input_fingerprint: str
    output_fingerprint: str
    event_ids: tuple[str, ...]
    from_basis: PriceBasis
    to_basis: PriceBasis
    target_session: date
    target_isin: str

@dataclass(frozen=True)
class PriceSeries:
    bars: tuple[PriceBar, ...]     # immutable raw values stay in RawBar/source repository
    basis: BasisMetadata
    issues: tuple[IntegrityIssue, ...]

def tag_source_bars(bars: Sequence[RawBar], *, source_basis_evidence: EvidenceRef | None) -> PriceSeries: ...
def adjust_to_session(
    series: PriceSeries, actions: ActionResolution, *,
    target_session: date, target_isin: str,
    request_id: str,
) -> PriceSeries: ...
def transform_basis_explicitly(
    series: PriceSeries, actions: ActionResolution, *,
    new_target_session: date, new_target_isin: str, request_id: str,
) -> PriceSeries: ...
def forward_events_for_indicators(series: PriceSeries, actions: ActionResolution) -> tuple[ActionDecision, ...]: ...
```

`tag_source_bars` must reject an unsupported `RAW` claim; absent methodology yields `UNKNOWN`. `adjust_to_session` accepts verified, nonduplicate events and converts **earlier** eligible OHLC to the target share basis once; it records event IDs. Volume conversion is reciprocal only for share-count-changing events with verified factor. Delivery quantity/pct are separate inputs and must not be inferred from OHLC. An `UNKNOWN` basis or unresolved event spanning the requested comparison blocks conversion.

Idempotency is defined by `request_id` **and** the canonical request fingerprint, including input/source fingerprint, event IDs, decision version, target session and target ISIN. First application records a `TransformationRecord`. An exact repeat of that same request on its returned series returns the same series unchanged, with no new record. An event replayed through a different request/path raises `BasisReplayError`, even if the target looks equivalent. A different target requires `transform_basis_explicitly` with a new request and a validated path; `adjust_to_session` must not silently retarget. A changed source fingerprint with a reused request ID raises `BasisProvenanceError`. Unknown original basis raises `UnknownBasisError`. No path may apply an event ID twice, and transformed bars must retain their immutable source-bar link.

## `market_context.py`: common consumer boundary

```python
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
    field_names: tuple[str, ...]   # only affected fields, not the whole stock by default
    disposition: ImpactDisposition
    from_session: date | None
    through_session: date | None
    issue_codes: tuple[str, ...]

def build_market_context(
    request: MarketRequest, *,
    source_repository: "ReadOnlyMarketSource",
    decision_repository: "VersionedDecisionSource",
) -> ResolvedMarketContext: ...

def indicator_inputs(context: ResolvedMarketContext) -> tuple[PriceSeries, tuple[ActionDecision, ...], SessionCalendar]: ...
def comparable_inputs(context: ResolvedMarketContext) -> PriceSeries | IntegrityIssue: ...
def impact_for(
    context: ResolvedMarketContext, *, kind: CalculationKind,
    field_names: Sequence[str], window_start: date, window_end: date,
) -> CalculationImpact: ...
```

`ReadOnlyMarketSource` adapts the existing DuckDB views and Parquet files; `VersionedDecisionSource` reads separate decision/evidence sidecars. Neither writes during context creation. All source rows and decisions must be cut off at `request.asof_session` and, for `AS_KNOWN`, at `request.known_at`. `input_fingerprint` includes source digests, resolver/decision versions, calendar version, as-of date and known-at policy. Missing publication metadata is a blocking issue for historically applying an action, not a fabricated timestamp.

Consumers use one context: `indicators.py` receives raw bars + approved forward events + session IDs; `ranking_quality.py` receives either those inputs or a comparable adjusted series with **no** replay; `stock_ranking.py` uses the same identity/eligibility and PIT membership; `fibonacci_engine.py`, `discovery_data.py` and `multi_timeframe.py` receive the same comparable basis and unresolved-event boundary. Keep existing function names as transitional adapters, but do not permit an adapter to suppress context warnings or silently use legacy exact-ISIN rules in new outputs. UI/report records must carry resolution version, basis and issue codes.

### Calculation-specific unresolved-action policy

`impact_for` evaluates the **actual input window and fields**, not a stock-wide Boolean. Each consumer must persist its impact and issue codes. An unavailable factor receives no artificial positive score; the ranking's existing missing-factor policy remains unchanged unless separately approved. Do not exclude an entire stock when unaffected factors remain valid.

| Decision/event | Indicators | Ranking | Charts | Fibonacci |
|---|---|---|---|---|
| Verified split or bonus with verified identity/basis | Normal forward adjustment once; existing formulas. | Use verified indicators/factors normally. | Show comparable adjusted series with basis label. | Analyze comparable swings and levels normally. |
| Unresolved historical bonus crossing the input window | Mark price/volume-derived values dependent on crossing history unavailable until clean post-event warm-up; delivery values assessed separately. | Suppress only factors that depend on unavailable inputs; retain independent factors and warning, applying existing eligibility rules only where required inputs are missing. | Raw bars may be shown as raw with visible discontinuity warning; no falsely continuous adjusted overlay. | Suppress swings/levels/confluence crossing event; post-event-only swings may become available after their own confirmation/warm-up. |
| Unresolved rights issue or demerger | Assess whether comparable price basis is affected; warn. If unknown and window crosses event, block only affected calculations, then re-warm post-event. | Retain unaffected factor results; flag comparability and assess existing minimum eligibility requirements, never silently turn a dropped notice into eligibility. | Show raw series and warning; only supported adjusted overlays. | Suppress cross-event levels when comparability cannot be established; allow later independent post-event swings. |
| Verified unrelated ISIN transition / symbol reuse | Reset indicator history at identity boundary; no state transfer. | Evaluate new security on its own history; no predecessor membership/score carryover. | Separate segments with identity warning. | Reset swing history; no cross-identity anchors or confluence. |

The precise field dependency matrix (EMA, RSI, ATR, NR, relative volume, delivery trend, ranking factors and Fibonacci windows) must be finalized before coding; a global `unresolved_action=True` cannot replace it.

## Error handling and open decisions

- Invalid argument (naive `known_at`, nonpositive factor, invalid date range, duplicate session ID, inconsistent OHLC) → typed validation exception; no output.
- Missing source row, unknown calendar span, unverified lineage/action, unknown basis → explicit unavailable result with issue code; do not fill or infer.
- Conflicting verified decisions, multiple bars for one identity/session, event replay, source fingerprint drift → hard integrity error; stop that symbol/date and audit.
- Decide ownership of shared types (`market_context.py` versus `market_types.py`), official evidence format, inclusive source `valid_to` conversion, stable notice/event IDs, source basis for Tej/FYERS, handling of late notice publication, rights/demerger field-dependency policy, and what the existing ranking eligibility gate requires after an affected factor is unavailable. These decisions precede implementation.
