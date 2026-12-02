# Roadmap
- v0.1 / v0.2: baseline retained, 42 tests rerun.
- v0.3: persistent local agent tasks, synthetic worker, autonomous laboratory, deterministic next-open entries and exits, shadow comparison, learning proposals and backup. 53 tests pass. No distributed agent processes or LangGraph.
- v0.4: implement robust order state machine and authorized Webull sandbox contract, licensed market ingestion, real clock/calendar, partial fills and pending capital reservations. Canada account eligibility unverified.
- v0.5: six data-dependent strategy implementations, point-in-time data, FX ledger and global sector/correlation risk, rigorous walk-forward / blind test design.
- v0.6: true shadow portfolios, strategy version registry, promotion/retirement gates, debate, missed-rally and ablation research.
- v0.7: production frontend, chart library, WebSockets, all 20 pages.
- v0.8: authorized research data providers, scheduled reports/notifications, optional Ollama and strictly budgeted OpenAI.
- v0.9: PostgreSQL / Redis / LangGraph as needed, RBAC and security, deployment, independent audits and tests.
- v1.0: blocked until acceptance criteria are actually verified. No real-money path in any release.

## v0.4 actual milestone
Delivered synthetic pending-order lifecycle, reservation-aware common risk gate, nine imported-evidence analyzers, six research signal hypotheses, mock-tested read-only SEC and Webull diagnostics, two dashboard sections. Phase v0.4 is still incomplete. Prioritize replay clock and isolated historical/authorized-price paper execution, then proper broker transport and reconciliation. Do not promote to v1.0.
