# NIFTY 500 Discovery — UI audit

Audited 18 December 2026. Scope: read-only inspection of app.py, discovery_data.py, discovery_charts.py, the Streamlit theme, ranking and indicator schemas, saved reports, and the running application at http://localhost:8501. The desktop browser viewport was approximately 1536 × 674. Search was exercised; **Refresh Data was inspected but not clicked**, because doing so would update local datasets. No application code, schema, dataset, or calculation was changed.

## Existing UI inventory and reviewed screens

| Area | What already works | Controls and behavior |
|---|---|---|
| Sidebar and shared header | Three-page navigation, saved ranking date, manual refresh, non-live warning, separate ranking/OHLCV/indicator/delivery/NIFTY 50/NIFTY 500 dates, last refresh timestamp and status. | Navigation uses session state. Date picker loads an immutable Parquet snapshot. Refresh starts daily_refresh.py in a local subprocess and disables itself while the lock exists. Query caches expire after 120 seconds. |
| Dashboard | Top 20 scores, sectors and categories; stock selector; new Top 20 entrants/exits; 12 largest absolute daily and weekly rank movements with comparison dates. | Dropdown plus “Open stock details” button navigates to details. Movement comes from saved Parquet reports; positive rank change means improvement. |
| Stock Screener | All ranked stocks; symbol/company search; sector, category and daily-trend filters; rank, score, 21-day momentum and 3-month NIFTY 500 relative-strength sorts; filtered CSV export; stock selector. | Searching “Ather” reduced the live list from 479 to 1. Filters and sorting use saved ranking rows. Unranked members are excluded. |
| Stock Details | Identity, sector/category, overall/market/sector rank, daily/weekly trend, day/week rank change; score, NIFTY 50/sector relative strength and score coverage; five factor bars and weighted-point table; explanation, contributors and data notes; daily OHLC/EMA20/50/200, RSI14, volume/delivery; completed-week candles with EMA10/20/40; 63-session price-relative strength. | Stock dropdown is limited to ranked rows. Charts stop at the selected snapshot. Existing adjustment logic truncates history after an unresolved action. Plotly supplies hover, zoom, pan, fullscreen and PNG export. |

No additional app pages or expandable research panels were found. discovery_data.py owns queries, filtering, freshness and stock series; discovery_charts.py owns the Plotly charts; app.py owns presentation. A dark theme is configured in .streamlit/config.toml.

## Current strengths

- This is a working research view, not a mockup. The live screen showed the **17 December 2026** snapshot, 479 ranked of 499 stored members, and daily/weekly movement against 16 and 11 December.
- Saved-date selection and chart capping distinguish historical research from current data. Separate source dates avoid presenting an index update as a stock update.
- Details already combine ranking rationale with adjusted price history, multi-timeframe charts, delivery and benchmark comparisons. Missing delivery and unavailable sector proxies remain blank or flagged.
- The screener operates on real saved results; its CSV export follows the filters. Reusable data/chart functions and cache wrappers already exist.

## UX problems and limitations, ordered by impact

1. **Freshness is hard to read.** Six equal-width date metrics truncate to “2026-12-…” even at the observed desktop width. The last-success value is raw UTC ISO text; “complete_with_warnings” is exposed as an internal status string. The warning messages themselves are absent from the common header.
2. **Repeated header content consumes the first viewport.** Title, amber snapshot notice, six dates and two captions recur on all screens. On the screener, the table begins below the fold. Stock-specific detail also starts low.
3. **Tables hide useful columns.** Long category strings dominate width and push momentum, relative strength and day/week rank changes out of view. The fixed-height table has its own scroll inside a long page. A row cannot directly open details; users must reselect the stock in a separate dropdown.
4. **Movement is present but weakly signaled.** Entrants/exits are comma-separated lists; biggest *absolute* movers mix improvement and decline in uncolored tables. “day 13 · week 11” in details lacks an explicit “places gained” label or rank-history graphic.
5. **Details require extensive scrolling.** The five factor scores appear in a chart and again in a table. The explanation is one long semicolon-separated string of internal values. Three tall charts follow. Preserve the saved detail, but layer its presentation.
6. **Data quality is mostly hidden.** Dashboard counts show 479/499 without a route to the 20 unranked names and reasons. The latest coverage report records 495 members with EQ price, delivery and indicators and four without EQ price. The ranking snapshot also records 12 insufficient-warmup and four post-action-insufficient-warmup rows. Pipeline warnings, missing symbols, ISIN changes and action caveats live in files. Per-stock quality flags are low-contrast captions.
7. **Market context is absent.** Official NIFTY 50/500 index levels are stored, but only dates are shown. There is no close/session return, eligibility breakdown or labeled breadth summary. Ranked-stock trend counts can form a proxy, but should not be called exchange advance/decline breadth.
8. **Refresh feedback is minimal.** The button launches a subprocess and shows a start toast. There is no stage progress, imported counts, warning list or log link. Clarify that “read-only research” means no trading; refresh does write to the local research store.

The desktop visual review supports the spacing and truncation findings. A mobile viewport was not tested; the fixed six-column freshness row and three-column filter row warrant a narrow-width check.

## Proposed dashboard structure

    Compact header: title | snapshot date | EOD badge | refresh status and IST time
    Market strip: NIFTY 50/500 close and change | ranked/member count | data-health badge
    Discovery: Top 20 compact table with score, day/week movement, one-click details
    Movement: entrants/exits | largest improvers | largest decliners | comparison dates
    Research preview: selected stock identity, factors, quality flags

Use restrained green/red/neutral indicators with **text and signed numbers**, not color alone. Make stock identity, as-of date, rank and score the primary anchors. Keep full provenance and factor contributions available behind optional disclosure. For Stock Details, put a compact “at a glance” row above tabs or short sections for **Price & trend**, **Relative strength**, **Ranking history**, and **Data quality**. Keep adjustment and completed-week caveats beside the chart they qualify.

## Data availability matrix

| Proposed feature | Existing data | UI work and boundary |
|---|---|---|
| Readable source dates, successful refresh in IST, status/warnings | freshness(); data/refresh/last_run.json, last_success.json, coverage.json | Formatting/layout only. Preserve separate stock, delivery, index and ranking dates. Show warning text on demand. |
| NIFTY 50/500 close and prior-session % change | Dated market_indices OHLC, 1 January 2020–17 December 2026 | New read-only as-of query using the previous observed session. Label price-index return, not total return or live quote. |
| Eligible, ranked, unranked and reasons | Saved all_stocks.parquet and summary.json | Surface 499/479/20 and a drill-down; retain unranked rows in coverage counts. |
| Trend breadth | Saved daily_trend on ranked rows: 123 up, 156 down, 200 mixed on 17 December | Can show **ranked-universe trend mix** now. True exchange advance/decline needs a new dated aggregation and validation; it is not stored. |
| Top 20, entrants/exits, improved/declining lists | Immutable ranking and daily/weekly movement CSV/Parquet | Presentation only. Keep comparison dates and distinguish Top 20 entry from first-ever snapshot appearance. |
| Identity, ranks, sector/industry, factors and rationale | Saved ranking rows | Already displayed partly. Add industry and classification freshness/quality caveat from the same row. |
| RSI14, ADR20, NR4/NR7, ATR14, relative volume, delivery trend | Saved ranking row and historical indicator_history | RSI is charted. ADR/NR/ATR and others are stored but not shown. Keep null/warm-up flags. ADR5/10 exist in indicator history, not the ranking row. |
| Price performance and momentum | Saved 21/63-session momentum, adjusted OHLCV and weekly bars | Momentum appears in screener but not detail summary. Other return windows need read-only dated calculations with existing adjustment rules; no live price exists. |
| NIFTY 50/sector relative strength | Saved 1/3/6/12-month measures plus existing 63-session chart | 3-month metrics/chart already shown. Sector comparison is a proxy and incomplete: 358 of 499 had sector-index RS in the latest summary. Do not fill gaps. |
| Historical rank chart | 34 saved dates: 30 June 2022, 30 October 2026, and 32 daily dates from 2 November to 17 December 2026 | Chart saved observations only. Continuous 2020–October 2026 ranks are **not available** without a separate backfill and point-in-time review. |
| Data-health panel | Coverage JSON, missing-symbol CSV, quality flags, missing components, unresolved-action flags and refresh logs | Read-only aggregation/display. Stored membership last changed 30 September 2026; do not imply later membership was fully verified. |

## Reusable UI opportunities

Keep the data and chart modules. Factor the repeated stock picker and table configuration into small presentation helpers. Use one compact as-of/freshness component across pages. A shared formatting layer should handle IST timestamps, missing values, percentages, signed rank changes and quality badges. Reuse saved ranking and movement rows; do not recalculate scores or indicators in the UI. Preserve cache keys based on snapshot and file modification time.

## Small implementation phases for approval

1. **Clarity and density:** compact header, IST refresh time, readable source dates, human status labels and warning summary; shorten category display into tags/tooltip while preserving full text in export/details. Check wide and narrow viewports.
2. **Discovery workflow:** Top 20 and screener tables with visible score and rank movement, row-to-detail navigation, separate improver/decliner and entrant/exit groups, comparison-date labels. Preserve existing filters, sorts and CSV.
3. **Research view:** compact overview with stored RSI/ADR/NR/ATR/momentum, clearer factor summary and saved rationale, tabs for existing charts and dated rank history. Keep provenance and missing-data flags visible.
4. **Market and data health:** official index close/session change, ranked-universe trend mix, unranked drill-down, missing-symbol/action/pipeline warning panel. Add only read-only queries and focused UI tests.

Each phase should include visual checks at desktop and narrow widths plus existing Streamlit AppTest coverage. No phase requires a new source, strategy, scoring change, indicator change or database migration.

## Rendered evidence

Screenshots of the running local app captured during this audit:

![Dashboard header and Top 20](ui_audit_screenshots/dashboard.jpg)

![Screener filters](ui_audit_screenshots/screener.jpg)

![Screener table and export](ui_audit_screenshots/screener_table.jpg)

![Stock details summary](ui_audit_screenshots/stock_details.jpg)

![Factor table and explanation](ui_audit_screenshots/factors_explanation.jpg)

![Daily price chart](ui_audit_screenshots/daily_chart.jpg)

![Completed-week chart](ui_audit_screenshots/weekly_chart.jpg)

![Weekly ranking movement](ui_audit_screenshots/ranking_movement.jpg)

## Phase 7.1 implementation — 18 December 2026

Implemented the highest-priority presentation changes while retaining the same ranking, indicator and chart calculations:

- Replaced six truncated date metrics with four readable stock/indicator/delivery/benchmark dates. The saved ranking remains labeled as completed-session research, and the last successful refresh is converted from its stored UTC timestamp to IST. Pipeline statuses now read **Complete**, **Complete with Warnings**, **Failed**, **Partial** or **Running**.
- The Top 20 and screener tables now keep rank, symbol, company, two-decimal score, readable compact sector/category labels, and day/week rank direction within the desktop width. The existing CSV export still contains full sector/category values. Selecting a table row opens the existing Stock Details view and carries the symbol through the rerun; the stock dropdown remains as a fallback.
- Daily and weekly movement use separate tabs, each with its actual comparison date, Top 20 entrants/exits, consistently strong names, and distinct improver/decliner tables with previous rank, current rank and signed direction.
- A compact quality summary and expandable details display missing EQ prices, delivery gaps among price-bearing members, unresolved **historical** action flags, observed ISIN changes, unranked eligible stocks and latest pipeline warnings. Historical snapshot selection does not substitute current coverage values or zero-fill unavailable coverage.
- Search and sort share one screener row; sector/category/trend filters remain available in a disclosure row. The existing three-page navigation, stock detail charts, CSV download and manual refresh button remain.

Validation: all **54** automated tests passed. The rendered Dashboard, Stock Screener and Stock Details screens were checked in the local browser; screener search returned one matching stock for “Inox India,” a Top 20 row opened its existing detail page with the correct symbol, and both movement tabs and the quality expander were checked. Refresh Data was not triggered. The immutable ranking folders and database schema were not edited.

Remaining recommendations: add official index close/session-return context; add a dated rank-history chart using only saved observations; simplify the long factor explanation and tall detail chart stack; add more explicit refresh-stage progress. A narrow/mobile viewport still needs visual review. Historical membership and source-quality limitations in the original audit remain unchanged.

### Updated screenshots

![Phase 7.1 Dashboard](ui_audit_screenshots/phase71_dashboard.jpg)

![Phase 7.1 Stock Screener](ui_audit_screenshots/phase71_screener.jpg)

![Phase 7.1 Stock Details](ui_audit_screenshots/phase71_stock_details.jpg)

![Phase 7.1 daily movement](ui_audit_screenshots/phase71_movement_daily.jpg)

![Phase 7.1 weekly movement](ui_audit_screenshots/phase71_movement_weekly.jpg)

![Phase 7.1 data quality](ui_audit_screenshots/phase71_data_quality.jpg)
