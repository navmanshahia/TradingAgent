# QUANT NEXUS — v0.9 local development milestone
Date: 2026-12-02. **Local paper research software, not a production or v1.0 release.**

## Verification
Functional baseline: 9c0665640c41d330e03a5fa70d4089f6319ec886, after merging PRs #7–#11.
- [Default Python suite and JavaScript syntax](https://github.com/navmanshahia/TradingAgent/actions/runs/46850960435): 118 passed, 7 skipped (optional service tests), 1 warning.
- [PostgreSQL integration](https://github.com/navmanshahia/TradingAgent/actions/runs/46850960255): 6 passed against a real service.
- [Redis and LangGraph orchestration](https://github.com/navmanshahia/TradingAgent/actions/runs/46850960283): 3 passed, including independent research worker processes.
- [Legacy browser smoke](https://github.com/navmanshahia/TradingAgent/actions/runs/46850960330), [native Next.js build/browser smoke](https://github.com/navmanshahia/TradingAgent/actions/runs/46850960424), and [Docker deployment/backup/restore/restart smoke](https://github.com/navmanshahia/TradingAgent/actions/runs/46850960279): passed.
The suites overlap; counts should not be summed as unique tests. Smoke coverage does not constitute an independent security or production audit.

## Implemented
- Existing five USD virtual departments, synthetic autonomous experiments, pending orders, reservations, partial fills, protective exits, emergency halt. Synthetic autonomous entries now share the pending-order gateway at the next opening.
- Isolated CAD/USD multi-wallet paper ledger with dated user-supplied marks, explicit FX exchange, FIFO partial exits, native/base currency P&L, reconciliation and enforced concentration/correlation/risk/loss limits. The existing balances were not migrated.
- Historical CSV research and restartable replay, 20 strategy hypotheses, walk-forward evaluation, independent shadow leagues, chronological challenger reviews, scanner, portfolio scenarios and evidence tools.
- Research evolution registry with bounded parameter search, training-only selection, later nonoverlapping one-use holdout, embargo, minimum trades, friction stress, versioned champion, optional research-only promotion, rollback and retirement. It does not change active trading rules or approve live execution.
- 25-role durable research jobs with optional distributed Redis wake hints and SQL claim/recovery; real deterministic LangGraph fan-out and chief dependency barrier. No distributed trading orders.
- Local token/TOTP authentication and viewer/researcher/operator permissions, expiry, revocation and audit. 21 legacy sections and 21 routed native Next.js workbench sections. Legacy UI retained; feature parity and independent security testing are not complete.
- Optional PostgreSQL with transactional integer-cent ledger support, dedicated schema lock, and SQLite-to-pristine-PostgreSQL migration with counts and content verification. SQLite remains default; no owner's database was migrated.
- Localhost nonroot Docker configuration and verified backup/restore/restart smoke. Optional SMTP/Telegram scheduled-report dispatch support.

## External integrations not verified against the owner's accounts
Alpha Vantage historical/intraday research, SEC metadata, Ollama, consent-gated OpenAI advisory, SMTP and Telegram adapters remain optional. Mock/contract tests do not establish account access, entitlements, costs or successful live delivery. Paid AI is disabled by default; no paid request was submitted. No broker order was submitted.

## Remaining release blockers
1. Webull US sandbox diagnostic is read-only; no authenticated broker reconciliation or outbound order submission. Confirm jurisdiction/account eligibility with Webull and configure approved sandbox credentials locally. Do not bypass restrictions.
2. Authorized provider credentials, data licenses, actual timestamp/freshness and calendar/corporate-action validation, comprehensive research feeds, and independent out-of-sample market testing are still required. Research metrics are not verified profitability.
3. Synthetic, historical and multi-currency ledgers are intentionally isolated. Currency wallet exits are manual simulated fills with planned protective brackets, not automated protective execution; settlement, complete FX cash attribution and unified global risk/execution are unfinished. The five original departments remain USD.
4. Research registry promotion is intentionally separate from actual trading strategy approval. No automated real-market trading or online retraining is authorized.
5. Production hosting, TLS/secrets, independent security audit, tenant isolation, sustained fault/load testing, PostgreSQL backup/restore and actual owner database cutover remain unverified. Redis/LangGraph distribute research jobs, not trading writes. PostgreSQL serializes ledger transactions by schema.
6. Owner-side configuration and verification of optional broker/data/AI/notification services remain necessary. Keep all secrets local and out of source control.

## Start locally
Install requirements, then run `python -m uvicorn nexus.api:app --host 127.0.0.1 --port 8000`.
For the optional Next.js UI, use Node 20.9+ and in another terminal run `cd next-ui`, `npm install`, `npm run build`, `npm run start`; open http://127.0.0.1:3000.
See README.md and SECURITY.md for PostgreSQL, Redis, LangGraph, authentication and migration instructions. Do not expose either development server publicly.

## Merged development
[PR 7](https://github.com/navmanshahia/TradingAgent/pull/7) · [PR 8](https://github.com/navmanshahia/TradingAgent/pull/8) · [PR 9](https://github.com/navmanshahia/TradingAgent/pull/9) · [PR 10](https://github.com/navmanshahia/TradingAgent/pull/10) · [PR 11](https://github.com/navmanshahia/TradingAgent/pull/11).
