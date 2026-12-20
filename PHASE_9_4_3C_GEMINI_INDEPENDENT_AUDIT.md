# Phase 9.4.3C — Independent Gemini Re-Audit

**Role:** Independent senior quant-platform architect and Python code auditor  
**Scope:** Re-audit of the five Market Integrity resolver modules (`security_identity.py`, `corporate_action_resolver.py`, `exchange_sessions.py`, `price_basis.py`, `market_context.py`), all four Market Integrity test files, `AI_CONTROL` documentation, and the prior audit/remediation reports.  
**Restrictions honored:** Strictly read-only. No Python source, test, DuckDB, CSV, Parquet, snapshot, Phase 9.3 staging, ranking, or Fibonacci file was modified. No refresh, rebuild, or migration script was run. This report is the sole file created.

---

## 1. Executive Verdict

**Verdict: PASS (for the isolated resolver foundation)**

All seven findings (**N1–N7**) raised in the Phase 9.4.3B independent audit are **VERIFIED FIXED** at the resolver contract level, with zero regressions in the original **98**, prior resolver **41**, or new **13** tests (**152/152 passed**). Two minor new edge cases (**C1** predecessor-symbol cross-ISIN overlap after rename, **C2** empty-bar delivery returning `normal`) and one minor boundary note (**C3** direct `MarketRequest` construction without `build_market_context`) were discovered and are documented below. None block beginning **read-only DuckDB adapter development**.

**Real-market boundary:** Passing synthetic tests do **not** validate real NSE data, provider basis methodologies, official exchange close times, or any of the open real-world corporate-action/identity disputes. Calculation-engine integration remains **gated** on the adapter, real evidence review, and an isolated staging comparison.

---

## 2. N1–N7 Verification Matrix

| Finding | Status | Exact File / Function / Line | Independent Verification Summary |
|---|---|---|---|
| **N1** — Cross-ISIN overlapping identity intervals | **VERIFIED FIXED** | `security_identity.py:210–217, 260–268` (`resolve_identity`) | Original Probe C (`ACME/OLD [6–8)`, `ACME/OLD [8–10)`, `ACME/NEW [8–∞)`) now returns `unresolved` with blocking `OVERLAPPING_IDENTITY_INTERVALS`. Duplicate overlapping `OLDCO/ISIN1` predecessor rows after rename also return `unresolved` (Probe 1a). *See new Low defect C1 for a narrower `OLDCO/ISIN2` predecessor-symbol edge case.* |
| **N2** — Session window identity & OHLC-only NR | **VERIFIED FIXED** | `exchange_sessions.py:144–186` (`consecutive_window`) | Requires explicit 4-tuple `expected_instrument=(exchange, series, symbol, isin)`; validates `expected_instrument[0] == calendar.exchange`; rejects absent/empty fields (including `PriceBar` lacking `exchange`/`series` and all-NULL `isin`) and mismatches. Allows `volume=None` for valid OHLC-only NR4/NR7 windows (Probes 3a–3d). |
| **N3** — `ADJUSTED_TO` bypass of unresolved actions | **VERIFIED FIXED** | `price_basis.py:194–198` (`validate_comparable_basis`); `market_context.py:163–167` (`build_market_context`) | Both `adjust_to_session` (RAW path) and the `ADJUSTED_TO` passthrough branch now invoke `validate_comparable_basis`, blocking comparable output when an unresolved action crosses the series. |
| **N4** — Consistent price-affecting event-ID reconciliation | **VERIFIED FIXED** | `price_basis.py:161–164` (`applicable_price_event_ids`); `market_context.py:133` (`build_market_context`) | Single shared predicate filters `a.price_factor is not None` and `any(bar.date < a.ex_date for bar in series.bars)`. Verified non-price-factor demergers stay in `actions.applicable` without falsely triggering `ADJUSTED_EVENT_PROVENANCE_INCOMPLETE`. |
| **N5** — `impact_for` precedence, batching & delivery independence | **VERIFIED FIXED** | `market_context.py:249–282` (`impact_for`) | `RESET_HISTORY` only applies when `disposition != UNAVAILABLE`. Batching `("accumulation", "delivery_trend")` with missing delivery now returns `unavailable` with `delivery_trend` affected (Probe 5b), while `accumulation` alone returns `warn` (Probe 5a). Pure delivery-only requests exempt `_PRICE_BASIS_ONLY_BLOCKERS`. *See new Low/Medium edge case C2 for empty-bar delivery.* |
| **N6** — NULL-ISIN same-security adjudication | **VERIFIED FIXED** | `corporate_action_resolver.py:143–156` (`_identity_allows`) | Accepts NULL-ISIN same-security notice **only** with exact `reviewed_notice_identities`, explicit `adjudicated_notice_ids`, `succ in (None, pred)`, and matching dated `symbol`/`pred` interval at `ex_date`. Infers no ISIN bridge. Wrong symbol (`OTHER`) with adjudication is rejected (Probe 6). |
| **N7** — Historical `AS_KNOWN` calendar/delivery timestamps & close cutoff | **VERIFIED FIXED** | `exchange_sessions.py:34, 41` (`ExchangeSession.close_at`); `market_context.py:143–158, 179–192` (`build_market_context`); `security_identity.py:108–111` (`MarketRequest`) | Checks `close_at` (including overnight UTC closes), checks evidence availability for all historical sessions and closures inside `[first_day, asof_session]`, gates `DeliveryObservation` timestamps (failing closed on untimestamped/late values in `AS_KNOWN`), and rejects non-UTC datetimes such as IST (Probe 8). *See boundary note C3.* |

---

## 3. Independently Reproduced Counterexamples

Executed read-only via `.venv\Scripts\python.exe -B`:

- **Probe 1a (`OLDCO/ISIN1` duplicate overlap after rename):** `unresolved`, `['OVERLAPPING_IDENTITY_INTERVALS']`.
- **Probe 1b (`OLDCO/ISIN2` cross-ISIN overlap on predecessor symbol after rename):** `verified`, `[]` *(new defect C1)*.
- **Probe 2 (original N1 Probe C re-run):** `unresolved`, `[('OVERLAPPING_IDENTITY_INTERVALS', 'blocking')]`.
- **Probe 3a–3d (`consecutive_window`):**
  - No `expected_instrument` → `EXPECTED_INSTRUMENT_REQUIRED`.
  - Wrong exchange (`BSE` vs `NSE`) → `INSTRUMENT_EXCHANGE_MISMATCH`.
  - `PriceBar` (missing `exchange`/`series`) → `INCOMPLETE_INSTRUMENT_IDENTITY`.
  - Missing `volume` with valid OHLC and matching `expected_instrument` → `SessionWindow`.
- **Probe 4 (empty bars + empty delivery + `UNKNOWN` basis, `delivery_trend`):** `normal`, `()` *(new edge case C2)*.
- **Probe 5a–5b (`impact_for` batching with missing delivery):**
  - `("accumulation",)` → `warn`, `('accumulation',)`, `('MISSING_DELIVERY',)`.
  - `("accumulation", "delivery_trend")` → `unavailable`, `('accumulation', 'delivery_trend')`, `('MISSING_DELIVERY',)`.
- **Probe 6 (NULL-ISIN notice with wrong symbol `OTHER` + adjudication):** `applicable = 0`, `unresolved = 0` (filtered cleanly).
- **Probe 7a–7b (`MarketRequest` with `2025-12-31` cutoff for `2025-01-09`):** `MarketRequest` constructs directly *(note C3)*, and `build_market_context` blocks it with `AFTER_EXCHANGE_CLOSE`.
- **Probe 8 (IST timezone-aware `known_at`):** raises `ValueError: known_at must be timezone-aware UTC`.
- **Probe 9 (chained 2:1 split on 7 Jan + 1:1 bonus on 8 Jan):** raw closes `[1000, 500, 250]` and volumes `[100, 200, 400]` adjust to closes `[Decimal('250.00'), Decimal('250.0'), Decimal('250')]` and volumes `[Decimal('400'), Decimal('400'), Decimal('400')]`.

---

## 4. Newly Discovered Defects & Boundary Notes

### C1 — Predecessor-symbol cross-ISIN overlap after rename not flagged (**Low**)
- **Location:** `security_identity.py:260–268` (`resolve_identity`)
- **Behavior:** After a rename `OLDCO/ISIN1 → NEWCO/ISIN1`, if an unrelated interval `OLDCO/ISIN2` overlaps `OLDCO/ISIN1` (same predecessor symbol, different ISIN), `relevant` (`r.symbol == request.symbol or r in selected or r.isin == current.isin`) excludes `OLDCO/ISIN2`, so `resolve_identity` returns `verified` with no overlap issue (Probe 1b).
- **Mitigation:** `selected` only contains `OLDCO/ISIN1`, so no `ISIN2` bars enter `raw_prices`. Still, include `r.symbol in {x.symbol for x in selected}` in `relevant` (and compare against `selected` on symbol overlap) during adapter follow-up.

### C2 — Empty-bar `delivery_trend` returns `NORMAL` when delivery is empty (**Low/Medium**)
- **Location:** `market_context.py:255–260` (`impact_for`)
- **Behavior:** When `context.raw_prices.bars` is empty (`()`), `delivery_by_session` is empty (`{}`), and `source_basis_evidence` is `None`, `delivery_only=True` skips `UNKNOWN_SOURCE_PRICE_BASIS`, and `any(context.delivery_by_session.get(b.date) is None for b in context.raw_prices.bars ...)` evaluates to `False`, returning `normal ()` (Probe 4).
- **Fix hint:** Guard on empty bars in `[window_start, window_end]` (or require at least one bar/observation in the window) before returning `NORMAL` for delivery-only queries.

### C3 — Direct `MarketRequest` construction lacks cutoff date bound (**Low / boundary note**)
- **Location:** `security_identity.py:108–111` (`MarketRequest.__post_init__`)
- **Behavior:** Removing `self.information_cutoff.date() > self.asof_session` properly enables overnight exchange closes inside `build_market_context` (which validates against `ExchangeSession.close_at`). However, callers that bypass `build_market_context` and invoke `resolve_identity` or `resolve_actions` directly can supply an arbitrary future `known_at` without raising. Keep `market_context.py` as the sole assembly boundary.

---

## 5. Regression-Test Quality Assessment

Independently executed (read-only `-B`):
- **Original non-Market-Integrity tests:** **98 ran, 0 failures, 0 errors**.
- **Prior three Market Integrity test modules:** **41 ran, 0 failures, 0 errors**.
- **New `tests/test_market_integrity_phase943c.py`:** **13 ran, 0 failures, 0 errors**.
- **Full combined suite (`unittest discover -s tests -q`):** **152 ran, 0 failures, 0 errors** in 13.652s (exact sum: 98 + 41 + 13 = 152). Only pre-existing Streamlit bare-mode and `screen.py` SQLite `ResourceWarning`s appeared.

**Quality notes:**
- The 13 new tests genuinely target N1–N7 (including both negative and positive controls and the overnight-close boundary).
- `tests/test_market_integrity_remediation.py` was cleanly updated for the stricter `expected_instrument` contract without weakening assertions.
- Note on claim verification: the **5,513 unchanged data files** hash verification reported in `PHASE_9_4_3C_REMEDIATION_REPORT.md` references a baseline manifest in `C:\Users\rgass\AppData\Local\Temp\` outside this workspace, so this read-only audit does **not** independently re-certify that historical SHA-256 comparison.
- **Recommended follow-up tests:** add tests for C1 (`OLDCO/ISIN2` predecessor-symbol overlap) and C2 (empty bars + empty delivery returning `UNAVAILABLE` for `delivery_trend`).

---

## 6. Independent Arithmetic Results

- Chained **2:1 split** (`10→5`, `pf=0.5`, `vf=2`) followed by **1:1 bonus** (`pf=0.5`, `vf=2`) in Probe 9 produced exact closes `[250, 250, 250]` and volumes `[400, 400, 400]` across all three bars.
- Ex-date semantics, forward-event vs backward-adjustment separation, and replay/idempotency protections remain intact.
- `tests/test_market_integrity_arithmetic.py` continues to pass against the legacy `indicators.calculate` oracles (not yet wired to the resolvers).

---

## 7. Remaining Real-Market Evidence Limitations

Synthetic tests validate code logic **only**. The following remain **unresolved** and must not be invented or approved without sourced, dated evidence:
- 87 mismatched corporate-action notices.
- Five split-related ISIN transitions.
- NATCOPHARM rights action.
- CONCORDBIO and TECHM bonuses.
- RELIANCE corporate-action history (demerger and upstream basis).
- Official NSE holidays, special sessions, and official session `close_at` timestamps.
- Tej/FYERS historical price-basis methodology and effective periods.
- Historical delivery publication/capture timestamps.

---

## 8. Readiness Verdict

- **Read-only DuckDB adapter development:** **READY.** The resolver contracts, fail-closed gates, fingerprints, and N1–N7 remediations are solid enough to begin building the read-only adapter and evidence sidecar layer. Address C1 and C2 as small hygiene fixes before relying on adapter-produced contexts.
- **Calculation-engine integration (indicators, ranking, Fibonacci):** **NOT READY.** Requires (1) building the read-only adapter with timestamped `close_at` and `DeliveryObservation` metadata, (2) resolving C1–C2 with tests, (3) adjudicating or formally scoping the unresolved real-market NSE evidence list above, and (4) executing an isolated staging migration and independent comparison before any promotion.
