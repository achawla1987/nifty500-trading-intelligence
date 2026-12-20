# Market data and calculation policy

- Preserve raw symbol, ISIN, OHLCV, notice text and source provenance. No synthetic market bars, zero-filled missing values or silent interpolation.
- Treat upstream Tej/FYERS price basis as `UNKNOWN` until supported by verified methodology evidence. The resolver's synthetic tests are not such evidence.
- Keep symbol identity and action applicability separate. An ISIN bridge needs a verified lineage decision; action evidence alone does not approve it.
- Record exchange session evidence explicitly. An unverified closure or special session is `UNKNOWN`, not a holiday.
- Historical as-of calculations limit bars to the session and decisions/notices to their known-at availability. Corrected research and as-known simulations require separate versions.
- Apply verified split/bonus factors once; retain event IDs, source fingerprints, target share basis and transformation history. Rights/demergers without supported terms remain unresolved.
- Show unavailable affected calculations and warnings explicitly. Unaffected fields may remain available; no artificial score credit for missing data.

The source schemas and unresolved evidence are documented in [the interface specification](../PHASE_9_4_2A_INTERFACE_SPEC.md) and [Phase 9.4.2B review](../PHASE_9_4_2B_CONTRACT_REVIEW.md).

**Owner information needed:** source licenses and usage rights, Tej/FYERS adjustment methodologies, delivery quantity basis, official notice availability timestamps, holiday/special-session sources and data retention policy.
