# Market Integrity architecture

The foundation has five isolated modules: `security_identity.py`, `corporate_action_resolver.py`, `exchange_sessions.py`, `price_basis.py` and `market_context.py`. `market_context.py` assembles independent identity, action, session and basis decisions into a dated context. Current calculation engines do **not** consume this context yet.

```text
curated source/evidence inputs + versioned decisions
    -> identity / actions / sessions / price basis
    -> market context + field-specific issues
    -> future indicator, ranking, chart and Fibonacci adapters
```

The modules have no DuckDB adapter and do not approve real NSE identity, corporate actions, official calendars or Tej/FYERS price basis. The existing [Phase 9.3 staging implementation](../phase93_migration.py) remains a separate reproduction path. The planned integration dependencies and boundaries are in [the implementation map](../PHASE_9_4_2A_IMPLEMENTATION_MAP.md).

**Owner information needed:** approved source adapters, evidence storage and versioning format, deployment topology and ownership of any authoritative architecture document outside this workspace.
