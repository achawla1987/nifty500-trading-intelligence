# Phase 5.3 strategy research and backtest

Run date: 17 December 2026. Historical price cutoff: 30 October 2026. Starting capital: ₹25,000, no monthly contributions. The research runner is `python advanced_backtest.py`. Outputs are under `data/advanced_backtests/`, separate from preserved Phase 5 reports. The original strategy rules, configurations and transaction cost settings were not changed.

## Implementation and data rules

`advanced_strategies.py` adds three independently configurable rules. `backtest.load_market` accepts optional advanced configuration and uses the same dated membership join, stored indicator rows, unresolved-action exclusion and next-session execution as before. It leaves original behavior unchanged when the optional argument is absent. The existing simulator handles position sizing, cash, Indian delivery costs, 5 bps slippage, ATR stops, 2:1 targets, 20-session maximum hold, five positions and 90% maximum exposure. A 20-session exit is approximately four trading weeks. Sensitivity checks include 30, 60 and 120 sessions, but the original exit and target logic can close positions much earlier. No strategy-specific exit was introduced.

- **D, NR4/NR7 trend breakout:** a prior NR setup within three bars; close above EMA20 above EMA50; close above the **previous** ten-bar high; relative volume at least 1.5. A near-resistance setup is reported separately by the rule and never passed to the backtester as an entry.
- **E, Supertrend EMA pullback:** Supertrend final bands use stored Wilder ATR14, 3× ATR, previous final bands and previous close. Current bullish state, EMA20 above EMA50, previous close within 3% of EMA20 or EMA50, RSI 50–75, close above prior high and current open, relative volume at least 1.2, and at most 8% above EMA20. Supertrend state is updated in symbol/date order. Its initial direction is estimated from the first ATR-ready bar's close versus midpoint, so the early warm-up state is approximate.
- **G, 52-week high breakout:** 252 **previous observed EQ bars** determine the high, excluding the signal bar. Requires price above EMA20 above EMA50 above EMA200, RSI at least 55, relative volume at least 1.2 and price at most 12% above EMA20. A near-high setup is distinct from confirmation. It requires a complete 252-bar warm-up in the available series, but 252 observed bars do not prove that every exchange session was present.
- **F, relative strength momentum:** pending. The local DuckDB foundation has no verified historical NIFTY 50 benchmark bars. The [official NIFTY Indices historical-data page](https://www.niftyindices.com/reports/historical-data) identifies an intended source, but a complete, dated and independently checked series was not acquired in this phase. The rule and regime comparisons are disabled. No benchmark or relative strength values were fabricated.

Delivery thresholds are optional and default to `null` because historical delivery is incomplete. Setting a threshold requires a present delivery percentage. All breakout levels use prior bars. Missing required prices, indicators, ATR or delivery when enabled reject a signal; no zero fills or interpolation. Existing point-in-time membership and corporate-action limitations remain as documented in `DATA_FOUNDATION.md` and `BACKTEST_ENGINE.md`.

## Full-period results

These are after all configured charges and slippage, with marked open positions included in ending equity. Full-period portfolio results are path dependent and should not be read as independent repeated-trade averages.

| Variant | Closed trades | Win rate | Profit factor | Net marked return | Max drawdown |
|---|---:|---:|---:|---:|---:|
| Original NR breakout | 759 | 29.4% | 0.63 | −89.85% | −90.50% |
| Original RSI momentum | 900 | 31.1% | 0.72 | −81.59% | −82.51% |
| Original ADR expansion | 849 | 29.0% | 0.70 | −84.11% | −84.60% |
| D, trend breakout | 740 | 32.2% | 0.71 | −81.46% | −83.17% |
| E, Supertrend pullback | 921 | 29.5% | 0.83 | −71.03% | −83.50% |
| G, 52-week high | 585 | 31.1% | 0.67 | −76.08% | −81.31% |
| Original combined, original allocation | 890 | 28.4% | 0.64 | −86.69% | −87.06% |
| D+E+G, equal allocation | 860 | 29.2% | 0.66 | −85.73% | −86.98% |
| All six available, equal allocation | 873 | 27.3% | 0.60 | −81.79% | −82.53% |

The original combined variant reproduces the saved corrected result (890 closed trades and ₹3,327.44 final marked equity). The user's earlier 886-trade figure refers to a previous forensic snapshot; the current saved corrected report contains 890.

## Forward evaluation and stability

The fixed periods are 2020–2023 in sample, 2024 validation, and 2025–October 2026 final holdout. All three new strategies lost in 2024 and final holdout. D's period net P&L was −₹10,797, −₹5,446 and −₹12,021; E's was +₹269, −₹5,243 and −₹15,390; G's was −₹7,320, −₹5,906 and −₹11,102 respectively. E's tiny positive in-sample *marked* P&L has profit factor below 1 and failed both later periods. Fixed forward calendar evaluations for 2022, 2023 and 2024 are in `walk_forward.csv`; none shows stable annual success. Full year and month returns, including positive month fractions, are in the generated CSVs.

Holding-period sensitivity of 20/30/60/120 sessions and risk/reward sensitivity of 1.5/2/3 were evaluated **in sample only** in `parameter_sensitivity_in_sample.csv`. Changing the maximum hold did not rescue D or G in sample. E's 20-session in-sample result was marginally positive while 30/60/120 were negative. These are diagnostic comparisons, not parameter selection. Strategy-specific confirmation thresholds were not optimized against returns.

The prespecified robust-portfolio gate requires at least 20 closed trades, positive net marked P&L and profit factor above 1 in **both** training and validation, plus validation drawdown no worse than 50%. No original or new strategy passed. `selection.csv` records this decision. No artificial "robust" portfolio was constructed.

## Signal overlap and research decision

`signal_overlap.csv` counts same-stock, same-date confirmed signals before portfolio constraints. D generated 13,048 signals, **all** of which also met the original NR breakout rule. E generated 13,315, of which 13,239 (99.4%) also met original RSI momentum. G generated 5,692; 3,347 overlapped original NR breakout and 4,037 overlapped RSI momentum. The simulator already prevents more than one open position per stock, and deterministic candidate ordering resolves same-day duplicates. Combined results should not be interpreted as six independent sources of alpha.

**Decision:** reject D as a redundant, loss-making variant of the original NR rule. Reject E for deployment despite its relatively less negative full-period result: it is heavily redundant, churns frequently, and fails validation and holdout. Reject G for deployment because its net results and forward stability are poor, though it is somewhat more distinct. F requires verified NIFTY 50 history before any judgment. No strategy is currently promising under this execution and cost model. The 4–8% move is a research target, not an input or predicted return.

## Reproduction and limitations

Run `python -m unittest discover -s tests -q` and `python advanced_backtest.py`. The runner writes individual trades, equity curves, monthly/yearly returns, aggregate comparison, all trade rows, period comparisons, forward evaluations, in-sample sensitivity, selection and overlap. The full database is local and not committed, so exact reproduction requires the same data snapshot and configuration. Current historical membership has documented symbol mismatches and incomplete member-days. The simulator's existing action and missing held-position flags remain material. The score used for simultaneous entries is the existing screening score, not a probability of profit. No market-regime or benchmark-relative return is claimed without a verified benchmark. No broker API, UI or automated execution was added.
