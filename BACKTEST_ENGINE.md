# Historical backtesting engine

Run `python backtest.py` after the data foundation, indicators and strategy files are built. The default tests 2020-01-01 through the latest available market date, currently 2026-10-30. Use `--start YYYY-MM-DD --end YYYY-MM-DD` for a bounded run. Edit `backtest_config.json` for capital, costs, risk, holding period, targets, portfolio limits and contributions. No broker orders are submitted.

`backtest.py` reads the existing `indicator_history`, `latest_prices`, `membership` and `actions` views. It applies the functions in `strategies.py` to completed historical bars, with the dated membership filter. Only confirmed signals enter the portfolio. Signals are ranked by the existing score. An entry is attempted at the following market session's open and is skipped if that stock has no bar. An unresolved action flag blocks new signals. Source history ends in October 2026. The simulator never uses a future bar to create a signal.

## Execution and capital

The default capital is ₹25,000 with no contribution, 1% risk per trade, five positions and 90% maximum exposure. Combined allocation is 34% NR breakout, 33% RSI momentum and 33% ADR expansion. Independent tests assign the selected strategy 100% of available exposure. Whole-share entry quantity is the minimum permitted by cash, exposure, strategy allocation and initial stop distance. Costs are included in the cash check. Multiple strategies cannot open the same stock concurrently.

The entry stop is entry fill minus two signal-date ATRs. The default target is twice that initial risk. Alternatives of 1.5 and 3 are evaluated in the in-sample period. Maximum holding is 20 observed stock sessions. Supported configuration values include 5, 10, 15, 20, 30, 60 and 120 sessions. Optional trailing stop ratchets upward using that bar's close and ATR. A close below EMA20 or reaching maximum holding schedules an exit for the **next available stock open**. An intraday stop or target can fill on the current bar. A simultaneous stop and target uses the stop and labels the trade ambiguous. A gap below stop fills at that day's open with sell slippage. Missing bars cause no execution. Open positions are marked using their last available close, and missing position bars are reported.

On a recognized split or equity bonus ex-date, position shares and stop/target levels are adjusted before the daily bar. Nonintegral entitlements and unsupported actions flag the trade. Fractional shares are dropped without invented cash proceeds. Such trades remain in the reported portfolio, so results with action flags need review. The historic indicator engine separately flags unresolved action histories. Delisted positions with no later market bar remain open at the last observed price and can overstate final equity. The open-position count is reported. This is a material limitation.

## Costs

The default model uses editable FYERS-style delivery assumptions as of the research date, applied uniformly to the full history. Brokerage is the lesser of ₹20 or 0.3% per executed order. Delivery sells add ₹12.50 depository charges. Both sides include STT at 0.1%, exchange transaction charge at 0.00297%, SEBI charge at 0.0001%, and GST at 18% on brokerage, exchange, SEBI and depository components. Buys add stamp duty at 0.015%. Slippage is 5 basis points on each fill. See [FYERS charges](https://fyers.in/charges-list), [NSE levies](https://www.nseindia.com/static/invest/first-time-investor-sebi-turnover-fees-stt-other-levies), and the [FYERS pricing page](https://fyers.in/pricing). Contract-note details, exchange revisions and historic rate changes were not modelled. Costs must be reviewed before relying on net results.

## Reports and limits

The preserved Phase 5 files remain in `data/backtests/`. After the Phase 5.1 audit, new runs write to `data/backtests_corrected/`. Each strategy and combined folder has `trades.csv`, `equity_curve.csv`, `monthly_returns.csv`, `yearly_returns.csv`, `open_positions.csv` and `summary.json`. The root has comparison and validation CSVs. Metrics include trade counts, win/loss summaries, holding time, return, CAGR, drawdown, Sharpe, Sortino, profit factor, expectancy and exposure. Monthly and annual returns remove period cash contributions approximately. CAGR is null when contributions are enabled. Open positions are marked, so final equity includes unrealized gains and losses. `valuation_verified` is false when a held stock has no price bar in any included series.

The predefined in-sample period is 2020–2023, validation is 2024 and the final holdout is 2025–October 2026. `walk_forward.csv` reports fixed-rule tests in 2022, 2023 and 2024 after expanding training windows. This is forward-period validation without parameter fitting. The 1.5, 2 and 3 reward ratios are compared only in the in-sample period. The final holdout was not used to select parameters. No optimization claim is made.

There is no verified NIFTY 50 benchmark table in this project. Benchmark return, excess return and benchmark drawdown are null. `regime_analysis.py` can classify an independently verified chronological benchmark by its relation to a prior 200-session average with a ±5% sideways band, but no market-regime performance is reported until such data is supplied. Any benchmark comparison must align trading dates.

The first full run's negative outcomes should be treated as evidence against the current configuration, subject to the limitations above. No strategy is claimed profitable. Run `python -m unittest discover -s tests -v` for execution, costs, sizing, action, date and existing indicator/strategy checks.

| Portfolio | Closed trades | Final marked equity | Win rate | Profit factor | Maximum drawdown |
|---|---:|---:|---:|---:|---:|
| NR breakout | 754 | ₹2,618 | 29.6% | 0.63 | 90.2% |
| RSI momentum | 893 | ₹4,447 | 30.3% | 0.72 | 82.4% |
| ADR expansion | 836 | ₹4,061 | 29.2% | 0.69 | 84.2% |
| Combined | 886 | ₹4,596 | 28.9% | 0.68 | 83.2% |

This table is the preserved Phase 5 baseline. It reflects one illustrative cost schedule, the initial ₹25,000, no deposits, default rules and open positions marked at the latest close. The baseline combined run has five open positions and 126 missing open-position bars. Phase 5.1 identified ignored BE/BZ bars and look-ahead sizing. See [BACKTEST_FORENSIC_REPORT.md](BACKTEST_FORENSIC_REPORT.md) for corrected results and remaining valuation gaps.
