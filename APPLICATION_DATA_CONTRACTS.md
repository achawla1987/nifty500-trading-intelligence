# Stock Discovery MVP data contracts

These are proposed **read-model contracts**, grounded in current files and columns. They do not change production schemas.

## Existing sources inspected

| Read model | Existing source and key | Relevant current fields / coverage |
|---|---|---|
| Ranking row | `data/ranking_history/<date>/all_stocks.parquet`; `(date,symbol,isin)` | Latest 2026-12-17: 499 rows, 479 ranked. `overall_rank`, `overall_score`, factors, `daily_rsi14`, `adr20`, `nr4`, `nr7`, trends, relative strength, `score_coverage_pct`, `missing_components`, `quality_flags`, `unranked_reason`. Earlier Phase 6.2 snapshots are a read-only fallback. |
| Movement | `daily_movement.parquet`, `weekly_movement.parquet`; `(date,comparison,symbol)` | Latest files each have 499 rows. `comparison_date`, `current_rank`, `previous_rank`, `rank_change`, `top20_entrant`, `top20_exit`, `consistently_strong`, `no_comparison`. Comparison dates come from existing immutable snapshots. |
| Sector rotation | `data/sector_rotation/snapshots/<date>/sector_rotation.parquet`; `(date,sector)` | Latest: 16 sector proxies. Quadrant, sector rank, relative return, trends, mapped/ranked stock counts and breadth numerator/denominator fields. `sector_leaders.parquet` has 79 latest rows. These are proxy sectors, not official sector constituent lists. |
| Fibonacci | `data/fibonacci/<date>/analysis.parquet`; `(date,symbol,isin)` | Latest: 479 rows. `status`, `last_bar_date`, `last_unresolved_action`, `gap_reset`, `adjustment_method`, `price_sha256`, `analysis_json`. It is a separate research output and never a ranking factor. |
| Chart/indicator history | Read-only DuckDB `latest_prices`, `latest_delivery`, `indicator_history`; `(date,symbol[,isin],series)` | Available from 2020-01-01 through 2026-12-17. `indicator_history` includes EMA20/50/200, RSI14, ATR14, ADR5/10/20, NR4/NR7, relative volume and delivery trend. Query only through selected snapshot date. |
| Benchmarks / membership | DuckDB `market_indices`; `(date,index_name)`, `membership`; dated `(symbol,valid_from,valid_to)` | NIFTY 50/500 OHLC and sector proxies; membership valid-from/to. Use matching completed dates, not latest rows for historical views. |
| Refresh / quality | `data/refresh/{last_run,last_success,coverage}.json`, missing-symbol and ISIN CSV reports | Current successful saved ranking: 2026-12-17; latest run 2026-12-18 was `complete_with_warnings` with zero new imports. Show stock, indicator, delivery and benchmark dates separately. |
| Restricted evidence | `phase96_staging/v1/{pilot_results.json,STOCK_CALCULATION_EXCEPTIONS.csv,STAGING_OUTPUT_MANIFEST.json}` | 14-stock pilot only, two dates. 2026-12-16: 6 ranked, 11 Fibonacci-ready; 79 exception rows across both dates. **Not production and not full-universe coverage.** |

## Proposed UI object contracts

Every response should carry `snapshot_date`, `source_version`, `source_path_or_fingerprint`, `data_asof`, `status ∈ {verified, partial, unavailable}`, and `issue_codes[]`. A missing value stays `null` and has a reason. Status is **per calculation**, never inferred from a stock's presence in a ranking file. A `verified` status requires an approved integrity gate; an unreviewed legacy row is at most `partial`.

- `MarketOverview`: selected date; NIFTY 50/500 close and prior **verified** session return; ranked/eligible counts; advance/decline/unchanged counts with the exact denominator; sector-proxy summary; freshness timestamps. If matching prior price bars or session evidence are missing, return `unavailable` for that metric, not zero.
- `RankingRow`: saved rank/score and factor fields; company/sector/category; daily/weekly prior rank and change; indicator filters; `status` and issues. Top 20 is the first 20 **eligible rows from one identified snapshot version**. Do not mix pilot and production ranks or treat a pilot rank as a full-universe rank.
- `StockResearch`: identity `(symbol,isin,date)`; bounded daily/weekly bars and indicators; saved ranking history; independent `FibonacciResearch` status/levels; warnings by calculation. A blocked adjusted-price history may still allow separately verified current/raw observations, with explicit labels.
- `ScreenResult`: selected date, filters and sorted `RankingRow` list. NR4/NR7 booleans, RSI14 and ADR20 are already in ranking snapshots; ADR5/10 require a dated `indicator_history` join if included later. Strategy signals are a **different** saved dataset and need a matching date and strategy version.

## Date and availability rules

`ranking_history.comparison_dates()` chooses the previous **saved** ranking date and the latest saved date in the prior calendar week; that may differ from the previous exchange session when a snapshot is missing. The UI must show actual comparison dates and `no_comparison`. There is no independent weekly-scored ranking output today.

Read `all_stocks.parquet` for the selected date, attach only same-date movement files, and select the exact same date for sector/Fibonacci outputs. Do not fall through to a newer Fibonacci file. Historical chart and benchmark queries must use `date <= selected_date` and the dated ISIN/membership scope. Missing session, unresolved action, unknown price basis or missing volume/delivery must be reflected at field or window level. Staging exception registers are authoritative only for their named symbols and dates; absence from a 14-stock register is **not** proof of verification.
