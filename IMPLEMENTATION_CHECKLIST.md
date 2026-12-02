# v0.3 implementation checklist
Baseline independently rerun locally: 42/42 tests. This checklist is requirements-group based, with code/test evidence and honest blockers. No independent external reviewer has audited the release.

| Original section | Current status | Evidence / remaining gap |
|---|---|---|
| 1 Mission | Partial | Local autonomous synthetic workflow; not production v1.0. |
| 2 Cost restrictions | Tested Free Mode | No Claude or paid AI calls, locked $0; Ollama / Hybrid pending. |
| 3 Audit | Tested | Existing code and docs inspected, 42 baseline tests rerun; checklist and handoff maintained. |
| 4 Agents | Partial | `autonomy.py` schedules 25 roles; 16 local roles operate to differing depths, nine external blocked; separate processes, full role functionality, external evidence pending. |
| 5 Communication | Tested local subset | `auto_tasks`, persistent correlation, priority, deduplication, task outputs, retries, dead state, cancellation, heartbeat; no distributed event bus, leases, timeouts or full configurable frequencies. |
| 6 Market scanning | Partial / externally blocked | Synthetic scan per bar; 14 technical hypotheses, read-only daily adapter. No live exchange universe or calendar-aware scheduler. |
| 7 Webull | Externally blocked / not implemented | Official US sandbox documentation reviewed; Canadian entitlement and credentials needed; no SDK/order adapter or contract tests yet. |
| 8 Autonomous trading | Tested synthetic subset | `autonomy.py`, `worker.py`, `demo.py`, `test_autonomy.py`; next-open workflow, decisions, exits, reconciliation, research. Assisted/manual runner modes observe only. |
| 9 Entry/exit | Partial | Simulated next-open, gap filter, expiry, deterministic stop/target/time/previous trailing; no partial exits, resting orders, breakeven or live quotes. |
| 10 Risk | Partial | Existing atomic sizing, loss/drawdown, halt, duplicate, open risk and new unmarked exposure block; sector/currency/correlation/liquidity/overnight rules pending. |
| 11 Budget | Partial | Five USD ledgers, integer cents, existing marks and transaction safety; CAD, reservations, custom departments pending. |
| 12 Strategy library | Partial | 14 technical rules; six data-dependent rules not implemented. Synthetic eligibility not market validation. |
| 13 Time Machine | Partial | Original chronological replay, holdout/bootstrap, new synthetic sequence; point-in-time real events, full walk-forward, delisted universe/corporate actions pending. |
| 14 Learning | Tested local subset | Post-exit prefix holdout, proposal records; no strategy version/promotion/parameter search pipeline. |
| 15 Shadow | Tested local subset | One prospective alternative 3R target per actual entry; isolated P&L; full shadow portfolios and statistical significance pending. |
| 16 Debate | Partial | Role findings and opposing deterministic review; no multi-perspective independent debate room or models. |
| 17 Congressional/institutional | Externally blocked / pending | Explicit missing-provider states; disclosure ingestion not implemented. |
| 18 Hidden gems | Externally blocked / pending | Explicit missing-provider state; financial screening not implemented. |
| 19 Advanced intelligence | Partial | Prediction append-only triggers, basic role statistics, cost screen; missed rally, ablation, manipulation detection, crash protection extensions and retirement pending. |
| 20 Market intelligence | Externally blocked / pending | Nine external roles unavailable; authorized data adapters/fixtures pending. |
| 21 Frontend | Partial | Nine usable lightweight sections; 20-page Next.js rewrite pending. |
| 22 Charts | Partial | Existing canvas charts and replay; professional charting pending. |
| 23 Agent visualization | Partial | Polling activity cards, decisions, results, heartbeat; interactive network pending. |
| 24 Notifications/reports | Partial | Existing synthetic threshold alerts and CSV journal; SMTP/Telegram/schedules/calendar pending. |
| 25 Architecture | Partial | FastAPI/SQLite transactional schema v3, worker; PostgreSQL, Redis, LangGraph, WebSockets, Next.js pending. |
| 26 AI costs | Tested Free Mode | $0 locked; configurable budgets and optional model integrations pending. |
| 27 Security | Partial | Local guard, reserved symbol ownership, risk gateway, append-only triggers, backup; production identity/RBAC/2FA/rate limiting/audit pending. |
| 28 Testing | Tested local subset | 53 passing tests, including baseline; browser e2e, real provider, security and deployment tests pending. |
| 29 Deployment | Partial | CLI worker, backup, Docker profile, local instructions; Docker/VPS not tested. |
| 30 Development order | In progress | v0.3 local milestone with some v0.4–0.6 functionality; release gate unmet. |
| 31 Implementation rules | In progress | Real code and tests, known gaps preserved; no misleading v1.0 claim. |
| 32 Demo | Tested synthetic subset | DEMO_RESULTS.json; 160 bars, restart, eight closed trades, learning; tests cover stale proposal, halt, duplicate and failure. No live-provider failure test. |
| 33 Documentation | Implemented | Status, checklist, roadmap, handoff, docs and milestone Git commits in working repository. |
| 34 Final instruction | In progress | Functional local research milestone; external blockers and substantial coding remain. |

## v0.4 delta against v0.3 checklist
| Requirement | Current status / evidence |
|---|---|
| Pending order lifecycle and reservations | Tested local subset — `nexus/pending.py`, `engine.py`, `stream.py`, `test_pending.py`; capped market/limit, expiry, cancel/replace, partial-then-cancel, cash/risk reservations, shared deterministic gate. Multi-bar residual, real order book, broker execution and reconciliation pending. |
| Nine data-dependent agents | Implemented research subset — `evidence.py`, `test_evidence.py`; imported records only, separate from autonomous runner; live feeds and full functionality pending. |
| Six missing strategies | Implemented signal subset — `event_signals`, `test_evidence.py`; not backtest-integrated/market-validated; disabled for execution. |
| Point-in-time evidence | Tested local subset — `EvidenceStore.asof`, append-only triggers; user asserts publication time and source; no external authentication. |
| Webull | Externally blocked / partial — `webull_paper.py` read-only official SDK diagnostic with mock tests; real integration and paper order transport pending. |
| SEC | Partial — `providers.SECSubmissions`, mock contract; recent filings metadata only. |
| Dashboard | Partial — 11 sections; JS syntax and API checks, browser navigation blocked; no Next.js. |
| Tests | Tested local subset — 67 passing; baseline preserved; not independent production validation. |
| Other v0.4–v1.0 requirements | Status unchanged from earlier checklist unless explicitly listed above. |
