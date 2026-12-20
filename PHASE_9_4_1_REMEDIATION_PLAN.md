# Phase 9.4.1 — historical integrity remediation design

Investigation date: 19 December 2026. This is a read-only design review of [PHASE_9_4_INDEPENDENT_AUDIT.md](PHASE_9_4_INDEPENDENT_AUDIT.md), the integrated source, production DuckDB views, and Phase 9.3 staging outputs. No production or staging code, database record, indicator, ranking, or Fibonacci file was changed. The proposed rules below require approval and further source verification before implementation.

## Summary

The three defects share a **missing, explicit point-in-time market-event model**. Corporate-action identity, share-basis conversion, and expected exchange sessions are inferred independently in several consumers. An ISIN mismatch is currently treated as either a hard segment break or a reason to discard an action, while NR4/NR7 have no exchange-session input. A common dated, auditable source layer should resolve identity and session validity before any indicator, ranking, chart, or Fibonacci calculation. The formulas need not change.

The existing database provides useful but incomplete evidence: `symbol_history` has dated `(symbol, ISIN)` intervals, but no predecessor/successor key or verification status; `latest_actions` has ex-date, type, ratio, ISIN, source and raw notice text, but no verified publication timestamp or explicit successor ISIN. The NIFTY 50 index archive has **1,729 full-OHLC trading dates** from 1 Jan 2020 to 17 Dec 2026, exactly matching the distinct full-market EQ dates in the current database. That parity supports an observed-session calendar for this historical range. It does not independently certify every official holiday or future archive revision.

## 1. Corporate actions across ISIN transitions

### Root cause and affected files

`build_indicators.py:53–102` partitions every ISIN change into a fresh segment; `calculate_by_isin` then accepts actions only when `action.isin == segment.isin` and the ex-date lies inside that segment. `stock_ranking.py:28–58, 115–136` selects only the latest exact-ISIN segment, filters actions to the active ISIN, and can force recalculation. `ranking_quality.py` determines post-event warm-up and eligibility. `discovery_data.py` and `fibonacci_engine.py` independently repeat exact-ISIN action filtering. `phase93_migration.py` calls these functions. None consumes a verified predecessor-to-successor relationship.

`symbol_history` can identify a **same-ISIN rename** by nonoverlapping dated intervals: `CADILAHC` ended 4 Mar 2022 and `ZYDUSLIFE` began 7 Mar 2022 under `INE010B01027`; `CROMPGREAV` and `CGPOWER` similarly share `INE067A01029`. That is different from a **same-symbol ISIN change**, which may be a split, bonus, restructuring, or an unrelated security event. The present code bridges aliases only when the same ISIN and dated intervals agree, and only when the current segment lacks the configured warm-up. It never proves cross-ISIN continuity.

### Affected stocks and dates

- The Phase 9.4 audit found **87** split/bonus notice rows whose ISIN differs from the first post-ex-date price bar, covering **74** membership symbols. **70** have a close ratio within 15% of the stated share factor. These counts include notice rows, not necessarily unique economic events.
- Of those 87: **44** notice ISINs ended in `symbol_history` within seven days before the ex-date, **35** ended earlier than that, **6** are absent from that symbol's history, and **2** are NULL. The stale and absent groups are decisive reasons **not** to accept every same-symbol predecessor notice automatically.
- There are **79** observed ISIN transitions across 75 membership symbols. **45** transitions have a same-day relevant action; **38** have a same-day split notice whose ISIN matches the immediately preceding price ISIN.
- Latest eligibility losses all coincide with a same-day split and new price ISIN: `ANGELONE` 26 Feb 2026 (post-split 198 sessions), `KOTAKBANK` 14 Jan 2026 (228), `MCX` 2 Jan 2026 (236), `NUVAMA` 26 Dec 2025 (241), and `TDPOWERSYS` 24 Aug 2026 (79). Their observed close ratios are **0.099, 0.197, 0.202, 0.196, 0.508**, against stated share factors **0.1, 0.2, 0.2, 0.2, 0.5**. The KOTAKBANK and TDPOWERSYS notices refer to an older ISIN than the immediately preceding price segment.
- Same-symbol, stale-notice examples: BEL's 15 Sep 2022 bonus names an ISIN whose `symbol_history` interval ended in 2017; HDFCBANK's 26 Aug 2025 bonus names an ISIN whose interval ended in 2011. Both price moves corroborate the bonus factor. This is evidence of notice/ISIN inconsistency, **not** proof that an arbitrary stale-ISIN notice may be applied.
- `NATCOPHARM` gained rank 259 because a 1 Oct 2026 rights notice with an older ISIN was dropped. Its economic effect remains unverified. The full 121-symbol first-change ledger and dated values are in the Phase 9.4 audit.

### Safe correction rule

Introduce a **versioned, dated security-lineage decision** for each proposed transition, separate from raw `symbol_history`. A decision should record old/new ISIN, old/new symbol, ex-date/effective session, event type, factor, source notice ID/hash and URL, source publication/availability time if known, reviewer/evidence reference, verification status, and resolution version. Preserve the raw notice and raw bars unchanged.

1. **Same ISIN, renamed symbol:** allow price continuity only when dated symbol intervals do not ambiguously overlap and the as-of membership/symbol mapping is valid. No share conversion is implied by the rename.
2. **Different ISIN, same security after split/bonus:** permit predecessor action and history continuity only after the notice and successor mapping are verified. Strong candidates have a matching pre-event price ISIN, same-day transition, stated split/bonus factor, consistent price/volume behavior and dated source records. A stale or absent action ISIN requires explicit adjudication, even when the price ratio looks right.
3. **Unrelated, ambiguous, or unsupported transition:** keep the strict segment break. Do not transfer an action, indicator state, or old price history across it. An unverified rights/demerger event should remain unresolved and may suspend eligibility rather than silently becoming safe when its ISIN differs.
4. Map each approved action to one unique economic event ID and one effective exchange session: ex-date if a valid bar exists, otherwise the first subsequent *verified* session for that security. Never infer event identity solely from symbol text or a price jump. Do not apply an event twice when both a split and a duplicate notice describe the same conversion.
5. Use the same as-of lineage and action decisions in indicator ingestion, ranking, Fibonacci, stock charts, and historical simulations. Historical decisions must not incorporate a notice before its verified public availability.

### Regression tests

Cover a same-ISIN rename (`CADILAHC`→`ZYDUSLIFE`), a verified split transition (`ANGELONE`), a stale predecessor ISIN (BEL/HDFCBANK), an absent predecessor ISIN, overlapping aliases, an unrelated same-symbol new security, NULL-ISIN price bars, missing ex-date bars, duplicate notices, a verified factor, an unresolved rights action (`NATCOPHARM`), and historical as-of dates before/after both the event and notice availability. Assert old and successor histories are bridged **only** for approved lineage and that an event is applied once.

### Expected historical impact and risks

Reinstating verified continuity could restore some or all five currently lost eligible stocks and change the 121-symbol indicator differences, downstream scores, the latest Top 20, and many saved-date rankings. The exact count cannot be estimated safely without the missing lineage evidence. Incorrectly bridging a true security replacement would introduce a worse survivorship/identity error. Historical snapshot and indicator versions must remain separate; Phase 9.3 output must not be edited in place.

## 2. Fibonacci corporate-action consistency

### Root cause and affected files

`fibonacci_engine.py:242–275, 283–333` filters to exact-ISIN actions and excludes NULL-ISIN notices in both single-stock and batch paths. `_adjust` then retro-adjusts the selected raw history via `multi_timeframe.adjusted_bars`. `discovery_data.py:193–255` applies the same exclusion to chart bars. `build_indicators.py` quarantines NULL-ISIN actions before its **forward state adjustment**; `stock_ranking.py` filters actions before `ranking_quality.prepare_stock`. Thus consumers share the current exclusion decision but **do not share a single action-resolution record or a single comparable-price basis**.

### Affected stocks, bars, and dates

`CONCORDBIO` has a NULL-ISIN 1:1 bonus dated **4 Nov 2026**, with `INE338H01029` price bars on both sides; close changes ₹1,227.90→₹655.50 (ratio 0.534). All bars **before** the ex-date should be converted to the post-bonus share basis if the notice is verified. Excluding the action leaves earlier OHLC and reciprocal volume unconverted. Its staged EMA20 first differs on 4 Nov (saved 650.3963; staged 1,238.3640). Its **30** affected staged Fibonacci dates are 4 Nov–17 Dec 2026.

`TECHM` has a NULL-ISIN 1:1 bonus dated **30 Nov 2026**, with `INE669C01036` on both sides; close changes ₹1,813.90→₹950.50 (ratio 0.524). Its staged EMA20 first differs on 30 Nov (saved 892.6910; staged 1,694.8582). Its **14** affected Fibonacci dates are 30 Nov–17 Dec 2026. The Phase 9.4 audit found **44** changed common-stock Fibonacci rows in total; on the first affected dates, staged daily short swing highs are approximately double the saved ones (CONCORDBIO 1,395.60 versus 697.80; TECHM 1,860.00 versus 930.00).

### Proposed correction

Resolve the two notices through the verified action decision described above. If verified, apply the 0.5 price and 2× volume share-basis conversion **once** to every relevant pre-ex-date bar; use the same event in forward indicators and the same as-of basis in Fibonacci and charts. If still unverified, retain the quarantine but mark affected cross-event indicators, swing anchors, levels, ranking inputs and chart overlays **unavailable/unresolved** until enough post-event history exists. A warning next to a numerically distorted Fibonacci level is insufficient. Continue to show raw OHLCV with a clearly labeled unadjusted basis where useful; never fabricate adjusted bars.

Keep a single resolved-action provenance list per stock/as-of date. Indicator calculations may convert prior state forward at the event; Fibonacci and charting may retro-adjust earlier bars to the as-of share basis. Those algorithms should agree on the economically comparable series. Ranking must not apply a factor twice (additional finding below).

### Regression tests

For both bonus examples, verify pre-event OHLC ×0.5 and volume ×2, post-event values unchanged, indicator EMA/ATR continuity, identical chart/Fibonacci price basis, correctly dated pivots, and no future notice use. Compare a single-stock request with a full snapshot. Test an unresolved notice explicitly suppresses cross-event levels rather than emitting distorted ones. Test a split and bonus with missing ex-date bars and confirm one conversion at the first eligible post-event bar. Include bullish/bearish Fibonacci level arithmetic to ensure the formulas themselves remain unchanged.

### Expected historical impact and risks

At least the **44** common-stock Fibonacci results and the two stocks' post-event indicators may change again; ranking scores or eligibility can also move. If a notice is not independently verified, affected research coverage may decrease instead of showing false precision. Ex-date publication timing and the exact price basis of each upstream OHLCV source must be recorded. Official notice evidence and source adjustment methodology are still required.

## 3. NR4/NR7 consecutive exchange sessions

### Root cause and affected files

`indicators.py:23–116` stores the last four/seven *observed valid stock bars* in `ranges`. It has no exchange-calendar input. A missing stock bar therefore disappears from the deque and the next available row is treated as adjacent; weekends, holidays, suspensions and missing-source records are not distinguished. `build_indicators.py` and `phase93_migration.py` feed sorted stock rows without expected session IDs. `stock_ranking.py`, `ranking_quality.py`, and the factor engine consume these flags. Fibonacci separately has `_market_sessions` and detects missing-session gaps, but that calendar is not shared with indicators.

### Affected stocks and dates

The independent audit found **256** staged true NR4 rows and **311** true NR7 rows crossing at least one missing full-market session, across **115** symbols. `HFCL` on **7–8 Dec 2026** is true for both despite a break from 2 Sep to 7 Dec; its four-bar window spans **65** observed market sessions. Those two rows appear in staged saved-date rankings at ranks 167 and 189. `MTARTECH` on **21–23 Oct 2026** and `VALIANTORG` on **23–25 Sep 2026** are further examples. The appendix lists all 115 symbols, first/last affected dates, and counts.

### Proposed correction

Use a dated, verified **exchange session ID** sequence rather than calendar-day arithmetic or the previous stock row. For the current 2020–2026 data, NIFTY 50 archive dates and distinct full-market EQ dates agree exactly on 1,729 dates; reconcile these against an official NSE session/holiday record before treating the sequence as authoritative. Include legitimate special sessions. A weekend or official holiday is absent from the session sequence and therefore does not break continuity.

For each stock, a valid bar must map to an expected exchange session. `NR4` requires the current bar and three immediately preceding valid stock bars with session IDs `s, s−1, s−2, s−3`; `NR7` analogously requires `s…s−6`. An absent expected stock bar, invalid OHLCV, unresolved identity break, or unverified session-calendar gap yields **unavailable (`None`)** until four/seven consecutive valid sessions are rebuilt. Do not fill a missing bar or silently use an older stock row. Compute the contraction only after continuity is proven, then compare the current high–low range with the minimum range in that exact window (ties permitted, matching the existing `<=` rule). Do not change EMA/RSI/ATR gap policy as a side effect without a separate decision.

### Regression tests

Include a normal four- and seven-session sequence, a weekend, a known official holiday, a special trading session, a one-session missing stock bar, a long suspension like HFCL, an invalid bar, and an ISIN reset. Assert `None` during re-warm-up, correct ties, no zero/interpolated bars, and no reference to future calendar dates. Compare implementation against an independent session-index calculation on real HFCL/MTARTECH samples. Test an incomplete or disagreeing NIFTY 50 versus full-market calendar fails visibly rather than guessing.

### Expected historical impact and risks

The cited **256 NR4 / 311 NR7** true rows are candidates to become unavailable; the exact total of all flags affected by re-warm-up may be larger. Sector and stock ranks can change where these flags contribute to volatility structure; two HFCL saved ranking rows are already known. The correction must be versioned and recomputed into new staging outputs. An exchange calendar inferred from an incomplete index file could incorrectly suppress valid signals, so official holiday/special-session reconciliation is a required evidence gate.

## Additional consistency finding: ranking recomputation can apply a factor twice

This was exposed while comparing the three engines. `ranking_quality.py:26–40` first calls `adjusted_bars(clean, later_actions)`, which converts earlier bars to the latest share basis. In the forced-recompute branch it then passes those **already adjusted** bars and the **same action events** to `indicators.calculate`, which scales indicator state again at the event. A 21-bar 2:1 split example yields EMA20 **50.00** from raw bars plus one action, **50.00** from adjusted bars with no event, but **27.38095** from adjusted bars plus the action. This is a separate **DEFECT** in the ranking recomputation path; the Fibonacci engine only retro-adjusts once. On actual latest-date data, RELIANCE's recomputed EMA200 is **1,315.948534** versus stored **1,316.011744**; the difference has decayed but is measurable. Historical dates nearer an event may differ more.

The safe design is to choose **one** basis for recomputation: raw bars with dated action events, or fully adjusted bars without replaying events. Add tests comparing both methods through split/bonus dates, after an unresolved-event cut, and over long EMA200 warm-up; assert ranking indicator fields agree with the staged indicator engine within numerical tolerance. Quantify score and eligibility effects in a later isolated rebuild. This finding should be resolved alongside, not hidden behind, the three requested fixes.

## Shared decision gates and order of work

1. Gather verified notice and ISIN-successor evidence for the 87 mismatched split/bonus rows, prioritizing the five eligibility losses, 20 strong first-difference cases, CONCORDBIO and TECHM, and NATCOPHARM's rights issue. Preserve explicit `verified`, `unresolved`, and `rejected` decisions with as-of availability.
2. Design one central identity/action resolver and one exchange-session sequence. Make all consumers use them; keep raw source records immutable. Specify the current price/share basis and a visible unresolved state in every output.
3. Correct the double-adjustment path and implement focused regression tests before any data migration. Reconcile independent indicator and Fibonacci examples.
4. Only after evidence and tests pass, calculate a **new versioned staging** set of indicators, rankings, charts/Fibonacci outputs and comparisons. Preserve every Phase 9.3 and production snapshot byte-for-byte; do not switch the dashboard without a separate decision.

No implementation or data promotion was performed in this phase.

## Appendix — stocks with NR4/NR7 flags crossing missing exchange sessions

Counts are affected **true** flags in Phase 9.3 staged indicators; dates are first and last such rows for each symbol. This is an investigation list, not a corrected signal set.

| Symbol | First affected | Last affected | NR4 rows | NR7 rows |
|---|---|---|---:|---:|
| ADANIGREEN | 2021-09-20 | 2021-09-20 | 0 | 1 |
| ADANIPOWER | 2021-09-20 | 2024-03-21 | 4 | 5 |
| AFFLE | 2020-05-27 | 2021-09-16 | 3 | 6 |
| ALLCARGO | 2023-05-04 | 2025-12-02 | 3 | 2 |
| ALOKINDS | 2023-03-03 | 2024-04-25 | 3 | 3 |
| ANANTRAJ | 2020-10-21 | 2021-12-06 | 1 | 4 |
| ATGL | 2021-09-13 | 2022-03-03 | 3 | 2 |
| AWL | 2022-08-16 | 2022-08-16 | 1 | 1 |
| BAJAJELEC | 2023-10-03 | 2023-10-09 | 1 | 4 |
| BBOX | 2024-02-02 | 2025-09-12 | 4 | 4 |
| BCG | 2021-10-14 | 2026-05-21 | 12 | 14 |
| BEML | 2022-09-28 | 2022-09-28 | 0 | 1 |
| BLS | 2022-01-17 | 2022-01-17 | 1 | 0 |
| BORORENEW | 2020-03-25 | 2025-03-27 | 4 | 3 |
| CDSL | 2021-10-26 | 2021-11-01 | 2 | 3 |
| CGPOWER | 2020-09-15 | 2021-09-15 | 3 | 1 |
| COCHINSHIP | 2025-01-03 | 2025-01-03 | 0 | 1 |
| DBCORP | 2024-05-13 | 2024-05-18 | 2 | 3 |
| DBREALTY | 2021-04-30 | 2026-08-13 | 10 | 14 |
| DCAL | 2025-09-11 | 2025-09-16 | 1 | 2 |
| DEEPAKFERT | 2021-09-20 | 2021-09-23 | 2 | 3 |
| DHANI | 2023-11-07 | 2023-11-08 | 2 | 2 |
| DISHTV | 2022-01-07 | 2026-08-13 | 2 | 4 |
| DMART | 2020-05-27 | 2020-06-01 | 1 | 1 |
| EASEMYTRIP | 2022-01-06 | 2022-01-06 | 1 | 1 |
| ECLERX | 2021-09-22 | 2021-09-27 | 1 | 2 |
| EDELWEISS | 2023-06-16 | 2023-06-20 | 3 | 2 |
| FCONSUMER | 2022-12-06 | 2022-12-13 | 2 | 2 |
| FLFL | 2022-11-28 | 2023-03-02 | 1 | 2 |
| FLUOROCHEM | 2022-05-17 | 2022-05-17 | 1 | 1 |
| FSC | 2021-07-20 | 2021-07-23 | 3 | 1 |
| GALLANTT | 2022-09-06 | 2024-12-18 | 3 | 1 |
| GAYAPROJ | 2026-09-03 | 2026-09-07 | 0 | 2 |
| GEPIL | 2024-10-08 | 2024-10-15 | 2 | 3 |
| GHCL | 2023-04-25 | 2023-05-02 | 2 | 2 |
| GPIL | 2021-09-27 | 2021-10-04 | 2 | 3 |
| GRAVITA | 2022-06-21 | 2022-06-24 | 2 | 2 |
| GREENPANEL | 2021-09-27 | 2021-09-27 | 1 | 0 |
| HAPPSTMNDS | 2021-12-29 | 2022-02-04 | 1 | 3 |
| HATHWAY | 2020-11-09 | 2020-11-13 | 2 | 4 |
| HEMIPROP | 2021-04-29 | 2021-04-30 | 1 | 2 |
| HFCL | 2021-10-11 | 2026-12-08 | 3 | 2 |
| HIMATSEIDE | 2021-10-26 | 2021-10-27 | 2 | 2 |
| HSCL | 2024-04-16 | 2024-05-02 | 4 | 3 |
| IBULISL | 2020-08-19 | 2020-08-19 | 1 | 1 |
| IIFL | 2021-09-13 | 2021-11-01 | 1 | 1 |
| INDOSTAR | 2024-03-15 | 2024-03-15 | 0 | 1 |
| INFIBEAM | 2020-12-28 | 2024-09-30 | 4 | 4 |
| ITI | 2025-04-15 | 2025-04-15 | 1 | 1 |
| JAIBALAJI | 2020-05-27 | 2026-08-12 | 6 | 5 |
| JINDWORLD | 2022-07-25 | 2022-08-01 | 2 | 4 |
| JPPOWER | 2020-05-29 | 2024-05-18 | 2 | 4 |
| JSWENERGY | 2022-04-25 | 2022-05-02 | 1 | 1 |
| JSWHL | 2025-08-04 | 2025-08-05 | 2 | 0 |
| KENNAMET | 2026-04-20 | 2026-04-20 | 1 | 0 |
| KIRLFER | 2026-04-22 | 2026-04-22 | 1 | 1 |
| KIRLOSBROS | 2021-09-13 | 2021-11-01 | 3 | 4 |
| LATENTVIEW | 2024-07-18 | 2024-07-24 | 1 | 1 |
| MAHSCOOTER | 2025-11-19 | 2025-11-19 | 1 | 0 |
| MMTC | 2025-06-26 | 2025-06-27 | 0 | 2 |
| MTARTECH | 2026-10-21 | 2026-10-23 | 2 | 2 |
| NAZARA | 2022-01-05 | 2022-01-06 | 2 | 2 |
| NETWORK18 | 2024-04-23 | 2024-04-23 | 1 | 1 |
| NEWGEN | 2021-10-11 | 2021-10-13 | 3 | 2 |
| NIITLTD | 2023-06-22 | 2023-06-30 | 3 | 6 |
| OLAELEC | 2025-12-02 | 2025-12-05 | 1 | 2 |
| OMAXE | 2024-10-08 | 2024-10-09 | 2 | 1 |
| PCJEWELLER | 2020-05-29 | 2020-06-02 | 1 | 1 |
| PFOCUS | 2021-07-20 | 2026-07-22 | 4 | 4 |
| PGEL | 2020-11-12 | 2022-09-16 | 2 | 3 |
| PNBHOUSING | 2021-09-13 | 2021-09-15 | 2 | 0 |
| POONAWALLA | 2021-09-29 | 2021-09-29 | 1 | 0 |
| PRAJIND | 2021-09-13 | 2021-12-24 | 2 | 3 |
| PTC | 2022-12-28 | 2022-12-28 | 1 | 1 |
| PTCIL | 2024-10-08 | 2024-10-11 | 1 | 1 |
| QUESS | 2025-04-30 | 2025-05-06 | 1 | 1 |
| RAYMOND | 2024-07-29 | 2025-06-03 | 4 | 7 |
| RELCAPITAL | 2021-02-03 | 2022-01-07 | 4 | 3 |
| RELINFRA | 2020-06-03 | 2025-01-03 | 7 | 10 |
| RENUKA | 2021-10-14 | 2021-10-14 | 1 | 0 |
| RPOWER | 2021-02-04 | 2025-09-15 | 7 | 9 |
| SADBHAV | 2023-02-28 | 2026-06-03 | 11 | 16 |
| SAGILITY | 2025-03-06 | 2025-03-06 | 0 | 1 |
| SANOFI | 2024-07-01 | 2024-07-05 | 2 | 3 |
| SARDAEN | 2021-09-20 | 2021-09-23 | 2 | 3 |
| SAREGAMA | 2023-08-11 | 2023-08-17 | 1 | 2 |
| SCHNEIDER | 2024-05-18 | 2026-05-21 | 3 | 4 |
| SCI | 2023-04-19 | 2023-04-24 | 3 | 3 |
| SEQUENT | 2024-12-31 | 2024-12-31 | 1 | 1 |
| SHILPAMED | 2025-09-10 | 2025-09-12 | 2 | 3 |
| SHRIPISTON | 2023-11-07 | 2023-11-07 | 1 | 0 |
| SKFINDIA | 2025-10-31 | 2025-11-03 | 2 | 1 |
| SOLARA | 2024-10-10 | 2024-10-10 | 1 | 1 |
| SPANDANA | 2022-12-06 | 2022-12-07 | 2 | 2 |
| SPARC | 2024-04-23 | 2024-04-30 | 2 | 4 |
| STAR | 2024-12-23 | 2024-12-26 | 2 | 3 |
| SUPPETRO | 2021-09-15 | 2021-09-15 | 1 | 1 |
| SUVEN | 2020-02-03 | 2025-09-11 | 6 | 6 |
| SUZLON | 2024-04-24 | 2024-04-24 | 1 | 1 |
| SWSOLAR | 2023-11-08 | 2023-11-13 | 2 | 1 |
| TAKE | 2023-11-07 | 2026-07-22 | 4 | 5 |
| TANLA | 2020-12-22 | 2021-10-01 | 3 | 3 |
| TATAINVEST | 2024-06-07 | 2024-06-10 | 0 | 2 |
| TATASTLLP | 2021-09-15 | 2021-09-15 | 1 | 0 |
| TECHNOE | 2024-09-09 | 2024-09-12 | 1 | 2 |
| TEJASNET | 2021-09-28 | 2021-10-01 | 1 | 1 |
| TRIDENT | 2022-05-02 | 2022-05-02 | 0 | 1 |
| TRIVENI | 2026-08-06 | 2026-08-12 | 2 | 4 |
| TTML | 2020-06-01 | 2025-09-10 | 6 | 7 |
| TV18BRDCST | 2024-04-23 | 2024-04-26 | 2 | 3 |
| TVSSCS | 2026-05-19 | 2026-05-19 | 1 | 1 |
| VAKRANGEE | 2023-06-30 | 2023-07-05 | 3 | 4 |
| VALIANTORG | 2025-11-03 | 2026-09-25 | 3 | 5 |
| WOCKPHARMA | 2024-10-11 | 2024-10-14 | 0 | 2 |
| ZENTEC | 2023-11-23 | 2024-02-14 | 3 | 2 |

## Appendix — mismatched split/bonus notice candidates

These are the 87 relevant notice rows whose ISIN differs from the first EQ price bar on or after the ex-date. `Prior ≤7d` means the notice ISIN's dated symbol-history interval ended at most seven calendar days earlier; `Stale >7d` and `Absent` need explicit source adjudication. `NULL` has no notice ISIN. A close ratio near a share factor is corroborating evidence only. Duplicate rows on one date can represent distinct source notices or event types and must be deduplicated by verified economic event ID before adjustment.

| Symbol | Ex-date | Action | Notice ISIN | Price ISIN | History relation |
|---|---|---|---|---|---|
| 360ONE | 2023-03-02 | bonus | INE466L01020 | INE466L01038 | Prior ≤7d |
| 360ONE | 2023-03-02 | split | INE466L01020 | INE466L01038 | Prior ≤7d |
| ADANIPOWER | 2025-09-22 | split | INE814H01011 | INE814H01029 | Prior ≤7d |
| AJANTPHARM | 2022-06-22 | bonus | INE031B01015 | INE031B01049 | Stale >7d |
| ALKYLAMINE | 2021-05-11 | split | INE150B01013 | INE150B01021 | Stale >7d |
| ANGELONE | 2026-02-26 | split | INE732I01013 | INE732I01021 | Prior ≤7d |
| APLAPOLLO | 2021-09-16 | bonus | INE702C01019 | INE702C01027 | Stale >7d |
| ASTRAL | 2021-03-18 | bonus | INE006I01012 | INE006I01046 | Absent |
| ASTRAL | 2023-03-14 | bonus | INE006I01012 | INE006I01046 | Absent |
| BAJFINANCE | 2025-06-16 | bonus | INE296A01016 | INE296A01032 | Stale >7d |
| BAJFINANCE | 2025-06-16 | split | INE296A01016 | INE296A01032 | Stale >7d |
| BDL | 2024-05-24 | split | INE171Z01018 | INE171Z01026 | Prior ≤7d |
| BEL | 2022-09-15 | bonus | INE263A01016 | INE263A01024 | Stale >7d |
| BEML | 2025-11-03 | split | INE258A01016 | INE258A01024 | Prior ≤7d |
| BERGEPAINT | 2023-09-22 | bonus | INE463A01020 | INE463A01038 | Stale >7d |
| BHARATRAS | 2025-12-12 | bonus | INE838B01013 | INE838B01021 | Prior ≤7d |
| BHARATRAS | 2025-12-12 | split | INE838B01013 | INE838B01021 | Prior ≤7d |
| BLS | 2022-05-13 | bonus | INE153T01019 | INE153T01027 | Stale >7d |
| BLS | 2022-12-08 | bonus | INE153T01019 | INE153T01027 | Stale >7d |
| BRITANNIA | 2021-05-25 | bonus | INE216A01014 | INE216A01030 | Absent |
| CAMS | 2025-12-05 | split | INE596I01012 | INE596I01020 | Prior ≤7d |
| CANBK | 2024-05-15 | split | INE476A01014 | INE476A01022 | Prior ≤7d |
| CGCL | 2024-03-05 | bonus | INE180C01018 | INE180C01042 | Stale >7d |
| CGCL | 2024-03-05 | split | INE180C01018 | INE180C01042 | Stale >7d |
| COCHINSHIP | 2024-01-10 | split | INE704P01017 | INE704P01025 | Prior ≤7d |
| COFORGE | 2025-06-04 | split | INE591G01017 | INE591G01025 | Prior ≤7d |
| CONCOR | 2025-07-04 | bonus | INE111A01017 | INE111A01025 | Stale >7d |
| CONCORDBIO | 2026-11-04 | bonus | NULL | INE338H01029 | NULL |
| CUPID | 2024-04-04 | bonus | INE509F01011 | INE509F01029 | Prior ≤7d |
| CUPID | 2024-04-04 | split | INE509F01011 | INE509F01029 | Prior ≤7d |
| CUPID | 2026-03-09 | bonus | INE509F01011 | INE509F01029 | Stale >7d |
| DRREDDY | 2024-10-28 | split | INE089A01023 | INE089A01031 | Prior ≤7d |
| EASEMYTRIP | 2024-11-29 | bonus | INE07O001018 | INE07O001026 | Stale >7d |
| ELECON | 2024-07-19 | split | INE205B01023 | INE205B01031 | Prior ≤7d |
| GAEL | 2024-03-15 | bonus | INE036B01022 | INE036B01030 | Stale >7d |
| GODFRYPHLP | 2025-09-16 | bonus | INE260B01010 | INE260B01028 | Stale >7d |
| GPIL | 2024-10-04 | split | INE177H01013 | INE177H01039 | Stale >7d |
| HAL | 2023-09-28 | split | INE066F01012 | INE066F01020 | Prior ≤7d |
| HDFCBANK | 2025-08-26 | bonus | INE040A01018 | INE040A01034 | Stale >7d |
| IEX | 2021-12-03 | bonus | INE022Q01012 | INE022Q01020 | Stale >7d |
| IGL | 2025-01-31 | bonus | INE203G01019 | INE203G01027 | Stale >7d |
| IOLCP | 2025-03-11 | split | INE485C01011 | INE485C01029 | Prior ≤7d |
| IRB | 2023-02-22 | split | INE821I01014 | INE821I01022 | Prior ≤7d |
| IRB | 2026-03-30 | bonus | INE821I01014 | INE821I01022 | Stale >7d |
| IRCON | 2021-05-20 | bonus | INE962Y01013 | INE962Y01021 | Stale >7d |
| JAIBALAJI | 2025-01-17 | split | INE091G01018 | INE091G01026 | Prior ≤7d |
| JBCHEPHARM | 2023-09-18 | split | INE572A01028 | INE572A01036 | Prior ≤7d |
| JBMA | 2022-02-21 | split | INE927D01010 | INE927D01028 | Stale >7d |
| JBMA | 2025-01-31 | split | INE927D01010 | INE927D01051 | Stale >7d |
| JINDALSAW | 2024-10-09 | split | INE324A01024 | INE324A01032 | Prior ≤7d |
| JINDWORLD | 2025-02-28 | bonus | INE247D01013 | INE247D01039 | Stale >7d |
| JSWDULUX | 2026-10-22 | split | INE133A01011 | INE133A01029 | Prior ≤7d |
| KANSAINER | 2023-07-04 | bonus | INE531A01016 | INE531A01024 | Stale >7d |
| KARURVYSYA | 2025-08-26 | bonus | INE036D01010 | INE036D01028 | Stale >7d |
| KIMS | 2024-09-13 | split | INE967H01017 | INE967H01025 | Prior ≤7d |
| KNRCON | 2021-02-03 | bonus | INE634I01011 | INE634I01029 | Stale >7d |
| KOTAKBANK | 2026-01-14 | split | INE237A01010 | INE237A01036 | Absent |
| KPRMILL | 2021-09-24 | split | INE930H01015 | INE930H01023 | Stale >7d |
| KSB | 2024-07-25 | split | INE999A01015 | INE999A01023 | Prior ≤7d |
| MAZDOCK | 2024-12-27 | split | INE249Z01012 | INE249Z01020 | Prior ≤7d |
| MCX | 2026-01-02 | split | INE745G01035 | INE745G01043 | Prior ≤7d |
| NAUKRI | 2025-05-07 | split | INE663F01024 | INE663F01032 | Prior ≤7d |
| NAVA | 2025-01-20 | split | INE725A01022 | INE725A01030 | Prior ≤7d |
| NAZARA | 2025-09-26 | bonus | INE418L01021 | INE418L01047 | Prior ≤7d |
| NAZARA | 2025-09-26 | split | INE418L01021 | INE418L01047 | Prior ≤7d |
| NBCC | 2024-10-07 | bonus | INE095N01015 | INE095N01031 | Stale >7d |
| NESTLEIND | 2024-01-05 | split | INE239A01016 | INE239A01024 | Prior ≤7d |
| NESTLEIND | 2025-08-08 | bonus | INE239A01016 | INE239A01024 | Stale >7d |
| NUVAMA | 2025-12-26 | split | INE531F01015 | INE531F01023 | Prior ≤7d |
| PCJEWELLER | 2024-12-16 | split | INE785M01013 | INE785M01021 | Prior ≤7d |
| PERSISTENT | 2024-03-28 | split | INE262H01013 | INE262H01021 | Prior ≤7d |
| PGEL | 2024-07-10 | split | INE457L01011 | INE457L01029 | Prior ≤7d |
| REDINGTON | 2021-08-18 | bonus | INE891D01018 | INE891D01026 | Absent |
| SAPPHIRE | 2024-09-05 | split | INE806T01012 | INE806T01020 | Prior ≤7d |
| SARDAEN | 2023-08-04 | split | INE385C01013 | INE385C01021 | Prior ≤7d |
| SHILPAMED | 2025-10-03 | bonus | INE790G01023 | INE790G01031 | Stale >7d |
| SHRIRAMFIN | 2025-01-10 | split | INE721A01013 | INE721A01047 | Prior ≤7d |
| SPLPETRO | 2023-01-06 | split | INE663A01025 | INE663A01033 | Prior ≤7d |
| TATAINVEST | 2025-10-14 | split | INE672A01018 | INE672A01026 | Prior ≤7d |
| TDPOWERSYS | 2026-08-24 | split | INE419M01019 | INE419M01035 | Stale >7d |
| TECHM | 2026-11-30 | bonus | NULL | INE669C01036 | NULL |
| TRENT | 2026-06-04 | bonus | INE849A01012 | INE849A01020 | Stale >7d |
| TVSMOTOR | 2025-08-25 | bonus | INE494B01015 | INE494B01023 | Absent |
| VBL | 2023-06-15 | split | INE200M01013 | INE200M01021 | Prior ≤7d |
| VBL | 2024-09-12 | split | INE200M01013 | INE200M01039 | Stale >7d |
| VESUVIUS | 2025-06-10 | split | INE386A01015 | INE386A01023 | Prior ≤7d |
| ZYDUSWELL | 2025-09-18 | split | INE768C01010 | INE768C01028 | Prior ≤7d |
