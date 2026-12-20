# NIFTY 500 Stock Discovery Dashboard

A local stock research dashboard backed by saved ranking snapshots, DuckDB and Parquet. The dashboard reads saved results and offers a manual completed-session refresh. It does not submit orders or contact a broker.

## Windows setup

From PowerShell in this project directory, with Python 3.11 or newer:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.address 127.0.0.1
```

If PowerShell blocks activation, call `.\.venv\Scripts\python.exe` in place of `python` for the last two commands. Open the local URL printed by Streamlit. The app requires the existing `data/nifty500.duckdb`, its referenced Parquet files, and at least one saved ranking under `data/ranking_history/` or `data/rankings_phase62/`. Starting the app does not download data.

## Screens

- **Dashboard:** top 20 saved ranks with score and day/week movement; separate daily and weekly entrants, exits, improvers, decliners and consistently strong names; sector analysis with rotation, breadth, dated leaders and emerging strength; expandable data-quality details.
- **Stock Screener:** all ranked stocks, symbol/company search, sector/category/daily-trend filters, score/momentum/3-month relative-strength sorting, filtered CSV export. Select a table row to open Stock Details, or use the stock picker.
- **Stock Details:** daily and completed-week candles; daily EMA20/50/200, RSI14, volume and delivery percentage; weekly EMA10/20/40; 63-session price-relative strength versus NIFTY 50 and a reviewed sector index proxy; confirmed-pivot Fibonacci levels and optional chart overlays; score, factor points and saved ranking explanation.

Select a saved ranking date in the sidebar. The latest available snapshot is selected by default. The header shows **separate readable dates** for stock OHLCV, indicators, delivery and the NIFTY 50/500 benchmarks, plus the last successful refresh in IST and a human-readable pipeline status. A saved ranking stays historical even if an index archive is newer. Stock charts stop at that snapshot date.

Daily chart prices and volumes use the project's existing split/bonus adjustment rules. A stock with an unresolved action displays only the clean post-action segment. Missing delivery and benchmark observations remain blank. Weekly charts exclude the current ISO week, matching the ranking engine. The displayed sector index is a comparison proxy, not necessarily an index holding. The stored score and chart indicator recomputation can have tiny rounding differences; the chart uses the existing indicator calculator on the adjusted chart series.

Source-specific freshness is shown in the app and `data/refresh/coverage.json`. Index freshness alone does **not** imply fresh stock rankings. Data and historical classification limitations are detailed in `STOCK_SELECTION_AUDIT.md` and `REFRESH_PIPELINE.md`.

## Updating the local view

Run the completed-session refresh from PowerShell:

```powershell
.\.venv\Scripts\python.exe daily_refresh.py
```

The **Refresh Data** sidebar button starts the same local pipeline in the background. Refresh the browser after it finishes. The pipeline uses Tej's keyless full-market OHLCV snapshot, official NSE delivery and corporate-action archives, and official index archives. It preserves prior ranking folders. It can also import an existing FYERS CSV with `daily_refresh.py --fyers-csv path.csv`; no FYERS authenticated adapter or credentials are configured. See [REFRESH_PIPELINE.md](REFRESH_PIPELINE.md) for source checks, resume behavior, logs and Windows Task Scheduler setup. Data query caches expire after two minutes.

Sector research is generated after saved rankings by the daily pipeline, or on demand with `python sector_leaders.py`. It uses only the existing index store, indicator history and dated ranking snapshots. Outputs are under `data/sector_rotation/`; existing dated outputs remain immutable. See [SECTOR_ROTATION_REPORT.md](SECTOR_ROTATION_REPORT.md) and [SECTOR_DATA_AVAILABILITY.md](SECTOR_DATA_AVAILABILITY.md) for formulas, coverage and mapping limits.

Fibonacci research is generated after saved rankings by the daily pipeline. Use `python fibonacci_engine.py --all-saved` to fill missing saved ranking dates, or `python fibonacci_engine.py --asof YYYY-MM-DD` for any completed local market date from 2020 onward. Outputs are under `data/fibonacci/YYYY-MM-DD/`; existing dated files are skipped. Stock Details lets you inspect 20-, 60- and 120-session confirmed swings on daily and completed-week candles. See [FIBONACCI_ANALYSIS_REPORT.md](FIBONACCI_ANALYSIS_REPORT.md) for pivot timing, formulas and limitations.

## Tests

```powershell
python -m unittest discover -s tests -q
```

`discovery_data.py` is the read-only data and filter layer; `discovery_charts.py` contains Plotly figures; `app.py` contains only Streamlit presentation and navigation.
