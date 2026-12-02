# QUANT NEXUS — v0.11 local development milestone
Date: 2026-12-02. Local paper simulation and research; not a production release.

## Verified functional baseline
Commit b8ac3393ff0ced52664ddc79bd28a96ef3899a13; PRs #13, #14 and #15 merged into main.
- [Default backend and JS syntax](https://github.com/navmanshahia/TradingAgent/actions/runs/46855936271): 137 passed, 13 optional tests skipped, 1 warning.
- [PostgreSQL](https://github.com/navmanshahia/TradingAgent/actions/runs/46855936286): 8 passed.
- [Redis/LangGraph](https://github.com/navmanshahia/TradingAgent/actions/runs/46855936524): 3 passed.
- [Exchange calendars and T+1 settlement](https://github.com/navmanshahia/TradingAgent/actions/runs/46855936401): 5 passed.
- [Native Next.js browser](https://github.com/navmanshahia/TradingAgent/actions/runs/46855936416), [legacy browser](https://github.com/navmanshahia/TradingAgent/actions/runs/46855936285), [Docker smoke](https://github.com/navmanshahia/TradingAgent/actions/runs/46855936503): passed.
Suites overlap. No external account access or real money execution tested.

## This milestone
- Durable opt-in recurring research scheduler, explicit pause/resume, fenced leases, duplicate-bar suppression, atomic creation of 25-role research batches, persistent worker recovery. Requires authorized configured data; provider tests are mock-based. Research only.
- New CAD/USD accounts may opt into T+1 cash availability (calendar dependency). USD uses XNYS, CAD uses XTSE by assumption; proceeds are locked until the next session date. Existing accounts and portfolio replays retain instant settlement.
- Optional shared fixed-CAD-budget risk gate across selected non-replay currency accounts and the original five departments. Configured FX, symbol and sector classification, pending reservations and planned-risk limits; unknown/conflicting classifications block entry. Does not combine independent experiment capital or establish synchronized marked equity.
- Native Next.js imported OHLCV chart with candlesticks, volume, EMA9/EMA21/SMA20, history range, OHLCV inspection. Imported options-chain analytics for quotes, spread, expiry summaries and model Greeks. Actual provider data unverified.
- Explicit later-data historical paper experiment can freeze a qualifying promoted research champion version and parameters; overlapping holdout dates and incompatible fingerprint rejected. Existing runs unchanged by promotion or rollback. Local worker supports advancing a selected portfolio replay.
- Existing 25 research roles, 20 strategy hypotheses, 21 dashboard sections, legacy synthetic portfolios, CAD/USD managed execution, independent historical/shadow replays, PostgreSQL/Redis/LangGraph, authentication, backup and recovery are retained.

## Remaining software engineering / validation
- Continuous real-market forward paper execution with decision-time/quote-time alignment, session-aware recovery and independently verified inputs; research scheduler does not place orders.
- Full shared ledger migration and synchronized global marked equity, realized loss, correlation and settlement across all legacy/managed/replay accounts. Existing ledgers intentionally isolated; fixed-budget guard is opt-in.
- Online strategy retraining and active strategy promotion beyond explicitly authorized new historical paper runs; independent real-market out-of-sample validation and capital-allocation policy.
- Comprehensive authenticated financial/news/institutional/congressional/options adapters and coverage; imported evidence analytics do not prove feed connectivity.
- Full native/legacy UX parity, professional terminal features beyond imported chart, sustained load/chaos testing, database-native PITR, production identity/tenant isolation/security hardening and independent audit.
- Webull US sandbox diagnostic remains read-only; outbound sandbox order implementation and eligibility are not established. No live-money order path.
- Actual licensed market data, AI, SMTP and Telegram configuration and verification, approved hosting environment/TLS/secrets/deployment. Credentials must remain local, not in GitHub. Paid AI disabled by default.

## Local use
Install requirements and run `python -m uvicorn nexus.api:app --host 127.0.0.1 --port 8000`.
Optional native UI: in next-ui, `npm install`, `npm run build`, `npm run start`, then http://127.0.0.1:3000.
See README.md, SECURITY.md and .env.example. Do not expose development servers publicly.
