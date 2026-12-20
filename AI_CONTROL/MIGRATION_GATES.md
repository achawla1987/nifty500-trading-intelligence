# Migration gates

**Current gate: Phase 9.4.3 isolated foundation only.** Five resolver/context modules and new pure Python tests are permitted. Existing indicator, ranking, Fibonacci, UI and backtest code is outside this gate.

Before an integration phase is authorized:

1. Review resolver contracts, independent identity/action evidence and unresolved case ledger.
2. Pass isolated resolver tests, the original 98-test suite, compilation and import checks; publish exact counts.
3. Approve source adapters and field-specific unresolved-action rules. Do not infer real-market validation from synthetic fixtures.
4. Define a **new** versioned staging root, manifests, source/decision/calendar fingerprints and resume behavior. Preserve `data/phase93_staging` and all production outputs.
5. Independently compare historical indicators, rankings and Fibonacci results; protect existing snapshot hashes and require separate promotion approval.

At this gate, do not run `daily_refresh.py` or `build_indicators.py`, regenerate rankings/Fibonacci, modify DuckDB or historical datasets, or switch the dashboard to new data. [Phase 9.4.2A implementation map](../PHASE_9_4_2A_IMPLEMENTATION_MAP.md) gives the later dependency order.

**Owner information needed:** promotion authority, required audit sign-off, immutable baseline hashes, staging root approval and rollback procedure.
