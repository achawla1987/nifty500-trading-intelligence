# Phase 8.1 — sector rotation and leaders

## Scope and availability

The preliminary audit is in [SECTOR_DATA_AVAILABILITY.md](SECTOR_DATA_AVAILABILITY.md). At the latest saved date, **17 December 2026**, 16 reviewed sector-index proxies have sufficient close history for rotation. The 499-member snapshot has 479 ranked stocks; **358 ranked stocks** have a dated reviewed sector-index proxy and valid sector-relative strength. The other 121 ranked stocks have no defensible index proxy. The 16 analyzed proxies cover those 358 stocks, rather than 16 mutually exclusive official exchange sector constituent lists. Every stock belongs to its saved `sector_index` proxy only; no current taxonomy is backfilled before its effective date.

## Methods

- Price performance is `100 × (index close now / close N common observed sessions earlier − 1)` for 21, 63 and 126 sessions. An index session is usable only with a same-date NIFTY 50 close. A missing sector close inside a window makes that window unavailable. No price or delivery value is filled.
- Three-month relative strength reuses the local `relative_strength.relative_return` compounded price-ratio method on 63 matched sessions. Relative acceleration is the current 21-session relative return minus the preceding 21-session relative return. Daily and weekly trend are the signs of one-session and five-session index close returns. Momentum direction is the change in absolute 21-session return versus the preceding 21 sessions. These are **price-index** measures and exclude dividends.
- Quadrants require at least 127 matched sessions. Configurable zero-percent boundaries in `sector_config.json`: positive 3-month relative strength plus positive relative acceleration = **Leading**; positive plus nonpositive = **Weakening**; nonpositive plus nonpositive = **Lagging**; nonpositive plus positive = **Improving**. Missing data = **Unavailable**. These are descriptive labels, not standardized or licensed RRG values.
- Sector rank orders eligible indexes by three-month NIFTY 50 relative strength, then absolute three-month performance and name. Daily, five-session weekly, and 21-session monthly comparisons use prior observed index sessions. Each dated row stores its previous quadrant and rank change.
- Stock breadth and leaders use saved point-in-time ranking rows with a dated reviewed proxy, valid rank and score, and a nonfuture industry availability date. EMA20 and EMA50 breadth joins the existing same-date `latest_prices` and `indicator_history` rows. Momentum and relative-strength breadth use saved 21-session momentum and 3-month NIFTY 50 relative strength. Each metric stores **its own numerator and denominator**; missing inputs are excluded. Mapped and ranked counts are separate. This is mapped-stock breadth, not official index constituent breadth.
- Top five per proxy are ordered by the **unchanged** saved overall score, with symbol as tie-breaker. Sector relative-strength, momentum, accumulation, trend and ranking movement fields are copied from existing saved rows and movement files. Highlights select maximum observed NIFTY 50 relative strength, maximum saved momentum acceleration, maximum accumulation factor, and highest overall score among daily/weekly aligned stocks. Missing fields cannot win.
- An emerging leader requires a previous saved stock snapshot no more than ten calendar days earlier, rising 3-month NIFTY 50 relative strength, positive saved momentum acceleration, both saved trends up **with at least one trend newly up**, positive 3-month sector-relative strength and top-quartile sector-relative strength among mapped peers. Missing or stale prior observations produce no verified signal. The list is descriptive, not a recommendation.

## Latest sector classification and top five

| Rank | Sector-index proxy | Quadrant | 3m RS vs N50 | Top stocks by saved score |
|---:|---|---|---:|---|
| 1 | Nifty Pharma | Leading | +7.44% | GLENMARK, RUBICON, SAILIFE, ZYDUSLIFE, MANKIND |
| 2 | Nifty Healthcare Index | Leading | +5.16% | ASTERDM, APOLLOHOSP, MEDANTA, VIJAYA, NH |
| 3 | Nifty Realty | Weakening | +4.79% | DLF, PHOENIXLTD, LODHA, OBEROIRLTY, PRESTIGE |
| 4 | Nifty Bank | Weakening | +2.67% | KOTAKBANK, AXISBANK, BANKBARODA, ICICIBANK, RBLBANK |
| 5 | Nifty Financial Services | Weakening | +2.58% | MOTILALOFS, ANGELONE, MCX, POONAWALLA, ANANDRATHI |
| 6 | Nifty IT | Improving | −1.67% | CYIENT, COFORGE, LTTS, BBOX, TECHM |
| 7 | Nifty FMCG | Improving | −1.76% | HONASA, MARICO, CUPID, ABDL, LTFOODS |
| 8 | Nifty Media | Lagging | −1.96% | PVRINOX, SUNTV, PFOCUS, ZEEL (four mapped) |
| 9 | Nifty Retail | Improving | −3.62% | URBANCO, ETERNAL, NYKAA, LENSKART, NAUKRI |
| 10 | Nifty Auto | Improving | −4.25% | ATHERENERG, SANSERA, FORCEMOT, BOSCHLTD, CRAFTSMAN |
| 11 | Nifty Chemicals | Improving | −7.74% | AETHER, NAVINFLUOR, FLUOROCHEM, ANURAS, PRIVISCL |
| 12 | Nifty Oil & Gas | Lagging | −8.71% | AEGISVOPAK, AEGISLOG, PETRONET, GAIL, HINDPETRO |
| 13 | Nifty Consumer Durables | Improving | −9.79% | KALYANKJIL, LGEINDIA, TITAN, BLUESTARCO, PGEL |
| 14 | Nifty Energy | Improving | −11.59% | ACMESOLAR, POWERGRID, NHPC, CESC, JSWENERGY |
| 15 | Nifty Telecommunications | Improving | −16.75% | TATACOMM, BHARTIARTL, ITI, RAILTEL, HFCL |
| 16 | Nifty Metal | Lagging | −17.57% | JSWSTEEL, JINDALSTEL, HINDALCO, HINDZINC, SAIL |

The latest verified emerging screen contains **one stock: ANANDRATHI** (Nifty Financial Services proxy). Its 3-month NIFTY 50 relative strength improved 4.06 percentage points from the prior saved session; saved momentum acceleration was +0.56 points; sector-relative strength was +0.74%; at least one trend turned up and both are now up. The saved `emerging_leaders` file holds the measured evidence and prior comparison date. Other stocks may be strong without meeting this stricter *emerging* definition.

## Storage, UI and run

`python sector_leaders.py` builds the initial output and appends only new index dates on later runs. The completed daily refresh also calls this builder after stock-ranking snapshots are saved; a sector-build failure is logged as a refresh warning without undoing market data or stock rankings. Index-only history lives in immutable `data/sector_rotation/history/through_*.csv|parquet` chunks; dated stock-linked outputs live in immutable `data/sector_rotation/snapshots/YYYY-MM-DD/` files (`sector_rotation`, `sector_leaders`, `sector_highlights`, and `emerging_leaders`, CSV and Parquet where nonempty). Existing files are skipped, a source/config fingerprint detects retrospective changes, and a `completed.json` marker makes reruns fast. The final build contains 22,907 index-sector observations across 34 saved ranking dates, 277 sector research files and about 8.8 MB. The Dashboard's **Sector analysis** section reads these outputs, shows a selected proxy's breadth, leaders, mapped ranked constituents, emerging leaders and 63-session historical relative-strength/transition view. The three existing app screens remain unchanged in count.

## Limitations and checks

Index performance is independently observable; historical industry and sector-proxy assignments rely on the source's dated publication-deadline proxy and reviewed mappings, not a complete official point-in-time sector constituent archive. The 2022 saved ranking has only legacy direct proxies. No stock leader or breadth result is interpolated between saved ranking dates. Retail and Telecommunications index archives start 15 June 2026; Chemicals starts 11 March 2025. Some archive rows supply close only. Two November 2026 index archives are missing; no holiday is inferred. Mapping a stock to a sector index does **not** mean it is an index constituent. Existing corporate-action caveats in saved stock rankings carry through to leaders.

The immutable output writer intentionally does not revise earlier sector files when source history or thresholds change; such corrections require a separately versioned rebuild and review. Existing ranking, indicator and backtest calculations and saved stock snapshots were not changed.

Tests independently check returns and relative ratios, missing-session windows, quadrants/transitions, dated mapping, metric denominators, leader ordering, emerging evidence, reproducibility and no future leakage. Full suite: **61 passed** (`python -m unittest discover -s tests -q`).
