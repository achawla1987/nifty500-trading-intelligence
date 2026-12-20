# Phase 9.4.3C — targeted Market Integrity resolver remediation

## Executive summary

The seven findings in [Gemini's independent audit](PHASE_9_4_3B_GEMINI_INDEPENDENT_AUDIT.md) were reproduced with synthetic, in-memory cases where practical and corrected within the isolated resolver layer. No real NSE identity, notice, calendar, delivery or price-basis evidence was adjudicated. The resolver layer is **ready for independent Gemini re-audit**, not calculation-engine integration or data migration.

Baseline before edits: branch `feature/phase-9-1-isin-integrity`, commit `567dc682c4c916a7e015729211db9743bc7a2db8`; combined suite **139/139**. Thirteen new tests initially yielded eight failures and three errors; the two other tests were positive controls. After correction: original **98/98**, prior resolver **41/41**, new **13/13**, combined **152/152**. Nine Python files parsed and all five resolver modules imported. Four focused determinism tests passed on each of two consecutive runs.

## N1–N7 remediation matrix

| Finding | Original defect | Correction and changed function | Regression test / expected and observed result |
|---|---|---|---|
| **N1 — FIXED** | A valid predecessor/successor pair concealed a second overlapping cross-ISIN interval; same-identity duplicates could also overlap. | `security_identity.py:resolve_identity` checks every dated interval for the requested symbol before active selection, then checks relevant alias/chain overlaps. All overlaps emit blocking `OVERLAPPING_IDENTITY_INTERVALS`; chronological nonoverlap remains verified. | `test_n1_cross_isin_overlap_and_duplicate_identity_intervals_block`, `test_n1_valid_transition_remains_verified`: invalid histories unresolved with blocking overlap, valid OLD→NEW verified; **passed**. |
| **N2 — FIXED** | `consecutive_window` accepted `PriceBar` without exchange/series, NULL ISIN and an unintended stock. | `exchange_sessions.py:consecutive_window` requires an explicit expected `(exchange, series, symbol, ISIN)` key and rejects absent/mismatched fields; OHLC remains independent of volume. Existing test callers were updated. | `test_n2_requires_complete_expected_instrument`: complete matching RAW window and no-volume NR window accepted; incomplete/wrong instrument rejected; **passed**. |
| **N3 — FIXED** | `ADJUSTED_TO` passthrough skipped unresolved-action checks. | `price_basis.py:validate_comparable_basis` is the shared unresolved-action/event-provenance gate; `market_context.py:build_market_context` calls it before adjusted passthrough. | `test_n3_adjusted_source_cannot_bypass_unresolved_action`, `test_n3_complete_adjusted_history_remains_comparable`: unresolved rights block cross-event comparable prices; fully verified split history remains comparable; **passed**. |
| **N4 — FIXED** | Context reconciliation counted `price_factor=None` events while basis transformation did not. | `price_basis.py:applicable_price_event_ids` centralizes the approved price-factor event predicate; context and basis validation use it. Non-price events remain in `actions.applicable`. | `test_n4_non_price_event_does_not_enter_price_event_ids`: split ID reconciles, factorless demerger remains in action history and does not falsely block comparable prices; **passed**. |
| **N5 — FIXED** | `RESET_HISTORY` overrode blocking `UNAVAILABLE`; a mixed batch downgraded missing delivery; basis-only blocking incorrectly suppressed independently evidenced delivery. | `market_context.py:impact_for` preserves strict blocking precedence, reports delivery among affected fields, uses the stricter batch disposition and exempts only price-basis-specific blockers for pure delivery. Identity/calendar/source blockers still apply. | `test_n5_blocking_precedes_unrelated_reset`, `test_n5_batched_delivery_retains_strictest_disposition`, `test_n5_unknown_basis_does_not_mask_verified_delivery_only`: expected unavailable/unavailable/normal then unavailable with identity blocker; **passed**. |
| **N6 — FIXED within approved contract** | Explicitly adjudicated NULL-ISIN same-security bonus needed an unrelated cross-ISIN link on the ex-date. | `corporate_action_resolver.py:_identity_allows` accepts a NULL-ISIN notice only with exact reviewed notice identity, explicit notice adjudication, same-ISIN predecessor/successor and a matching dated symbol/ISIN interval at ex-date. It establishes no identity bridge. This follows Phase 9.4.2A test ID-06. | `test_n6_explicit_null_isin_same_security_adjudication`: explicitly reviewed 1:1 bonus resolves to price factor `0.5` and share-volume factor `2`; absent adjudication stays unresolved; **passed**. No real bonus was approved. |
| **N7 — FIXED at resolver contract level** | Historical session evidence and delivery availability were unchecked; UTC date comparison allowed after-close knowledge. | `exchange_sessions.py:ExchangeSession.close_at` carries a per-session UTC close. `market_context.py:build_market_context` gates the as-of cutoff against that close, checks evidence availability for all sessions/closures in the selected history, and accepts timestamped `DeliveryObservation`. Untimestamped or late delivery is unavailable in `AS_KNOWN`; corrected research retains legacy bare values. `security_identity.py:MarketRequest` no longer assumes a UTC-date boundary. | `test_n7_late_historical_session_evidence_blocks`, `test_n7_delivery_evidence_known_at_and_missing_metadata`, `test_n7_exchange_close_cutoff_rejects_late_same_utc_day`: late history blocks, late/unknown delivery fails closed, 10:00 UTC close accepted and 23:00 UTC rejected; synthetic overnight-close metadata also accepted; **passed**. |

The older context test for a mixed EMA/delivery request was strengthened to expect both affected fields when delivery history is missing; its test was retained and passes. No approved financial formula was changed. The earlier independent arithmetic tests remain unchanged and pass.

## Files changed and validation

Modified resolver modules: `security_identity.py`, `corporate_action_resolver.py`, `exchange_sessions.py`, `price_basis.py`, `market_context.py`. Directly necessary tests: `tests/test_market_integrity_resolvers.py`, `tests/test_market_integrity_remediation.py`, new `tests/test_market_integrity_phase943c.py`. Governance: `AI_CONTROL/DECISION_LOG.md`, `AI_CONTROL/CURRENT_STATUS.md`, this report.

Commands/results:

- `python -m unittest tests.test_market_integrity_phase943c -q` → **13/13**.
- Original non-Market-Integrity test modules → **98/98**.
- Prior three Market Integrity test modules → **41/41**.
- `python -m unittest discover -s tests -q` → **152/152**, no collection conflicts.
- `python -B` in-memory `compile()` of five resolver modules and four resolver test modules, plus import of five modules → passed.
- Four selected deterministic/identity/context tests run twice → **4/4 each run**.

The full suite emitted pre-existing Streamlit bare-mode and `screen.py` SQLite resource warnings without test failures. The branch's five resolver files were already untracked before this phase, so `git diff` alone cannot show their changes; working-tree status and the complete allowed file list were reviewed. No tracked prohibited file changed.

## Historical data protection and SHA-256 verification

Before editing, SHA-256 hashes were recorded for **5,513 project data files**, totaling **1,041,181,485 bytes**: CSV, Parquet, DuckDB and DB files under `data/` plus project-root files. The temporary baseline manifest is `C:\Users\rgass\AppData\Local\Temp\phase943c_data_hashes_before.tsv` (outside the project). After tests, every path was rehashed: **5,513 present, 0 missing, 0 changed, 0 added**. The 35 similar files under `.venv` are third-party package fixtures, not project datasets, and were excluded.

No DuckDB connection or write, refresh, indicator rebuild, ranking/Fibonacci regeneration, Phase 9.3 staging change, data promotion or calculation-engine/UI edit was performed. `git diff --name-only` reported no tracked-file changes; the relevant changes are confined to the untracked resolver/test/docs files listed above.

## Remaining limits and re-audit gate

The new `close_at` and `DeliveryObservation.evidence` fields are contracts, not verified market records. A future adapter must supply official session close times with source evidence and delivery publication/capture timestamps. Missing metadata fails closed in `AS_KNOWN`. The synthetic NULL-ISIN approval test is not authority to approve CONCORDBIO, TECHM or any other actual notice. The 87 mismatched notices, five ISIN transitions, NATCOPHARM rights, RELIANCE, official calendar and provider price-basis questions remain open.

**Recommendation:** Gemini can independently re-audit N1–N7 against the new tests and source. Do not begin adapter output reliance, calculation-engine integration, staging migration or promotion without a separate approval and real evidence review.
