# Phase 9.2 controlled code integration

Completed: 19 December 2026. Branch: `feature/phase-9-1-isin-integrity`.

## Scope and backups

Integrated these nine Python files from `NIFTY500_Phase9_1_Final_Integration.zip`; each archive member matched its entry in `SHA256SUMS.txt` before installation:

| Integrated file | Baseline backup |
|---|---|
| `app.py` | `phase9_2_backup/app.py` |
| `build_indicators.py` | `phase9_2_backup/build_indicators.py` |
| `discovery_data.py` | `phase9_2_backup/discovery_data.py` |
| `discovery_ui.py` | `phase9_2_backup/discovery_ui.py` |
| `fibonacci_engine.py` | `phase9_2_backup/fibonacci_engine.py` |
| `indicators.py` | `phase9_2_backup/indicators.py` |
| `ranking_history.py` | `phase9_2_backup/ranking_history.py` |
| `ranking_quality.py` | `phase9_2_backup/ranking_quality.py` |
| `stock_ranking.py` | `phase9_2_backup/stock_ranking.py` |

Installed the two corrected regression tests from `phase9_1_preparation/tests/` into `tests/`: `test_fibonacci_snapshot_isolation.py` and `test_phase9_1_integrity.py`. They contain the approved package tests with the global fake-DuckDB injection removed. The Phase 9.1 fixture and UI test corrections in `tests/test_stock_ranking.py` and `tests/test_discovery_dashboard.py` remain in place; copies of both are also in `phase9_2_backup/tests/`.

The current sector and Fibonacci UI is retained in the integrated `app.py` and `discovery_ui.py`. The nine modules were installed together so their new cross-file imports resolve. No new external dependency was added. The Git repository had no commits and all project files were untracked before this work; the requested branch is active, while the file backups provide the concrete pre-integration rollback point.

## Validation

| Check | Result |
|---|---|
| Python compilation of nine modules and two new tests | Passed |
| Backend imports (`build_indicators`, discovery, Fibonacci, indicators, ranking) | Passed |
| Combined original and regression suite | **98 passed, 0 failed** (`unittest discover -s tests`) |
| Streamlit HTTP startup | Passed; `/_stcore/health` returned HTTP 200 on temporary port 8502; server stopped afterward |
| Dashboard | Rendered without exception; Top 20, 18 metrics, daily/weekly movement, entrants, quality panel, and two sector charts present |
| Stock Screener | Rendered without exception; ranking table and symbol/company search present |
| Stock Details | Rendered without exception; daily/weekly/relative-strength charts and factor information present |
| Sector Rotation | Dashboard tabs, quadrant/sector content, and sector tables rendered |
| Fibonacci | Details tab and six-structure section rendered; daily/weekly charts and overlay checkbox rendered; checking overlay caused no exception |
| Missing-data and warning display | Dashboard quality caption displayed 4 missing EQ prices, 0 missing delivery with price, 43 unresolved-action histories, 7 ISIN review cases, and 20 unranked; details displayed a data note. No values were filled or fabricated. |

The tests include installed real-DuckDB coverage in the original suite. The 25 new regression tests use SQLite, mocks, pure calculations, and temporary files; they do not replace a later data rebuild validation.

## Historical data protection

Before integration, SHA-256 hashes were recorded for **all 4,075 files** under `data/`, including `data/nifty500.duckdb`, Parquet, CSV, manifests, and historical snapshots, in `phase9_2_backup/data_sha256_before.json`. Rehashing after code integration, tests, and UI checks found **0 changed, 0 added, and 0 removed** data files. The DuckDB SHA-256 remained `e40870b5a7bff70edc2b4bcd5585113b2936cb4a41673f6bbbf030cc2030bcde`.

`daily_refresh.py` and `build_indicators.py` were not executed. No indicators, ranking snapshots, Fibonacci snapshots, DuckDB records, or historical Parquet/CSV datasets were regenerated or overwritten.

## Remaining risks and next gate

- Existing indicator Parquet and immutable ranking/Fibonacci snapshots still reflect the previous identity and action policy. Code is integrated, but historical outputs have **not** been migrated.
- The new indicator source digest would invalidate 791 membership-symbol entries and cause a broad recalculation if the builder or daily refresh pipeline were run. Those commands require a separate approved, versioned migration plan.
- The Phase 9.1 read-only assessment found latest ranking coverage would change from 479 to 470 after applying the new policy; nine lost-eligibility stocks, including four with unresolved action metadata, need review before data migration.
- Thirty of 36 saved Fibonacci snapshots contain stock rows potentially affected by quarantined NULL-ISIN bonus actions. Existing snapshots were deliberately preserved and may differ from newly calculated chart inputs for those stocks.
- Git has no pre-existing commit history. The active branch and file backups exist, but source files remain untracked until a deliberate repository baseline is committed.

Stop point: code integration and validation only. No data rebuild has started.
