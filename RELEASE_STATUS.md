# QUANT NEXUS — v0.8 local development milestone
Date: 2026-12-02. **Not a production or v1.0 release.**

## Verification
The implementation at 8df5032dc33f6434109eaad799d5ce25402b8ff6 was merged in PR #6 (main merge c23d7987abd46a98bcaf4bdb4884bf353854bd7a).
- 105 pytest tests passed; inline JavaScript syntax passed.
- Chromium end-to-end smoke passed (historical research, paper replay, scanner, reconciliation, shadow league, agent jobs and navigation).
- Backend: https://github.com/navmanshahia/TradingAgent/actions/runs/46846690719
- Browser: https://github.com/navmanshahia/TradingAgent/actions/runs/46846690858
- PR #5: https://github.com/navmanshahia/TradingAgent/pull/5
- PR #6: https://github.com/navmanshahia/TradingAgent/pull/6

## Implemented and locally tested
- Five existing USD virtual departments; synthetic autonomous experiments; pending-order reservations, multi-bar residual limit fills, protective exits and emergency halt.
- Explicit historical CSV research, 20 strategy hypotheses, chronological walk-forward, persisted isolated historical paper runner with CAD/USD denomination and restart.
- Independent equal-capital shadow leagues; synchronized replay, rule fingerprints and append-only chronological challenger reviews. No strategy is automatically promoted.
- Independent research agent batches: 25 role jobs, up to eight local workers, durable leases, retry/recovery and chief dependency barrier. External roles analyze supplied evidence or remain blocked. Existing synthetic execution scheduler remains separate.
- Research scanner, cash reconciliation, explicit FX portfolio scenario valuation, sector exposure, matched-interval correlations and stress tests.
- 20 functional HTML/JS dashboard sections; Chromium smoke, not complete browser coverage or Next.js.
- Optional single-operator token plus TOTP, session expiry/revocation, login throttling, no-store and audit events.
- Optional SMTP and Telegram daily dispatch CLI, deduplicated local records. Requires configuration and OS scheduler.

## Implemented adapters, not authenticated or verified against live services
- Alpha Vantage compact daily and opt-in intraday research polling: licensed entitlement required for intraday; local request limit, freshness window and no synthetic fallback. No exchange calendar or production execution.
- SEC recent submissions metadata, imported evidence analyzers; no comprehensive holdings, earnings, options, news or congressional feeds.
- Local Ollama advisory and consent-gated OpenAI Responses advisory; both optional. Paid mode defaults to disabled and zero budget. Local cost estimate is not an external billing cap.
- SMTP and Telegram: mock contract tested; no messages sent.

## Release blockers / unfinished engineering
1. Webull: US sandbox read-only diagnostic only. No outbound order submission or authenticated reconciliation. Official SDK country list reviewed and Canada is not listed; verify eligibility and sandbox credentials on the owner's machine. Do not work around regional restrictions.
2. Authorized market data: verify actual provider entitlements, timestamps, corporate actions, data licensing and trading calendar; independent out-of-sample market validation. No synthetic gate authorizes real market orders.
3. Unified historical/synthetic autonomous execution and portfolio risk: actual CAD/USD multi-currency ledger, exchange-day clock for main engine, enforced sector/correlation limits, full partial exit/reconciliation and additional liquidity scenarios.
4. Independent autonomous strategy learning: research-only reviews exist; no automated promotion or retraining, no independent verified live evidence or live agent deployment.
5. Production engineering: Next.js migration, PostgreSQL/Redis/LangGraph or explicitly justified alternatives, multi-user RBAC, TLS/secret management, external audit, fault and load testing, backup/restore drill, and deployment to a selected environment.
6. Actual broker, AI, data and notification credentials/configuration, licenses and account permissions must stay local. No paid request or real-money order was submitted during development.

## Start locally
Install requirements, then run `python -m uvicorn nexus.api:app --host 127.0.0.1 --port 8000`.
Use README.md and SECURITY.md for optional integration settings. Do not expose the development server publicly. Keep API secrets and personal financial data out of source control. No strategy or backtest constitutes verified profitability.
