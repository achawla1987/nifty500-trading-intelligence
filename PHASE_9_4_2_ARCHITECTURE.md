# Phase 9.4.2 — common market integrity architecture

**Status:** design for review only. This document proposes interfaces and a migration path; no resolver, production code, database, Parquet file, ranking, indicator, or Fibonacci output was changed in this phase. Phase 9.3 staging and production snapshots remain separate.

## Evidence and scope

This design uses [the Phase 9.4 independent audit](PHASE_9_4_INDEPENDENT_AUDIT.md), [the Phase 9.4.1 remediation plan](PHASE_9_4_1_REMEDIATION_PLAN.md), current source code, and read-only inspection of the current DuckDB views. **AI_CONTROL documentation was not available** in this project, adjacent project folders, the checked local document/download paths, or the connected page/project inventory. Its requirements must be reconciled before implementation approval; this design does not claim compliance with an unseen document.

Current evidence: 87 split/bonus notice rows have a different or NULL ISIN from the first post-event price bar; the 87 comprise 44 recently ended notice-ISIN intervals, 35 older intervals, six ISINs absent from the symbol history, and two NULLs. Five stocks lose latest ranking eligibility after split-related ISIN resets: ANGELONE, KOTAKBANK, MCX, NUVAMA, and TDPOWERSYS. NATCOPHARM becomes eligible after a stale-ISIN rights notice is excluded. CONCORDBIO and TECHM account for 44 changed common-stock Fibonacci calculations because their NULL-ISIN bonus notices are quarantined. Across 115 stocks, 256 true NR4 and 311 true NR7 rows span missing observed exchange sessions. `ranking_quality.prepare_stock` can also adjust a price series and replay the same event in `indicators.calculate`; the RELIANCE EMA200 discrepancy is an observed example.

The current `symbol_history` view supplies dated symbol–ISIN intervals, but no verified cross-ISIN relationship. `latest_actions` preserves notice text and basic event fields, but not a verified publication time, unique economic-event identifier, or successor ISIN. Raw prices contain symbol, series, ISIN, OHLCV, date and source. The 1,729 NIFTY 50 full-OHLC archive dates from 1 January 2020 through 17 December 2026 match 1,729 distinct full-market EQ dates; this is useful observed-session evidence, not proof of a complete official holiday and special-session calendar.

## Core rule

Every calculation requests one **versioned, point-in-time market context**. It contains a dated security identity chain, deduplicated action decisions, a price-basis declaration, and a session index. Consumers do not decide independently whether an ISIN mismatch is a rename, whether an action applies, or whether two stock rows are consecutive. The context exposes unresolved evidence explicitly; it never creates synthetic bars or infers continuity from a symbol or price ratio alone.

```mermaid
flowchart LR
  P[Raw EQ OHLCV and source provenance] --> I[Security Identity Resolver]
  H[Dated symbol history and verified lineage decisions] --> I
  A[Raw notices and source availability] --> C[Corporate Action Resolver]
  I --> C
  X[NSE index dates, EQ dates, official calendar evidence] --> S[Exchange Session Calendar]
  P --> B[Price-Basis Contract]
  C --> B
  I --> M[Resolved Market Context]
  C --> M
  S --> M
  B --> M
  M --> E[Indicator engine]
  M --> R[Ranking and eligibility]
  M --> F[Fibonacci and charts]
  E --> R
```

## Proposed modules and interfaces

Use Python standard-library types/dataclasses and existing DuckDB/Parquet dependencies. Persist **decision records as versioned sidecars in a future, new staging tree**; do not alter raw source views or the Phase 9.3 tree. A DuckDB view over those sidecars is optional only after schema compatibility review. All interfaces accept `asof_session` and `known_at`; the latter prevents later source information from leaking into historical simulations.

| Module | Responsibility | Principal interface |
|---|---|---|
| `security_identity.py` | Read raw symbol/ISIN intervals; resolve same-ISIN dated renames and explicitly adjudicated predecessor/successor relationships. | `resolve(raw_symbol, raw_isin, asof_session, known_at, decision_version) -> IdentityResolution` |
| `corporate_action_resolver.py` | Preserve all notices; group duplicate notices into economic events; adjudicate applicability, factor, and effective session. | `resolve(identity, through_session, known_at, decision_version) -> ActionResolution` |
| `exchange_sessions.py` | Build and verify dated exchange session IDs; map stock bars to expected sessions and report gaps. | `session_id(date) -> int | Unknown`; `consecutive_window(bars, end_session, length) -> Window | Unavailable` |
| `price_basis.py` | Enforce raw/adjusted provenance and one-time share conversion; provide comparable as-of OHLCV. | `adjust(raw_series, resolved_actions, target_session) -> AdjustedSeries`; reject replay of applied event IDs |
| `market_context.py` | Assemble the same identity, actions, basis, sessions and warnings for every consumer. | `context(symbol_or_isin, asof_session, known_at, decision_version) -> ResolvedMarketContext` |

These are proposed names, not new files created in this phase. `IdentityResolution`, `ActionResolution`, and `ResolvedMarketContext` should carry `verified`, `unresolved`, or `rejected` decisions and immutable provenance. Callers must handle unresolved states; an empty action list must not mean that a known action was safely rejected.

### Data contracts and invariants

| Contract | Required fields and behavior |
|---|---|
| Raw bar | Exchange, series, raw symbol, raw ISIN (nullable), session date, OHLCV, source locator/digest, ingestion timestamp, basis=`RAW` or documented source-adjusted basis. Preserve unchanged. An unknown source basis blocks further adjustment. |
| Identity decision | Predecessor and successor ISIN/symbol, valid intervals, effective session, relationship type, evidence references, reviewed/available timestamps, status, decision version. Same-ISIN renames require compatible nonoverlapping intervals and no share conversion. Different-ISIN continuity requires explicit verified evidence; no symbol-only or price-ratio-only bridge. |
| Action event | Stable economic-event ID, all original notice IDs and raw subjects, action type, ex-date, record date, effective session, predecessor/successor ISINs, price and volume factors or unresolved factor, notice publication/availability time, source/evidence, status and decision version. Duplicate notices map to one event; conflicting notices stay unresolved. |
| Session | Exchange, trading date, increasing integer session ID, source and verification status. Official holidays/weekends have no session ID; special trading sessions do. A missing stock bar on an expected session is a gap, not a zero bar. Disagreeing calendar sources produce `Unknown` pending review. |
| Price series | Explicit `RAW` or `ADJUSTED_TO(session, share_ISIN)` basis, source digest, identity/action/calendar versions, and applied economic-event IDs. A transformation accepts raw input or proves its target basis; it cannot apply an event already listed. OHLC scale by verified price factor; volume uses the reciprocal share factor only when appropriate and documented. Delivery quantity/percentage must follow its own source basis. |
| Calculation output | As-of session, known-at cutoff, input and decision fingerprints, basis, eligibility/warning state, and calculation version. Unresolved actions that compromise cross-event comparability yield unavailable derived values until an uncontaminated post-event window exists. |

Action ex-date and effective session are distinct. An action may become effective on the first verified post-ex-date security session if the ex-date bar is absent, but it must never be shifted onto an arbitrary later observed stock row without flagging the missing sessions. A source notice whose public availability is unknown cannot be retroactively treated as known in a historical simulation. Resolution may be recalculated later for *corrected research history*, but that result must be versioned separately from the information available to an as-of backtest.

### One-time adjustment contract

There are two valid equivalent indicator inputs: **raw bars plus verified events** for forward state conversion, or **already adjusted bars with no event replay**. The API should make the choice explicit and reject adjusted bars plus the same events. Fibonacci and charts may retro-adjust raw earlier bars to the as-of share basis using the same resolved event IDs. Indicator state and retro-adjusted analytical prices must agree within declared numerical tolerance for verified split/bonus cases. Unsupported rights/demergers cannot be coerced into a split factor. A lineage transition with an unresolved action is a hard comparability boundary until adjudicated.

### Session semantics

For a bar with exchange session ID `s`, NR4 requires valid bars on `s-3 … s`; NR7 requires `s-6 … s`. Their current ranges are compared only after the exact window exists; a missing or invalid stock bar, unresolved identity boundary, or unknown calendar segment returns `None` and starts a new warm-up sequence. A holiday or weekend does not break the sequence because it has no ID. Retain the current tie rule (`current range <= minimum of the window`). This change is confined to NR4/NR7; EMA/RSI/ATR gap policy requires a separate explicit decision.

## Case resolution queue

| Case | Required adjudication before a corrected output |
|---|---|
| 87 mismatched split/bonus notice rows | Group notices into unique economic events; verify source notice, dated identity lineage, factor, and source availability. Prioritize 44 near-transition rows, but do not auto-approve them. Individually review 35 stale, six absent, and two NULL rows. Price ratio is corroboration only. Maintain a row-to-event decision ledger, including unresolved/rejected reasons. |
| Five eligibility losses | Verify each split succession and post-event share basis. ANGELONE, MCX and NUVAMA have close same-day transition evidence; KOTAKBANK and TDPOWERSYS notices cite older ISINs, requiring an explicit multi-step chain. Recompute warm-up/eligibility only after verified continuity. |
| NATCOPHARM | Treat the stale-ISIN rights notice as unresolved until instrument and economic terms are verified. The staged rank 259 must not be construed as validated solely because the notice was excluded. |
| CONCORDBIO and TECHM | Verify the two NULL-ISIN 1:1 bonuses and source basis. If confirmed, apply 0.5 price and 2× share-volume conversion exactly once to pre-event raw bars; otherwise suppress cross-event Fibonacci levels and comparable indicators. Recheck all 44 affected common-stock calculations. |
| 115 NR4/NR7 stocks | Validate the observed calendar against official NSE holiday and special-session evidence; calculate exact missing-session windows. Check HFCL, MTARTECH, VALIANTORG independently, then all 256/311 flagged rows and the wider re-warm-up population. |
| RELIANCE | Compare raw+event against adjusted+no-event EMA200 and all ranking inputs across the event. Reject adjusted+event; determine any score/eligibility effect in new staging only. |

## Existing files requiring changes in a later approved implementation

| File | Planned integration |
|---|---|
| `build_indicators.py` | Use shared identity/action/session decisions instead of unconditional NULL-action quarantine and exact-ISIN-only segment/action rules; retain raw provenance and resumability. |
| `indicators.py` | Accept validated session IDs for NR4/NR7 and an explicit raw/event or adjusted/no-event price-basis contract. Keep indicator formulas unchanged. |
| `ranking_quality.py` | Remove the adjusted-bars-plus-event double application; propagate unresolved actions and basis metadata through eligibility. |
| `stock_ranking.py` | Replace independent ISIN/action filtering with the shared context; preserve point-in-time membership, scoring weights and factor formulas. |
| `multi_timeframe.py` | Accept resolved action IDs and tagged basis for one-time retro adjustment; preserve existing timeframe aggregation. |
| `fibonacci_engine.py` | Use the same action and price-basis decisions for single-stock and batch paths; suppress contaminated cross-event levels when unresolved. Preserve swing/level formulas. |
| `discovery_data.py` | Supply common context and warnings to chart/details queries; stop independent action filtering. |
| `daily_refresh.py` | In a later phase, record new source/action/calendar evidence and invalidate affected derived outputs without running a refresh during migration. |
| `phase93_migration.py` | Keep untouched as the Phase 9.3 reproduction path. A separate migration driver should write only to a newly versioned staging directory. |
| `app.py` / `discovery_charts.py` | Only if required to label unresolved basis and unavailable levels; no ranking, indicator or Fibonacci formula logic in UI. |

Backward compatibility: retain existing public calculation entry points as adapters while callers migrate, but make their legacy identity/basis behavior explicit and fail closed on ambiguous actions. Never silently return an untagged adjusted series as though it were raw. Existing historical outputs remain readable with their original version labels.

## Migration sequence and approval gates

1. **Resolve documentation and evidence.** Obtain the current AI_CONTROL project documentation and reconcile its constraints. Capture official or independently verifiable notices, ISIN succession records, source adjustment methodology and publication timestamps for the case queue. Record an explicit unresolved decision where evidence is absent.
2. **Freeze interfaces and decision records.** Define field schemas, event-deduplication key, known-at rules, version IDs and source fingerprints. Keep raw data immutable; put decisions in a separate versioned sidecar. Do not change production DuckDB schema merely to store decisions.
3. **Implement shared resolvers behind tests.** Prove verified same-ISIN rename and cross-ISIN transition cases, unrelated same-symbol rejection, duplicate notices, stale/NULL notices, effective-session handling, and known-at cutoffs. Reject action replay at the type/validation boundary.
4. **Integrate consumers one by one.** First indicator ingestion and NR4/NR7, then ranking recomputation and the RELIANCE double-adjustment path, then Fibonacci and charts. Require the single-stock and batch Fibonacci paths to agree. Preserve current weights, indicators other than session semantics, and Fibonacci formulas.
5. **Build a new isolated staging version.** Recompute the 791 indicator datasets, 34 saved-date ranking snapshots and 30 affected Fibonacci snapshots into a new directory separate from `data/phase93_staging` and all production directories. Generate source/decision manifests and before/after ledgers for 121 changed symbols, five eligibility losses, NATCOPHARM, 44 Fibonacci changes and NR4/NR7 changes. No dashboard switch.
6. **Independent audit before any promotion request.** Check files and row keys, all decision provenance, reproducibility, as-of availability, no future bars, source/decision hashes, score arithmetic, and production/Phase 9.3 byte hashes. Promotion remains a separate approval decision and is not part of this plan's execution.

## Test strategy

- **Identity:** dated CADILAHC→ZYDUSLIFE same-ISIN rename; verified ANGELONE split succession; multi-step KOTAKBANK/TDPOWERSYS; overlapping aliases, reused symbol, NULL price ISIN and unverified predecessor must remain separate.
- **Events:** split and bonus factor arithmetic; duplicate economic notices applied once; conflicting factors unresolved; BEL/HDFCBANK stale notice, CONCORDBIO/TECHM NULL notices, NATCOPHARM rights; missing ex-date bar; publication after as-of is invisible to backtests.
- **Basis:** raw+events equals adjusted+no replay for EMA/RSI/ATR and chart/Fibonacci price inputs where mathematically applicable; adjusted+same events raises an error. Test RELIANCE over EMA200 warm-up and both bonus examples. No synthetic OHLCV or zero-filled volume/delivery.
- **Sessions:** ordinary week, weekend, official holiday, special session, one missing stock bar, long HFCL gap, invalid bar and ISIN boundary. `None` until four/seven consecutive valid sessions; verify ties. A disagreement between EQ and NIFTY 50 session sources blocks classification pending review.
- **Historical integration:** identical results on repeat runs and resumed runs; no future source availability or pivot confirmation leakage; same saved-date membership; no duplicate symbol/date records; same source decisions in indicator, ranking, chart and Fibonacci paths. Compare independently calculated sample values, not solely old production results.

## Risks and unresolved decisions

1. **External evidence:** the 87 notice rows are not 87 proven economic events. Official lineage, notice availability and source adjustment metadata are incomplete. Until verified, do not bridge or publish precise cross-event analytics.
2. **Calendar authority:** EQ and NIFTY 50 date parity supports the observed 2020–2026 sequence but does not certify holidays or special sessions. Missing whole-market archive dates can masquerade as holidays; resolve against official records before treating session IDs as authoritative.
3. **Action economics:** rights and demergers may require terms beyond a simple share factor. Volume, delivery and index source bases may differ. An unknown basis must remain explicit.
4. **As-of versus corrected history:** a later verified action can repair research history, but a historical simulation may only use evidence known at its date. Store both decision time and effective market time; do not backdate knowledge silently.
5. **Coverage tradeoff:** fail-closed unresolved states can temporarily reduce eligibility and Fibonacci coverage. The precise ranking and snapshot impact cannot be known before adjudication and a new isolated rebuild.
6. **AI_CONTROL:** its current documentation was not located. Any cross-project architecture requirements remain an open gate before code work.

**Decision requested for the next phase:** approve the shared contracts and evidence-first sequence after the AI_CONTROL documentation is supplied/reconciled. This report does not authorize a rebuild or data promotion.
