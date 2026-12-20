# Current status — Phase 9.4.4

- Git branch at implementation: `feature/phase-9-1-isin-integrity`.
- Latest existing commits at start of this phase: `567dc68` (Phase 9.3 staging migration/comparison), `ecdbc4f` (integrated Phase 9.1 code baseline). Phase 9.4 documents and new resolver files are uncommitted; this file does not claim a new commit.
- Phase 9.4.2B contracts: approved for the isolated foundation by the Phase 9.4.3 request.
- Original suite baseline: **98/98** passing under `unittest`; new isolated tests: **31/31**; combined: **129/129**. Python compilation and five-module import checks passed. These are test results, not real-market evidence approval.
- Production DuckDB, source datasets, Phase 9.3 staging, historical rankings and Fibonacci snapshots were not targeted for modification by Phase 9.4.3. Resolvers are not integrated into existing engines.
- Open evidence: 87 mismatched notice rows; five split-related ISIN transitions; NATCOPHARM rights; CONCORDBIO/TECHM bonuses; RELIANCE demerger; official NSE closures/special sessions; Tej/FYERS price basis.
- Next step requires separate authorization for adapters and calculation-engine integration after evidence/contract review.

## Phase 9.4.3B isolated remediation

- Eight independently audited resolver defects were addressed in the five isolated resolver modules; ten new synthetic regression tests were written and shown failing before the corrections.
- Original project suite: **98/98** passing. Resolver suite, including the new regressions: **41/41**. Combined suite: **139/139**. Parsing and five-module import checks passed.
- The resolvers are still not connected to DuckDB adapters, calculation engines, UI or production data. No market-evidence identity/action approval has been made.
- Provider methodology periods, notice identity adjudications and official exchange calendar evidence still require real source review before an adapter may rely on these decisions. See [remediation report](../PHASE_9_4_3B_REMEDIATION_REPORT.md).

## Phase 9.4.3C targeted remediation

- Gemini's seven residual/new findings were addressed in the isolated resolver layer. Thirteen new synthetic tests reproduce the findings and boundaries. The original 98 tests, prior 41 resolver tests and new 13 tests pass together: **152/152**.
- Compilation/import and repeated determinism checks passed. SHA-256 comparison of **5,513 pre-existing CSV, Parquet, DuckDB and DB files** under `data/` and the project root found **0 changed, 0 missing, 0 added**.
- No calculation engine, UI, DuckDB adapter, ranking/Fibonacci snapshot, production dataset or Phase 9.3 staging migration was changed. The resolver layer remains isolated and awaits independent Gemini re-audit.
- Real-world notice, identity, price-basis, delivery and exchange-close evidence still requires approved source records. See [Phase 9.4.3C report](../PHASE_9_4_3C_REMEDIATION_REPORT.md).

## Phase 9.4.3D final resolver hygiene

- C1 predecessor-symbol overlap, C2 empty/partial delivery window and C3 direct-context cutoff bypass have targeted corrections and five new synthetic tests.
- Existing **152/152** tests remain passing; combined suite **157/157**. Compilation/import and repeated focused determinism tests pass.
- SHA-256 comparison of **5,513** project data files against a before-edit baseline found **0 changed and 0 missing** files; file count is unchanged.
- Only `security_identity.py`, `market_context.py`, the new focused test file, this governance documentation and the remediation report were edited. Resolver output remains isolated from calculation engines and datasets. Phase 9.4.4 awaits explicit approval.

## Phase 9.4.4 read-only adapter checkpoint

- A read-only DuckDB adapter and versioned observational sidecars were created only under `phase944_working/`. [Adapter report](../phase944_working/PHASE_9_4_4_ADAPTER_REPORT.md) and [data-quality report](../phase944_working/PHASE_9_4_4_DATA_QUALITY_REPORT.md) contain actual schema mappings and counts.
- The 157 existing tests and 10 new adapter tests pass: **167/167** combined. Adapter compilation/import and repeat-run manifest determinism passed.
- The initial sidecar approves **no** identity or action decisions. Historical calendar closes, source publication timestamps and price-basis methodology remain unavailable; comparable adjusted prices and `AS_KNOWN` outputs fail closed.
- Production DuckDB, CSV/Parquet files, historical snapshots and Phase 9.3 staging remain unchanged by SHA-256 comparison. No refresh, rebuild, ranking or Fibonacci regeneration ran.
- Next gate: independent adapter/evidence review and explicit approval before calculation-engine integration.

**Owner information needed:** whether another AI_CONTROL authority exists, final evidence decisions, and explicit approval for the next integration phase.
