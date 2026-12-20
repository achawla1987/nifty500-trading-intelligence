# Stock Discovery MVP architecture

## Existing application

The frontend is a single local **Streamlit** application in `app.py`, with Plotly figures in `discovery_charts.py`, presentation helpers in `discovery_ui.py`, and read-only queries in `discovery_data.py`. There is no HTTP API or separate frontend service. `app.py` already has Dashboard, Stock Screener and Stock Details navigation, a saved-date selector, an explicit end-of-day refresh button, mtime-keyed Streamlit caches, stock table selection and CSV export. Keep this structure for the MVP.

| Section | Working elements today | Practical MVP addition or correction |
|---|---|---|
| Dashboard | Ranked-universe count, Top 20, daily/weekly movement, sector rotation and leaders, freshness and quality panel | NIFTY 50/500 completed-session summary and clearly defined NIFTY 500 breadth. Label every ranked list with its calculation/evidence status. |
| Stock Screener | Search, sector/category/trend filters, score/momentum/RS sort, historic saved dates, rank movement and CSV | Add NR4/NR7, RSI14 and ADR20 filters from the saved ranking row. Call the existing weekly movement a **weekly rank comparison**; it is not an independently scored weekly ranking. Show setup/strategy outputs only for dates where saved files exist. |
| Stock Details | Daily/weekly charts, EMA, RSI, volume/delivery, relative strength, factor explanation, ranking movement, separate Fibonacci tab and overlay | Add a compact dated ranking-history view. Gate charts and Fibonacci by the same approved identity/action/price-basis status; `stock_detail()` currently rereads corporate actions and adjusts chart bars separately. Reserve a future optional SWOT tab without implementing or fabricating analysis. |

## Recommended shape

```mermaid
flowchart LR
  A[DuckDB raw and indicator views] --> R[Existing refresh and calculation jobs]
  R --> S[Immutable ranking and movement Parquet]
  R --> F[Independent Fibonacci Parquet]
  R --> T[Sector rotation Parquet]
  E[Versioned integrity decisions and exception registers] --> P[Read-only discovery_data status overlay]
  S --> P
  F --> P
  T --> P
  P --> U[Existing Streamlit app]
```

Keep Streamlit as the only UI tier and `discovery_data.py` as the read model. Read one selected snapshot date at a time; query bounded stock history only when Stock Details opens; preserve current cache keys based on file/DB mtimes. A tiny status overlay keyed by `(snapshot version, date, symbol, ISIN, calculation)` can merge existing snapshot rows with reviewed integrity decisions and exception registers **without altering ranking formulas or Parquet schemas**. Never silently replace a production row with a staging row. A snapshot source selector should appear only after an explicitly approved staged dataset exists.

### Trust and visibility rule

Use three user-facing states: **Verified** (approved identity, price basis, session and material action evidence for that calculation window), **Partial** (saved output exists but has a documented missing component or legacy evidence gap), and **Unavailable** (no valid result or a blocking exception). A stock can be verified for a price-only indicator while unavailable for an action-spanning chart or Fibonacci structure. Show the source/snapshot date and issue code near the value. Keep Fibonacci separate from ranking scores.

The latest production ranking snapshot is 2026-12-17 with **479 ranked of 499** members; the Phase 9.6 restricted pilot is **14 stocks** on 2026-12-16, with **6 ranked** and **11 Fibonacci results**. These are distinct scopes. The existing full-universe Top 20 can be shown as a **saved legacy ranking with an integrity-review label**; it must not be presented as a verified restricted Top 20. Do not claim that the 14-stock pilot validates the other 485 members.

### Daily update boundary

`daily_refresh.py` already ingests sources independently, updates indicators, calls `ranking_history.generate()`, then builds sector and Fibonacci outputs. `ranking_history.generate()` writes a new date in a temporary folder and keeps existing snapshots immutable. It computes prior saved-day and prior-week comparisons from saved rankings. The MVP should display only the last **successful, fully identified output version** and its actual data dates; a failed or partial refresh must leave the previous saved result intact. Adopting restricted calculations requires a separate approval/promotion gate and a full-universe staging pass, not a UI-side recomputation.

## Gaps to resolve before labeling the MVP trusted

1. The current UI reads production snapshots directly; Phase 9.5/9.6 evidence gates and exception statuses are not wired into `discovery_data.py`. The pilot is insufficient to classify the full universe.
2. Stock Details chart construction uses a separate action path. An approved chart read model must share the calculation context or clearly label legacy chart history as partial.
3. Daily NIFTY 500 breadth is not a dedicated saved market-wide output. Existing sector breadth covers dated mapped/ranked stocks and must keep that denominator label.
4. Current strategy-screen files exist for only a few dates (for example 2020-06-01 and 2026-10-30). Do not imply daily historical NR breakout strategy results; NR4/NR7 flags themselves are present in ranking snapshots.
5. Weekly movement is available, but there is no independent weekly stock score series. Use saved daily ranks compared with the prior week's saved date until a separately specified weekly ranking is approved.

No new web service, database, queue, broker integration or dependency is needed for this MVP.
