# NIFTY 500 project context

This directory records the local Market Integrity controls requested in Phase 9.4.3. It is a **new minimal structure**, not a recovered prior AI_CONTROL authority. The owner should confirm or replace its authority if another AI_CONTROL project exists.

- Project: standalone NIFTY 500 Stock Discovery and research application, historical data from January 2020 onward.
- Existing stack: Python, DuckDB, Parquet and Streamlit; FYERS is an incremental-data option, not an authenticated adapter in this project.
- Current task boundary: isolated shared resolvers and pure Python tests. No connection to live ranking, indicator, Fibonacci or UI calculation paths yet.
- Roles stated in the Phase 9.4.3 request: ChatGPT owns architecture and acceptance decisions; Gemini performs independent evidence research; Codex implements and tests. This is a workflow statement, not evidence approval.
- Source-of-truth design: [Phase 9.4.2B review](../PHASE_9_4_2B_CONTRACT_REVIEW.md), [interface specification](../PHASE_9_4_2A_INTERFACE_SPEC.md), [test specification](../PHASE_9_4_2A_TEST_SPEC.md).

**Owner information needed:** name/role of the person authorized to approve evidence, migrations and production promotion; location of any pre-existing authoritative AI_CONTROL material; retention and access requirements for evidence records.
