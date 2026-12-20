# Phase 9.4.2A — implementation map and documentation gap

**Planning artifact only.** No resolver, adapter, test, DuckDB schema, source dataset, staging output or production snapshot was changed. The companion [interface specification](PHASE_9_4_2A_INTERFACE_SPEC.md) and [test specification](PHASE_9_4_2A_TEST_SPEC.md) are proposed contracts for a separately approved implementation phase.

## Current source-to-consumer map

| Current path | Verified behavior | Later change needed |
|---|---|---|
| `data_foundation.py` / DuckDB views | `latest_prices`, `latest_delivery`, `latest_actions`, `membership`, `symbol_history`, `market_indices`, `industry_snapshots` expose raw and derived sources. No lineage decision, notice-publication timestamp or price-basis tag in current view schemas. | Read-only source adapter with exact column mapping and source fingerprints; separately persisted decision/evidence sidecars. Do not mutate source views merely to add resolver metadata. |
| `build_indicators.calculate_by_isin` | `partition_isin_segments` resets at every ISIN change/NULL gap; `quarantine_null_isin_actions` drops all NULL-ISIN actions; accepts exact segment ISIN only. | Use `ResolvedMarketContext`, approved lineage/events and exchange session IDs; preserve current FIELDS output via versioned adapter. |
| `indicators.calculate(rows, actions=())` | Consumes seven-field tuples and six-field event tuples; forward-adjusts indicator state. NR4/NR7 deque uses last observed valid rows, without expected session IDs. | Add explicit raw+event and session inputs; retain EMA/RSI/ATR formulas. NR4/NR7 require exact IDs and return `None` across gaps. Define legacy adapter behavior for existing callers. |
| `multi_timeframe.adjusted_bars` | Retro-adjusts dict bars using ex-date, without event IDs or basis provenance. `weekly_snapshot` calls `indicators.calculate` on aggregated weekly rows. | Accept tagged series and resolved event IDs; prevent replay; keep completed-week aggregation semantics. Weekly basis/action behavior needs a verified compatibility decision. |
| `ranking_quality.prepare_stock` | Retro-adjusts returned `bars`; forced recompute calls `calculate` on raw `clean` bars with events. RELIANCE's actual call path was reproduced: no adjusted-bars-plus-event replay. Stored/recomputed EMA difference comes from full-history versus post-demerger warm-up. | Add explicit basis metadata and one-time-event enforcement; retain raw+event calculation and separately tagged comparable bars. Test window/reset policy before altering calculations. |
| `stock_ranking.rank_stocks` | PIT membership by symbol/date; selects latest exact-ISIN segment, optional same-ISIN alias bridge; filters actions to active ISIN; loads `indicator_history`. | Use shared identity/action decisions without changing membership, weights, factor arithmetic or output schema in place. Recompute only into new staging. |
| `fibonacci_engine.analyze_asof` / `_snapshot_inputs` | Independently selects ISIN segments, quarantines NULL notices and adjusts bars; `_market_sessions` unions EQ and NIFTY 50 dates. | Both single-stock and batch paths use the same context and price basis. Suppress cross-event anchors on unresolved actions; leave pivot/level formulas unchanged. |
| `discovery_data.stock_detail` / `filter_chart_inputs` | Independently filters chart bars/actions and creates retro-adjusted chart series. | Consume resolved comparable series and issue codes; preserve raw display and date labels where adjusted comparison is unavailable. |
| `phase93_migration.py` | Read-only source attach, exact-ISIN policy, resumable indicator manifest, 34 ranking dates and 30 Fibonacci dates written to `data/phase93_staging`. | **Freeze as reproduction path.** A different versioned migration driver writes to a new directory. Do not repoint or overwrite Phase 9.3. |
| Existing tests | `unittest`/pytest-compatible; Phase 9.1 tests codify legacy quarantine/reset behavior, Fibonacci snapshot isolation uses SQLite, other ranking/indicator tests use small fixtures. | Keep legacy behavior tests versioned and add pure Python, read-only DuckDB, and evidence-gated tests described in the test specification. |

**RELIANCE investigation result:** The current `ranking_quality.py` passes `clean` (raw) rows, not `bars` (adjusted), into `calculate`. A read-only spy trace on 17 December 2026 showed `adjusted_bars(846 raw rows, [2024-10-28 bonus])`, followed by `calculate(846 raw rows, [same bonus])`. The recompute input first close was ₹2,619.85 (raw); the returned comparable first close was ₹1,309.925 (adjusted). Independent EMA200 over the post-2023-demerger raw window with one bonus scaling equals actual recompute **1315.9485344072552**. Independent full-history EMA200 equals stored **1316.0117437031095**. The prior double-adjustment description is **NOT REPRODUCED** on this code path. Event IDs and price-basis metadata do not exist in the current view/function signatures, so the future contract must make them explicit. Full trace and classification are in [the contract review](PHASE_9_4_2B_CONTRACT_REVIEW.md).

## Proposed dependency direction

```mermaid
flowchart TD
  S[Read-only DuckDB/Parquet source adapter] --> MC[market_context.py]
  D[Versioned evidence and decision sidecars] --> MC
  SI[security_identity.py] --> MC
  CA[corporate_action_resolver.py] --> MC
  ES[exchange_sessions.py] --> MC
  PB[price_basis.py] --> MC
  SI --> CA
  ES --> CA
  CA --> PB
  SI --> PB
  MC --> BI[build_indicators.py / indicators.py]
  MC --> SR[stock_ranking.py / ranking_quality.py]
  MC --> FE[fibonacci_engine.py]
  MC --> DD[discovery_data.py / multi_timeframe.py]
  BI --> SR
  SR --> FE
  SR --> DD
```

Dependency rule: resolver modules must not import ranking, indicator, Fibonacci, Streamlit, or migration code. `market_context.py` assembles the resolvers and owns input cutoffs; consumers never back-import one another to resolve identity/action/basis. The current `fibonacci_engine` imports `discovery_data` for snapshots and `stock_ranking` for segment selection; the latter must be removed when the common context replaces segment selection. A small snapshot-reader utility could break the former link if an import cycle appears. Avoid a new third-party dependency.

## Work packages for a later approved phase

1. **Evidence and contract freeze:** obtain/reconcile AI_CONTROL owner material if it exists; confirm inclusive/exclusive date conventions; establish **independent** identity and action decision ledgers, notice/event IDs, availability timestamps, source basis, official session/closure evidence and verified/unresolved/rejected states. Retain all 87 raw mismatch rows and their proposed event groups. Approval gate: no split/bonus notice alone can approve an ISIN bridge; unresolved entries explicit.
2. **Pure resolver layer:** implement shared types, identity, actions, explicit three-state session lookup and price-basis idempotency with no DuckDB writes. Approval gate: pure tests cover identity ambiguity, event deduplication/factors, Monday missing-ex-date bar, exact-request repeat versus replay, explicit retarget, and unknown calendar/basis.
3. **Read-only source adapter and context:** map actual DuckDB view columns; version source/decision/calendar fingerprints; support `asof_session` and `known_at`; prove missing publication time does not leak into as-known runs. Approval gate: DuckDB integration tests, no mutation of source DB or existing datasets.
4. **Indicator/ranking integration:** adapt indicator builder and ranking quality, retaining the verified raw+event recompute path unless a new defect is demonstrated, then ranking. Keep existing scoring weights and PIT membership. Approval gate: independent EMA, RSI14, ATR14, NR4, NR7, relative-volume and delivery-trend checks; split/bonus false-volatility checks; calculation-specific unresolved impacts; legacy/new policy separation; no replay.
5. **Fibonacci/chart integration:** reuse the same context in single and batch analysis and stock details; retain formulas and suppress unresolved cross-event levels. Approval gate: CONCORDBIO/TECHM checks, no future pivots, matching single/batch results.
6. **New staging migration and independent audit:** create a fresh versioned staging root distinct from `data/phase93_staging`, production indicators, rankings and Fibonacci directories. Compare 791 indicator datasets, 121 changed symbols, five losses, NATCOPHARM, 34 rankings, 30 Fibonacci snapshots/44 changed calculations and 115 NR4/NR7 symbols. Check manifests, reproducibility, known-at chronology and original file hashes. Promotion remains separate.

## AI_CONTROL investigation

No `AI_CONTROL` file or reference was found in the current Nifty 500 repository, its visible untracked documents, adjacent `ChatGPT` project folders, or filename search of the accessible OneDrive/Downloads paths. The connected page search for `AI_CONTROL` returned no page, and the Codex project inventory contained no project with that name. This establishes **not found in the accessible locations**, not that it never existed. It may be an external project, a renamed/private document, or a path not mounted in this workspace. No substitute policy has been invented or written.

If the document is genuinely absent, propose (but do not create in this phase) a small `AI_CONTROL/` documentation structure:

| Proposed file | Information needed from owner |
|---|---|
| `PROJECT_CONTEXT.md` | Owner, purpose, scope, project boundaries, affected systems and authoritative contacts. |
| `ARCHITECTURE.md` | Current component/data flow, source-of-truth boundaries, interfaces and version ownership. |
| `DECISION_LOG.md` | Dated decisions, evidence references, approver, status, supersession/version history and unresolved items. |
| `DATA_POLICY.md` | Source licenses, raw/adjusted price definitions, permitted uses, PIT/known-at rule, retention and source provenance. |
| `MIGRATION_GATES.md` | Allowed staging/production writes, required tests/audit/hash checks, approval authority, promotion and rollback process. |
| `CURRENT_STATUS.md` | Current phase, baseline commit/data versions, open defects, owner decisions due, next approved action. |

The owner must provide the current AI_CONTROL path or attachment, or confirm that it is absent and approve the minimal replacement scope. Until then, no architecture requirement should be attributed to AI_CONTROL.

## Open decisions

- Authoritative evidence for predecessor/successor ISIN chains, particularly KOTAKBANK and TDPOWERSYS, and for the 87 mismatch rows; split/bonus price ratios are corroboration only.
- Official NSE closure/special-session evidence and how to handle a whole-market archival gap when NIFTY 50 and EQ dates agree with each other but both omit a real session.
- Tej/FYERS source price and volume adjustment methodologies; how delivery quantities map to share basis.
- Historical known-at policy where notice publication time is missing; corrected research and as-known backtest versions must stay distinct.
- Final field-dependency map for unresolved bonus, rights and demerger effects across indicators, ranking, charts and Fibonacci; avoid stock-wide exclusion when only one calculation is affected.
- RELIANCE double adjustment is **not reproduced** in the current path. Decide how to expose the distinct full-history and post-demerger EMA windows and their basis provenance; no calculation fix is justified by the prior claim alone.
- Location and authority of current AI_CONTROL documentation.
