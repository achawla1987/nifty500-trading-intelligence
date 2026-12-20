# Practical Stock Discovery MVP roadmap

This is a plan only. No UI, calculation or data changes are authorized by this document.

| Small phase | Work | Completion check |
|---|---|---|
| 1. Read-model contract | Add a small status/provenance adapter in `discovery_data.py` for saved snapshots and approved exception/evidence manifests. Define one selected source version and date. Preserve legacy and staging boundaries. | Every visible score, chart and Fibonacci result has a date, source version and verified/partial/unavailable state; blocked stocks cannot appear silently as verified. |
| 2. Dashboard | Reuse existing Top 20, sector rotation, freshness and quality sections. Add completed-session NIFTY 50/500 summary. Add market-wide breadth only when valid same-ISIN current/prior bars and a verified session denominator are available; otherwise label unavailable. | Top 20 source and coverage are explicit. Breadth denominator and benchmark dates are visible. No historical data is called live. |
| 3. Screener | Extend existing saved-row filters with NR4/NR7, RSI14 range and ADR20 range. Keep existing search, category, sector, trend, sorting, daily/weekly movement and CSV. Label weekly as prior-week **comparison**. | Filters reproduce saved-row values; unranked/blocked rows are separated with reasons; exports include date/source/status. Historical dates never use later snapshots. |
| 4. Stock Details | Add saved ranking-history trend and a compact factor/indicator timeline. Reuse existing charts, but gate adjusted views through the approved common market context or mark legacy chart basis partial. Keep Fibonacci as a separately gated tab/overlay. | Chart, ranking and Fibonacci show independent availability and issue codes; no corporate action is readjusted or approved in the UI. |
| 5. Incremental release gate | After a separately approved full-universe restricted staging run, compare its coverage and Top 20 with legacy outputs, validate statuses, then choose an explicit promoted snapshot version for the UI. Preserve all older snapshots. | Tests for missing data, identity/action blocks, date alignment, navigation and cache invalidation pass; the selected full-universe version is approved and reproducible. |

The current code already covers much of phases 2–4. Prioritize the **status/provenance gate** before polishing screens. Until a full-universe restricted snapshot is approved, retain the existing production lists as clearly labeled saved legacy research and keep the 14-stock pilot separate. Do not use the pilot to replace the production Top 20.

Use the present Python, Streamlit, Plotly, DuckDB and Parquet stack. Keep a local process and read-only UI queries. No FastAPI service, frontend rewrite, new database, automation layer, SWOT generator or broker link is needed for the MVP. SWOT-style analysis remains a future, separately sourced feature.
