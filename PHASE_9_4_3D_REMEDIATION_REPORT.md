# Phase 9.4.3D — final resolver hygiene fixes

## Result

The C1 and C2 defects and C3 integration boundary from [Gemini's Phase 9.4.3C audit](PHASE_9_4_3C_GEMINI_INDEPENDENT_AUDIT.md) were reproduced with synthetic tests before correction. The first run of five focused tests produced **four failures** (the fifth was a positive control). The corrections are confined to `security_identity.py`, `market_context.py`, directly necessary tests, and AI_CONTROL documentation. The resolver layer remains isolated from calculation engines and data adapters.

| Finding | Correction | Focused tests and outcome |
|---|---|---|
| **C1 — FIXED** | `resolve_identity` expands overlap validation to every dated interval whose symbol belongs to the selected chain, including predecessor symbols. Same-symbol cross-ISIN overlaps produce blocking `OVERLAPPING_IDENTITY_INTERVALS` and `UNRESOLVED` status. Unrelated symbols are excluded from this check. | `test_c1_probe_1b_predecessor_symbol_cross_isin_overlap_blocks` reproduces OLDCO/ISIN2 overlapping the renamed OLDCO/ISIN1 history. `test_c1_valid_rename_and_nonoverlapping_symbol_reuse_remain_valid` keeps valid rename, nonoverlapping reuse and unrelated OTHER symbol verified. Both pass. |
| **C2 — FIXED** | `impact_for` checks delivery observations against every verified exchange session in the **caller-supplied calculation window**. Zero sessions or a missing observation yields `MISSING_DELIVERY`; pure delivery returns `UNAVAILABLE`. A delivery-only window with verified observations remains `NORMAL` even when price basis alone is unknown. | `test_c2_empty_prices_and_delivery_cannot_return_normal` reproduces Gemini Probe 4; `test_c2_delivery_window_coverage_and_independent_evidence` covers valid independent delivery and a partially missing window. Both pass. |
| **C3 — ENFORCED AT CONTEXT BOUNDARY** | `ResolvedMarketContext.__post_init__` rejects an apparently usable `AS_KNOWN` context whose request exceeds the calendar's exchange-specific close. `build_market_context` remains the assembly entry point and records blocking `AFTER_EXCHANGE_CLOSE` with no comparable prices. `MarketRequest` retains overnight UTC-close support. | `test_c3_context_construction_cannot_bypass_exchange_close` shows that the builder blocks a late cutoff and direct `replace`/construction cannot silently turn a valid context into a usable late one. Passes. |

For C2, this impact API validates availability over the window supplied by its caller. `delivery_trend` itself uses the existing indicator's 20-prior-session formula; a future caller must include that warm-up span when requesting an impact assessment. No indicator formula or calculation module was changed. For C3, no DuckDB adapter exists yet: this guard prevents an invalid direct context from appearing usable, while the documented integration rule requires future adapters to call `build_market_context`.

## Validation and scope

- Baseline before edits: branch `feature/phase-9-1-isin-integrity`, commit `567dc682c4c916a7e015729211db9743bc7a2db8`; **152/152** tests passed.
- After edits: targeted Market Integrity suite **59/59**; complete suite **157/157** (152 existing plus 5 new). Zero failures or collection conflicts.
- Ten resolver/test Python files compiled in memory and all five resolver modules imported successfully.
- Three focused C1–C3 tests passed on each of two separate deterministic runs.
- Before/after SHA-256 comparison of **5,513** project CSV, Parquet, DuckDB and DB files under `data/` and the project root found **0 changed, 0 missing, 0 added**; total baseline size **1,041,181,485 bytes**. The temporary before-edit manifest is `C:\Users\rgass\AppData\Local\Temp\phase943d_data_hashes_before.tsv`.

Exact files changed in this phase: `security_identity.py`, `market_context.py`, `tests/test_market_integrity_phase943d.py`, `AI_CONTROL/DECISION_LOG.md`, `AI_CONTROL/CURRENT_STATUS.md`, and this report. No calculation engine, DuckDB record, CSV/Parquet dataset, ranking/Fibonacci snapshot or Phase 9.3 staging file was modified. No refresh or rebuild script was run.

## Remaining boundary

These are synthetic resolver tests. They do not adjudicate real NSE lineage, notice identity, exchange-close evidence, delivery publication timestamps or provider price basis. The adapter must use `build_market_context` and supply the full requested warm-up window for delivery impact checks. **Stop at Phase 9.4.3D; Phase 9.4.4 requires separate approval.**
