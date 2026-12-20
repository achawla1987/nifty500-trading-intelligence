# Phase 9.4.3B — isolated resolver remediation

## Scope and result

The five market-integrity resolver modules were corrected in isolation. The existing calculation, ranking, Fibonacci, UI and backtesting modules were not edited or connected to these resolvers. All cases below use synthetic fixtures; **no NSE instrument, notice, calendar date or provider methodology has been approved**.

Before the corrections, the first eight new regression tests produced ten failure reports (including both conflicting-decision input orders). Two additional boundary tests were then added. After correction, the original 98 tests, 31 prior resolver tests and 10 new tests pass together: **139/139, 0 failures, 0 collection conflicts**. The original suite separately passed **98/98**; the resolver suite passed **41/41**. Eight changed/new files parsed and all five resolver modules imported. Three focused determinism tests passed on each of two consecutive runs; calendar-content fingerprint comparisons passed.

## Findings

| Audit finding | Status | Correction and regression evidence |
|---|---|---|
| 1. Foreign notices grouped/applied | **FIXED** | Candidate grouping now retains raw symbol **and** ISIN boundaries. Approved decisions name each reviewed notice identity; dated interval, decision predecessor and approved lineage are checked. NULL-ISIN and mismatched identities need explicit adjudication. `test_foreign_notice_identity_never_applies_or_merges`. |
| 2. Order-dependent duplicate decisions | **FIXED** | Conflicting records with one economic event ID, and a notice assigned to two event IDs, raise `ValueError` before lookup. Both input orders tested. Explicit supersession is not implemented; conflicting versions are rejected. |
| 3. Impossible identity bridge | **FIXED** | Predecessor must end at the effective transition, successor must start there, and the intervals cannot overlap or reverse. Invalid links remain excluded with a blocking dated issue. Bar-chain validation now checks date, symbol and ISIN. `test_impossible_identity_transition_fails_closed`. |
| 4. Historical knowledge leakage | **FIXED** | `AS_KNOWN` requests require an explicit UTC cutoff on the as-of date. Decision availability plus evidence publication/capture, interval evidence, bar-source availability, basis methodology and session evidence are checked. Missing timestamps cannot establish historical knowledge. Late decision/evidence and late bar tests pass. |
| 5. Unproven adjusted source | **FIXED** | Methodology evidence must match provider and cover each bar's date with an explicit basis. Adjusted source event IDs must be present and reconcile to approved actions before comparable prices or direct basis transformation. Wrong-provider and missing-event tests pass. |
| 6. Blocking context reported NORMAL | **FIXED** | Current-date bar absence is blocking. `impact_for`, `comparable_inputs` and `indicator_inputs` respect blocking identity/calendar/basis/source issues. Volume and delivery are separately gated; `accumulation` is recognized as a mixed ranking component. Missing-bar, unknown-calendar and component tests pass. |
| 7. Mixed-stock session window | **FIXED** | The exact expected sessions must contain one consistent exchange, series, symbol and ISIN. NR windows validate OHLC without requiring volume. `volume_issue` separately gates volume-dependent work. Mixed-stock and missing-volume tests pass. |
| 8. Calendar content absent from fingerprint | **FIXED** | `SessionCalendar.content_fingerprint` hashes sessions, closures, unknown intervals, coverage and provenance; market-context fingerprints use it. A same-version calendar with changed contents now changes the context fingerprint. |

## Files changed

- `security_identity.py`, `corporate_action_resolver.py`, `exchange_sessions.py`, `price_basis.py`, `market_context.py`
- `tests/test_market_integrity_resolvers.py` (fixtures and expectations updated for the stricter contract)
- `tests/test_market_integrity_remediation.py` (ten new regression tests)
- `AI_CONTROL/DECISION_LOG.md`, `AI_CONTROL/CURRENT_STATUS.md`, this report

`tests/test_market_integrity_arithmetic.py` was run but not changed. The existing indicator, ranking, Fibonacci, discovery and app modules were not changed. No refresh/rebuild, DuckDB write, Parquet/CSV write, snapshot regeneration, staging promotion or data integration was performed.

## Remaining limits

**DEFERRED — real evidence adjudication and adapter integration.** Synthetic tests establish resolver behavior only. The 87 mismatched notices, five eligibility losses, NATCOPHARM rights, CONCORDBIO/TECHM bonuses, RELIANCE event and official NSE closures/special sessions still need sourced, dated evidence. Provider basis methodology requires a verified provider-specific effective period. Calendar and source availability times must be populated by a future read-only adapter; absent metadata fails closed. No production financial outputs have been recalculated or certified.

The action resolver rejects a notice assigned to multiple events rather than implementing supersession; a future explicit, versioned supersession contract would need separate approval. Field-level `accumulation` attribution is represented as a mixed component warning or unavailable result, not a rewrite of the existing factor formula.

## Validation commands

- `python -m unittest tests.test_market_integrity_remediation tests.test_market_integrity_resolvers tests.test_market_integrity_arithmetic -q` → **41/41**.
- Original `tests/test_*.py` modules excluding `test_market_integrity_*` → **98/98**.
- `python -m unittest discover -s tests -q` → **139/139**.
- `python -B` AST parse of five modules and three resolver test files, plus imports of all five modules → passed.

The test run emitted existing Streamlit bare-mode and `screen.py` SQLite resource warnings. They did not fail tests and are outside this resolver-only scope.
