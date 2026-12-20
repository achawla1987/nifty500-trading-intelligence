# Phase 9.4 independent historical migration audit

Audit date: 19 December 2026. Scope: read-only inspection of the production DuckDB, existing production Parquet snapshots, the Phase 9.3 staging tree, source code, and the pre-migration SHA-256 manifest. No code or data was modified; this report is the only new file. Verdicts below refer to the staging result, not to investment quality.

## Executive finding

**Material discrepancies remain unexplained or unresolved.** The staged files are internally well formed, but the exact-ISIN action filter drops split and bonus notices that refer to the pre-action ISIN. Independently calculated examples show large false indicator discontinuities. Quarantining two NULL-ISIN 1:1 bonuses yields implausible Fibonacci anchors while the raw price approximately halves. Five latest-date eligibility losses coincide with split-driven ISIN changes. The NR4/NR7 implementation also treats observed stock bars separated by missing market sessions as consecutive. These are **DEFECT** or **WARNING** findings; this audit does not support a promotion recommendation.

## Independent verification of requested counts

| Item | Independent result | Verdict |
|---|---:|---|
| Indicator Parquet files and manifest hashes | **791/791** files present; all 791 SHA-256 values match; **1,124,164** staged rows, dated 1 Jan 2020–17 Dec 2026 | PASS |
| Symbols with any changed indicator field | **121**, from an independent old/staged symbol-date join | PASS for count; causes below |
| Latest saved versus staged ranking coverage | **479/499 → 475/499** on 17 Dec 2026 | PASS for count |
| Latest ranked-to-unranked | **5**: ANGELONE, KOTAKBANK, MCX, NUVAMA, TDPOWERSYS | PASS for count; WARNING for interpretation |
| Latest unranked-to-ranked | **1**: NATCOPHARM, staged rank 259 | PASS for count; WARNING for cause |
| Staged ranking snapshots | **34**, **16,969** symbol-date rows; no duplicate keys, nonmembers, date mismatches, missing ranks in the 1…N sequence, or score/contribution discrepancies greater than 0.06 rounding points | PASS |
| Changed Fibonacci calculations for common stocks | **44** adjusted-price fingerprints: CONCORDBIO 30 dates; TECHM 14 dates | PASS for count; DEFECT for input treatment |
| Staged Fibonacci snapshots | **30**, **14,106** rows; manifests agree with row counts and dates | PASS |
| Existing production files | SHA-256 of all **4,075** pre-migration files unchanged | PASS |

The 34 rankings cover dates with existing saved rankings, starting 30 June 2022; they are not a daily ranking backfill from 2020. The Fibonacci comparison has **211** universe-only row differences (181 removed, 30 added) in addition to the 44 common-stock calculation differences. These groups must remain separate.

## Material findings

### 1. Pre-action ISIN notices are excluded — DEFECT

Among 200 split/bonus notices for historical membership symbols, **87** have an ISIN different from the first price bar on or after the ex-date; **70** of those have an observed close ratio within 15% of the stated share conversion factor. This price check is corroborating evidence, not a substitute for official instrument mapping. For 30 of the 121 changed symbols, the first indicator difference is directly on a mismatched-ISIN action's effective bar; 20 of those 30 have a valid ratio and corroborating price move.

Independent EMA20 arithmetic, using `prior EMA × action factor + 2/21 × (current close − prior EMA × factor)`, gives:

| Stock and ex-date | Factor / observed close ratio | Prior EMA20 | Expected adjusted = saved | Staged unadjusted EMA20 | Saved / staged ATR14 |
|---|---:|---:|---:|---:|---:|
| BEL, 15 Sep 2022 bonus | 0.333 / 0.331 | 315.6667 | **105.7820** | **296.1841** | 2.9301 / 23.7295 |
| HDFCBANK, 26 Aug 2025 bonus | 0.500 / 0.496 | 1,987.1980 | **991.6753** | **1,890.6458** | 12.6865 / 93.9944 |
| TRENT, 4 Jun 2026 bonus | 0.667 / 0.666 | 4,182.4733 | **2,793.0093** | **4,054.3901** | 81.0345 / 218.6660 |

The staged numbers match the formula *without* applying the action. Thus the staged EMA/ATR discontinuities are real calculation consequences, not a comparison artifact. The notice-to-new-ISIN relationship must be verified and handled explicitly. Applying every mismatched notice by symbol alone would also be unsafe.

### 2. Split-related eligibility losses — WARNING

Each of the five latest-date losses begins a new ISIN segment on the date of a recorded split. The staging policy resets indicator history and enforces the configured **253 clean sessions**, even when EMA200 has already warmed up. Direct source-bar counts confirm:

| Stock | Split / new segment date | Old rank → staged | Post-split sessions | Staged EMA200 |
|---|---|---:|---:|---|
| ANGELONE | 26 Feb 2026 | 19 → unranked | 198 | unavailable |
| KOTAKBANK | 14 Jan 2026 | 29 → unranked | 228 | available |
| MCX | 2 Jan 2026 | 31 → unranked | 236 | available |
| NUVAMA | 26 Dec 2025 | 186 → unranked | 241 | available |
| TDPOWERSYS | 24 Aug 2026 | 264 → unranked | 79 | unavailable |

Across 79 membership-symbol ISIN transitions, **38** have a same-day split notice carrying the immediately prior ISIN. The conservative reset follows the implemented policy, but it may discard economically continuous, officially verifiable pre-split history. Two of the five notices reference an even older ISIN, so a simple previous-ISIN join would not resolve every case. Official ISIN succession evidence and adjusted-price checks are needed before deciding whether to bridge these histories.

### 3. NATCOPHARM becomes eligible after a rights notice is filtered — WARNING

NATCOPHARM's 1 Oct 2026 rights notice references `INE987B01018`; its price bar uses `INE987B01026`. The saved latest indicator has `unresolved_action=True` and the stock is unranked (`post_action_insufficient_warmup`). Staging excludes that notice, sets `unresolved_action=False`, and ranks the stock **259** with score **36.44**. The observed close moved only from ₹827.50 to ₹821.30, which does not establish whether the rights issue needs a price adjustment. The notice's instrument identity and economic effect have not been independently verified; the new eligibility must not be treated as validated.

### 4. NULL-ISIN bonuses distort Fibonacci inputs — DEFECT

The two quarantined source notices are 1:1 bonuses, and the same known price ISIN is present before and after each ex-date. CONCORDBIO closes move ₹1,227.90 → ₹655.50 (ratio 0.534); TECHM ₹1,813.90 → ₹950.50 (ratio 0.524). Both are close to the 0.5 share factor. Quarantine is an appropriate review state, but publishing calculated levels from the unadjusted discontinuity is unsafe.

| Stock, snapshot date | Saved daily short swing high → staged | Saved 23.6% retracement → staged | Saved nearest support → staged |
|---|---:|---:|---:|
| CONCORDBIO, 4 Nov 2026 | 697.80 → **1,395.60** | 606.2728 → **1,255.7116** | 652.0364 → 561.2550 |
| TECHM, 30 Nov 2026 | 930.00 → **1,860.00** | 868.3070 → **1,736.6140** | 912.7195 → unavailable |

All 44 common-stock Fibonacci changes are these two symbols. Independent recomputation of swing-based retracement/extension prices agrees with the *staged anchors*, so the formulas are internally consistent; the adjustment input is the defect. Across staged Fibonacci rows, swing anchors changed 44 times, confirmation/availability dates 36, retracements 44, extensions 44, nearest reference 41, and confluence zones 44.

### 5. NR4/NR7 cross missing market sessions — DEFECT (pre-existing)

Using distinct full-market EQ dates as the session calendar, **256** staged `NR4=True` rows and **311** `NR7=True` rows span at least one missing market session; **115** symbols are affected. HFCL on 8 Dec 2026 is marked both NR4 and NR7 even though its four observed bars reach back to 1 Sep and the 4-bar window spans **65 market sessions**. The price file has no HFCL bars between 2 Sep and 7 Dec. Two affected HFCL rows (7–8 Dec) appear in the 34 staged ranking snapshots at ranks 167 and 189. This behavior is inherited from the indicator implementation, but it violates a consecutive-market-session interpretation of NR4/NR7 and can affect volatility setup scores.

## Formula, chronology, and structural checks

- **PASS:** Independently implemented SMA-seeded EMA20/50/200 and Wilder RSI14/ATR14 from raw, chronological bars. At 17 Dec 2026, all values, NR4 and NR7 matched staging for complete-history 3MINDIA and AIAENG and for ANGELONE's 198-bar post-ISIN segment. Example: 3MINDIA RSI14 **43.023926**, ATR14 **579.935866**; ANGELONE EMA200 unavailable as expected.
- **EXPECTED CHANGE:** For 19 changed stocks, an exact-ISIN corporate action becomes effective on the first later observed bar. Most are unresolved demerger notices, now flagged rather than silently skipped. Example: ALLCARGO's 18 Apr 2023 demerger is flagged on its next bar, 3 May 2023. BCG's 18 Aug 2021 bonus is applied on its next bar, 12 Oct 2021. Long gaps require separate source review.
- **PASS:** All 34 ranking summaries agree with staged Parquet counts. The latest Top 20 differs by ETERNAL entering and ANGELONE leaving; 19 names remain common. Latest scores differ for 23 stocks and factor scores for 24; 462 ranks move, mostly by cascade after eligibility changes. Score equals the sum of rounded factor contributions within 0.06 points for all ranked rows.
- **PASS:** All 14,106 staged Fibonacci rows satisfy `pivot_date ≤ confirmation_date ≤ available_date ≤ as-of date` where anchors exist. Independently recalculated level prices match the recorded bullish/bearish retracement and extension formulas; nearest support/resistance stays on the correct side of price; confluence centers lie within zone bounds. No staged last-bar date exceeds the snapshot date.
- **PASS:** Staged indicators contain no duplicate symbol-date rows; staged rankings and Fibonacci snapshots contain no duplicate symbol per date. No staged indicator date lacks a source EQ price, and the full-market EQ source has zero invalid OHLCV rows under basic positivity/range checks. The 34 ranking snapshots have no membership-as-of or date-alignment violations. Industry availability dates are no later than the configured five-day lag cutoff.
- **WARNING:** An ex-date alone does not prove when an action notice became publicly available. The stored action views lack a verified publication timestamp for each notice. The structural as-of checks above cannot fully establish historical information availability, especially for late or corrected notices.

## Per-stock changed-value ledger

The ledger below covers **every one of the 121 independently identified changed indicator symbols**. First differences divide into 70 ISIN resets, 30 mismatched-ISIN notices, 19 exact-ISIN notices applied on a later bar, and two quarantined NULL-ISIN notices. Ledger verdicts are **22 DEFECT**, **80 WARNING**, and **19 EXPECTED CHANGE**. Each row reports the first changed symbol-date and one representative old→staged indicator value, the observed first-change cause, whether it is expected, and ranking impact. It does not claim to list every changed indicator row; `data/phase93_staging/comparisons/indicator_by_symbol.csv` contains per-field counts. `Rank/score Δ dates` counts saved ranking dates with a changed overall rank or score, respectively; `latest` shows production → staging on 17 Dec 2026, or `—` when the stock is absent from that saved universe. The defect and warning rules in this ledger follow the source checks above.

| Symbol | First changed date | Old → staged value | First-change cause | Expected? | Verdict | Rank/score Δ dates; latest old → staged |
|---|---|---|---|---|---|---|
| 360ONE | 2023-03-02 | history_count: 28 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/0; 75→71 |
| ADANIPOWER | 2025-09-22 | history_count: 1218 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/32; 359→354 |
| AFFLE | 2021-10-08 | history_count: 325 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 34/1; 263→258 |
| AJANTPHARM | 2022-06-22 | ema20: 1,184.6845 → 1,719.1792 | bonus notice ISIN≠bar | No | DEFECT | 34/1; 217→211 |
| ALKYLAMINE | 2021-05-11 | ema20: 2,993.8426 → 6,963.9922 | split notice ISIN≠bar | No | DEFECT | 1/0; — |
| ALLCARGO | 2023-05-03 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 1/0; — |
| ANANTRAJ | 2020-10-20 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 33/0; 453→448 |
| ANGELONE | 2026-02-26 | history_count: 1068 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 34/33; 19→∅ |
| APLAPOLLO | 2020-12-16 | history_count: 242 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 34/1; 441→436 |
| ASTRAL | 2021-03-18 | ema20: 1,704.9896 → 2,218.8370 | bonus notice ISIN≠bar | No | DEFECT | 34/0; 356→351 |
| BAJAJFINSV | 2022-09-14 | history_count: 674 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 34/0; 219→213 |
| BAJFINANCE | 2025-06-16 | history_count: 1356 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/7; 155→150 |
| BBOX | 2022-05-17 | history_count: 112 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 31/0; 69→66 |
| BCG | 2021-10-12 | ema20: 34.4209 → 29.1719 | bonus on next bar | Yes | EXPECTED CHANGE | 1/0; — |
| BDL | 2024-05-24 | history_count: 1093 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 34/3; 169→164 |
| BEL | 2022-09-15 | ema20: 105.7820 → 296.1841 | bonus notice ISIN≠bar | No | DEFECT | 34/0; 107→103 |
| BEML | 2022-09-22 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 32/33; 46→43 |
| BERGEPAINT | 2023-09-22 | ema20: 608.8779 → 717.9049 | bonus notice ISIN≠bar | No | DEFECT | 34/0; 459→454 |
| BHARATRAS | 2025-12-12 | history_count: 1480 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 0/0; — |
| BLS | 2022-05-13 | ema20: 165.1957 → 314.7438 | bonus notice ISIN≠bar | No | DEFECT | 33/0; 102→98 |
| BORORENEW | 2020-03-23 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 1/0; — |
| BRITANNIA | 2021-05-25 | unresolved_action: True → False | bonus notice ISIN≠bar | Unverified | WARNING | 34/1; 321→315 |
| CAMS | 2025-12-05 | history_count: 1285 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 34/33; 177→175 |
| CANBK | 2024-05-15 | history_count: 1086 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 34/2; 283→278 |
| CESC | 2021-09-20 | history_count: 429 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 34/1; 251→246 |
| CGCL | 2023-02-17 | unresolved_action: True → False | rights notice ISIN≠bar | Unverified | WARNING | 34/1; 192→186 |
| COCHINSHIP | 2024-01-10 | history_count: 1002 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 34/0; 360→355 |
| COFORGE | 2025-06-04 | history_count: 1189 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 26/14; 41→37 |
| CONCOR | 2025-07-04 | ema20: 602.1214 → 738.3744 | bonus notice ISIN≠bar | No | DEFECT | 34/13; 458→453 |
| CONCORDBIO | 2026-11-04 | ema20: 650.3963 → 1,238.3640 | NULL-ISIN bonus quarantined | No | DEFECT | 33/30; 311→344 |
| CUPID | 2024-10-28 | history_count: 983 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 23/28; 37→44 |
| DBREALTY | 2025-08-01 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 0/0; — |
| DIXON | 2021-03-19 | history_count: 306 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 34/0; 348→342 |
| DRREDDY | 2024-10-28 | history_count: 1200 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/1; 114→109 |
| EASEMYTRIP | 2022-11-22 | history_count: 358 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 0/0; — |
| EICHERMOT | 2020-08-25 | history_count: 163 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 33/0; 71→68 |
| ELECON | 2024-07-19 | history_count: 1131 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/0; 333→327 |
| FINPIPE | 2021-04-19 | history_count: 324 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 1/0; — |
| GAEL | 2020-10-05 | history_count: 191 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 1/0; — |
| GHCL | 2023-04-24 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 0/0; — |
| GODFRYPHLP | 2025-09-16 | ema20: 3,480.9831 → 9,748.8539 | bonus notice ISIN≠bar | No | DEFECT | 34/0; 472→467 |
| GPIL | 2021-10-27 | history_count: 387 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 33/0; 410→405 |
| GRASIM | 2024-01-10 | unresolved_action: True → False | rights notice ISIN≠bar | Unverified | WARNING | 34/0; 188→182 |
| HAL | 2023-09-28 | history_count: 932 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 34/0; 47→42 |
| HDFCBANK | 2025-08-26 | ema20: 991.6753 → 1,890.6458 | bonus notice ISIN≠bar | No | DEFECT | 34/27; 113→134 |
| HERITGFOOD | 2023-01-20 | unresolved_action: True → False | rights notice ISIN≠bar | Unverified | WARNING | 0/0; — |
| HLEGLAS | 2022-10-19 | history_count: 411 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 1/0; — |
| IEX | 2021-12-03 | ema20: 252.7809 → 709.6285 | bonus notice ISIN≠bar | No | DEFECT | 34/1; 350→345 |
| IGL | 2025-01-31 | ema20: 198.3196 → 377.4202 | bonus notice ISIN≠bar | No | DEFECT | 34/18; 272→268 |
| IOLCP | 2025-03-11 | history_count: 1293 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 0/0; — |
| IPCALAB | 2022-01-11 | history_count: 507 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 33/1; 203→197 |
| IRB | 2023-02-22 | history_count: 785 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/18; 439→434 |
| IRCON | 2020-04-08 | history_count: 68 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 34/0; 281→276 |
| IRCTC | 2021-10-29 | history_count: 457 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 34/1; 373→368 |
| JAIBALAJI | 2025-01-17 | history_count: 847 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 0/0; — |
| JBCHEPHARM | 2023-09-18 | history_count: 925 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 1/0; — |
| JBMA | 2022-02-21 | ema20: 551.5723 → 1,305.2165 | split notice ISIN≠bar | No | DEFECT | 33/0; 461→456 |
| JINDALSAW | 2024-10-09 | history_count: 1187 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/6; 324→318 |
| JINDWORLD | 2025-02-28 | ema20: 75.6910 → 346.9503 | bonus notice ISIN≠bar | Unverified | WARNING | 0/0; — |
| JSWDULUX | 2026-10-22 | history_count: 131 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 0/0; — |
| JUBLFOOD | 2022-04-20 | history_count: 573 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 34/1; 288→283 |
| KANSAINER | 2023-07-04 | ema20: 300.7329 → 435.9041 | bonus notice ISIN≠bar | No | DEFECT | 1/0; — |
| KARURVYSYA | 2025-08-26 | ema20: 217.5731 → 256.9715 | bonus notice ISIN≠bar | No | DEFECT | 32/33; 322→317 |
| KIMS | 2024-09-13 | history_count: 799 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/0; 218→212 |
| KNRCON | 2021-02-03 | ema20: 187.3613 → 353.8465 | bonus notice ISIN≠bar | No | DEFECT | 1/0; — |
| KOTAKBANK | 2026-01-14 | history_count: 1502 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 34/33; 29→∅ |
| KPRMILL | 2021-09-24 | ema20: 415.4640 → 1,901.5102 | split notice ISIN≠bar | No | DEFECT | 30/1; 38→34 |
| KSB | 2024-07-25 | history_count: 1135 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/0; 386→381 |
| LAURUSLABS | 2020-09-30 | history_count: 189 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 20/0; 30→28 |
| M&MFIN | 2020-07-22 | unresolved_action: True → False | rights notice ISIN≠bar | Unverified | WARNING | 34/5; 413→408 |
| MAZDOCK | 2024-12-27 | history_count: 1046 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 34/0; 339→333 |
| MCX | 2026-01-02 | history_count: 1494 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 34/33; 31→∅ |
| NATCOPHARM | 2026-10-01 | unresolved_action: True → False | rights notice ISIN≠bar | Unverified | WARNING | 34/33; ∅→259 |
| NAUKRI | 2025-05-07 | history_count: 1328 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 34/28; 119→114 |
| NAVA | 2025-01-20 | history_count: 614 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/3; 358→353 |
| NAZARA | 2025-09-26 | history_count: 1060 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 1/0; — |
| NBCC | 2024-10-07 | ema20: 117.1187 → 170.1623 | bonus notice ISIN≠bar | No | DEFECT | 34/3; 422→417 |
| NESTLEIND | 2024-01-05 | history_count: 999 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 34/33; 269→264 |
| NEWGEN | 2024-02-12 | ema20: 1,029.2534 → 550.6839 | bonus on next bar | Yes | EXPECTED CHANGE | 0/0; — |
| NIITLTD | 2023-06-22 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 0/0; — |
| NUVAMA | 2025-12-26 | history_count: 550 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/33; 186→∅ |
| PCBL | 2022-04-12 | history_count: 61 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 33/0; 419→414 |
| PCJEWELLER | 2024-12-31 | history_count: 1100 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 0/0; — |
| PERSISTENT | 2024-03-28 | history_count: 1056 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 31/1; 110→106 |
| PGEL | 2024-07-10 | history_count: 988 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/1; 202→196 |
| QUESS | 2025-04-30 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 1/0; — |
| RAYMOND | 2024-07-26 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 0/0; — |
| REDINGTON | 2021-08-18 | ema20: 163.1228 → 310.5741 | bonus notice ISIN≠bar | No | DEFECT | 34/1; 284→279 |
| RKFORGE | 2022-03-15 | history_count: 550 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 29/0; 18→18 |
| SANOFI | 2024-06-28 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 1/0; — |
| SAPPHIRE | 2024-09-05 | history_count: 695 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 0/0; — |
| SARDAEN | 2023-08-04 | history_count: 833 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/0; 380→375 |
| SAREGAMA | 2022-04-27 | history_count: 391 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 1/1; — |
| SCHAEFFLER | 2022-02-09 | history_count: 527 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 34/1; 300→295 |
| SCI | 2023-04-19 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 34/0; 473→468 |
| SHILPAMED | 2025-10-03 | ema20: 405.0644 → 773.4669 | bonus notice ISIN≠bar | No | DEFECT | 1/0; — |
| SHOPERSTOP | 2020-11-19 | unresolved_action: True → False | rights notice ISIN≠bar | Unverified | WARNING | 0/0; — |
| SHRIRAMFIN | 2025-01-10 | history_count: 512 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/6; 347→341 |
| SIS | 2020-01-16 | history_count: 12 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 1/0; — |
| SKFINDIA | 2025-10-31 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 1/0; — |
| SOUTHBANK | 2024-02-27 | unresolved_action: True → False | rights notice ISIN≠bar | Unverified | WARNING | 0/0; — |
| SPLPETRO | 2023-01-06 | history_count: 148 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 0/0; — |
| STAR | 2024-12-20 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 1/0; — |
| STLTECH | 2025-05-09 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 1/0; ∅→∅ |
| SUVEN | 2020-02-03 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 0/0; — |
| TATAINVEST | 2025-10-14 | history_count: 1377 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 34/27; 299→294 |
| TATASTEEL | 2022-07-29 | history_count: 644 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 34/0; 451→446 |
| TDPOWERSYS | 2022-11-01 | history_count: 706 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 33/33; 264→∅ |
| TECHM | 2026-11-30 | ema20: 892.6910 → 1,694.8582 | NULL-ISIN bonus quarantined | No | DEFECT | 27/14; 72→475 |
| TRENT | 2026-06-04 | ema20: 2,793.0093 → 4,054.3901 | bonus notice ISIN≠bar | No | DEFECT | 34/33; 150→241 |
| TRIVENI | 2026-08-05 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 1/0; — |
| TTKPRESTIG | 2021-12-15 | history_count: 488 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 1/1; — |
| TVSMOTOR | 2025-08-25 | unresolved_action: True → False | bonus notice ISIN≠bar | Unverified | WARNING | 28/17; 125→120 |
| VAIBHAVGBL | 2021-05-10 | history_count: 338 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 1/0; — |
| VAKRANGEE | 2023-06-30 | unresolved_action: False → True | demerger on next bar | Yes | EXPECTED CHANGE | 1/0; — |
| VBL | 2023-06-15 | history_count: 860 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 33/3; 260→255 |
| VESUVIUS | 2025-06-10 | history_count: 1352 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 0/0; — |
| VINATIORGA | 2020-02-06 | history_count: 28 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 1/0; — |
| VTL | 2022-03-25 | history_count: 557 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 34/1; 248→243 |
| YESBANK | 2020-03-16 | history_count: 53 → 1 | ISIN reset | Policy yes; continuity unverified | WARNING | 34/0; 357→352 |
| ZYDUSWELL | 2025-09-18 | history_count: 1422 → 1 | ISIN reset (split notice) | Policy yes; continuity unverified | WARNING | 34/21; 409→404 |

## Evidence still required

1. Official or broker-validated old/new ISIN succession for split and bonus events, including the 38 same-day old-ISIN split transitions and 20 strongly corroborated mismatched-action events. Price ratios are evidence, not definitive proof of instrument identity.
2. Verification of the two NULL-ISIN 1:1 bonuses and an explicit policy for suppressing analytical levels while an adjustment remains unresolved.
3. Verification of NATCOPHARM's rights notice and whether the staged eligibility is economically and historically valid.
4. A market-session-based NR4/NR7 rule or a documented decision to redefine them as observed-stock-bar windows, plus the resulting ranking impact.
5. Notice publication/availability timestamps to rule out action-information look-ahead. The current ex-date-only filter cannot supply that proof.

**Audit conclusion:** the counts and file integrity checks pass, but the corporate-action and missing-session defects are material. No promotion recommendation is made.
