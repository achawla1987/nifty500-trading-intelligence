# Technical indicator engine

Run `python build_indicators.py` after `python data_foundation.py` or a FYERS CSV import. Output is one Parquet file per NIFTY 500 membership symbol under `data/indicators/`. `manifest.json` holds a SHA-256 of each symbol's source bars, delivery values and relevant actions. Unchanged symbols are skipped. A changed symbol is recomputed from 2020 onward because an EMA correction can affect every later value. This avoids work for untouched symbols, though an update affecting every symbol still requires a full calculation pass. DuckDB views `indicator_history` and `indicator_latest_eligible` expose the files. The latter requires membership on the latest price date. Values from before a membership interval remain in `indicator_history` solely as warm-up and must be joined to dated membership for backtests.

Calculations use chronological completed EQ bars. A missing member bar does not become zero or a fabricated observation. Windows count observed trading bars, so holidays do not consume a window. Source-wide calendar gaps and symbol mismatches remain in `data/validation.json`. A symbol with no EQ bars has no indicator file. Data begins 2020-01-01, so early values have explicit null warm-up. Imported FYERS bars participate only after the latest published Tej bar. They need manual basis checks before use.

## Formulas

- EMA N seeds with the simple mean of the first N closes. Thereafter `EMA = previous EMA + 2/(N+1) × (close − previous EMA)` for N of 20, 50 and 200.
- RSI 14 uses 14 close-to-close gains and losses to seed arithmetic averages, then Wilder smoothing with 13/14 prior weight. RSI is 100 when average loss is zero, including a flat series.
- True range is the maximum of high-low, absolute high minus prior close, and absolute low minus prior close. ATR 14 seeds with the mean of 14 true ranges, then Wilder smoothing. The first bar has no true range.
- ADR N is the simple mean of `100 × (high − low) / low` across the latest N bars, for 5, 10 and 20. Percent units.
- NR4/NR7 are true when today's high-low is less than or equal to the minimum range in the last four or seven observed bars. Ties qualify. Values are null before warm-up.
- Bollinger Band Width uses 20 closes, population standard deviation and two-standard-deviation bands. Width in percent is `400 × standard deviation / mean close`. Squeeze is true when current width is at or below the 20th percentile of the preceding 20–120 available widths. This definition requires at least 40 closes and uses no future widths.
- Relative volume is current share volume divided by the **previous** 20-bar mean, requiring 21 observations. Expansion is relative volume at least 1.5. A zero denominator produces null.
- Delivery percentage comes from the matching date, symbol and series. Delivery trend is today's percentage minus the prior 20 available delivery percentages, in percentage points. Any missing value in that lookback makes the trend null.

## Corporate actions and limits

On the ex-date, prior price state is converted to current share units for reliable equity splits (`new face value / old face value`) and equity bonuses (`old shares / total shares`). Prior volume state is inversely scaled. Historical stored rows remain as known on their dates. Dividends are not folded into OHLC indicators. Demergers, mergers, rights and actions without usable equity ratios set `unresolved_action` from the event date onward. The seven unusual bonus records identified by the data foundation need review before treating their symbols as clean. Identity changes, stale membership boundaries and incomplete FYERS overlap checks remain upstream limitations.

The existing database has no verified NIFTY 50 benchmark history. Relative strength is pending. No benchmark values are synthesized.

Run `python -m unittest discover -s tests -v` for calculation checks. Tests cover independent EMA, ADR, ATR, RSI and delivery values, warm-up, narrow ranges, volume, action conversion, missing delivery and future-bar isolation.

## Built snapshot

The 17 December build stored 1,100,667 historical rows for 791 symbols. The latest date is 2026-10-30. `data/indicators/latest_eligible.csv` contains 494 dated membership matches, and `data/indicators/sample_10.csv` contains the requested ten large-cap examples. Of the latest rows, 483 have EMA 200, 493 have RSI 14, 492 have a squeeze value and 30 carry an unresolved action flag. The five open membership symbols without a latest indicator row are BAGMANE, BIRET, EMBASSY, HFCL and STLTECH. The first three are REIT symbols. Investigate the last two for price gaps or identity mismatches. Files in `data/indicators/` occupy about 96.7 MB including CSV exports. An independent DuckDB window query for RELIANCE on 2026-10-30 matched ADR 5 at 2.495628 and relative volume at 0.971616.

## Phase 6.1 addendum

The statement above that benchmark relative strength was pending records the Phase 3 state. Phase 6.1 imported official index price bars and computes stock relative strength in the separate discovery engine described in `STOCK_RANKING_ENGINE.md`. The stored daily indicator files and their formulas were not changed.
