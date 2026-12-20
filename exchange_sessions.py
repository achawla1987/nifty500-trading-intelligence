"""Evidence-gated exchange calendar and exact consecutive-session windows."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum
from math import isfinite
from typing import Mapping, Sequence

from security_identity import EvidenceRef, IntegrityIssue, _utc_aware, stable_fingerprint


class CalendarStatus(str, Enum):
    VERIFIED = "verified"
    PROVISIONAL = "provisional"
    UNKNOWN = "unknown"


class SessionState(str, Enum):
    TRADING_SESSION = "trading_session"
    VERIFIED_CLOSED = "verified_closed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ExchangeSession:
    exchange: str
    date: date
    session_id: int
    kind: str  # regular or special
    status: CalendarStatus
    evidence: tuple[EvidenceRef, ...]
    close_at: datetime | None = None

    def __post_init__(self):
        if self.session_id < 0 or self.kind not in ("regular", "special"):
            raise ValueError("invalid exchange session")
        if self.status == CalendarStatus.VERIFIED and not self.evidence:
            raise ValueError("verified session requires evidence")
        _utc_aware(self.close_at, "session close_at")


@dataclass(frozen=True)
class SessionCalendar:
    exchange: str
    version: str
    through: date
    sessions: tuple[ExchangeSession, ...]
    verified_closures: Mapping[date, tuple[EvidenceRef, ...]]
    unknown_intervals: tuple[tuple[date, date], ...]
    source_fingerprint: str

    @property
    def content_fingerprint(self) -> str:
        return stable_fingerprint((self.exchange, self.version, self.through, self.sessions,
                                   self.verified_closures, self.unknown_intervals, self.source_fingerprint))

    def __post_init__(self):
        if not self.exchange or not self.version or not self.source_fingerprint:
            raise ValueError("calendar provenance required")
        if len({s.date for s in self.sessions}) != len(self.sessions) or len({s.session_id for s in self.sessions}) != len(self.sessions):
            raise ValueError("duplicate session date or ID")
        ordered = sorted(self.sessions, key=lambda s: s.date)
        if [s.session_id for s in ordered] != sorted(s.session_id for s in ordered):
            raise ValueError("session IDs not chronological")
        if ordered and any(b.session_id != a.session_id + 1 for a, b in zip(ordered, ordered[1:])):
            raise ValueError("verified calendar session IDs must be consecutive")
        if any(s.exchange != self.exchange or s.date > self.through for s in self.sessions):
            raise ValueError("calendar exchange/through mismatch")
        if any(not evidence for evidence in self.verified_closures.values()):
            raise ValueError("verified closure needs evidence")
        if set(self.verified_closures) & {s.date for s in self.sessions}:
            raise ValueError("trading and closed on same date")


@dataclass(frozen=True)
class SessionLookup:
    date: date
    state: SessionState
    session: ExchangeSession | None
    evidence: tuple[EvidenceRef, ...]
    reason: str


@dataclass(frozen=True)
class SessionWindow:
    end_session: ExchangeSession
    required_ids: tuple[int, ...]
    bar_ids: tuple[str, ...]


def reconcile_calendar(
    eq_dates: Sequence[date], benchmark_dates: Sequence[date],
    official_sessions: Sequence[ExchangeSession],
    verified_closures: Mapping[date, tuple[EvidenceRef, ...]], *, exchange: str, through: date,
) -> SessionCalendar:
    """Use official evidence; observed EQ/index agreement alone never verifies a session."""
    official = tuple(sorted((s for s in official_sessions if s.date <= through), key=lambda s: s.date))
    eq, benchmark = {d for d in eq_dates if d <= through}, {d for d in benchmark_dates if d <= through}
    mismatch = eq ^ benchmark
    official_days = {s.date for s in official}
    # A missing market archive on a verified trading day is a source gap, not a holiday.
    mismatch |= {d for d in official_days if d not in eq or d not in benchmark}
    mismatch |= {d for d in (eq | benchmark) if d not in official_days}
    mismatch |= {d for d in verified_closures if d in eq or d in benchmark}
    sessions = official  # provisional entries retain their IDs but lookup remains UNKNOWN
    closures = {d: tuple(refs) for d, refs in verified_closures.items() if d <= through and d not in mismatch}
    return SessionCalendar(exchange, stable_fingerprint((exchange, through, official, closures, sorted(eq), sorted(benchmark)))[:16],
                           through, sessions, closures, tuple((d, d) for d in sorted(mismatch)),
                           stable_fingerprint((official, closures, sorted(eq), sorted(benchmark))))


def session_on(calendar: SessionCalendar, day: date) -> SessionLookup:
    if day > calendar.through or any(start <= day <= end for start, end in calendar.unknown_intervals):
        return SessionLookup(day, SessionState.UNKNOWN, None, (), "outside or disputed calendar coverage")
    match = next((s for s in calendar.sessions if s.date == day), None)
    if match is not None and match.status == CalendarStatus.VERIFIED:
        return SessionLookup(day, SessionState.TRADING_SESSION, match, match.evidence, match.kind)
    if day in calendar.verified_closures:
        return SessionLookup(day, SessionState.VERIFIED_CLOSED, None, calendar.verified_closures[day], "verified closure")
    return SessionLookup(day, SessionState.UNKNOWN, None, (), "no approved session or closure evidence")


def _valid_bar(bar) -> bool:
    try:
        op, high, low, close = (float(getattr(bar, name)) for name in ("open", "high", "low", "close"))
        return all(isfinite(v) for v in (op, high, low, close)) and low > 0 and low <= min(op, close) and max(op, close) <= high
    except (TypeError, ValueError, AttributeError):
        return False


def volume_issue(bars: Sequence) -> IntegrityIssue | None:
    """Separate volume gate for relative volume and delivery calculations."""
    for bar in bars:
        value = getattr(bar, "volume", None)
        try:
            if value is None or not isfinite(float(value)) or float(value) < 0:
                return IntegrityIssue("MISSING_OR_INVALID_VOLUME", "blocking", (bar.date,))
        except (TypeError, ValueError, OverflowError):
            return IntegrityIssue("MISSING_OR_INVALID_VOLUME", "blocking", (bar.date,))
    return None


def consecutive_window(calendar: SessionCalendar, bars: Sequence, *, end_session: date,
                       length: int, expected_instrument: tuple[str, str, str, str] | None = None) -> SessionWindow | IntegrityIssue:
    if length <= 0:
        raise ValueError("window length must be positive")
    if expected_instrument is None or len(expected_instrument) != 4 or not all(expected_instrument):
        return IntegrityIssue("EXPECTED_INSTRUMENT_REQUIRED", "blocking", (end_session,))
    if expected_instrument[0] != calendar.exchange:
        return IntegrityIssue("INSTRUMENT_EXCHANGE_MISMATCH", "blocking", (end_session,))
    end = session_on(calendar, end_session)
    if end.state != SessionState.TRADING_SESSION or end.session is None:
        return IntegrityIssue("SESSION_UNKNOWN_OR_CLOSED", "blocking", (end_session,))
    ids = tuple(range(end.session.session_id - length + 1, end.session.session_id + 1))
    indexed_sessions = {s.session_id: s for s in calendar.sessions}
    if any(i not in indexed_sessions for i in ids):
        return IntegrityIssue("INSUFFICIENT_VERIFIED_SESSIONS", "blocking", (end_session,))
    first = indexed_sessions[ids[0]].date
    day = first
    while day <= end_session:
        if session_on(calendar, day).state == SessionState.UNKNOWN:
            return IntegrityIssue("UNKNOWN_CALENDAR_IN_WINDOW", "blocking", (day,))
        day += timedelta(days=1)
    by_date: dict[date, list] = {}
    for bar in bars:
        day = getattr(bar, "date", None)
        if day is not None:
            by_date.setdefault(day, []).append(bar)
    bar_ids = []
    for session_id in ids:
        day = indexed_sessions[session_id].date
        candidates = by_date.get(day, [])
        if len(candidates) != 1:
            return IntegrityIssue("MISSING_OR_DUPLICATE_STOCK_BAR", "blocking", (day,))
        if not _valid_bar(candidates[0]):
            return IntegrityIssue("INVALID_STOCK_BAR", "blocking", (day,))
        bar = candidates[0]
        key = tuple(getattr(bar, field, None) for field in ("exchange", "series", "symbol", "isin"))
        if any(part is None or part == "" for part in key):
            return IntegrityIssue("INCOMPLETE_INSTRUMENT_IDENTITY", "blocking", (day,))
        if key != expected_instrument:
            return IntegrityIssue("MIXED_INSTRUMENT_SESSION_WINDOW", "blocking", (day,))
        bar_ids.append(getattr(candidates[0], "bar_id", getattr(candidates[0], "origin_bar_id", "")))
    return SessionWindow(end.session, ids, tuple(bar_ids))
