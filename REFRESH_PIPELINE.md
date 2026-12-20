# Daily completed-session refresh

`daily_refresh.py` updates the local research store after a **completed** NSE trading session. It never streams ticks or connects to a trading endpoint. The process is resumable: raw source responses are cached by date, imports are idempotent, and existing ranking folders are immutable. Run it from the project directory:

```powershell
.\.venv\Scripts\python.exe daily_refresh.py
```

`--through YYYY-MM-DD` caps a backfill to an earlier completed date. `--fyers-csv path.csv` uses the existing completed FYERS export route instead of the Tej price API. `--skip-ranking` validates data and indicators without publishing rankings. A nonzero exit code indicates a partial or failed run; inspect `data/refresh/last_run.json` and the execution log.

## Sources and checks

| Component | Source | Stored in | Completion rule |
|---|---|---|---|
| Raw OHLCV and ISIN | [TejHQ documented keyless NSE snapshot](https://api.tejhq.dev/openapi.yaml), built from NSE bhavcopy | Existing `fyers_prices` **incremental overlay** with explicit `source='TejHQ NSE bhavcopy snapshot'` | Provider `/v1/status` published date, capped at yesterday in IST; official NIFTY 50/500 archive date must exist. |
| Delivery quantity and percent | [Official NSE full daily report](https://www.nseindia.in/all-reports), `sec_bhavdata_full_DDMMYYYY.csv` | Existing `export_delivery` overlay | Separate fetch; only explicit numeric fields and matching volume are imported. `-` remains missing. |
| Corporate actions | [Official NSE PR archive](https://www.nseindia.in/all-reports), `PRDDMMYY.zip` / `bcDDMMYYYY.csv` | Existing `export_actions` overlay | EQ notices dated from 14 calendar days before the base cutoff; ex dates after the base source and through the completed cutoff. Split and bonus ratios are parsed conservatively; unknown ratios remain null and flagged. |
| NIFTY 50, NIFTY 500 and available sector indices | [Official NSE index daily archive](https://www.niftyindices.com/reports/historical-data) | Existing `market_indices` Parquet view | Exact dated index bars, via `market_data.build`; stock and benchmark dates must match for relative strength. |

The [TejHQ data terms](https://tejhq.dev/data-terms) permit personal local research and storage but do not grant exchange data redistribution rights. Tej's code is MIT licensed; the market data is not. FYERS credentials and a direct authenticated adapter were not present in this project. The keyless snapshot is the active price route; normalized FYERS CSV import remains available. No new runtime dependency was added.

The price importer checks date, symbol/series key, OHLCV validity, source and raw-file hash. It rejects an overlap with the published base data and rejects changed values for an existing incremental key. Matching rows are skipped. Delivery and actions have the same no-silent-replacement rule. Corrections to a source need explicit investigation and reconciliation before changing history. The raw dated JSON, CSV and PR ZIP responses remain in `data/refresh/cache/` for provenance.

The importer never zero-fills missing price, delivery or action fields. A source failure is logged at its own stage and later runs retry that component. Corporate-action archive gaps stop ranking publication for affected dates. Price-session gaps also stop publication. Delivery can lag independently; the factor score then receives no positive credit for absent delivery, as in the existing ranking engine. Unresolved PR notices outside stored membership are reported as warnings, with status `complete_with_warnings`; a warning affecting a stored membership symbol makes the run partial.

## Indicator and ranking sequence

1. Compare the provider's published date with yesterday in IST; extend the official index cache if needed.
2. Select completed dates with both NIFTY 50 and NIFTY 500 index bars after the historical source cutoff.
3. Fetch and validate missing full-market price snapshots; import all real rows with ISIN and provenance.
4. Independently fetch NSE full reports for dates without delivery, compare reported volume against price rows, and import matching observations. Missing delivery stays null.
5. Fetch/reuse official PR archives, parse EQ notices and ratios, and import dated actions. Warnings and missing archives are reported.
6. Run the existing `build_indicators.py` digest-based per-symbol builder when inputs changed. It recalculates affected symbol histories with the existing `indicators.calculate`, retaining historical Parquet rows. Unchanged runs skip this step.
7. Generate each missing daily ranking with unchanged `ranking_config.json` and `stock_ranking.py` functions. `ranking_history.py` first builds in a temporary folder, then publishes the folder only when complete. A pre-existing snapshot is never overwritten. `--verify-existing` recalculates and raises on a different result.
8. Save daily and previous-week rank movements alongside each immutable snapshot. Positive rank change means an improving rank (`previous_rank - current_rank`). A new Top 20 entrant was outside the prior Top 20; an exit was inside it previously. “Consistently strong” means Top 20 in both compared snapshots. “Newly emerging” means current Top 50 after previous rank above 100 or absent.

The previous-week comparison uses the **last saved trading session in the immediately prior ISO week**. If none exists, its comparison date and rank deltas remain null; they are never inferred from calendar arithmetic or future data.

## Files and dashboard

- `data/refresh/execution_log.jsonl`: one record per execution, including failures.
- `data/refresh/last_run.json`, `last_success.json`, `coverage.json`: latest status, last complete run, separate source dates/counts and latest stored-member price/delivery/indicator coverage.
- `data/refresh/missing_symbols.csv`: member/session pairs without an EQ bar; BE-only is identified separately.
- `data/refresh/isin_changes.csv`: observed EQ ISIN transitions after the base cutoff for review.
- `data/ranking_history/YYYY-MM-DD/`: immutable full ranking and top/category/sector CSV and Parquet outputs, summary, `daily_movement` and `weekly_movement` CSV/Parquet.

The dashboard shows the saved ranking date, latest OHLCV, indicators, delivery and both core indices separately, plus the last successful refresh. It does **not** label an older ranking as live. The manual **Refresh Data** button starts the same command-line pipeline in a hidden local subprocess and writes `manual_stdout.log`. Refreshing the browser page after completion shows the new saved snapshot. Query caches expire after two minutes.

## Windows Task Scheduler

Create a **Daily** task at **07:30 local India time**. This is after the prior NSE market close and allows for delayed end-of-day source publication, including Friday data on Saturday. The pipeline uses the provider's published date and official index archives, so weekends and exchange holidays produce no invented sessions; each run is logged. Configure:

- **Program:** the absolute path to `.venv\Scripts\python.exe` in this project.
- **Arguments:** the absolute path to `daily_refresh.py`, in quotes.
- **Start in:** the absolute project directory (without quotes in the Task Scheduler field).
- **Run only when the user is logged on** for this local personal app, or configure a trusted local account with access to the OneDrive folder and network.

Do not schedule overlapping executions. The lock file prevents a second concurrent run. If an interrupted process leaves `data/refresh/refresh.lock`, check that no `daily_refresh.py` process is running before removing that stale file, then rerun; cached downloads and committed imports are reused.

## Data limitations

The existing historical membership release file's last change is 2026-09-30; later constituent changes need separate official release review. The December 2026 [NSE Indices demerger notice](https://www.niftyindices.com/Press_Release/ind_prs03122026.pdf) illustrates a temporary NIFTY 500 constituent that the local historical membership source does not encode. `missing_symbols.csv` measures only symbols in the **stored** membership intervals. The official PR corporate-action file has no ISIN field, so its notices remain symbol based; unknown or changing identities need manual exchange-record reconciliation. Industry snapshots also have a deadline-based availability proxy, not verified publication times. A completed price refresh does not by itself verify delivery, action completeness, membership correctness or ranking freshness; the separate dates and warnings are intentional.
