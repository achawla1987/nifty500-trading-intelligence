# Phase 9.4.3 independent Market Integrity code audit

## Executive verdict — **FAIL**

The five modules are isolated from production calculations, so these defects have **not** changed current rankings or historical files. They are not safe as the decision layer of a DuckDB adapter or calculation engine yet. In-memory counterexamples show wrong-security corporate actions being approved, decision outcomes changing with input order, impossible identity continuity being marked verified, historical information leakage, and blocking issues being reported as normal calculations. A read-only adapter **schema mapping design** can proceed, but do not connect it to these resolver outputs until the high-severity corrections and tests below pass.

This audit read all five implementation modules, the six `AI_CONTROL` documents, [Phase 9.4.3 implementation report](PHASE_9_4_3_IMPLEMENTATION_REPORT.md), the 31 new tests, and the authoritative [Phase 9.4.2B contract review](PHASE_9_4_2B_CONTRACT_REVIEW.md) and [interface specification](PHASE_9_4_2A_INTERFACE_SPEC.md). Suspected failures were reproduced with `python -B` and in-memory synthetic fixtures. **No real NSE identity or action has been adjudicated.** No implementation, test, DuckDB, Parquet, CSV or staging file was modified; this report is the only audit output.

## Confirmed defects

### 1. Cross-security notice can apply a split or bonus — **Critical**

**Location:** `corporate_action_resolver.py:98–110` (`group_notice_candidates`), `:122–131` (`_identity_allows`), `:153–203` (`resolve_actions`). The group accepts a notice if either its symbol **or** ISIN matches the identity chain. `_identity_allows` validates only the decision's predecessor/successor fields, never the **raw notice** symbol/ISIN against those fields. For same-ISIN decisions, it returns true at line 127–128 without checking a dated transition or notice instrument.

**Reproduction:** A verified `ACME OLD→NEW` identity chain and a 2:1 split decision for OLD→NEW were supplied. A notice with `raw_symbol=ACME, raw_isin=UNRELATED` was accepted as `event-1`; changing it to `raw_symbol=OTHER, raw_isin=OLD` also accepted it. The first case adjusted ACME's pre-event close **100→50** and volume **100→200**, although the notice explicitly named a different ISIN. These are synthetic fixtures demonstrating a logic path, not claims about an actual NSE notice.

**Impact:** A wrong split/bonus factor can corrupt OHLCV, EMA/ATR/RSI, NR flags, relative volume, ranking eligibility and Fibonacci levels. This is directly relevant to the 87 mismatch rows and the two NULL-ISIN bonuses, which must remain unresolved without specific evidence.

**Minimal correction:** Bind each notice in an approved economic event to its reviewed instrument identity and dated action scope. Require explicit adjudication of NULL/stale/foreign notice ISINs; a decision matching the active chain is insufficient. Do not merge notices across incompatible instrument identities by symbol/date/type alone. Add wrong-symbol, wrong-ISIN and mixed-ISIN duplicate tests.

### 2. Duplicate decisions with one event ID are silently overwritten — **Critical**

**Location:** `corporate_action_resolver.py:143–163`. `{d.economic_event_id: d ...}` overwrites conflicting decisions that share an ID. The later `seen_events` check at lines 196–198 cannot detect a duplicate already collapsed in this dictionary.

**Reproduction:** Two decisions for `notice-1`, same `economic_event_id=event-1`, one `VERIFIED` and one `REJECTED`, were passed in opposite orders. `[VERIFIED, REJECTED]` produced **0 applicable, 1 rejected**; `[REJECTED, VERIFIED]` produced **1 applicable, 0 rejected**. No conflict issue was emitted.

**Impact:** Input ordering can change whether a factor is applied, making runs nonreproducible and potentially changing every downstream price/indicator/rank after that event.

**Minimal correction:** Reject duplicate decision IDs with nonidentical content before building a lookup, or return a blocking conflict. Also reject one notice linked to multiple economic event IDs unless an explicit supersession/version rule resolves it. Test both input orders.

### 3. Verified ISIN bridge ignores transition-date validity — **High**

**Location:** `security_identity.py:193–225`. The resolver checks whether predecessor and successor `(symbol, ISIN)` pairs appear **anywhere** in historical intervals, then traverses a verified link. It never checks that the predecessor was valid immediately before, or the successor valid on, `effective_session`; it does not reject temporal overlap or reversal for cross-ISIN links.

**Reproduction:** A verified OLD→NEW transition effective **8 Jan 2025** was supplied with NEW valid from 8 Jan and OLD valid only **9 Jan–10 Jan**. At as-of 10 Jan the resolver returned `status=verified`, included both intervals and emitted **no issue**, even though the predecessor did not exist at the claimed transition and overlapped the successor afterward.

**Impact:** Bars of an unrelated/reused security can enter a supposedly continuous history, affecting warm-up, actions, indicators, eligibility and swing anchors. A verified decision record alone does not cure inconsistent dated source intervals.

**Minimal correction:** Validate predecessor/successor intervals against the decision's effective session, chronology, overlap and any gap. When source intervals disagree with approved lineage, fail closed with a dated issue; do not silently bridge. Test predecessor-after-transition, successor-before-transition, overlap, gap and multi-step succession. `validate_identity_chain` (`security_identity.py:262–275`) receives only `(date, ISIN)` and cannot check bar **symbol**; either expand that contract or ensure all callers use the full symbol/ISIN/date check in `market_context.py:84–87`.

### 4. Historical known-at controls can admit future information — **High**

**Location:** `security_identity.py:89–96,172–175,193–204`; `corporate_action_resolver.py:138–141,169–176`; `market_context.py:77–82,100–109`. `MarketRequest` allows `AS_KNOWN` with `known_at` after the historical as-of session. Resolvers compare decision `available_at` with `known_at`, but not the publication times of their **supporting evidence** or symbol intervals. The context date-caps bars yet does not check each bar's source availability timestamp.

**Reproduction:** An as-of **9 Jan** request with `known_at=10 Jan` approved an identity decision first available on 10 Jan. Separately, a decision marked available on 7 Jan but backed by evidence published on **12 Jan** was approved on 9 Jan; the equivalent action decision was applied. A 7 Jan stock bar whose source `published_at=10 Jan` also entered a 9 Jan context. These examples violate the as-known meaning, even though no future bar *date* is present.

**Impact:** Historical simulations may use later corrected notices, identity mappings or source bars and overstate signal quality. This is a point-in-time data defect, not merely a missing warning.

**Minimal correction:** For `AS_KNOWN`, define and enforce the session's permitted information cutoff, including time-zone/after-close rules. Require decision availability **and all evidence/source availability** to be no later than that cutoff. If publication metadata is absent, return unresolved rather than backdating knowledge. Add tests for evidence later than decision, late source bars, and an invalid future `known_at`.

### 5. Adjusted-source provenance is accepted without event reconciliation — **High**

**Location:** `price_basis.py:114–143` (`tag_source_bars`), `market_context.py:109–120`. Any non-NULL `EvidenceRef` permits a source's self-declared RAW/ADJUSTED basis; it is not checked against the bar source, method scope or availability. `source_applied_event_ids=()` is accepted as a fully adjusted series. When target session/ISIN matches, `build_market_context` returns that series directly without reconciling it with applicable verified events.

**Reproduction:** A RAW bar from one fixture source plus an unrelated `EvidenceRef` was classified `raw` with no issue. A declared `ADJUSTED_TO` bar with an **empty** applied-event list was classified adjusted. In a context with one verified split event and the same target, it was returned as `comparable_prices` with no missing-event warning (only a missing ex-date bar warning). Different source datasets do receive different **content fingerprints**; the defect is the unjustified basis classification and absent event reconciliation, not a hash collision.

**Impact:** Already-adjusted data could be adjusted again elsewhere, or an unadjusted source could be displayed as comparable. Price/volume indicators, ranks and Fibonacci levels may be materially wrong.

**Minimal correction:** Bind methodology evidence to each provider/source segment and effective period. For an adjusted source, require verified applied-event IDs or a documented no-event basis and reconcile them against all applicable events before returning `comparable_prices`. Unknown/mixed provenance must stay `UNKNOWN`. Add mixed-source, wrong-evidence and empty/missing event-ID tests.

### 6. Blocking context issues can yield NORMAL impact and usable prices — **High**

**Location:** `market_context.py:88–133,140–143,151–198`. `impact_for` considers only excluded `UNRELATED_SYMBOL_REUSE` links, unresolved actions and unknown price basis. It ignores `context.issues`, `identity.status`, missing current stock bar and unknown calendar status. `comparable_inputs` checks only whether `comparable_prices` is non-NULL.

**Reproduction:** With an unverified as-of calendar, `build_market_context` emitted `ASOF_SESSION_NOT_VERIFIED` **blocking**, but `impact_for(..., INDICATOR, ('ema20',))` returned **NORMAL** with no issue codes. With an unresolved OLD→NEW identity transition, the context still returned `comparable_prices`, and an EMA20 impact over the new segment returned NORMAL. A context dated 9 Jan with its latest stock bar on 7 Jan likewise returned comparable prices with no missing-current-bar issue. This does not prove that a post-transition-only EMA is always wrong, but it falsely presents a complete verified context.

**Impact:** Future adapters could silently rank a stale or unverified stock, or expose adjusted charts/Fibonacci despite a blocking integrity issue. `impact_for` also marks the whole existing `accumulation` ranking factor unavailable after an unresolved split while `delivery trend` remains normal; the actual factor mixes price/volume and delivery components (`factor_engine.py:78–83`). Conversely, an unrecognized price indicator name returns NORMAL. The approved field-specific policy is not implemented robustly.

**Minimal correction:** Define a small issue-to-calculation gating table, require a current eligible stock bar for date-specific outputs, and make `comparable_inputs` respect blocking basis/identity/calendar issues. Return a scoped warning or unavailable state for unresolved identity rather than an unqualified NORMAL. Map actual ranking **components** rather than assuming every factor except names beginning `delivery` is homogeneous. Test blocking calendar, unresolved identity, stale current bar, `accumulation` subcomponents and unknown fields.

### 7. Session window accepts bars from different stocks — **High**

**Location:** `exchange_sessions.py:126–157`. `consecutive_window` indexes supplied bars only by date; it does not check symbol, ISIN, exchange or series. It validates OHLCV values but not that all bars belong to one resolved identity chain.

**Reproduction:** Four verified sessions on 6–9 Jan were populated with alternating ACME/BETA bars. The function returned a valid `SessionWindow` with IDs `ACME:6`, `BETA:7`, `ACME:8`, `BETA:9`. An NR4/NR7 caller could use ranges from two securities as though consecutive for one stock.

**Impact:** False or missed contraction flags and downstream volatility/ranking changes if an adapter supplies a mixed set. The current `market_context` filters by symbol, but this public helper has no such guard and could be called directly.

**Minimal correction:** Require an expected exchange/series/resolved security key on the window API, or validate a typed single-security series before indexing. Retain the existing exact-session and unknown-date checks. Test alternating symbols, ISIN transition without approved lineage and wrong series.

### 8. Calendar content is not bound to the context fingerprint — **Medium**

**Location:** `exchange_sessions.py:43–67` accepts a caller-supplied `source_fingerprint`; `market_context.py:130–133` hashes that string, not the actual session/closure/unknown contents. The `reconcile_calendar` helper computes a hash, but the `ReadOnlyMarketSource.calendar` Protocol can supply a `SessionCalendar` directly.

**Reproduction:** Two calendars with the same version and supplied source fingerprint, but one containing 6,7,8,9 Jan and the other 6,7,9 Jan, produced **identical `ResolvedMarketContext.input_fingerprint` values**. Their session IDs and potential NR windows differ.

**Impact:** Cache/manifests may regard a materially changed calendar as unchanged and preserve incorrect historical flags. This is a provenance-contract defect, although a disciplined adapter could avoid it.

**Minimal correction:** Derive or verify the calendar fingerprint from immutable session, closure and unknown-state content at construction; include that verified digest in the context fingerprint. Test same version with changed session content.

## Behaviors that held in the inspected paths

- The ex-date remains the event's economic date; the resolver binds `effective_session_id` to that calendar date, and `market_context` records a missing ex-date stock bar. It does not shift the event to the next observed stock row (`corporate_action_resolver.py:177–203`, `market_context.py:104–108`). The later indicator replay path is **not integrated**, so its future scheduling is untested.
- For a properly scoped verified 2:1 split or 1:1 bonus fixture, the price factor is 0.5 and reciprocal share-volume factor is 2 (`corporate_action_resolver.py:89–95,180–185`; `price_basis.py:175–198`). The wrong-security case above shows that correct arithmetic is insufficient without correct event identity.
- The ordinary raw-series path rejects an unknown basis, detects a second application through a different request, and returns the same series for an exact repeated request (`price_basis.py:201–234`). The adjusted-source bypass in finding 5 remains.
- `consecutive_window` does reject a missing dated stock bar and an unknown intervening calendar day when it receives a correctly scoped single-stock series (`exchange_sessions.py:133–155`). It has no official NSE calendar input yet.

## Session/volume policy question — **Medium, not a confirmed defect**

`exchange_sessions.py:118–123` treats a missing volume as `INVALID_STOCK_BAR`; an otherwise valid OHLC sequence therefore cannot produce NR4/NR7. A synthetic four-session fixture with one `volume=None` returned `INVALID_STOCK_BAR`. NR4/NR7 use only high–low range, so a price-valid/volume-missing bar could be usable for contraction while volume-specific indicators stay unavailable. The approved contracts say “valid bar” but do not settle this distinction. Decide explicitly before integration and test the chosen rule. Likewise, the evidence model currently accepts any nonempty source label as a verified calendar assertion; official provenance authentication belongs at the future adapter/decision gate and was **not** established by these synthetic tests.

## Missing regression tests

1. Identity predecessor/successor intervals inconsistent with effective date; cross-ISIN overlap, reverse chronology, multi-step chain, reused symbol with contradictory intervals; bar **symbol and ISIN** validation.
2. Wrong-symbol and wrong-ISIN notices, NULL/stale notice with and without explicit scope adjudication, two different-ISIN notices grouped on one ex-date, duplicate decision ID/order and one notice in multiple events.
3. `AS_KNOWN` request whose `known_at` exceeds its market cutoff; decision evidence published after availability; late bar/interval source and calendar revision availability.
4. Source basis evidence for the wrong provider/period; mixed Tej/FYERS segments; adjusted source with empty/incomplete event list; action replay through context and explicit retarget after an intervening event.
5. `impact_for` with actual blocking issue, unresolved identity, missing as-of bar, `accumulation` delivery/volume components and unknown indicator name.
6. Mixed-stock/series session windows; provisional session and unverified closure in a window; missing-volume-but-valid-OHLC rule; 7-session windows across official holiday and special session.
7. Context fingerprint changes when calendar content changes but version/source label does not.

The 31 new tests mostly verify intended happy-path behavior with internally consistent synthetic fixtures. Five independent arithmetic tests are useful for EMA, RSI14, ATR14, NR4/NR7, relative volume, delivery trend and split/bonus factor arithmetic, but they call the **existing** `indicators.calculate`, not the new resolvers integrated with that engine. No DuckDB adapter or real-evidence tests exist. The reported **129/129** pass count remains meaningful as a regression baseline for tested paths; it is **not** evidence that these integrity gates are safe or that any real NSE event has been resolved.

## Readiness decision

**Not ready for a functional DuckDB adapter or calculation-engine integration.** Fix findings 1–7 and add their minimal failing tests first; bind calendar fingerprints before relying on resumable caches. Read-only work to map existing DuckDB columns and locate missing evidence can continue without making resolver decisions or generating derived data. Keep every real event in the 87-row mismatch set and the named rights/bonus/demerger cases unresolved until independently verified. Preserve all production and Phase 9.3 outputs.
