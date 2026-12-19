# Phase 9.1 integration preparation and read-only impact

Assessment date: 19 December 2026. Source: the local `data/nifty500.duckdb` through `duckdb.connect(..., read_only=True)`, the existing indicator manifest, and saved Fibonacci Parquet files. The proposed Phase 9.1 Python files were evaluated in an isolated temporary staging directory; none was installed into the application. No refresh, builder, database write, or snapshot rebuild was run.

## Test preparation

- `tests/test_stock_ranking.py`: added the production `isin` column to its `latest_actions` fixture. This removes the SQL binding conflict found in the pre-integration audit.
- `phase9_1_preparation/tests/test_fibonacci_snapshot_isolation.py` and `test_phase9_1_integrity.py`: preserved corrected copies of the ZIP tests. Removed the global `sys.modules["duckdb"]` fake-module injection. The tests now import the real installed dependency through the application modules and use their own SQLite or local mocks where intended. They are deliberately outside the current `tests` discovery path until application integration.
- `tests/test_discovery_dashboard.py`: corrected stale UI assertions. The current dashboard renders `Top 20 stocks` as Markdown, and Stock Details uses the selected stock's identity as its heading. No application UI was changed.

For the combined run, all nine ZIP application files and the corrected tests were placed in a separate temporary copy with the current supporting modules/configuration and a junction to existing data. The junction was used only by read-only tests. The current project still imports its original application files.

## Actual data impact

| Measure | Result | Scope and interpretation |
|---|---:|---|
| Membership symbols with EQ prices requiring first-run indicator recalculation | **791** | 796 distinct historical membership symbols; five have no EQ price rows. Phase 9.1 adds ISIN to the source digest, so all 791 existing manifest entries would be invalidated even where values stay the same. |
| Symbols with NULL-ISIN EQ price bars | **0** | Also zero across the full-market `latest_prices` view. No existing price bars would be excluded for this reason today. |
| Symbols with NULL-ISIN corporate actions | **86** | Historical membership symbols, 86 action records of all types. Full market: 219 symbols / 220 records. Only **2 membership symbols / 2 records** (`CONCORDBIO`, `TECHM`, both bonuses) are among the five action types that the affected analysis code reads. Full market: 73 symbols / 73 relevant records. |
| Symbols with multiple exact-ISIN EQ segments | **75** | Historical membership symbols; 79 transition events. Full market: 348 symbols / 368 transitions. |
| Historical dates affected by identity resets | **78 transition dates** | Across the 75 membership symbols. There are **63,600 symbol-date bars** on or after their first transition, spanning **1,718 distinct trading dates**. These are an exposure count, not a claim that every calculated value differs. |
| Latest ranked stocks potentially losing eligibility | **9 confirmed** | Read-only execution of old and staged new `rank_stocks` on 17 Dec 2026: **479 → 470** ranked from the same 499 eligible rows. No gains; 25 symbols have changed or removed scores. Historical eligibility loss has not been exhaustively recomputed across all saved dates. |
| Existing Fibonacci snapshots potentially changing | **30 of 36** | 44 stock-snapshot rows for `CONCORDBIO` or `TECHM` on/after their NULL-ISIN bonus dates. These are candidates because old code included those actions and new code quarantines them; a changed final level for every row has not been independently established. Saved snapshots remain untouched. |

The nine latest-date ranking losses are `ANGELONE`, `BRITANNIA`, `GRASIM`, `KOTAKBANK`, `M&MFIN`, `MCX`, `NUVAMA`, `TDPOWERSYS`, and `TVSMOTOR`. Five report insufficient warm-up after the ISIN filter; four report an unresolved flag without usable action metadata. The latter require corporate-action review before treating the eligibility loss as a desired permanent outcome.

The 75-symbol identity exposure is based on actual chronological EQ bars joined to historical membership symbols. A reset date is the first bar with a changed non-NULL ISIN. The 63,600 rows count all later bars for those symbols because recursive indicators may retain a reset's effect; it is an upper-bound exposure measure. With no NULL-ISIN price bars and no observed return to a prior ISIN among membership symbols, existing Fibonacci price inputs are unlikely to change solely from price identity selection. The 30-snapshot estimate is driven by the two relevant NULL-ISIN bonus actions.

## Test results and compatibility

| Run | Result | Coverage |
|---|---|---|
| Current project original suite | **73 passed, 0 failed** | Current application modules, installed real DuckDB where used. |
| Isolated combined suite | **98 passed, 0 failed** | 73 original tests plus 25 corrected Phase 9.1 regressions against the staged ZIP modules. |

There were no test collection conflicts after removing the global fake-module injection. Six new tests use in-memory SQLite to check Fibonacci SQL isolation; the other 19 use pure calculations, temporary files, or mocks. They do not by themselves validate a full production rebuild. The combined suite included existing real-DuckDB tests, and the old/new latest ranking comparison separately queried the actual database with read-only connections.

The first staging run also exposed a missing `sector_mapping.csv` in the temporary copy and stale dashboard heading assertions. The CSV was supplied to staging and the assertions were updated to match the already-running UI. These were staging/test issues, not application-code regressions.

## Recommended migration sequence — not executed

1. Review the nine latest-date eligibility losses, especially the four corporate-action metadata cases. Decide whether the stricter quarantine policy and resulting coverage reduction are acceptable.
2. Preserve existing DuckDB, indicator Parquet, ranking snapshots, and Fibonacci snapshots. Record hashes and use a **versioned output directory** for any recalculation; the ZIP's current builder writes indicator files in place, so it must not be run against the existing output directory as-is.
3. Integrate the nine application files and move the corrected new tests into `tests` as one controlled change. Re-run the combined 98-test suite and a read-only production schema check.
4. Recalculate the 791 indicator symbols into versioned storage. Validate counts, dates, action quarantine logs, transition boundaries, and changed values before switching any application view.
5. Generate new versioned ranking and Fibonacci snapshots for affected dates. Keep the 32 existing ranking and 36 existing Fibonacci snapshot directories immutable. Compare coverage and representative symbols, then explicitly select which version the UI serves.
6. Promote only after the validation gate; retain the original data and code path for rollback.

No rebuild or integration approval has been assumed.
