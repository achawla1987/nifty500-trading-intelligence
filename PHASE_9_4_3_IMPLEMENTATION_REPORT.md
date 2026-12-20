# Phase 9.4.3 — shared Market Integrity resolver foundation

**Outcome:** isolated pure Python foundation implemented and validated. The resolvers are **not integrated** into indicators, ranking, Fibonacci, charts, dashboard, refresh or backtesting. Synthetic test evidence does not approve any real NSE event or instrument relationship.

## Files created and modified

| New files | Purpose |
|---|---|
| `security_identity.py` | Dated symbol/ISIN intervals, separate verified lineage decisions, unrelated symbol reuse, known-at gating, issue codes and deterministic fingerprints. |
| `corporate_action_resolver.py` | Candidate notice grouping, explicit economic-event decisions, split/bonus factor checks, duplicate/conflict handling, ex-date session binding and unresolved/rejected states. |
| `exchange_sessions.py` | Verified trading/closure/unknown lookup, special-session representation, official-evidence reconciliation and consecutive valid-bar windows. |
| `price_basis.py` | Tagged raw/adjusted/unknown basis, source and action fingerprints, event IDs, transformation history, exact-repeat idempotency, replay rejection and explicit forward retargeting. |
| `market_context.py` | Protocol-based assembly from supplied source and decision repositories; dated/known-at context, missing-ex-date and identity-gap issues, calculation-specific impact assessment. |
| `tests/test_market_integrity_resolvers.py` | 26 pure Python resolver/context tests using explicit synthetic evidence. |
| `tests/test_market_integrity_arithmetic.py` | Five independent arithmetic tests for existing EMA, RSI14, ATR14, NR4/NR7, relative volume, delivery trend and split/bonus basis effects. |
| `AI_CONTROL/` | Six requested minimal documents: `PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, `DECISION_LOG.md`, `DATA_POLICY.md`, `MIGRATION_GATES.md`, `CURRENT_STATUS.md`. |
| `PHASE_9_4_3_IMPLEMENTATION_REPORT.md` | This report. |

No pre-existing Python module, test file, schema, dataset or backup was modified. The Phase 9.4.2A/2B specifications remain the approved design references.

## Implemented interfaces and safeguards

- `resolve_identity` accepts dated intervals and **separate** lineage decisions. Same-ISIN cross-symbol renames and different-ISIN transitions both require a verified identity decision; dated intervals must also be unambiguous. A split/bonus notice is never passed as identity approval. Reused symbols remain separate.
- `resolve_actions` groups candidate duplicate notices but applies only explicitly verified decisions with visible notice/decision timestamps, a matching identity chain and a verified calendar ex-date. It keeps the economic ex-date and its session ID when a stock bar is missing. Unsupported rights/demergers have no invented factor.
- `session_on` returns `TRADING_SESSION`, `VERIFIED_CLOSED` or `UNKNOWN`. Closures require supplied evidence; an absent weekend/holiday record is unknown. `consecutive_window` checks every intervening calendar date and exact stock-bar session IDs, so it cannot skip a missing bar or unverified closure.
- `tag_source_bars` requires explicit methodology evidence to tag a source as raw or adjusted. `adjust_to_session` records event IDs, source/decision fingerprints and target share basis. Exact request repeat returns unchanged; another path replaying an applied event rejects. `transform_basis_explicitly` permits a validated forward target change. Unknown original basis blocks adjustment.
- `build_market_context` combines these decisions without storage I/O, reports unresolved quality issues, and cuts raw bars to the requested as-of date. `impact_for` scopes unavailable/warning/reset states to affected calculation fields and windows rather than automatically rejecting a whole stock.

The five modules use the standard library only. `ReadOnlyMarketSource` and `VersionedDecisionSource` are Protocol boundaries; **no DuckDB adapter or real evidence sidecar was implemented** in this phase.

## Validation

| Check | Result |
|---|---:|
| Existing suite (`unittest`, original modules only) | **98 passed, 0 failed** |
| New isolated pure Python tests | **31 passed, 0 failed** |
| Combined test discovery | **129 passed, 0 failed** |
| `py_compile` for five modules and two new test files | Passed |
| Import check for all five modules | **5/5 passed** |
| Repeated identity/action/context fingerprint checks | Passed in pure Python tests |
| New DuckDB adapter/integration tests | **0** — outside scope |

The existing suite emitted Streamlit bare-mode and SQLite ResourceWarnings but had no test failures. `pytest` is not installed in this environment, so the requested suite was run with its existing `unittest` compatibility; no dependency was installed. Arithmetic tests use independent reference calculations, but they validate fixture logic and current formulas, **not** real-market events or the future integration path.

## Data protection and evidence limits

No refresh or rebuild script ran. No DuckDB write connection, Parquet/CSV writer, ranking/Fibonacci generator or promotion path exists in the new modules. `git status` showed only the newly created module/test/control files for this phase, with no tracked-file diff. The production DB's last-write timestamp remained **18 Dec 2026 18:51:54** and the Phase 9.3 indicator manifest's remained **19 Dec 2026 16:09:20** at final inspection; both predate this work. This confirms that this phase did not target those files for modification; no fresh byte-for-byte baseline manifest was generated.

No real-market decision was approved for the 87 mismatched notice rows, five split-related ISIN transitions, NATCOPHARM rights, CONCORDBIO/TECHM bonuses, RELIANCE demerger, official NSE closures/special sessions or Tej/FYERS upstream price basis. Without reviewed evidence, the new interfaces return unresolved/unknown and block affected comparability. The newly created AI_CONTROL directory is a minimal local proposal, **not** a recovered external authority; its owner and any pre-existing location remain to be confirmed.

## Known limitations and next phase

1. The source and decision repositories are interfaces only. They cannot yet consume existing DuckDB views or curated real evidence, so no production stock is newly resolved or re-ranked.
2. The field-dependency policy in `impact_for` covers known indicator names and a conservative ranking-factor classification; it needs an approved factor-by-factor matrix before engine integration.
3. Explicit basis retargeting supports forward transformations with newly verified actions. A backward target change requires the original raw series; it is blocked rather than inverted implicitly.
4. Source-adjusted data requires explicit target and applied-event metadata. Unknown Tej/FYERS methodology remains blocked.
5. Official calendar evidence must be supplied before actual NR4/NR7 validation. The source-date agreement in current DuckDB is not official closure certification.
6. Legacy tests encode the old exact-ISIN/null-action policy. Keep them versioned and review expected changes when an adapter is authorized.

**Recommended next phase:** separately approve a read-only DuckDB source adapter and versioned evidence/decision sidecars, then test the context on reviewed market cases. Only after those gates should calculation engines consume the context and a new isolated staging migration be considered. No integration or data rebuild was performed here.
