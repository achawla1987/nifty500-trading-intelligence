# NIFTY 500 Trading Intelligence Platform — MVP Architecture

> This document records the locked architectural decisions for R1. It describes the
> target architecture only — no code, data, configuration or existing project
> documents are modified by this document.

---

## 1. Final Application Architecture

### 1.1 Single-Tier Streamlit Application

The R1 application is a single local Streamlit process ([app.py](app.py)) with no
HTTP API layer, no separate frontend service, and no broker connection.

```
┌─────────────────────────────────────────────────────────┐
│                    Streamlit UI (app.py)                  │
│  ┌──────────┐ ┌──────────────┐ ┌──────────────────────┐ │
│  │ Dashboard│ │Stock Screener│ │   Stock Details       │ │
│  │          │ │              │ │                        │ │
│  │ Top 20   │ │ Search/filter│ │ 6 KPI cards           │ │
│  │ Movement │ │ NR4/7, RSI,  │ │ Daily chart tab        │ │
│  │ Sector   │ │ ADR, sort    │ │ Weekly chart tab       │ │
│  │ Rotation │ │ CSV export   │ │ RS chart tab           │ │
│  │ Quality  │ │              │ │ Factors & Fibonacci    │ │
│  └──────────┘ └──────────────┘ │ External chart links  │ │
│                               └──────────────────────┘ │
└───────────────┬─────────────────────────────────────────┘
                │ read-only queries
    ┌───────────▼───────────────────────────────────────┐
    │         discovery_data.py (read model)             │
    │  load_rankings, stock_detail, freshness,           │
    │  movement_data, load_fibonacci_snapshot,           │
    │  load_sector_snapshot, load_sector_history         │
    └───────────┬───────────────────────────────────────┘
                │
    ┌───────────▼───────────────────────────────────────┐
    │              DuckDB (nifty500.duckdb)               │
    │  latest_prices · latest_delivery · latest_actions   │
    │  membership · symbol_history · market_indices       │
    │  indicator_history (Parquet-backed views)           │
    └────────────────────────────────────────────────────┘
                │
    ┌───────────▼───────────────────────────────────────┐
    │           Parquet snapshot store                    │
    │  data/ranking_history/YYYY-MM-DD/                  │
    │  data/fibonacci/YYYY-MM-DD/                        │
    │  data/sector_rotation/snapshots/YYYY-MM-DD/        │
    │  data/indicators/<SYMBOL>.parquet                  │
    └─────────────────────────────────────────────────────┘
                │
    ┌───────────▼───────────────────────────────────────┐
    │          daily_refresh.py (EOD pipeline)            │
    │  TejHQ · NSE full report · NSE PR · index archive  │
    │  → build_indicators → rank_stocks → sector_leaders  │
    │  → fibonacci_engine → snapshot writer               │
    └─────────────────────────────────────────────────────┘
```

### 1.2 Design Principles

- **Read-only UI**: `app.py` never writes to DuckDB or Parquet. All writes flow
  exclusively through `daily_refresh.py` and its subprocess.
- **Immutable snapshots**: Each refresh date produces a new dated folder. Existing
  snapshots are never modified in place.
- **mtime-keyed caching**: Streamlit `@st.cache_data` keys include file modification
  timestamps so caches invalidate when underlying Parquet files change.
- **PIT discipline**: Indicator, ranking and Fibonacci calculations never query
  price rows after the requested as-of date.
- **Three-state trust model**: Every ranked stock and every chart/Fibonacci result
  is labeled **Verified**, **Partial** or **Unavailable** with an issue code.

---

## 2. Existing Modules to Reuse

All modules listed below are reused as-is. No refactoring is required for R1.

| Module | Role | Key exports |
|---|---|---|
| [indicators.py](indicators.py) | Streaming daily indicator generator | `calculate(rows, actions)` — EMA 20/50/200, RSI 14, ATR 14, ADR 5/10/20, NR4/NR7, BB width/squeeze, relative volume, delivery pct/trend |
| [build_indicators.py](build_indicators.py) | Per-symbol indicator Parquet writer | `run()`, `quarantine_null_isin_actions()`, `partition_isin_segments()` — ISIN-segmented indicator state resets |
| [factor_engine.py](factor_engine.py) | Discovery factor calculator | `calculate_factors()`, `structure_features()` — 5 factors (trend, relative_strength, momentum, accumulation, structure_volatility) |
| [stock_ranking.py](stock_ranking.py) | Universe ranking engine | `rank_stocks()`, `select_isin_segment()`, `isin_history_bridge()` — PIT universe, factor scores, categories, explanations |
| [stock_categories.py](stock_categories.py) | Category classifier | `classify()` — Strong Trend, Emerging Momentum, RS Leader, Breakout Candidate, Consolidation Candidate, Accumulation Candidate, Weakening Trend |
| [strategies.py](strategies.py) | Screening strategies | `nr_breakout`, `rsi_momentum`, `adr_expansion`, `score()` |
| [screen.py](screen.py) | Screener runner | `screen()`, `write_outputs()` — PIT scan across universe, CSV + Parquet outputs |
| [fibonacci_engine.py](fibonacci_engine.py) | Fibonacci analysis | `detect_pivots()`, `select_swing()`, `levels()`, `nearest()`, `confluence()`, `analyze()`, `build_pending()` |
| [multi_timeframe.py](multi_timeframe.py) | Weekly bars and adjustment | `completed_weekly_bars()`, `weekly_snapshot()`, `adjusted_bars()`, `adjustment_factor()`, `ema_series()` |
| [relative_strength.py](relative_strength.py) | Relative return ratios | `relative_return()`, `stock_relative_strength()` — 1m/3m/6m/12m vs Nifty 50/500/sector |
| [sector_mapping.py](sector_mapping.py) | Industry-to-sector mapping | `load_mapping()`, `rows()` — 22-sector hierarchy with NSE sector index proxies |
| [sector_leaders.py](sector_leaders.py) | Sector rotation research | `build()` — 4-quadrant RRG, breadth metrics, emerging leaders, sector highlights |
| [sector_rotation.py](sector_rotation.py) | Sector rotation analysis | Quadrant transitions, momentum direction, rotation scoring |
| [market_data.py](market_data.py) | NSE index archive importer | `build()` — 21 indices from NSE daily archive into DuckDB `market_indices` |
| [ranking_history.py](ranking_history.py) | Snapshot reader and movement | `snapshot_dates()`, `snapshot_file()`, `generate()`, `movement_rows()`, `comparison_dates()` |
| [discovery_data.py](discovery_data.py) | Read model for UI | `load_rankings()`, `stock_detail()`, `freshness()`, `movement_data()`, `attach_movements()`, `load_fibonacci_snapshot()`, `load_sector_snapshot()`, `load_sector_history()`, `filter_rankings()`, `ranked_only()`, `csv_bytes()` |
| [discovery_charts.py](discovery_charts.py) | Plotly chart builders | `daily_figure()`, `weekly_figure()`, `relative_strength_figure()`, `sector_quadrant_figure()`, `sector_history_figure()`, `factor_score_figure()` — includes Fibonacci overlay on daily/weekly charts |
| [discovery_ui.py](discovery_ui.py) | Display formatting | `readable_date()`, `refresh_time_ist()`, `rank_change_text()`, `ranking_display_rows()`, `fibonacci_level_rows()`, `quality_summary()`, etc. |
| [daily_refresh.py](daily_refresh.py) | EOD refresh orchestrator | Resumable pipeline: TejHQ → NSE full → NSE PR → indicators → ranking → sector → Fibonacci |
| [import_fyers.py](import_fyers.py) | FYERS incremental overlay | `import_csv()` — idempotent completed-bar append to `fyers_prices` |
| [import_daily_supplements.py](import_daily_supplements.py) | Supplement importer | `import_csv()` — validates and appends supplement data |
| [security_identity.py](security_identity.py) | Identity resolution | `stable_fingerprint()`, ISIN relationship enums — used by identity review tooling |
| [corporate_action_resolver.py](corporate_action_resolver.py) | Action resolver | Unresolved action detection and adjustment factor computation |
| [exchange_sessions.py](exchange_sessions.py) | Session calendar | Valid trading session dates for gap detection in Fibonacci |
| [ranking_config.json](ranking_config.json) | Ranking thresholds | Factor weights, RS neutral band, momentum scale, category thresholds |
| [strategy_config.json](strategy_config.json) | Strategy thresholds | Per-strategy lookback, volume, RSI, ADR parameters |
| [fibonacci_config.json](fibonacci_config.json) | Fibonacci parameters | Pivot windows, horizons, retracement/extension ratios, cluster tolerance |
| [sector_config.json](sector_config.json) | Sector thresholds | Sector rotation quadrant boundaries, RS acceleration thresholds |
| [tests/](tests/) | Test suite | 73 passing tests: indicators, strategies, backtest, forensics, cost validation |

---

## 3. Required Changes for R1

All changes are additive. No existing module is deleted or structurally modified.

### 3.1 Snapshot Separation: NIFTY 500 and All NSE on the Same Date

**Location**: [stock_ranking.py:222-244](stock_ranking.py#L222-L244)

**Current behavior**: `write_outputs()` writes to `folder / "all_stocks.parquet"` etc.
within a single date-named directory.

**Required change**: Use a **universe subdirectory** within each date folder. The
snapshot path for each universe mode is:

```
data/ranking_history/YYYY-MM-DD/n500/all_stocks.parquet
data/ranking_history/YYYY-MM-DD/n500/daily_movement.parquet
data/ranking_history/YYYY-MM-DD/n500/weekly_movement.parquet
data/ranking_history/YYYY-MM-DD/anse/all_stocks.parquet
data/ranking_history/YYYY-MM-DD/anse/daily_movement.parquet
data/ranking_history/YYYY-MM-DD/anse/weekly_movement.parquet
```

Where `n500` = NIFTY 500-only universe, `anse` = All NSE EQ universe.

**Rules**:
- Existing snapshots (currently under `data/ranking_history/YYYY-MM-DD/` directly)
  are **never moved or modified**. They are implicitly treated as `n500` snapshots
  when the `n500` subfolder does not exist for that date (backward-compatible
  read fallback).
- When `ranking_history.generate()` runs, it writes to the subfolder matching
  the current universe mode. If the subfolder already exists, the run is rejected
  with an error (snapshots are immutable once written).
- `snapshot_file()` in [ranking_history.py](ranking_history.py) resolves the path:
  check `YYYY-MM-DD/<universe>/all_stocks.parquet` first; if absent, fall back
  to `YYYY-MM-DD/all_stocks.parquet` (legacy layout).
- The UI's `available_snapshots()` and sidebar date selector show each date once.
  The universe mode selector determines which subfolder is read for that date.
- Fibonacci and sector rotation snapshots do **not** carry universe-specific
  variants in R1. They are computed from the ranking snapshot and share the
  same `YYYY-MM-DD/` folder regardless of universe mode. (A future phase may
  split them if sector rotation formulas change for all-NSE.)

This strategy preserves every existing file on disk, requires no migration, and
allows both universe modes to coexist on the same date.

### 3.2 All-NSE Sector Mapping Extension — Backward-Compatible Schema

**Location**: [sector_mapping.py](sector_mapping.py), [sector_mapping.csv](sector_mapping.csv)

**Current behavior**: ~48 NIFTY 500 industries mapped to 22 NSE sectors. The
ranking output schema already contains `sector`, `industry`, `sector_index` and
`sector_mapping_status` as individual columns — this is confirmed in
[stock_ranking.py:172-174](stock_ranking.py#L172-L174).

**Required change**: Add inference rules for unmapped industries and populate the
`sector_mapping_status` field value `inferred` for heuristic assignments.
**Do not modify, rename or remove existing columns** (`sector`, `industry`,
`sector_index`). New metadata columns are added alongside existing ones:

| New field | Values | Meaning |
|---|---|---|
| `sector_mapping_status` | `official`, `inferred`, `unclassified` | Whether the sector assignment came from a verified mapping or a name heuristic |
| `industry_asof_date` | ISO date or null | The `as_of_date` from the industry snapshot used for this assignment |
| `industry_available_date` | ISO date or null | The `pit_available_date` deadline proxy |

These three columns are already present in the ranking output schema
([stock_ranking.py:174-176](stock_ranking.py#L174-L176)). The R1 work is to
populate them correctly for all-NSE symbols where the industry-to-sector lookup
falls through to heuristics.

The sector rotation engine ([sector_leaders.py](sector_leaders.py)) already
handles missing sector proxies — unclassified stocks appear in a separate bucket.
No Parquet schema migration is required; Parquet is schemaless and ignores
unknown columns on read. Older reader code that does not reference the new fields
continues to work unchanged.

### 3.3 External Chart Link Buttons — UNVERIFIED URL Patterns

**Location**: Stock Details tab in [app.py](app.py), added to the 6-KPI strip or
immediately below it.

**Approach**: Three buttons rendered as `st.link_button()` (or `st.markdown`
anchor tags as a fallback). URLs are constructed from the stock symbol and,
where required, the ISIN.

### ⚠️ UNVERIFIED URL PATTERNS — Confirm before implementation

The URL patterns below are **unverified**. They are based on publicly documented
broker chart URL conventions, not confirmed by actual navigation. Each pattern
must be tested by opening the URL in a browser before being committed to code.
If a pattern is incorrect, it should be corrected in the implementation step
rather than assumed to work.

| Broker | Proposed URL pattern | Proposed example | Verification status |
|---|---|---|---|
| FYERS | `https://www.fyers.in/chart/?symbol=NSE:{SYMBOL}-EQ` | `https://www.fyers.in/chart/?symbol=NSE:RELIANCE-EQ` | **Unverified** — test required |
| Angel One | `https://www.angelone.in/chart?symbol={SYMBOL}` | `https://www.angelone.in/chart?symbol=RELIANCE` | **Unverified** — test required |
| TradingView | `https://www.tradingview.com/chart/?symbol=NSE:{SYMBOL}` | `https://www.tradingview.com/chart/?symbol=NSE:RELIANCE` | **Unverified** — test required |

No broker API authentication is performed. These are read-only navigation links
only. Series suffix (`-EQ`) is hardcoded for the all-NSE EQ universe. If the
stock's `series` field is available and differs from `EQ`, substitute accordingly.

### 3.4 Universe Selector

**Location**: Sidebar in [app.py:797-818](app.py#L797-L818)

Add a `st.selectbox` with two options:
- `NIFTY 500` (default — existing behavior)
- `All NSE EQ` (new — queries full EQ universe)

When the universe changes, the snapshot selector reloads. The freshness panel
([app.py:77-115](app.py#L77-L115)) adds `all_nse_eligible` and
`all_nse_ranked` metrics when all-NSE mode is active.

### 3.5 Coverage Report in Quality Panel

**Location**: [app.py:169-203](app.py#L169-L203)

Extend the existing quality panel to include a coverage summary when all-NSE
mode is active. The summary reflects the actual snapshot's universe mode
(overridden for legacy snapshots without a subfolder):

```
Eligible: 1,850 · Ranked: 1,620 · ISIN unavailable: 12
Membership verified: 1,540 · Unverified: 310
Unranked: 230 (missing indicators: 85, unresolved action: 12, insufficient history: 98, ISIN absent: 35)
```

For NIFTY 500 mode, the same panel shows NIFTY 500 counts. For legacy snapshots
(pre-separation), the panel shows whatever counts the snapshot contains without
a universe-mode label.

### 3.6 Indicator Calculation Authority

**Single authoritative path**: [indicators.py](indicators.py) `calculate(rows, actions)` is the sole indicator calculation function. All indicator values in Parquet files, ranking snapshots and on-the-fly chart series must come from this function with identical inputs.

- [build_indicators.py](build_indicators.py) calls `indicators.calculate()` and writes the output to per-symbol Parquet. It does not recalculate or transform values.
- [discovery_data.py](discovery_data.py) `stock_detail()` calls `indicators.calculate()` directly when building chart series. The result must be numerically identical to the Parquet-cached version for the same input bars and actions.
- [factor_engine.py](factor_engine.py) and [multi_timeframe.py](multi_timeframe.py) consume indicator values from the output of `indicators.calculate()`; they do not independently compute EMA, RSI, ATR, ADR or NR values.

**Parquet caching contract**: The indicator Parquet writer must store values with full float precision. The on-the-fly reader must not round or transform values. If a divergence is detected between cached and freshly computed values for the same input, the cached value is treated as stale and recalculated. A version tag or input hash in the Parquet metadata enforces this.

**Corporate-action adjustment is part of the calculation path**, not a separate step. Both `indicators.calculate()` and `build_indicators.py` apply the same split/bonus factor progression in the same order. The NULL-ISIN quarantine ([build_indicators.py:31-50](build_indicators.py#L31-L50)) is applied before `indicators.calculate()` is called in both paths.

There is no other indicator computation path in the codebase. Any future module that needs indicator values must import `indicators.calculate` rather than reimplementing the formulas.

---

## 4. All-NSE Universe Requirements and Data Gaps

### 4.1 Current Data Inventory

| Dataset | Source | Date range | Completeness |
|---|---|---|---|
| OHLCV prices | TejHQ parquet + FYERS overlay | 2020-01-01 to current | Full NSE market; ISIN present |
| Delivery | NSE full daily report | 2020-current | Per-year parquet; ~100% for listed sessions |
| Corporate actions | NSE PR archive | 2020-current | Split, bonus, demerger, merger, rights |
| Membership | aditya-jha/nse-historical-membership | 2020-current | **NIFTY 500 only (index_id=221). No historical membership data exists for non-NIFTY 500 stocks.** |
| Symbol history / ISIN | tejhq symbol_history | Current | ISIN transitions tracked |
| Market indices | NSE index archive | 2020-current | 21 indices |

### 4.2 Historical Coverage Limitations for All-NSE Mode

**No verified historical membership outside NIFTY 500.** The `membership` view in
DuckDB is sourced from `aditya-jha/nse-historical-membership` filtered to
`index_id = 221` ([data_foundation.py:72](data_foundation.py#L72)). There is no
equivalent dated constituent list for the full NSE equity universe.

This creates three concrete limitations that must be surfaced to the user:

1. **Survivorship bias**: For all-NSE mode, the universe is sourced from
   `latest_prices WHERE series = 'EQ'` on the requested date. Stocks that were
   listed on that date but subsequently delisted (and thus absent from current
   TejHQ data) will be undercounted in historical all-NSE snapshots. The
   application must display a `survivorship_bias_risk` flag for all-NSE snapshots
   older than the earliest date where current TejHQ data provides complete coverage.

2. **No PIT universe verification for non-NIFTY 500 stocks**: A stock appearing
   in `latest_prices EQ` on a historical date does not constitute verified
   point-in-time membership evidence. The application must label all-NSE rankings
   as `universe_mode: all_nse` with `membership_source: prices_only` (not
   `membership_verified`) for symbols without a `membership` record.

3. **Historical date range asymmetry**: NIFTY 500 rankings can be generated from
   2020-01-01 with verified membership at each date. All-NSE rankings are only
   reliable from the first date where the TejHQ snapshot provides full-market
   coverage (currently 2020-01-01 based on [data_foundation.py:27](data_foundation.py#L27)),
   but delisted stocks are permanently missing. Do not claim equivalent historical
   coverage between the two modes.

### 4.3 Identified Gaps for All-NSE Mode

| Gap | Mitigation for R1 |
|---|---|
| No historical membership for non-NIFTY 500 stocks | Fall back to `latest_prices EQ` series on the requested date. Flag as `membership_unverified` and `survivorship_bias_risk` for historical snapshots. Do not synthesize or backfill membership intervals. |
| Sector mapping incomplete outside NIFTY 500 | Add name-heuristic inference and `Unclassified` bucket. Do not block ranking on sector assignment. |
| Indicator Parquet only covers ~48 NIFTY 500 symbols today | Compute indicators on-the-fly via `indicators.calculate()` for all-NSE symbols. Cache results in Parquet during refresh. |
| ISIN changes more frequent outside NIFTY 500 | Apply the existing NULL-ISIN quarantine and ISIN-segment isolation uniformly. Flag transitions for review. |
| Weekly factor scores not stored as standalone weekly ranking | Continue using daily ranking snapshots with weekly rank comparison (`weekly_movement.parquet`). Do not add independent weekly scoring in R1. |

---

## 5. Quick Screener Definitions

Quick Screeners use the existing [screen.py](screen.py) runner and
[strategies.py](strategies.py) strategies, applied to the selected universe
(NIFTY 500 or all-NSE EQ). Results are read from saved daily ranking snapshots
and filtered by the UI.

### 5.1 Available Screeners

**Strategy-based screeners** — require a prior `screen.py` run for the selected
date. The `data/screens/YYYY-MM-DD/` directory currently contains outputs for
only two dates (2020-06-01 and 2026-10-30). For all other dates, these screeners
are **unavailable** and must be labeled as such in the UI.

| Screener | Logic | Required input |
|---|---|---|
| **NR4/NR7 Breakout** | NR4 or NR7 contraction followed by close above prior 20-session high with relative volume ≥ `strategy_config.json` threshold (`relative_volume_min: 1.2`) | `strategies.nr_breakout` — reads 30-session indicator history per symbol |
| **RSI Momentum** | RSI14 in 50–75 range + EMA20/50 trend alignment + daily return ≥ 0.5% + relative volume ≥ 1.2 | `strategies.rsi_momentum` — reads 30-session indicator history per symbol |
| **ADR Expansion** | Prior ADR contraction (ADR5 < 0.85 × ADR20) followed by daily range ≥ 1.2 × prior range + relative volume ≥ 1.2 | `strategies.adr_expansion` — reads 30-session indicator history per symbol |

**Factor-based screeners** — filter the existing `all_stocks.parquet` ranking
snapshot directly. All required fields are present in the ranking output schema
([stock_ranking.py:172-200](stock_ranking.py#L172-L200)):

| Screener | Required ranking fields | Threshold (from [ranking_config.json](ranking_config.json)) |
|---|---|---|
| **Relative Strength Leaders** | `rs_nifty500_3m`, `rs_nifty50_3m` | `rs_nifty500_3m >= 5%` and `rs_nifty50_3m > 0` |
| **Breakout Candidates** | `breakout_proximity_pct`, `daily_trend` | `breakout_proximity_pct >= -3%` and `daily_trend != 'down'` |
| **Accumulation** | `relative_volume`, `delivery_trend`, `momentum_21d_pct` | `relative_volume >= 1.5`, `delivery_trend > 0`, `momentum_21d_pct > 0` |
| **Strong Trend** | `daily_trend`, `weekly_trend`, `factor_trend` | `daily_trend == 'up'`, `weekly_trend == 'up'`, `factor_trend >= 85` |

**Unavailable fields**: If a ranking row has a null value for any screener's
required field, that stock is excluded from that screener's results and the
screener's result count reflects only stocks with all required fields present.
The UI must not fabricate or impute missing values.

### 5.2 Screener UI (existing, extended)

The Stock Screener tab ([app.py:506-528](app.py#L506-L528)) already provides:
- Text search by symbol or company name
- Sector, category and daily trend filters
- Sort by Rank, Score, Momentum 21d, Relative strength 3m
- CSV export via `csv_bytes()`

**R1 addition**: Add a screener type selector (dropdown or sidebar buttons) that
filters the ranked table to show only stocks matching the selected screener's
criteria. For strategy-based screeners (NR4/7, RSI, ADR), read the existing
`data/screens/YYYY-MM-DD/` Parquet outputs — display a "No data for this date"
message if the directory does not exist. For factor-based screeners (RS Leaders,
Breakout, Accumulation, Strong Trend), filter the `all_stocks.parquet` ranking
rows directly using the thresholds above.

---

## 6. External Chart Integration Approach

### 6.1 Design

External chart links are read-only navigation buttons. No broker API credentials
are used. No data is fetched from the broker. No in-app candlestick engine is
built.

### 6.2 Placement

Buttons appear in the Stock Details tab, directly below the 6-KPI strip
([app.py:706-731](app.py#L706-L731)), on a single row:

```
[ Open in FYERS ]  [ Open in Angel One ]  [ Open in TradingView ]
```

### 6.3 URL Construction

### ⚠️ UNVERIFIED URL PATTERNS — Confirm before implementation

The URL patterns below are **unverified**. They are based on publicly documented
broker chart URL conventions, not confirmed by actual navigation. Each pattern
must be tested by opening the URL in a browser before being committed to code.

```python
EXTERNAL_CHARTS = {
    "fyers": lambda sym: f"https://www.fyers.in/chart/?symbol=NSE:{sym}-EQ",
    "angelone": lambda sym: f"https://www.angelone.in/chart?symbol={sym}",
    "tradingview": lambda sym: f"https://www.tradingview.com/chart/?symbol=NSE:{sym}",
}
```

Series suffix (`-EQ`) is hardcoded for the all-NSE EQ universe. If the stock's
`series` field is available and differs from `EQ`, substitute accordingly.

### 6.4 Graceful Degradation

If a broker URL pattern changes or returns an error, the link button opens a
new browser tab. No retry logic or error display is needed — navigation failure
is the user's browser's responsibility.

---

## 7. R1 Implementation Sequence

### Step 1 — Snapshot Separation and Universe Selector

1. Modify `ranking_history.generate()` to write into a universe subfolder
   (`n500` or `anse`) within the date directory.
2. Modify `snapshot_file()` to resolve the subfolder path with legacy fallback.
3. Add universe mode (`NIFTY 500` / `All NSE EQ`) to the sidebar in [app.py](app.py).
4. Modify `rank_stocks()` in [stock_ranking.py](stock_ranking.py) to accept a
   `universe_query` parameter. Default: NIFTY 500 membership. All-NSE: `latest_prices`
   EQ symbols.
5. Extend `freshness()` in [discovery_data.py](discovery_data.py) to return
   `universe_coverage` dict with eligible, ranked, unranked reason, and membership
   verification counts.
6. Add `membership_verified` / `membership_unverified` flags to ranking output.

**Exit condition**: All-NSE ranking produces the same result for NIFTY 500 stocks
as NIFTY 500-only mode (no regression in score, rank or category for the 500
constituent subset). Legacy snapshots load correctly under the `n500` fallback.

### Step 2 — All-NSE Sector Mapping

1. Add name-heuristic inference to [sector_mapping.py](sector_mapping.py).
2. Populate `sector_mapping_status` (`official`, `inferred`, `unclassified`) for
   all-NSE symbols where the industry-to-sector lookup falls through.
3. Verify sector rotation still renders with `Unclassified` bucket.

**Exit condition**: All-NSE mode shows sector distribution with < 5% unclassified
for symbols with recognizable names. Existing NIFTY 500 snapshots retain their
original `sector_mapping_status` values.

### Step 3 — External Chart Links

1. Add three `st.link_button` calls to Stock Details tab below KPI strip.
2. Wire symbol from `st.session_state.selected_symbol`.
3. **Verify** each URL pattern by opening it in a browser for 5 symbols
   (RELIANCE, TCS, HDFCBANK, ICICIBANK, SBIN). Correct patterns that fail.

**Exit condition**: Each button opens the correct chart page for all 5 tested
symbols. Unverified patterns that fail navigation are corrected before commit.

### Step 4 — Quick Screener Type Selector

1. Add screener type dropdown in Stock Screener tab.
2. Implement strategy-based filter (reads `data/screens/` for selected date).
   Show "No data for this date" when the directory does not exist.
3. Implement factor-based filter (reads `all_stocks.parquet` columns).
4. Maintain existing CSV export.

**Exit condition**: Each screener type returns non-empty results for at least one
recent ranking date, and results are reproducible across two consecutive runs.
Strategy-based screeners show an explicit "unavailable" label for dates without
`data/screens/` outputs.

### Step 5 — Indicator Caching for All-NSE

1. Modify `build_indicators.py` to write per-symbol Parquet for all-NSE symbols
   during refresh, not just NIFTY 500.
2. Verify `indicators.calculate()` on-the-fly fallback works when Parquet is
   absent.

**Exit condition**: Refresh completes without errors for all-NSE mode. All ranked
stocks have non-null `ema20`, `ema50`, `rsi14`. Cached and on-the-fly values are
numerically identical for the same inputs.

### Step 6 — Acceptance Testing

1. Run existing 73-test suite. All tests pass.
2. Manual validation: Dashboard, Screener, Stock Details, Fibonacci, Sector
   Rotation all render in both universe modes.
3. Verify freshness panel shows correct dates and coverage counts.
4. Verify external chart links open correctly for all 5 test symbols.

---

## 8. Acceptance Criteria and Stopping Conditions

### Acceptance Criteria (R1 is complete when all are true)

1. The Streamlit app runs in both NIFTY 500 and All NSE EQ modes from the sidebar.
2. All-NSE mode produces a ranked list with coverage stats: eligible count, ranked
   count, unranked reason breakdown, membership verification status, and
   survivorship-bias flag for historical snapshots.
3. ISIN integrity (NULL-ISIN quarantine, segment isolation) is applied uniformly
   across both modes. No NULL-ISIN bars appear in charts or indicator calculations.
4. Quick Screeners (NR4/7 Breakout, RSI Momentum, ADR Expansion, RS Leaders,
   Breakout Candidates, Accumulation, Strong Trend) are selectable and return
   filtered results from saved ranking snapshots. Strategy-based screeners show
   an explicit "unavailable" label for dates without precomputed outputs.
5. External chart buttons (FYERS, Angel One, TradingView) open correct chart URLs
   in a new browser tab. Each URL pattern is verified by actual navigation test.
6. Daily and weekly ranking movement is displayed for both universe modes.
7. Fibonacci analysis (6 structures, confluence zones, nearest support/resistance)
   renders for individual stocks in both modes.
8. Sector rotation quadrant plot renders with all-NSE sector mapping, including
   inferred and unclassified buckets.
9. The existing 73-test suite passes without modification.
10. No Phase 9.5, 9.6 or 9.6A staging code is promoted, imported or referenced
    from the application.

### Strict Stopping Conditions (stop immediately if any is true)

1. Any modification to existing Parquet files, DuckDB tables or snapshot directories
   outside `daily_refresh.py` and its approved subprocess.
2. Any promotion of Phase 9.5, 9.6 or 9.6A staging modules into the application
   import path.
3. Any addition of broker API authentication, order placement, or portfolio
   connection.
4. Any replacement of Plotly charts with a new in-app candlestick rendering engine.
5. Any modification to existing indicator, ranking, Fibonacci or screening formulas
   or output schemas.
6. Any deletion or archival of existing NIFTY 500 ranking snapshots or test files.
7. Any change to `requirements.txt` dependencies.
8. Any modification to the Phase 9.1 preparation directory
   (`phase9_1_preparation/`) or its tests.

If a stopping condition is encountered, halt work and report the specific condition
that was triggered. Do not attempt to work around it.

---

*Document prepared from read-only repository inspection. No code, data or
configuration changes are made or implied by this document.*
