# Phase 9.4.2B — final Market Integrity contract review

**Scope:** documentation updates and read-only RELIANCE investigation. No Python or test code, DuckDB records, production data, Phase 9.3 staging files, rankings or Fibonacci snapshots were changed. This review supersedes conflicting *proposed contract language* in earlier plans; it does not edit historical reports.

## Six required corrections

| # | Final contract | Where specified |
|---|---|---|
| 1. Independent identity/action decisions | `IdentityRelationship` distinguishes same-ISIN rename, verified same-security ISIN transition, verified restructuring successor and unrelated symbol reuse. A split/bonus notice can support inquiry but never authorizes an ISIN bridge. Cross-ISIN action applicability requires a separate verified `identity_decision_id`. | [Interface specification](PHASE_9_4_2A_INTERFACE_SPEC.md), identity/action sections; test IDs ID-02/02B. |
| 2. Economic ex-date | `ex_date` remains the economic date; `effective_session_id` is the verified calendar ID **of that ex-date**. A missing ex-date stock bar is logged. State conversion occurs before the first later eligible bar, without shifting the event date or deriving it from that row. Unknown/closed ex-date is unresolved. | Interface action/session sections; test ID-09. |
| 3. Price-basis idempotency | `BasisMetadata` includes source fingerprint, applied event IDs, target basis and transformation history. First request applies; exact repeat returns unchanged; replay via another path rejects; retarget requires explicit API; unknown original basis blocks. | Interface price-basis section; test BAS-02. |
| 4. Explicit session states | `session_on()` returns `SessionLookup` with `TRADING_SESSION`, `VERIFIED_CLOSED` or `UNKNOWN`. Closures require approved evidence/rule. Unknown gaps and unverified special sessions never count as holidays; NR4/NR7 cannot skip them. | Interface session section; tests SES-01/04/05. |
| 5. Independent indicator tests | Separate oracles for SMA-seeded EMA, Wilder RSI14 and ATR14, NR4, NR7, relative volume and delivery trend; split/bonus fixtures expose artificial volatility and false contraction flags. Preserve formulas except a demonstrated defect and the specified consecutive-session correction. | [Test specification](PHASE_9_4_2A_TEST_SPEC.md), independent indicator reference tests. |
| 6. Calculation-specific unresolved impacts | `impact_for()` evaluates field/window dependencies. Unresolved bonus suppresses affected cross-event analytics; rights/demerger receives a comparability assessment and warning; verified split proceeds normally; unrelated identity transition resets state/swing history. Ranking retains unaffected factors and does not automatically reject a whole stock. | Interface impact policy; tests IMP-01/02/03. |

## Final proposed interface surface

These are **proposed** Python APIs, not modules created in this phase:

```python
resolve_identity(intervals, decisions, *, request) -> IdentityResolution
validate_identity_chain(identity, bar_dates_and_isins) -> tuple[IntegrityIssue, ...]
group_notice_candidates(notices, identity) -> tuple[tuple[RawNotice, ...], ...]
resolve_actions(notices, decisions, *, identity, sessions, request) -> ActionResolution
reconcile_calendar(eq_dates, benchmark_dates, official_sessions,
                   verified_closures, *, exchange, through) -> SessionCalendar
session_on(calendar, day) -> SessionLookup
consecutive_window(calendar, bars, *, end_session, length) -> SessionWindow | IntegrityIssue
tag_source_bars(bars, *, source_basis_evidence) -> PriceSeries
adjust_to_session(series, actions, *, target_session, target_isin, request_id) -> PriceSeries
transform_basis_explicitly(series, actions, *, new_target_session,
                           new_target_isin, request_id) -> PriceSeries
forward_events_for_indicators(series, actions) -> tuple[ActionDecision, ...]
build_market_context(request, *, source_repository,
                     decision_repository) -> ResolvedMarketContext
impact_for(context, *, kind, field_names,
           window_start, window_end) -> CalculationImpact
```

The typed records are `MarketRequest(asof_session, known_at, knowledge_mode, versions)`, `LineageDecision`, `ActionDecision`, `SessionLookup`, `PriceSeries/BasisMetadata/TransformationRecord` and `ResolvedMarketContext`. The identity and action repositories are separate, versioned and read-only to calculations. `market_context.py` is the only assembly boundary for `indicators.py`, `stock_ranking.py`, `ranking_quality.py`, `fibonacci_engine.py`, `discovery_data.py` and `multi_timeframe.py`. The current DuckDB views lack notice publication timestamps, verified lineage, source basis tags and event IDs; those fields must come from reviewed sidecars or remain unresolved.

## RELIANCE: reproducible read-only call-path investigation

**Classification: NOT REPRODUCED** for the alleged *current-path double adjustment*. The numeric stored/recomputed EMA difference is reproduced, but it is explained by different history windows after an unresolved demerger, not by applying the 2024 bonus twice.

Read-only inputs: connect to `data/nifty500.duckdb` with `read_only=True`; select RELIANCE EQ rows ordered by date from `latest_prices` left-joined to `latest_delivery` on date/symbol/series; select rights, split, bonus, demerger and merger rows ordered by ex-date from `latest_actions`; fetch latest `indicator_history` row. Reproduce the ranking branch with `ranking_quality.prepare_stock(raw, actions, stored_indicator, date(2026,12,17))`. `stock_ranking.rank_stocks` calls `prepare_stock` after selecting the active ISIN segment and exact-ISIN actions; RELIANCE has one observed price ISIN (`INE002A01018`) across all 1,729 rows.

| Selected raw bar | Raw close | Raw volume | `adjusted_bars` returned close | Returned volume |
|---|---:|---:|---:|---:|
| 20 Jul 2023, first clean bar | 2619.85 | 19,358,812 | 1309.925 | 38,717,624 |
| 25 Oct 2024, pre-bonus | 2655.70 | 9,298,748 | 1327.85 | 18,597,496 |
| 28 Oct 2024, bonus ex-date | 1334.35 | 10,824,350 | 1334.35 | 10,824,350 |
| 17 Dec 2026, latest | 1244.00 | 18,112,153 | 1244.00 | 18,112,153 |

The selected notices are a 13 May 2020 1:15 rights issue, 20 July 2023 demerger, and 28 October 2024 1:1 bonus; all cite `INE002A01018` and have `tej-bazaar` as their action source. The raw bars above are `tej-bazaar` except the latest bar, which is a `TejHQ NSE bhavcopy snapshot`. Current tables/functions supply **no economic event IDs or basis metadata**. For reproduction only, the bonus can be referred to as `(RELIANCE, INE002A01018, 2024-10-28, bonus, 1:1)`; this tuple is *not* an approved stable event ID. The investigation infers that `adjusted_bars` applies 0.5 to pre-bonus prices and 2× to share volume. It does not certify the upstream raw/adjusted status of Tej data.

An in-process read-only spy on the two imported functions recorded the actual sequence:

```text
ranking_quality.prepare_stock(raw=1729 rows, actions=3, stored_indicator, asof=2026-12-17)
  last_bad = 2023-07-20 demerger; clean = 846 raw rows from that date
  later_actions = [2024-10-28 bonus]
  adjusted_bars(clean=846 raw rows, later_actions=[bonus])
  calculate(inputs=846 RAW rows, events=[bonus])
  return (846 adjusted bars, latest recomputed indicator, quality)
```

The `calculate` input's first close was **2619.85**, not the adjusted **1309.925**. The first EMA200 seed occurs 10 May 2024. Independent SMA-seeded EMA200 over those 846 raw closes, with prior EMA multiplied by 0.5 once on the bonus date and then updated by `2/201 × (close − prior EMA)`, gives **1315.9485344072552**. Actual `prepare_stock` recomputed EMA200 is **1315.9485344072552**. Independently calculating the 846 adjusted bars with **no** event also gives **1315.9485344072552**. Deliberately replaying the event on adjusted bars would give **1312.4182672868844**, which the current call path does not produce.

The stored production and Phase 9.3 indicator EMA200 is **1316.0117437031095**, with `history_count=1729` and `unresolved_action=True`. An independent EMA over all 1,729 raw closes with the same single bonus scaling gives **1316.0117437031095**. The recompute deliberately restarts at the 2023 demerger (`clean_sessions=846`, `clean_complete_weeks=178`, status `post_action_recomputed`); the different EMA seed/history explains the **0.0632092958543** difference. The existence and correct economic treatment of the demerger remain unresolved; this exercise establishes only the code-path explanation.

**Price-basis metadata available today:** none in `latest_prices`, `indicator_history`, `prepare_stock` outputs or action rows. The call trace supplies an inferred working basis: raw input + one bonus event for indicators; post-bonus adjusted comparison bars for ranking. Future metadata must record source fingerprint, basis, event ID, target share basis and transformation history. The prior Phase 9.4.1/9.4.2 assertion that this checked-in branch passes adjusted bars plus the same event to `calculate` is contradicted by the current source and trace; no calculation-code change is justified by that assertion.

## Test coverage and implementation dependencies

The companion test matrix separates pure Python tests, read-only DuckDB adapter tests and real-case tests gated on verified source evidence. It covers the four identity relationships, notices and factors, Monday missing-ex-date bar, exact-request idempotency versus replay, three session states, all seven requested indicator families, field-specific unresolved impacts, and historical known-at leakage. Legacy Phase 9.1 tests codify exact-ISIN/NULL-action behavior; they must remain attributable to the old policy or be revised in a separately approved code phase, never silently removed.

Dependency order: obtain evidence and freeze independent identity/action decisions → implement pure resolvers and three-state calendar → implement read-only source/context adapters → integrate indicators and ranking with field impacts → integrate Fibonacci/charts → run a **new isolated staging migration** and independent comparison. Keep `phase93_migration.py`, Phase 9.3 outputs and all production datasets unchanged. No promotion is implied.

## AI_CONTROL proposal and owner inputs

The earlier search found no accessible AI_CONTROL document or project; this phase did not repeat an open-ended search. **Do not create these files yet.** If the owner confirms the documentation is genuinely absent, the minimal proposed structure is `AI_CONTROL/PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, `DECISION_LOG.md`, `DATA_POLICY.md`, `MIGRATION_GATES.md` and `CURRENT_STATUS.md`. The [implementation map](PHASE_9_4_2A_IMPLEMENTATION_MAP.md) lists the information needed for each. The owner must supply the authoritative existing location or confirm absence, identify the policy owner/approver, and provide current source/basis, evidence, versioning and migration rules before the structure is populated.

## Unresolved decisions

1. Verify predecessor/successor ISIN evidence independently of split/bonus notices, especially stale and multi-step chains among the 87 mismatch rows.
2. Approve an official exchange session/holiday/special-session source, including handling of archive gaps and disputed ex-dates.
3. Establish Tej/FYERS source price basis, share-volume and delivery conventions, and notice publication/availability timestamps.
4. Finish a field-level dependency matrix for unresolved bonuses, rights and demergers; specify which ranking inputs are mandatory under current eligibility rules.
5. Decide how corrected research and as-known historical simulations are versioned and how an unresolved demerger affects the indicator warm-up window.
6. Locate or formally declare absent the authoritative AI_CONTROL documentation.

## Explicit approval checklist for implementation

- [ ] Owner confirms these updated interfaces and the separation of identity from action decisions.
- [ ] Owner approves the economic ex-date, three-state calendar and price-basis idempotency contracts.
- [ ] Owner accepts the RELIANCE finding as `NOT REPRODUCED` for current-path double adjustment, while keeping the demerger/basis metadata questions open.
- [ ] Evidence owners and format are designated for lineage, notices, calendar and upstream price basis; unresolved items stay unresolved.
- [ ] Field-level unresolved-action impacts and historical known-at policy are approved.
- [ ] AI_CONTROL source or absence and proposed documentation owner are confirmed.
- [ ] The separately scoped implementation phase, test gates and new staging output path are explicitly authorized.

**Checkpoint:** implementation approval is still pending. No rebuild, refresh, regeneration or promotion was performed.
