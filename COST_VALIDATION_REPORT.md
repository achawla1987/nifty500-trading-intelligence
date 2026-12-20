# Phase 5.2 transaction cost and trade economics audit

17 December 2026. This review uses the preserved Phase 5 trades and unchanged `backtest_config.json`. The original and corrected portfolio reports were not overwritten. No strategy conditions were changed. Trade-level counterfactuals retain recorded fills and share counts unless explicitly stated. Full portfolio scenarios use the corrected Phase 5.1 engine and are reported for the predeclared in-sample and 2024 validation periods only.

## Executive finding

The saved charge calculations **reconcile exactly to their configured formula**. The independent Decimal recomputation covers 3,369 trade rows across three standalone portfolios and the combined portfolio. Maximum per-trade expected-versus-ledger discrepancy is below ₹0.000000001. The main problem is economic. The combined portfolio earned about **₹7,767 before slippage and charges** on its fixed set of closed trades. Slippage cost ₹1,465, and modeled charges cost **₹26,695**, resulting in about **₹20,393 net closed-trade loss**. Charges are large relative to the ₹25,000 starting account and frequent small positions. This decomposition does not show what a no-cost portfolio would have selected or earned.

The model also treats every round trip as delivery. [FYERS says that delivery shares closed on the entry day are reclassified as intraday](https://support.fyers.in/portal/en/kb/articles/what-are-fyers-admin-square-off-call-trade-and-order-cancellation-charges). There were **35 same-day combined exits**. Applying FYERS' *current* intraday schedule to those recorded trades would reduce charges by approximately **₹1,060**. This is a confirmed product-classification limitation of the saved model, though historical effective dates and contract-note treatment remain unverified. A separate optional intraday cost profile and regression test were added. The original config and results remain unchanged. The current FYERS rate is a scenario, not a reconstructed 2020–2026 account statement.

## Source and rate audit

Rates below are basis points of each side's traded value unless stated otherwise. Buy turnover is entry fill × original entry shares. Sell turnover is exit fill × exit shares. Split and bonus trades use different share counts on each side. `cost_model.py` applies fees to those separate turnovers, with no duplicate STT or stamp charge. No fee is calculated on unrealized marks.

| Charge | Saved delivery setting | Verification and effective-date limit |
|---|---|---|
| Brokerage | Lesser of ₹20 or 30 bps per executed buy or sell order | Matches [FYERS' current delivery schedule](https://fyers.in/charges-list), checked 17 Dec 2026. Historic account rates are not established. |
| STT | 10 bps on buy and 10 bps on sell | Matches [NSE's delivery STT table](https://www.nseindia.com/static/invest/first-time-investor-sebi-turnover-fees-stt-other-levies). The [1 Oct 2024 circular](https://nsearchives.nseindia.com/content/circulars/FATAX63809.pdf) says delivery STT remained unchanged. Intraday sell STT is different. |
| NSE transaction | 0.297 bps on each side | Matches [NSE's ₹2.97 per lakh circular](https://nsearchives.nseindia.com/content/circulars/FA64232.pdf), effective 1 Oct 2024. [FYERS' current page](https://fyers.in/charges-list) instead lists **0.30699 bps** with no displayed effective date. The difference would add only about ₹3.45 including GST to the combined recorded turnover. Resolve against dated contract notes before changing the baseline. Pre-Oct-2024 history is not rate-reconstructed. |
| SEBI turnover | 0.01 bps each side, equivalent to ₹10 per crore | Matches [FYERS' current charge page](https://fyers.in/charges-list). Historic effective dates were not verified. |
| Stamp | 1.5 bps on buys only | Matches [NSE's delivery stamp table](https://www.nseindia.com/static/invest/first-time-investor-sebi-turnover-fees-stt-other-levies). National collection began 1 Jul 2020, so Jan–Jun 2020 requires a separate historical check. |
| DP debit | ₹12.50 on each delivery sell, plus GST | Matches [FYERS' current per-scrip debit fee](https://fyers.in/charges-list). The model charges once per sell trade. Contract notes should verify multiple same-day sells in one scrip and historic rates. |
| GST | 18% of brokerage, exchange charge, SEBI fee and DP debit | [FYERS lists GST on brokerage, exchange, clearing, SEBI and IPFT](https://fyers.in/charges-list), with DP fee separately listed plus GST. The model excludes STT and stamp from GST, which is correct for the listed schedule. FYERS lists zero equity clearing charge. It also lists IPFT at ₹0.01 per crore, omitted by the baseline model. On combined turnover this omission is about ₹0.0035 including GST. |
| Slippage | 5 bps on entry and exit fills | A research assumption, not a tax or broker charge. It has no official effective date. Daily OHLC cannot prove this fill quality. |

The code has no confirmed arithmetic error in the configured delivery formula. The small exchange-rate discrepancy, omitted IPFT and historic rate gaps are documented rather than silently applied. The optional `product='intraday'` branch in `cost_model.py` requires an explicit broker schedule. [broker_cost_profiles.json](broker_cost_profiles.json) contains only a current FYERS reference profile. No common rate is assumed for Shoonya, Zerodha, Paytm Money or Angel One. Their own current published schedules and actual account contract notes must populate separate profiles before broker comparisons. Brokerage and DP fees may differ materially. No broker API was used.

An independent ₹10,000 delivery turnover example yields **₹35.46226 on the buy** and **₹48.71226 on the sell** under saved settings. The sell includes the ₹12.50 DP debit and its GST. The buy includes stamp duty. The tests check these numbers and verify that an intraday calculation cannot silently use delivery settings.

## Reconciliation and cost attribution

| Saved portfolio | Closed trades | Buy charges | Sell charges | Total charges | Median round trip charge |
|---|---:|---:|---:|---:|---:|
| NR breakout | 754 | ₹6,045 | ₹16,977 | ₹23,022 | ₹28.79 |
| RSI momentum | 893 | ₹8,455 | ₹21,401 | ₹29,856 | ₹32.52 |
| ADR expansion | 836 | ₹8,219 | ₹20,324 | ₹28,544 | ₹33.30 |
| Combined | 886 | ₹6,908 | ₹19,787 | ₹26,695 | ₹28.53 |

Combined charges comprise ₹8,789 brokerage, ₹11,075 DP fees, ₹3,592 GST, ₹2,930 STT and about ₹309 exchange, SEBI and stamp. The combined fixed-trade waterfall is ₹7,767 before slippage and fees, ₹6,302 after slippage, −₹2,487 after brokerage, −₹5,726 after statutory charges, then −₹20,393 after DP and GST. A positive pre-cost trade became nonpositive after costs in **56** combined cases. [COST_RECONCILIATION.csv](COST_RECONCILIATION.csv) contains expected and ledger buy/sell amounts for every trade. [STRATEGY_COST_COMPARISON.csv](STRATEGY_COST_COMPARISON.csv) contains both-side components. Sample trades include AJANTPHARM in NR breakout (expected ₹6.18 buy, ₹20.70 sell), NAVINFLUOR in RSI momentum (₹6.53 and ₹20.33), and INDOSTAR in ADR expansion (₹31.34 and ₹43.97). Expected and actual values match within floating-point tolerance. [same_day_FYERS_cost_scenario.csv](data/forensics/same_day_FYERS_cost_scenario.csv) isolates the current-rate reclassification; it is not a full portfolio rerun.

## Frequency and trade economics

| Saved portfolio | Active months | Median trades per month | Average holding sessions | Stocks traded | Re-entries within 5 market sessions | Following a stop |
|---|---:|---:|---:|---:|---:|---:|
| NR breakout | 80 | 9 | 9.38 | 371 | 27 | 3 |
| RSI momentum | 80 | 11 | 8.92 | 415 | 17 | 0 |
| ADR expansion | 80 | 10 | 8.41 | 419 | 11 | 1 |
| Combined | 80 | 10 | 8.94 | 413 | 36 | 4 |

The combined portfolio entered as many as **22 trades in a month**. One stock appeared up to eight times. At least 95 combined executed trades had the same stock and signal date as an executed trade in another standalone strategy, a lower-bound overlap measure. One open position per stock is **already enforced** in the simulator. Rapid post-stop re-entry is uncommon, so it does not explain most cost drag. Broad repeated trading across hundreds of stocks, short holdings and per-sell DP fees do. [TRADING_FREQUENCY.csv](TRADING_FREQUENCY.csv) lists every month and stock. The overlap count uses executed standalone trades, so it misses signals that did not fit those portfolios.

[TRADE_ECONOMICS.csv](TRADE_ECONOMICS.csv) calculates ex-ante initial risk from signal-date ATR, configured target reward, projected round-trip charges at the target, net reward-to-risk, and the pre-slippage sell trigger needed to break even after all configured charges. In the combined portfolio, median break-even movement from the raw entry open is **2.05%**. Median projected reward-to-cost is **6.47**, while median net reward-to-risk falls to **1.29** from the nominal 2.0 target. Eight combined trades have a projected target reward no greater than costs, and 36 have reward-to-cost below 2. These calculations assume a full target fill and saved delivery fees. They do not predict a target hit or account for future corporate actions.

## Separate position-management scenarios

The predeclared [position_scenarios.csv](data/forensics/position_scenarios.csv) tests one restriction at a time on the corrected combined engine. It preserves strategy rules and uses only 2020–2023 in-sample and 2024 validation data. Figures are **marked final equity** from separate path-dependent simulations starting at ₹25,000 in each period.

| Restriction | In-sample trades / equity | 2024 validation trades / equity |
|---|---:|---:|
| Existing one position per stock | 498 / ₹12,939 | 132 / ₹26,158 |
| 5-session cooldown after stop | 498 / ₹12,939 | 136 / ₹23,637 |
| Minimum projected reward-to-cost 5 | 490 / ₹13,028 | 135 / ₹23,896 |
| Minimum ATR-based target move 3% | 498 / ₹12,939 | 132 / ₹26,158 |
| Maximum 8 entries per month | 364 / ₹17,564 | 94 / ₹18,918 |

The monthly cap helped in sample and harmed 2024 validation. The reward-to-cost threshold had little in-sample effect and harmed validation. The ATR move threshold did nothing at 3%. A cooldown did not help. These are illustrative thresholds, **not selected settings**. The 2025–2026 final holdout was not inspected for scenario choice. The results provide no robust basis to adopt a restriction now.

## Conclusions and next checks

1. **Confirmed**. Saved delivery charges were computed consistently with the saved schedule. Current FYERS classification for same-day exits is missing and likely overstates those trades' charges by about ₹1,060 on fixed fills. The listed FYERS exchange rate also differs slightly from the configured NSE circular rate. Historic broker rates, account terms, contract-note rounding and effective dates require dated evidence.
2. **Confirmed**. Trading frequency imposes a substantial economic hurdle at ₹25,000. Sell-side DP charges alone total ₹11,075 in the combined ledger. Cost and slippage consume the recorded gross opportunity. The current strategy results remain unprofitable under saved assumptions.
3. **Not established**. Lower frequency, a cooldown, a different broker, or a target filter will create durable profits. The two-period management scenarios were unstable. Validate any change with dated broker charges, independent execution assumptions and an untouched later period.

The cost-model change adds an explicit, opt-in intraday product schedule. Existing delivery calls behave identically. `backtest.py` also gained optional position-management gates used only by the scenario script. Its default simulation is unchanged. The original configuration and reports remain unchanged. **22 automated tests pass.** `REUSE_REGISTER.md` records the library review. No third-party package was installed.
