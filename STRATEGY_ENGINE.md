# NIFTY 500 strategy and screening engine

Run `python screen.py` for the latest available trading date or `python screen.py YYYY-MM-DD` for a historical session. Edit `strategy_config.json` to change thresholds, enable flags and score weights. The engine queries existing DuckDB `membership`, `latest_prices` and `indicator_history` views. It uses only completed EQ bars on or before the requested date. No indicator calculations or extra market datasets are duplicated.

Each requested date creates `data/screens/YYYY-MM-DD/` with `all_results.csv`, `all_results.parquet`, `ranked.csv`, and one CSV per strategy. The full file includes rejection reasons. Ranked and strategy files include setups and confirmed signals, with separate status, setup date and confirmation date. Only same-date historical members are evaluated. Symbols with no same-date EQ bar are explicitly rejected. The default configuration rejects rows with an unresolved corporate-action flag.

## Strategies

**NR4/NR7 breakout.** A setup requires an NR4 or NR7 contraction in the current or previous three observed sessions, price above EMA20 above EMA50, and a close within 3% below the prior seven-bar high. A confirmed breakout requires a prior setup, current close strictly above that prior high, and relative volume at least 1.2. Confirmation is dated on the breakout bar. This is a defined adaptation of PKScreener's narrow-range and high-breakout concepts. It uses the high-low NR flags already stored by the indicator engine.

**RSI momentum.** RSI14 from 50 through 75, close above EMA20 above EMA50, current close at least 0.5% above prior close and relative volume at least 1.2.

**ADR contraction and expansion.** Prior ADR5 at most 85% of prior ADR20, then current high-low range at least 1.2 times prior range. Close must exceed EMA20 above EMA50, with relative volume at least 1.2. Prior contraction with absent range and volume expansion is a setup.

## Ranking and limitations

All non-rejected strategy rows are ranked by score, then symbol and strategy. The fixed denominator is the configured total weight, initially trend 25, momentum 20, volatility 20, volume 20 and delivery 15. Components are each bounded from zero to one. Missing components add zero and are listed in `missing_score_components`. The score is a prioritization heuristic, not a calibrated return estimate. Rejections retain their score for diagnostics but do not enter the ranked list.

Membership intervals are applied at the requested date using an exclusive end. Earlier assessments found symbol mismatches and 499 open members. The screen does not infer unavailable prices or resolve identity gaps. `latest_prices` currently ends 2026-10-30 because the public historical export lags. FYERS rows will appear only after its overlap is validated through the data foundation. No benchmark relative strength, order execution, position sizing or backtesting is included. VectorBT and QuantStats remain future evaluation candidates, with licenses in `REUSE_REGISTER.md`.

The 2026-10-30 run evaluated 499 dated members and produced 23 confirmed signals and 23 setups across the three strategies. A 2020-06-01 run evaluated 509 dated members. These are rule outputs, not performance claims.
