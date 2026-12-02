# QUANT NEXUS — v0.10 local development milestone
Date: 2026-12-02. **Local paper research software; not a production release.**

## Verification
Functional baseline: 74b93cb5c44fc85e6a3d16449f7672067d427d8b, merged PR #12 (head 2541882676ce184ab9dad286fb14ba846d4d36d1).
- [Default Python suite and JS syntax](https://github.com/navmanshahia/TradingAgent/actions/runs/46853063366): 129 passed, 11 skipped (optional service/dependency tests), 1 warning.
- [PostgreSQL integration and logical backup/restore](https://github.com/navmanshahia/TradingAgent/actions/runs/46853063613): 8 passed.
- [Redis and LangGraph orchestration](https://github.com/navmanshahia/TradingAgent/actions/runs/46853063385): 3 passed.
- [Exchange calendar data quality](https://github.com/navmanshahia/TradingAgent/actions/runs/46853063341): 3 passed.
- [Legacy browser](https://github.com/navmanshahia/TradingAgent/actions/runs/46853063495), [Next.js build/browser](https://github.com/navmanshahia/TradingAgent/actions/runs/46853063350), [Docker backup/restore/restart](https://github.com/navmanshahia/TradingAgent/actions/runs/46853063459): passed.
These suites overlap; do not sum them as unique test counts. Browser checks are representative, not exhaustive. No owner credentials, real-money orders, paid model requests or live-provider data were used.

## Implemented
- Five original USD virtual departments and legacy simulations preserved.
- Managed CAD/USD virtual accounts: separate native wallets, capped next-bar orders, reserves, prior-volume entry proxy, partial fills with residual cancellation, stop/target/trailing/time exits, FIFO manual partial exits, halt and reconciled append-only accounting. Explicit FX conversion and equity attribution separate FX revaluation, FX conversion friction and security-related movement.
- Shared managed portfolio replay: up to eight synchronized synthetic or historical CSV assets, explicit FX observations, per-account risk, atomic cursor/ledger step, deterministic request retries, replay ownership, restart and end/cancel liquidation. Existing independent research engines remain available.
- Exchange-session audit for XNYS and XTSE full regular-session intraday bars: holidays, early closes, missing or misaligned bars, zero volume and large price discontinuities; optional replay gate. Corporate-action adjustment claims are not independently verified.
- Historical CSV research, 20 strategy hypotheses, walk-forward, independent shadow leagues, technical parameter evolution and versioned research-only champion registry. No automatic promotion into trading.
- 25-role independent research job system, optional PostgreSQL/Redis services and deterministic LangGraph DAG, durable SQL leases and recovery. No distributed broker execution.
- Local token/TOTP and viewer/researcher/operator roles; 21-section legacy and Next.js workbenches. Existing UI remains available; full UX parity and independent security audit not established.
- SQLite default; optional PostgreSQL, transactional migration into a pristine schema, private application-data logical backup/restore into a different pristine schema. Tested recovery of a populated replay and subsequent independent step. Active sessions are excluded.
- Replay fault injection verifies rollback after ledger mutation; 128 concurrent repeated requests across 16 cursor batches verified once-only advancement. No sustained production capacity claim.
- Localhost nonroot Docker deployment smoke, optional notification and AI adapters.

## External integrations and production limitations
1. Webull US sandbox diagnostic remains read-only. Account jurisdiction, eligibility, approved credentials and actual sandbox reconciliation are unverified. No outbound broker order implementation or authorization.
2. Licensed market-data and comprehensive research feeds still need owner-side access, timestamp/entitlement validation, independently verified corporate actions, and independent real-market out-of-sample testing. Imported historical/synthetic data and calendar checks are not proof of market validity.
3. The shared CAD/USD managed engine supports both replay sources, but legacy engines and accounts remain intentionally isolated; no cross-account global risk, T+1 settlement, tax basis or automatic migration. The opening FX observation is assumed available at that opening and constant within its bar. Protective exits model full liquidation; real liquidity is not established.
4. Research registry promotion is not trading authorization; actual execution strategy approval, independent market validation and online retraining remain outside this milestone.
5. No owner production deployment, external security audit, TLS/secret-manager configuration, tenant isolation, sustained load/chaos testing or database-native disaster recovery/PITR has been performed. The PostgreSQL backup is bounded logical application data with corruption checksum, not encrypted database-native recovery.
6. Optional Alpha Vantage, SEC metadata, Ollama, OpenAI, SMTP and Telegram adapters require owner configuration and live verification. Paid AI defaults off. Do not commit credentials or backup files.

## Start locally
Install requirements and run `python -m uvicorn nexus.api:app --host 127.0.0.1 --port 8000`.
Optional Next.js: Node 20.9+; `cd next-ui`, `npm install`, `npm run build`, `npm run start`; open http://127.0.0.1:3000.
README.md and SECURITY.md document optional dependencies, credential settings, storage and recovery. Do not expose development servers publicly.

## Development
[PR #12](https://github.com/navmanshahia/TradingAgent/pull/12) contains this milestone. Earlier PRs #1–#11 remain in main history.
