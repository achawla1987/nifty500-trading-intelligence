# Phase 9.4.3B — Independent Senior Technical Audit (Gemini)

**Role:** Independent read-only technical auditor  
**Scope:** Phase 9.4.3B remediation across the five isolated Market Integrity resolver modules, three Market Integrity test modules, prior Phase 9.4.3 audit, Phase 9.4.3B remediation report, approved Phase 9.4.2B contracts, and `AI_CONTROL` governance docs.  
**Restrictions honored:** No source code, test, DuckDB, CSV, Parquet, staging, ranking, Fibonacci, or UI file was modified. No refresh or rebuild script was executed. This report is the sole file created.

---

## 1. Executive Verdict

**Verdict: CONDITIONAL PASS**

Phase 9.4.3B represents a **substantial, genuine remediation** of the eight critical/high/medium defects from the original Phase 9.4.3 independent audit. Five of the eight original findings are **VERIFIED FIXED**, and three are **PARTIALLY FIXED** with reproducible residual gaps. Several **new, non-trivial defects** were discovered in edge cases and cross-module interactions (notably cross-ISIN overlap in `security_identity.py`, `ADJUSTED_TO` passthrough bypassing unresolved-action checks in `market_context.py`, `impact_for` disposition precedence bugs, and `PriceBar`/NULL-ISIN gaps in `consecutive_window`).

Because all five resolver modules remain **completely isolated** from existing calculation engines (`indicators.py`, `stock_ranking.py`, `ranking_quality.py`, `fibonacci_engine.py`, `discovery_data.py`, `app.py`), no production financial output has been affected. The foundation is suitable for **read-only DuckDB adapter design and mapping**, subject to fixing the residual/new High and Medium defects before relying on adapter outputs or integrating with calculation engines.

---

## 2. Independent Assessment of All Eight Original Findings

| # | Original Finding | Status | Summary of Independent Verification |
|---|---|---|---|
| 1 | Foreign corporate-action notices | **VERIFIED FIXED** | `group_notice_candidates` (`corporate_action_resolver.py:100–110`) now keys on `(exchange, ex_date, action_type, raw_symbol, raw_isin)`, preventing merging across incompatible symbol/ISIN pairs. `_identity_allows` (`corporate_action_resolver.py:125–157`) binds `reviewed_notice_identities` to exact `(notice_id, raw_symbol, raw_isin)` tuples and rejects foreign ISINs/symbols. *Note:* see new usability/contract gap N6 for NULL-ISIN same-security notices without a cross-ISIN transition on the exact ex-date. |
| 2 | Duplicate decision handling | **VERIFIED FIXED** | `resolve_actions` (`corporate_action_resolver.py:165–176`) checks both conflicting duplicate `economic_event_id` records and a single `notice_id` assigned to multiple `economic_event_id`s **before** constructing the lookup dictionary, raising `ValueError` deterministically regardless of input order. Verified in both orders. |
| 3 | Invalid security identity transitions | **PARTIALLY FIXED** | `_chronological_link` (`security_identity.py:191–196`) now requires `p.valid_from < effective_session`, `p.valid_to_exclusive == effective_session`, and `s.valid_from == effective_session`. `validate_identity_chain` (`security_identity.py:283–296`) now checks `(date, symbol, isin)`. **Residual defect:** `_chronological_link` uses `any(...)` and the overlap loop (`security_identity.py:255–261`) only checks `left.isin == right.isin and left.symbol != right.symbol`. A second overlapping predecessor interval with the **same symbol and different ISIN** is accepted as `verified` with zero issues (Probe C). |
| 4 | Historical information leakage | **PARTIALLY FIXED** | `MarketRequest.__post_init__` (`security_identity.py:108–111`) enforces explicit UTC-aware `information_cutoff`, `known_at <= information_cutoff`, and `information_cutoff.date() <= asof_session` for `AS_KNOWN`. Decision, evidence, interval, notice, bar-source, basis-methodology, and ex-date/as-of calendar timestamps are checked. **Residual gaps:** (a) non-as-of historical calendar sessions in `SessionCalendar` are **not** checked for `AS_KNOWN` availability (Probe J); (b) `ReadOnlyMarketSource.delivery_by_session` carries no `EvidenceRef` or timestamp (`market_context.py:153`), so delivery cannot be verified as known at `known_at`; (c) UTC date check allows `23:59:59Z` on `asof_session` (which is `05:29:59 IST` the next calendar day; NSE closes 15:30 IST / 10:00 UTC). |
| 5 | Price-basis provenance | **PARTIALLY FIXED** | `tag_source_bars` (`price_basis.py:114–149`) now validates `methodology_basis`, `source` provider match, `effective_from`, `effective_to_exclusive`, and non-empty `source_applied_event_ids`. **Residual/new defects:** (a) in `market_context.py:140–145`, an `ADJUSTED_TO` series passes directly into `comparable_prices` **without checking `actions.unresolved`** (Probe D), unlike the `RAW` branch; (b) `market_context.py:128` builds `approved_ids` without filtering `a.price_factor is not None`, disagreeing with `price_basis.py:153` (Probe E). |
| 6 | Incorrect NORMAL calculation impact | **VERIFIED FIXED** | `impact_for` (`market_context.py:206–213`) now gates on all `blocking` issues in `context.issues` and `identity.status != verified`. Missing `asof_session` bar emits blocking `MISSING_CURRENT_STOCK_BAR` (`market_context.py:125–126`). `comparable_inputs` and `indicator_inputs` both enforce blocking/identity checks. Volume and delivery have separate gates, and `accumulation` is recognized as `_RANKING_MIXED`. *Note:* separate precedence/batching defects discovered in `impact_for` are recorded below as N3, N4, and N5. |
| 7 | Mixed-stock exchange-session windows | **VERIFIED FIXED** | `consecutive_window` (`exchange_sessions.py:169–175`) rejects alternating symbols, ISINs, exchanges, and series (`EQ`/`BE` verified) via `MIXED_INSTRUMENT_SESSION_WINDOW`. OHLC validation (`_valid_bar`, lines 124–129) does not require volume, and `volume_issue` (lines 132–141) gates volume-dependent calculations separately. *Note:* `PriceBar`, all-NULL ISIN, and missing expected-security argument gaps are recorded as new defect N2. |
| 8 | Calendar fingerprint | **VERIFIED FIXED** | `SessionCalendar.content_fingerprint` (`exchange_sessions.py:53–56`) hashes `exchange`, `version`, `through`, `sessions`, `verified_closures`, `unknown_intervals`, and `source_fingerprint`. `build_market_context` (`market_context.py:155`) includes `calendar.content_fingerprint` in `input_fingerprint`. Changing calendar contents with identical `version` and `source_fingerprint` changes the fingerprint. |

---

## 3. Confirmed Residual & New Defects (with Locations and Reproducible Counterexamples)

All probes below were executed read-only via `.venv\Scripts\python.exe -B` with pure in-memory synthetic fixtures.

### N1 — Cross-ISIN overlapping predecessor interval accepted as `verified` (**High** — Residual on Finding 3)
- **Location:** `security_identity.py:191–196` (`_chronological_link`), `security_identity.py:255–261` (`resolve_identity`)
- **Defect:** `_chronological_link` returns `True` if *any* `(p, s)` pair meets `effective_session`. The overlap loop only inspects pairs where `left.isin == right.isin and left.symbol != right.symbol`, ignoring `left.symbol == right.symbol and left.isin != right.isin`.
- **Probe C counterexample:** Supply `ACME/OLD [Jan 6, Jan 8)`, `ACME/OLD [Jan 8, Jan 10)`, and `ACME/NEW [Jan 8, None)` with a verified `OLD→NEW` transition on `Jan 8`.
  - **Observed:** `status = verified`, `intervals = [OLD(6–8), NEW(8–None), OLD(8–10)]`, `issues = []`.
  - **Expected:** `status = unresolved` with a blocking overlap issue.
- **Financial/ranking impact:** Overlapping bars from two distinct ISINs can enter a supposedly continuous security history, corrupting warm-up, indicators, ranks, and Fibonacci swings.

### N2 — `consecutive_window` accepts `PriceBar` without exchange/series, all-NULL ISIN, and unasserted symbol (**Medium** — New edge case on Finding 7)
- **Location:** `exchange_sessions.py:169–175` (`consecutive_window`)
- **Defect:** `key = tuple(getattr(bar, field, None) for field in ("exchange", "series", "symbol", "isin"))` silently substitutes `None` when passed `PriceBar` objects (which lack `exchange` and `series` fields in `price_basis.py:69–79`). It also accepts a window where every bar has `isin=None`, and takes no expected instrument parameter (so 4 bars of `BETA` pass when the caller expects `ACME`).
- **Probe B counterexample:**
  - `PriceBar` window (4 bars) → returns `SessionWindow` without verifying `exchange`/`series`.
  - `RawBar` window with `isin=None` on all 4 days → returns `SessionWindow`.
  - `RawBar` window with `symbol="BETA"` on all 4 days → returns `SessionWindow`.
  - *(Positive check: `RawBar` alternating `EQ`/`BE` was correctly rejected with `MIXED_INSTRUMENT_SESSION_WINDOW`.)*
- **Financial/ranking impact:** Downstream callers passing `context.raw_prices.bars` (`PriceBar`) or unvalidated slices cannot rely on `consecutive_window` to enforce exchange, series, non-NULL ISIN, or target security identity.

### N3 — `ADJUSTED_TO` passthrough in `build_market_context` bypasses unresolved-action check (**High** — Residual on Finding 5)
- **Location:** `market_context.py:140–145` (`build_market_context`)
- **Defect:** For `RAW` bars, `adjust_to_session` calls `_check_unresolved` and suppresses `comparable_prices` when an unresolved action falls in `(first_bar_date, asof_session]`. For `ADJUSTED_TO` bars, `build_market_context` returns `comparable = raw` directly without checking `actions.unresolved` (which only emits `warning` issues, so `blocked` stays `False`).
- **Probe D counterexample:** An `ADJUSTED_TO` series (bars on 7 Jan and 9 Jan, target 9 Jan, applied event `e1` split on 8 Jan) alongside an **unresolved rights issue** on 8 Jan.
  - **Observed:** `comparable_prices` is **NOT `None`**; issues are `[('ACTION_UNVERIFIED', 'warning'), ('MISSING_EX_DATE_STOCK_BAR', 'warning')]`.
  - **Expected:** `comparable_prices` should be `None` (or explicitly blocked/flagged) when an unresolved action crosses the series, matching the `RAW` path.
- **Financial/ranking impact:** A future adapter could treat an adjusted series as fully comparable across an unresolved rights/demerger/bonus event.

### N4 — `market_context.py` vs `price_basis.py` event-ID reconciliation mismatch (**Medium** — New)
- **Location:** `market_context.py:128` vs `price_basis.py:153` (`_events_through`)
- **Defect:** `market_context.py:128` builds `approved_ids` from `actions.applicable` without requiring `a.price_factor is not None`, whereas `price_basis.py:153` filters `a.price_factor is not None`.
- **Probe E counterexample:** An `ADJUSTED_TO` series reconciled to a verified split (`e1`) plus a verified demerger (`e2`) with `price_factor=None`.
  - **Observed:** `market_context.py` emits blocking `ADJUSTED_EVENT_PROVENANCE_INCOMPLETE` and sets `comparable_prices = None`.
  - **Expected:** Consistent event-selection predicate between `market_context.py` and `price_basis.py`.

### N5 — `impact_for` precedence and mixed-field batching defects (**Medium** — New)
- **Location:** `market_context.py:206–247` (`impact_for`)
- **Three confirmed sub-issues:**
  1. **Probe F (`RESET_HISTORY` overrides `UNAVAILABLE`):** Lines 230–236 set `disposition = ImpactDisposition.RESET_HISTORY` unconditionally even when blocking issues already set `UNAVAILABLE`. With `UNKNOWN_SOURCE_PRICE_BASIS` blocking + `UNRELATED_SYMBOL_REUSE`, observed `disposition = reset_history` instead of `unavailable`.
  2. **Probe G (mixed + pure delivery field batching):** Lines 222–228 check `any(n in _RANKING_MIXED for n in names)`. With missing delivery:
     - `field_names=("delivery_trend",)` → `unavailable`.
     - `field_names=("accumulation", "delivery_trend")` → **`warn`** (downgrades `delivery_trend`).
  3. **Probe H (`UNKNOWN_SOURCE_PRICE_BASIS` blocks pure `delivery_trend`):** Although the comment at `market_context.py:239` states unknown source basis should not block sourced delivery percentages, `UNKNOWN_SOURCE_PRICE_BASIS` is a blocking issue in `context.issues`, so lines 206–210 mark `delivery_trend` as `unavailable` anyway. (Acceptable if intended as a global fail-closed policy, but the code contradicts its own comment.)

### N6 — NULL-ISIN same-security action cannot be approved even with explicit adjudication (**Low/Medium** — Contract usability gap)
- **Location:** `corporate_action_resolver.py:144–150` (`_identity_allows`)
- **Defect:** When `n.raw_isin is None` and there is **no** cross-ISIN transition on `n.ex_date` (same-security bonus such as the unresolved CONCORDBIO/TECHM cases), `_identity_allows` requires a verified `identity_decision_id` link with `link.effective_session == n.ex_date`, causing it to return `False` even when `reviewed_notice_identities` and `adjudicated_notice_ids` explicitly cover the notice.
- **Probe I counterexample:** Same-security `ACME/NEW` with a `NULL`-ISIN bonus on 8 Jan, explicitly reviewed and adjudicated → `applicable = 0, unresolved = 1, reason = "action identity applicability unverified"`.
- **Note:** This **fails closed** (safe), so it does not corrupt calculations, but it will block future approved adjudications for NULL-ISIN same-security bonuses unless the contract is updated.

### N7 — Non-as-of historical calendar evidence and delivery timestamps unchecked in `AS_KNOWN` (**Medium** — Residual on Finding 4)
- **Location:** `market_context.py:137–139, 153`
- **Defect:** (a) Only the `asof_session` lookup evidence (and ex-date lookup evidence in `resolve_actions`) is checked against `request.known_at`; historical window sessions backed by post-cutoff evidence enter `AS_KNOWN` silently (Probe J: 6 Jan session with 12 Jan evidence in a 9 Jan `AS_KNOWN` context → `issues = ()`, `comparable_prices` returned). (b) `delivery_by_session` carries no `EvidenceRef` or timestamp, so `AS_KNOWN` can only cap `d <= request.asof_session`.

### N8 — Minor hygiene observations (**Low**)
- `security_identity.py:204–206`: In `AS_KNOWN` mode, `SymbolInterval` rows with missing/late evidence are silently dropped without emitting an issue (if the *active* row drops, `ACTIVE_IDENTITY_AMBIGUOUS` fires; if a *predecessor* drops, it disappears silently).
- `security_identity.py:264–267`: An `UNRELATED_SYMBOL_REUSE` decision that failed `_chronological_link` still suppresses `UNVERIFIED_ISIN_TRANSITION` (though `status` remains `UNRESOLVED` due to the blocking chronology issue).
- `price_basis.py:121–122`: `tag_source_bars((), ...)` emits `UNKNOWN_SOURCE_PRICE_BASIS` even when there are simply no bars (still safely blocking).

---

## 4. Additional Independent Challenge Checks

- **Decimal factor arithmetic (Probe A):** Tested 8 split/bonus ratios (`1:1`, `2:1`, `1:2`, `3:2`, `1:5` bonuses; `10→3`, `10→2`, `10→7` splits). In all 8 cases, `Decimal(1) / price_factor == exact_volume_factor` under Python's 28-digit `Decimal` precision.
- **Ex-date semantics:** Missing ex-date stock bar logs `MISSING_EX_DATE_STOCK_BAR` without shifting `effective_session_id`.
- **Idempotency & replay:** `adjust_to_session` and `transform_basis_explicitly` bind `source_fingerprint`, `decision_version`, `calendar_version`, and `actions.fingerprint`; exact repeats return unchanged, replays reject with `BasisReplayError`.
- **Determinism:** `stable_fingerprint` canonicalizes dataclasses, dicts (sorted by `str(k)`), sets/frozensets, enums, dates/datetimes (ISO), and `Decimal`. Output fingerprints are deterministic across repeated runs.
- **Time-zone handling:** `_utc_aware` rejects naive and non-UTC datetimes consistently. *(See Finding 4 note regarding UTC vs IST NSE close cutoff.)*
- **Non-blocking check on `rights`/`demerger`:** Unverified rights and demerger notices remain `unresolved` with `price_factor=None`.

---

## 5. Independent Assessment of the 139 Reported Tests

Independently executed (read-only `-B`):
- Resolver suite (`test_market_integrity_remediation`, `test_market_integrity_resolvers`, `test_market_integrity_arithmetic`): **41/41 passed** in 0.046s.
- Full test suite (`unittest discover -s tests -q`): **139/139 passed** in 20.157s (implies **98** original tests passing; only pre-existing Streamlit bare-mode and `screen.py` SQLite `ResourceWarning`s emitted).

**Qualitative audit of test strength:**
- The **10 new tests** in `test_market_integrity_remediation.py` genuinely reproduce the original 8 audit failure modes and verify the intended fixes.
- The **5 arithmetic tests** in `test_market_integrity_arithmetic.py` provide independent pure-Python oracles for EMA, RSI14, ATR14, NR4/NR7, relative volume, delivery trend, and split/bonus scaling — **however**, they exercise the legacy `indicators.calculate`, **not** the new resolvers integrated with the engine.
- **Missing regression tests identified by this audit:**
  1. Cross-ISIN overlap where the predecessor has a second interval extending past `effective_session` (Probe C).
  2. `consecutive_window` with `PriceBar` (missing `exchange`/`series`), all-NULL `isin`, and an explicit expected-security key (Probe B).
  3. `ADJUSTED_TO` direct passthrough when an unresolved action falls inside the series (Probe D).
  4. `ADJUSTED_TO` event-ID reconciliation with a verified non-price-factor event (`price_factor=None`) (Probe E).
  5. `impact_for` precedence when `UNRELATED_SYMBOL_REUSE` coexists with a blocking issue (Probe F).
  6. `impact_for` batching `("accumulation", "delivery_trend")` with missing delivery (Probe G).
  7. `impact_for` on `delivery_trend` when `UNKNOWN_SOURCE_PRICE_BASIS` is present, aligned with documented policy (Probe H).
  8. Explicit adjudication of a NULL-ISIN same-security bonus with no cross-ISIN transition on `ex_date` (Probe I).
  9. `AS_KNOWN` context with late evidence on a non-as-of historical calendar session (Probe J).
  10. `AS_KNOWN` UTC vs IST intraday cutoff boundary (10:00 UTC vs 23:59 UTC on `asof_session`).
  11. `delivery_by_session` publication/availability timestamp gating in `AS_KNOWN`.

---

## 6. Real-Market Evidence Boundary

**Nothing in Phase 9.4.3B or this audit validates real NSE market data.** Synthetic fixture passes validate resolver logic only. The following remain **unresolved** and must not be approved or invented:
- The **87 mismatched corporate-action notices**.
- The **five split-related ISIN transitions**.
- **NATCOPHARM** rights action.
- **CONCORDBIO** bonus.
- **TECHM** bonus.
- **RELIANCE** corporate-action history (including demerger treatment and upstream basis).
- Official **NSE holidays and special sessions**.
- **Tej/FYERS** historical price-basis methodology and effective periods.

---

## 7. Recommended Minimal Corrections

1. **`security_identity.py` (N1):** Expand the overlap check (`lines 255–261`) to catch `left.symbol == right.symbol and left.isin != right.isin` (and same-`(symbol, isin)` duplicates with overlapping dates) across `selected`, not only `left.isin == right.isin and left.symbol != right.symbol`. Emit a blocking issue when found.
2. **`exchange_sessions.py` (N2):** Require an explicit expected `(exchange, series, symbol, isin)` check (or reject bars missing `exchange`/`series` or with `isin=None`) in `consecutive_window`.
3. **`market_context.py` (N3 & N4):**
   - Apply `_check_unresolved`-equivalent check to the `ADJUSTED_TO` passthrough branch (`lines 140–145`) so unresolved actions cannot silently pass through.
   - Align `market_context.py:128` with `price_basis.py:153` by filtering `a.price_factor is not None` when reconciling `applied_event_ids`.
4. **`market_context.py` (N5):**
   - Do not let `RESET_HISTORY` overwrite an already-set `UNAVAILABLE` blocking disposition (`lines 230–236`).
   - Evaluate mixed vs pure-delivery dispositions per field (or take the strictest disposition when both appear) so `accumulation` cannot downgrade `delivery_trend` from `UNAVAILABLE` to `WARN`.
   - Either align the comment at line 239 with global blocking or carve out sourced delivery percentages from `UNKNOWN_SOURCE_PRICE_BASIS`.
5. **`corporate_action_resolver.py` (N6):** Decide explicitly whether NULL-ISIN same-security actions may be adjudicated via a reviewed decision without a same-date cross-ISIN transition link.
6. **`market_context.py` (N7):** Check calendar evidence timestamps for all sessions inside a requested window in `AS_KNOWN` mode (or on `SessionCalendar` ingestion), and plan an `EvidenceRef`/timestamp field on `delivery_by_session` in the upcoming adapter schema.

---

## 8. Final Decision Criteria

- **A. Is the resolver foundation logically correct?**  
  **Partially (with minor targeted defects).** The core architecture, separation of identity from actions, economic ex-date model, price-basis idempotency, and fail-closed defaults are sound. Fixes N1–N5 are small, localized corrections.
- **B. Are the original eight defects genuinely fixed?**  
  **5 of 8 VERIFIED FIXED (Findings 1, 2, 6, 7, 8); 3 of 8 PARTIALLY FIXED (Findings 3, 4, 5).**
- **C. Is the implementation deterministic?**  
  **Yes.** `stable_fingerprint`, sorted iteration, order-independent duplicate/conflict rejection, and `SessionCalendar.content_fingerprint` make outputs deterministic across repeated runs and input orderings.
- **D. Is it safe to begin read-only DuckDB adapter development?**  
  **Yes, conditionally — for read-only adapter schema mapping and sidecar ingestion design.** Fix N1–N5 (especially N1 cross-ISIN overlap and N3 `ADJUSTED_TO` unresolved bypass) and add their regression tests before trusting adapter-assembled `ResolvedMarketContext` outputs.
- **E. Is it safe to integrate with indicators, ranking and Fibonacci?**  
  **NO.** Calculation-engine integration requires:
  1. Closing N1–N7 and adding the missing regression tests above.
  2. Completing the read-only DuckDB adapter with timestamped evidence/metadata sidecars (including `delivery_by_session` availability and IST cutoff definition).
  3. Obtaining real-market evidence decisions for the unresolved NSE items (87 mismatched notices, 5 ISIN transitions, NATCOPHARM, CONCORDBIO, TECHM, RELIANCE, official NSE calendar, Tej/FYERS price basis) — or explicitly keeping them unresolved with verified downstream impact handling.
  4. Running an isolated staging migration and independent comparison against baseline outputs before any promotion.
