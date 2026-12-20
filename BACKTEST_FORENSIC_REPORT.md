# Phase 5.1 backtest forensic report

17 December 2026. The original configuration and `data/backtests/` reports were preserved. This audit used the existing 2020-01-01 through 2026-10-30 dataset and strategy rules. Corrected reports are in `data/backtests_corrected/`, and diagnostic artifacts are in `data/forensics/`. The original combined run was reproduced at ₹4,596.46 marked final equity before comparing fixes. The conclusions below concern these specific data, rules and costs.

## Executive finding

**Configured trading costs are the largest measured drag.** Across the 886 closed combined trades, fixed-trade profit before slippage and fees was about ₹7,767. Slippage reduced it by ₹1,465. Brokerage, statutory charges, depository fees and GST reduced it by a further ₹26,695 to about **₹20,393 net loss** on closed trades. The fixed-trade gross figure is a decomposition, not a no-cost portfolio simulation, because removing costs would change future cash and trade selection. The combined win rate was 28.9% and profit factor 0.68. Repeated stop and trend-reversal losses also indicate weak exits or entries under the current rules. No parameter change is recommended solely from the in-sample results.

Two confirmed implementation errors affected the baseline. At the open, the simulator used other holdings' **same-day closes** for cash/exposure sizing. It also ignored valid BE-series bars for holdings that moved from EQ to BE, carrying stale prices and delaying exits. The former introduced future data into opening decisions. The latter caused all 126 reported missing-position dates in the original combined run. The corrected code uses previous known marks for opening allocation and allows real BE/BZ bars for held positions. New entries still require EQ signals. Existing strategy logic and thresholds were not changed. Synthetic regression tests cover both fixes.

| Combined scenario | Closed trades | Final marked equity | Missing held-position bars |
|---|---:|---:|---:|
| Preserved Phase 5 logic | 886 | ₹4,596 | 126 |
| Opening-size correction only | 878 | ₹3,374 | 202 |
| BE/BZ correction only | 893 | ₹5,702 | 0 |
| Both corrections | 890 | ₹3,327 | 0 |

These are path-dependent portfolio simulations. Differences cannot be added together or interpreted as isolated trade profit. The daily comparison is in [equity_before_after.csv](data/forensics/equity_before_after.csv). The corrected combined portfolio still has five open positions, all with a price bar on the last date. Its final marked equity is **₹3,327**, with 890 closed trades. Corrected individual marked equity is ₹2,537 for NR breakout, ₹4,602 for RSI momentum and ₹3,973 for ADR expansion. The NR final valuation is **unverified**, as explained below.

## Missing bars and corporate actions

All 126 missing combined bars belong to **SUPPETRO (65 sessions, June–September 2021)** and **TRIDENT (61 sessions, January–April 2022)**. The exchange price table contains BE bars on every one of those dates. Their absence in the baseline came from filtering held positions to EQ. The direct difference between an actual BE close and the stale EQ mark ranged from **−₹724.50 to +₹14.25** for those holdings. The daily observations are in [stale_price_impact.csv](data/forensics/stale_price_impact.csv). No zero or interpolated price was used. The corrected combined run has zero missing held-position bars. BE/BZ liquidity and stop-fill feasibility were not separately modelled, so the corrected exits still need market-microstructure review.

The corrected standalone NR portfolio still has **397 unverified valuation dates**. Its open ISEC position was entered on 20 March 2025 and lacks a tradable bar after the last EQ close. The [NSE suspension notice](https://www.icicisecurities.com/Upload/ArticleAttachments/Approval_from_NSE_for_Record_Date.pdf) states that ICICI Securities trading was suspended from 24 March 2025 under its merger into ICICI Bank, with 67 bank shares per 100 ISEC shares. The simulator has no verified entitlement and fractional-share settlement for that position. It retains a labelled last-observed mark, so ₹2,537 is **not a verified realizable final value**. The open-position file identifies this holding. Other splits and bonuses are converted on ex-date when ratios are available. Seven nonstandard bonus records remain unresolved upstream. Trades with unsupported actions are flagged, and their P&L needs review.

## Execution, sizing and cost audit

- Completed-bar signals are dated before entries. Entries use the next market session's open; an absent stock bar skips entry. The entry test and source inspection found no same-day close entry. The signal-to-entry gap is a real overnight move, with median around +0.4% in the combined trades.
- Initial stop equals entry fill minus two signal-date ATRs. The default target is two times the initial risk above entry. A gap through stop fills at the actual open with sell slippage. If stop and target both lie inside a bar, stop has priority. Trend reversal and holding-limit decisions made at the close fill at the next available open. Trailing stop is disabled by default. These rules are in `execution.py` and are covered by unit tests.
- Integer share sizing limits opening cash, 1% stated risk, five positions, 90% exposure and strategy allocation. The original open-time exposure calculation used current closes. The fix uses the previous completed close for existing positions and the actual entry fill for positions opened earlier that morning. No margin or fractional entry shares are allowed. A split/bonus entitlement that is fractional is dropped conservatively and flagged.
- The cost schedule matches the configurable model and the current [FYERS published delivery brokerage and DP fee](https://fyers.in/charges-list) and [NSE tax/levy description](https://www.nseindia.com/static/invest/first-time-investor-sebi-turnover-fees-stt-other-levies) at the time of review. It is applied uniformly to 2020–2026, so historical fee revisions and account-specific contract notes remain unverified. The reconstructed entry debit and final trade P&L reconcile within floating-point tolerance after recovering original entry share counts for split/bonus trades. The diagnostic's initial use of exit shares for entry cost was corrected before drawing conclusions.
- Missing held-position bars never become zero. A bar in BE/BZ now permits marking and exit for an existing holding. If no exchange bar exists, `valuation_verified` is false in the equity curve and the last observed mark is only a reference. Stale marks can distort drawdown, Sharpe and final equity. The NR portfolio is affected.

## Trade and strategy diagnosis

| Original independent test | Trades | Win rate | Median trade return | Gross P&L at recorded fills | Fees | Net closed-trade P&L |
|---|---:|---:|---:|---:|---:|---:|
| NR breakout | 754 | 29.6% | −5.37% | ₹633 | ₹23,022 | −₹22,379 |
| RSI momentum | 893 | 30.3% | −4.46% | ₹9,315 | ₹29,856 | −₹20,542 |
| ADR expansion | 836 | 29.2% | −4.01% | ₹7,635 | ₹28,544 | −₹20,909 |
| Combined | 886 | 28.9% | −4.87% | ₹6,302 | ₹26,695 | −₹20,393 |

The combined exits comprise 236 stops including gaps, 173 targets, 405 next-open trend reversals and 72 holding-limit exits. Trend reversals lost about ₹28,666 net and stops lost about ₹33,860. Targets gained about ₹37,551. The 405 trend exits include 382 losing trades. Ex-post, 122 of those 405 stocks closed at least 5% above their exit price within five later observed bars. This is **not** evidence that a later exit could have been known or captured. See [trade_summary.csv](data/forensics/trade_summary.csv), [combined_exit_reasons.csv](data/forensics/combined_exit_reasons.csv) and the enriched trade CSVs for individual winners, losers and post-exit movement.

**NR4/NR7 breakout.** Prior NR4-only setups lost 2.61% per trade on average, while setups with both NR4 and NR7 lost 2.09%. There were 260 stop or gap-stop exits out of 754. Relative volume between 1.5 and 2 had a less negative mean than other buckets, but higher volume was not consistently better. This supports a false-breakout hypothesis, not a causal finding. The current entry quality did not overcome costs.

**RSI momentum.** The signal bucket with RSI 70–80 had a 35% stop-exit rate, versus 8% for RSI 50–60. Mean returns were negative in all three RSI buckets. EMA50 above EMA200 coincided with a less negative mean (−1.3%) than the misaligned subset (−2.7%), but this was observational. The largest combined loss was a PIDILITIND overnight gap in March 2020. Exposure and timing may matter more than the absolute RSI threshold.

**ADR expansion.** Stronger prior ADR contraction did not produce a stable improvement. Mean returns ranged roughly −1.3% to −1.7% across the three eligible contraction-strength buckets. Its independent test had 197 stop or gap-stop exits and 413 trend exits. The data do not establish whether expansion is too early. Post-entry and exit behavior require a controlled rule test before any change.

Across the combined trades, score buckets were **not monotonic**. Average return was approximately −2.95% for scores 60–70, −2.06% for 70–80, −1.93% for 80–90 and −1.77% for 90+. The 50–60 bucket was worse at −4.13%. Delivery-percentage and stock-volatility buckets also varied, with small samples at extremes. [entry_quality.csv](data/forensics/entry_quality.csv) includes counts, win rates and stop frequencies for RSI, EMA spreads, EMA50/200 alignment, NR type, relative volume, prior ADR contraction, delivery percentage, entry gap, score and stock ADR. These are exploratory associations, not optimized cutoffs.

## Sensitivity and unavailable market regimes

The fixed execution sensitivity grid is in [exit_sensitivity.csv](data/forensics/exit_sensitivity.csv). It changes ATR multipliers, reward ratios, trailing stop, holding length and trend-reversal exit **without changing strategy signals**. In the corrected combined portfolio, ATR 2.5 ended the 2020–2023 in-sample period near ₹20,893 versus ₹12,939 at ATR 2.0, yet in 2024 validation it ended near ₹21,662 versus ₹26,158. Reward ratio 2.0 was best of the three tested in 2024, while 1.5 was better than 2.0 in sample. This instability argues against selecting a winner from the grid. Existing Phase 5 expanding-window and final holdout reports remain separate. The final 2025–2026 holdout was not used in this sensitivity grid.

There is no verified NIFTY 50 daily benchmark in the local DuckDB schema. Bullish, bearish, sideways and **market-wide** high/low-volatility performance are pending. Stock ADR buckets in the diagnostic are company-level volatility, not market regimes. No benchmark series or regime labels were fabricated. VectorBT was reconsidered for independent portfolio validation, but its [Commons Clause license](https://github.com/polakowo/vectorbt/blob/master/LICENSE.md) and the custom order/corporate-action mechanics make a drop-in comparison inappropriate. [QuantStats](https://github.com/ranaroussi/quantstats) offers Apache-licensed analytics but does not resolve missing inputs. PKScreener's filters were compared in the earlier reuse register. No new dependency was installed.

## Recommended work, in order

1. Resolve ISEC merger entitlement and any other permanently unpriced holdings, and exclude unverified marked equity from performance claims. Add dated security identity and corporate-action treatment before trusting standalone portfolio comparisons.
2. Validate configured delivery charges against historical contract notes or a dated fee schedule. Costs exceed the combined gross profit at recorded fills. Test a no-cost portfolio only as a diagnostic counterfactual, with changed trade selection disclosed.
3. Review stop and trend-reversal exits through a predefined, forward-only experiment. Current loss concentration is clear, while the sensitivity grid is unstable. Keep the final holdout sealed for any future rule selection.
4. Add a verified NIFTY 50 total-return or price series with documented adjustment and dates. Only then compare to buy-and-hold and classify market regimes.
5. Examine early post-entry stop-outs and NR/RSI/ADR signal subsets with minimum sample sizes. Treat score and indicator bucket findings as hypotheses until out-of-sample replication.

All **18 automated tests** pass, including new regression tests for open-time sizing, held BE-series execution and reconstruction of original entry shares after corporate actions. Original strategy rules, configuration and Phase 5 reports were not overwritten.
