# QUANT NEXUS — v0.12 local development milestone
Date: 2026-12-02. Local quantitative research and paper simulation; not a production or broker-connected release.

## Verified functional baseline
Commit 2821c0e3d1f07d62b2696a5725d6ecff2fca52cd; PRs #16, #17, #18 merged into main.
- [Default backend and JS syntax](https://github.com/navmanshahia/TradingAgent/actions/runs/46859205746): 143 passed, 17 skipped, 1 warning.
- [PostgreSQL integration](https://github.com/navmanshahia/TradingAgent/actions/runs/46859205926): 8 passed, 1 warning.
- [Redis/LangGraph orchestration](https://github.com/navmanshahia/TradingAgent/actions/runs/46859205821): 3 passed.
- [Exchange-calendar, settlement and forward paper tests](https://github.com/navmanshahia/TradingAgent/actions/runs/46859205826): 9 passed.
- [Native Next.js browser](https://github.com/navmanshahia/TradingAgent/actions/runs/46859205800), [legacy browser](https://github.com/navmanshahia/TradingAgent/actions/runs/46859205760), [Docker smoke](https://github.com/navmanshahia/TradingAgent/actions/runs/46859205733): passed.
Test suites overlap; these are not additive unique-test counts. Forward data and financial providers were mock tested; prospective promotion policy tests use injected metrics. No owner credentials, live broker orders, or paid AI requests used.

## This milestone
- Opt-in single-security CAD or USD forward paper runs, explicit provider OPEN timestamp convention, completed cached snapshots, session continuity gate, receipt-time decision fence, separately funded owned managed ledger, optional worker, T+1 cash availability and restart/deduplication. Late-arriving OHLCV protective exits are simulations, not executable quotes. Missing bars block; pause suspends monitoring. Fixed single-currency funding, no FX risk in forward runs.
- A forward run may explicitly bind to a research profile and select a qualifying active promoted version for a new flat-position decision. Parameters are frozen in the proposal. No automatic modification of existing trades.
- Persistent watchlists and cache-only research screening; stale, missing and failed latest snapshots do not pass. No extra provider calls during screening.
- Optional read-only financial-feed adapter for documented Alpha Vantage endpoints (news, EPS, overview, statements, holdings, congress/insider records, options, dividends/splits and macro data). Consent, bounded retention and shared intraday request limits. Receipt-time ticker-matched news import; EPS summaries and other reviewed mappings. Unconfirmed response schemas preserved as raw snapshots, not invented or backdated. Real account access and response compatibility still unverified.
- Prospective online learning jobs from newly observed forward bars, fixed training/holdout windows, training-only candidate selection, embargo and holdout openings strictly after selection, fenced commits and optional research-only promotion. One-use holdout, friction stress, version compatibility and no real execution. Old observations without raw bar payloads are not reconstructed.
- Previous 25-role research system, 20 strategy hypotheses, 21 routed dashboard sections, historical/shadow experiments, managed CAD/USD accounts, optional T+1, fixed shared risk budget, synthetic legacy portfolios, PostgreSQL/Redis/LangGraph, auth and backup/recovery remain in place.

## Remaining engineering and release gates
1. Multi-asset live forward execution, independently verified provider timestamp/entitlement and actual market inputs; forward worker currently handles a single security per independent account. Historical synchronized multi-asset replay is separate.
2. Full common ledger migration, synchronized cross-account marked equity/daily loss/correlation and actual performance-based capital transfers/allocation. Existing accounts and balances intentionally preserved; risk guard uses a fixed scenario budget. No automatic capital transfers implemented.
3. Automated normalization of complete authenticated financial statements, holdings, congress and options responses, comprehensive licensed data coverage and historical point-in-time verification. Snapshot acquisition and reviewed import are implemented; real response contracts remain unverified.
4. Independent market out-of-sample validation and genuine forward profitability testing; prospective learning software is not evidence of trading returns.
5. Full native/legacy UX parity, sustained production load and chaos testing, database-native PITR, production identity and tenant isolation, independent security audit and deployment hardening. Local smoke tests are not a production certification.
6. Webull US sandbox read-only diagnostic remains; broker submission, account eligibility and actual reconciliation are not implemented/verified. No real-money order transport.
7. Owner-side authorized data, AI, SMTP, Telegram, hosting, TLS/secrets and deployment configuration. Paid AI disabled by default. No credentials should be committed.

## Local use
Install requirements and run `python -m uvicorn nexus.api:app --host 127.0.0.1 --port 8000`.
Optional Next.js: in next-ui, `npm install`, `npm run build`, `npm run start`; open http://127.0.0.1:3000.
See README.md, SECURITY.md, .env.example for optional worker and service configuration. Do not expose development servers publicly.
