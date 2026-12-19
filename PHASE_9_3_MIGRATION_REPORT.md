# Phase 9.3 staging historical data migration

Completed 19 December 2026 on `feature/phase-9-1-isin-integrity`. The integrated application source was committed as baseline `ecdbc4f` before migration. The existing `phase9_2_backup/` files were preserved. All migration output is under `data/phase93_staging/`; the dashboard still reads production data.

## Staging output and method

`phase93_migration.py` reads `data/nifty500.duckdb` through read-only connections or a `READ_ONLY` attachment to an in-memory DuckDB connection. It reuses `calculate_by_isin`, `rank_stocks`, `write_outputs`, the existing movement calculation, and the existing Fibonacci calculation functions. It never calls `daily_refresh.py` or `build_indicators.py`. Each phase has a manifest and skips completed outputs on resume; files are built inside staging and published there after completion.

| Staging output | Result |
|---|---:|
| `indicators/*.parquet` | 791 symbols, 1,124,164 symbol-date rows |
| `indicator_manifest.json`, `audit/per_symbol_status.csv` | 796 historical membership symbols: 791 complete, 5 without price history |
| `audit/quarantined_corporate_actions.csv` | 2 NULL-ISIN bonus actions, `CONCORDBIO` and `TECHM` |
| `audit/ambiguous_isin_review.csv` | 0 rows; no NULL-ISIN EQ price bars occur in the current source |
| `audit/identity_transitions.csv` | 79 exact-ISIN transitions across 75 membership symbols |
| `audit/missing_history.csv` | 5 symbols: `BAGMANE`, `BIRET`, `EMBASSY`, `SGPC`, `SHTV` |
| `rankings/<date>/`, `movement/<date>/` | 34 saved ranking dates recalculated, including daily and weekly movement |
| `fibonacci/<date>/` | All 30 previously identified potentially affected saved dates recalculated |
| `comparisons/` | Detailed indicator, ranking, nine-stock and Fibonacci CSV comparisons plus `summary.json` |

Staging contains approximately **396.6 MB** across 2,502 files. The ranking comparison covers the **34 dates with existing saved rankings** (earliest 30 June 2022), not every trading session since January 2020. Fibonacci comparison uses the newly staged ranked universe; common-stock calculation changes and universe additions/removals are reported separately.

## Indicator comparison

All **1,124,164** production indicator rows matched a staged symbol-date row. **121 symbols** have at least one changed indicator value. Changed row counts by selected field:

| Indicator | Changed symbol-date rows |
|---|---:|
| EMA20 / EMA50 / EMA200 | 34,990 / 64,710 / 77,609 |
| RSI14 / ATR14 | 45,718 / 44,670 |
| NR4 / NR7 | 267 / 507 |
| ADR5 / ADR10 / ADR20 | 316 / 711 / 1,493 |
| Relative volume / delivery trend | 2,188 / 1,571 |
| Delivery percentage | 0 |
| Unresolved-action flag / history count | 19,977 / 63,600 |

All 79 observed ISIN transition rows have staged `history_count=1`, confirming that indicator state restarts at each boundary. The 63,600 changed history counts include all subsequent rows of the affected symbols. Detailed per-symbol counts are in `comparisons/indicator_by_symbol.csv`.

## Ranking comparison

On **17 December 2026**, saved production ranking coverage is **479/499** and staging coverage is **475/499**. Five stocks lose eligibility and one (`NATCOPHARM`) gains it. **462** overall ranks differ, largely because the eligible universe changed; **23** overall scores and **24** factor-score sets differ. The Top 20 has 19 stocks in common: **ETERNAL enters** and **ANGELONE exits**.

The nine stocks flagged in Phase 9.1 resolve as follows after staged indicator recalculation:

| Stock | Staged result | Reason or change |
|---|---|---|
| ANGELONE | Unranked | 198 clean sessions after ISIN reset; insufficient warm-up |
| KOTAKBANK | Unranked | 228 clean sessions; insufficient warm-up |
| MCX | Unranked | 236 clean sessions; insufficient warm-up |
| NUVAMA | Unranked | 241 clean sessions; insufficient warm-up |
| TDPOWERSYS | Unranked | 79 clean sessions; insufficient warm-up |
| BRITANNIA | Ranked 315 | Recomputed indicators remove the prior unresolved-action block |
| GRASIM | Ranked 182 | Recomputed indicators remove the prior unresolved-action block |
| M&MFIN | Ranked 408 | Recomputed indicators remove the prior unresolved-action block |
| TVSMOTOR | Ranked 120 | Recomputed indicators remove the prior unresolved-action block |

The latest staged daily movement has 8 Top 20 entrants and 8 exits; weekly movement has 7 entrants and 7 exits. The saved production movement files show 8/8 for both periods. Daily's entrant set substitutes ETERNAL for ANGELONE; weekly's old entrant ANGELONE and old exit ETERNAL no longer qualify as a pair. The Phase 9.1 movement classification also distinguishes newly ranked stocks from genuine entrants, so historical movement counts are not a pure score comparison. Full changes are in `comparisons/ranking_by_date.csv`, `ranking_changes.csv`, and `nine_stock_investigation.csv`.

## Fibonacci comparison

Thirty saved snapshots were recalculated using the staged ranked universe. Across common stocks, **44 stock-snapshot calculations** have changed adjusted-price fingerprints: 30 for `CONCORDBIO` after its 4 November bonus notice and 14 for `TECHM` after its 30 November bonus notice. For these rows:

| Feature | Changed stock-snapshot rows |
|---|---:|
| Swing high/low anchors | 44 |
| Pivot confirmation or availability dates | 36 |
| Retracement levels | 44 |
| Extension levels | 44 |
| Nearest potential support/resistance | 41 |
| Confluence zones | 44 |

The new ranked universe also removes **181** stock-snapshot rows and adds **30** across the 30 dates, yielding **255** changed or unmatched stock-snapshot rows in total. These universe differences should not be interpreted as Fibonacci formula changes. The formulas were not modified. Details are in `comparisons/fibonacci_changes.csv`.

## Validation and data protection

- **98 tests passed, 0 failed** with `unittest discover -s tests`. Tests include missing ex-date action handling, action application once, ISIN isolation, and historical as-of behavior.
- Source EQ OHLCV: **0 duplicate symbol/date/series keys** and **0 invalid OHLCV values** under the existing value/range checks.
- Staged indicators: **0 duplicate symbol-date keys** and **0 dates without a matching source EQ price**. Staged rankings and Fibonacci datasets have **0 duplicate symbols per snapshot**.
- All **14,106** staged Fibonacci rows were checked for last-bar, pivot, confirmation, and availability dates after the as-of date; **0 future-date violations** were found. Source queries are capped at each as-of date.
- Quarantine has 2 unique actions. A second indicator run preserved all 791 complete outputs and retained audit counts; the sampled Parquet hash and modification time were unchanged. Re-running ranking and Fibonacci phases likewise left sampled completed Parquet files unchanged.
- SHA-256 comparison against the pre-migration manifest found **0 changes to all 4,075 pre-existing data files**, including the production DuckDB and all existing Parquet, CSV, ranking, and Fibonacci snapshots. `data/phase93_staging/validation.json` records the checks.

## Outstanding review before any promotion

1. Review the five stocks made ineligible by short post-ISIN history; the policy intentionally avoids bridging an unverified instrument identity. Do not fill missing history synthetically.
2. Verify the two NULL-ISIN bonus notices against exchange records and determine whether a trusted ISIN can be assigned. They are quarantined in staging, not silently applied.
3. Review representative changed EMA/RSI/ATR and NR4/NR7 rows against raw bars and corporate-action dates. The comparison identifies differences but does not exhaustively adjudicate every one of the 121 changed symbols.
4. Decide how to version indicators and historical snapshots for a future promotion. Existing outputs remain immutable, and the dashboard has not been switched to staging.
5. Historical ranking recomputation covers existing saved dates only. A full daily backfill since 2020 would be a separate, larger job.

**Stop point:** staging migration and validation are complete. No production data was promoted or rebuilt in place.
