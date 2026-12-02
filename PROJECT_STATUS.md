# QUANT NEXUS v0.4 — local reserved order lifecycle and evidence research
Verified continuation of v0.3, **not a v1.0 release**. 53 baseline tests and 67 final tests passed. No paid AI or real-money execution. Same FastAPI/Python/SQLite and lightweight browser UI.

| Area | Status |
|---|---|
| Existing autonomous lab | Preserved; 25 scheduled roles, 16 local analysis/operational roles with differing depth; original 160-bar synthetic demonstration reproduced. Existing autonomous runner still uses its own proposal path. No independently scheduled parallel agents. |
| Pending orders | New local synthetic gateway: capped market and opening-only resting limit orders, reserve cash/risk, cancel, atomic replace, expire, idempotent execution/restart, partial fill with remaining quantity cancelled. Uses prior-volume liquidity proxy, not an order book. Only entries; exits use existing managed brackets. |
| Risk | Shared buy gate counts open reservations for all buy paths, exact quantity recheck on execution, emergency halt cancels reservations. Wall-clock risk date, no sector/correlation/FX, no complete global exposure model. |
| Evidence | Immutable-in-normal-SQL imported point-in-time records; nine research analyzers (news, earnings, congress, institutional, hidden gems, sentiment, macro, options, fundamentals). No independently verified feeds; current autonomous external roles remain blocked. |
| Strategy library | 14 original technical strategies with backtests; six new data-dependent research signal functions, not fully integrated into backtests/execution. All six disabled for autonomous trading. No market validation. |
| Webull | Read-only official SDK sandbox diagnostic, fixed US sandbox host and account checks, mocked contract only. No order transport, no SDK installed/tested, no Canadian verification or real account connection. |
| SEC | Read-only recent submissions metadata adapter; mock tests, no live request, no holdings parsing. |
| Dashboard | Eleven lightweight sections, pending controls and evidence research; API integration tests and JS syntax passed. Actual browser navigation blocked by environment policy. Next.js not implemented. |
| AI | Free deterministic mode only; no Claude or mandatory API costs. Ollama/OpenAI still pending. |
| Infrastructure | SQLite additive migration v4; prior data preserved. No PostgreSQL/Redis/LangGraph/WebSockets or production security. |

## Verified synthetic demonstration
160 bars, 1,227 agent tasks, eight round-trip trades, eight shadow comparisons, eight learning proposals, final cash $10,054.87 from $10,000, exact reconciliation. Results are generated from synthetic fixtures, not actual returns or proof of profitability. See DEMO_RESULTS.json.

## Remaining critical work
Authorized live/historical market data wired to isolated execution, replay-specific risk clock and exchange calendar, true residual multi-bar fills, broker reconciliation and sandbox order adapter, validated real-data strategies, independent concurrent scheduling, agent live evidence integration, CAD/USD accounting, advanced protective exits, full research pipeline, 20-page Next.js dashboard, optional AI, automated reports, security and production deployment. Do not claim these are complete. See HANDOFF.md.

## v0.5 research candidate
Added isolated explicit-source historical research API, all 20 strategies as backtest hypotheses, chronological rolling walk-forward with embargo, historical-time daily and drawdown gates for isolated research, dataset/evidence provenance hashes, and tests. The existing synthetic trading engine and its wall-clock limits remain unchanged. CI is required before acceptance. External market feeds, Webull execution, independent agents, production risk/FX, UI, reporting and deployment remain pending.

The historical research dashboard exposes the new API, saved run history and JSON export. The repository is still paper-only and not a complete v1.0 system.

## v0.6 candidate — persistent historical paper runner
Separate persisted virtual ledger, explicit source and authorization, 20 research hypotheses, single-bar atomic steps, pause/resume/cancel, next-opening simulated fills, prior-volume capacity, protective stops/targets/time exits, restart recovery and reconciliation. No real-time data or broker execution. Await CI. Existing synthetic runner and paper portfolios unchanged.

Additional local research increment: parallel explicit-universe scanner, nine imported-evidence analyses per symbol, portfolio cash reconciliation and report API/CLI, optional loopback Ollama advisory. None grants order authority. No verified real-time feed, distributed autonomous agents, actual model invocation, or production security. Await CI.

Additional pending lifecycle candidate: opt-in multi-bar residual limit fills, per-fill records, continuation-only aggregate exposure and risk checks, fee-aware conservative reservation, expiry/cancellation and residual cancellation after a protected lot exits. Existing immediate-cancel behavior retained. Await CI.

Additional local dashboard sections and opt-in TLS SMTP report CLI added. Historical worker stops and pauses affected run on error. SMTP and Ollama contracts are mock-tested only; actual endpoints are unverified. Dashboard remains lightweight HTML, not Next.js.

## v0.7 local candidate
Synchronized independent shadow strategy portfolios with equal capital, atomic group replay and restart, immutable research-review proposals using later nonoverlapping holdout, rule fingerprints, candidate-vs-champion results, and no automatic promotion. Await CI; live market evidence and broker execution remain unavailable.

Added persisted independently leased 25-role historical research batches with concurrent workers, expiry/retry fencing, immutable input snapshots, dependency-gated adjudication and no order authorization. Not yet the distributed live autonomous trading scheduler. Await CI.

Risk scenario analytics added: explicit timestamped CAD/USD conversion, sector concentration, aligned return correlation, and stress cases. Separate from execution gate. Daily report CLI with at-most-once persisted dispatch and optional Telegram transport; mock tests only, no actual scheduling or delivery configured.

Added four functional local dashboard sections (20 total): Shadow portfolios, Strategy learning, Agent workers, Portfolio scenarios. Extended Chromium smoke verification. Await CI; not a Next.js migration.

Optional single-operator token + TOTP sessions, hashed opaque tokens, expiry/revocation, replay rejection, login throttling and credential-free audit events added. Legacy loopback mode preserved. Production RBAC, deployment and independent audit still pending.

## v0.8 optional integration candidate
Authorized intraday Alpha Vantage research polling with cached provenance, stale-signal clearing, explicit entitlement, request spacing and daily reservation cap; optional OpenAI advisory with explicit per-call consent, disabled default, local estimated-cost budget and uncertain-cost retention. No authenticated external calls, no execution authority, and no provider billing guarantee. Await CI.
