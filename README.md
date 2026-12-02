# QUANT NEXUS v0.12 — local quantitative research and paper simulation

Local quantitative research workstation. **Paper simulation only; no live execution code, no Webull order execution.**

## Install and start

Extract the archive. From the `quant-nexus` folder, with Python 3.11+:

```sh
python -m venv .venv
```

Windows PowerShell: `.\.venv\Scripts\Activate.ps1`; macOS/Linux: `source .venv/bin/activate`.

```sh
python -m pip install -r requirements.txt
python -m uvicorn nexus.api:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. API: http://127.0.0.1:8000/docs. Optional Docker configuration: `docker compose up --build` (not tested here). Do not expose the development app publicly.

## Autonomous laboratory (new in v0.3)

Open **Autonomous lab**. Choose a department, rule and number of bars. Observation mode does not trade. To run the explicitly synthetic experimental strategy, select Autonomous synthetic experiment and check Permit simulated entries. The default Trend continuation rule passes the fixed synthetic smoke gate; other rules may be rejected. No real market strategy is validated.

In a second terminal with the same virtual environment and NEXUS_DB setting, run:

```sh
python -m nexus.worker --interval 0.5
```

The worker advances the persisted synthetic sequence and runs each queued task. Alternatively click Step one bar repeatedly. Pause freezes the clock, resume continues, cancel liquidates simulated positions at the last mark. Emergency halt blocks new entries while bars and protective exits can still advance. Do not run multiple workers intentionally. Observation is free and no AI APIs are used. Manual/assisted mode inside the runner currently observes; the existing manual paper terminal remains available separately. The chosen department ledger is affected by experimental paper trades; use the isolated demo below to avoid changing existing data.

For a fresh, isolated, no-credentials demonstration:

```sh
python -m nexus.demo
```

The demo creates a temporary database, runs 160 synthetic bars, restarts at bar 60, checks ledger reconciliation and prints a JSON report. It never touches your configured portfolio database. To back up the existing local ledger:

```sh
python -m nexus.backup backup.sqlite3
```

Stop both services before restoring a backup to NEXUS_DB. Keep the original file separately.

## Existing v0.2 features retained

1. Open **Managed simulation**. Commit a DEMO2 synthetic bar (default close $100). Create a managed buy with stop $98 and target $105. The engine sizes the position using deterministic rules and a simulated close-plus-5-bps fill.
2. Submit another later bar with high above $105 or low below $98. The engine automatically records a simulated exit. A bar touching both uses conservative stop-first ordering. Gap stops can lose more than planned. Trailing stop changes take effect on the next bar. Halt blocks new entries but preserves protective exits.
3. Create an alert, then submit a new bar meeting its threshold. Alerts are one-shot and are recorded in the tape and audit journal.
4. In **Research & predictions**, choose candidates and run a chronological holdout or tournament. Default candles are synthetic; optionally upload a timezone-aware OHLCV CSV (maximum 2,500 bars). No strategy is approved or promoted automatically. A single holdout is exploratory and repeated testing can contaminate it.
5. Record a prediction against the latest tape mark and an expiry timestamp later than that mark. Submit subsequent bars and evaluate expired predictions. Outcomes are committed once, using the first available bar at or after expiry.
6. **Agents** runs the existing 25 role evaluations and now stores each individual result. External-data roles still block; evaluation never authorizes an order.
7. **Terminal** retains v0.1 manual simulation and chart replay. Manual positions have cost-basis equity proxies and are not automatically closed by tape bars.

## Historical data adapter (optional)

Set `ALPHA_VANTAGE_API_KEY` in your local shell, not in chat or source code. Use `GET /api/providers/daily/AAPL` through API docs. The adapter requests compact daily unadjusted bars, excludes the current date and fails closed on missing/mismatched data. No key is bundled; only mocked contract tests were run. Verify data entitlement, exchange coverage, early close and corporate action handling before financial research. The provider is not wired to continuous scans or execution. Export returned bars to the historical CSV format if needed.

## Safety, migration and tests

Backup your previous SQLite file before replacing project files. Set `NEXUS_DB` to the existing database path to preserve data; startup applies additive migrations through v4. Existing order IDs without intent records reject retry rather than assuming a matching order. All balances remain USD. Only fully marked departments have meaningful marked equity; otherwise values are proxies. No real-money API exists.

`python -m pytest -q` runs tests. See PROJECT_STATUS.md, DEVELOPMENT_ROADMAP.md, TESTING_REPORT.md, INTEGRATIONS.md and SECURITY.md for exact limitations.

## New in v0.4: reserved paper orders and evidence research

The local pending-order gateway supports capped market and resting limit **entries on synthetic DEMO tapes only**. First commit a bar in Managed simulation. Open Pending paper orders, select the same symbol, choose quantity, a maximum price, stop, target and an expiry after the last committed mark. The cash reserve is quantity × cap + $1 entry fee; the risk reserve includes both $1 fees. A later synthetic opening can fill the order (5 bps friction, subject to cap); limit fills are opening-only. The model uses 1% of the prior bar volume as a capacity proxy, not actual available liquidity. Partial execution is terminal and cancels the remainder; no multi-bar residual fills. Orders expire at the first bar at or after expiry. A halt cancels all open reservations. Existing immediate simulated entry methods also respect pending reservations. Protective exits use the existing tape. Daily loss dates still use wall-clock time, not replay dates.

The Evidence research tab stores user-provided research records with explicit publication timestamps. JSON templates are examples, not financial facts. Replace all sample numbers with sourced facts, using consistent monetary units and currency. Query by symbol and historical timestamp; records published later are excluded. The nine research analyzers provide limited deterministic calculations (not connected live agents). Six event-dependent strategy hypotheses can be evaluated against matching historical OHLCV CSV plus imported evidence; none is execution-eligible. The existing 14 technical strategies are unchanged. All rates reported as fractions (e.g. 0.10 means 10%) unless the supplied series uses other units. Sources and timestamps are not independently authenticated. Do not use this as a live signal service.

### Optional read-only providers

- SEC submissions: set `SEC_USER_AGENT` locally to your identifying application name and contact email; request `GET /api/providers/sec/{cik}` using the API docs. This returns recent filing metadata, not holdings or an automatic Form 13F parser. No live request was made during development.
- Webull: see the official SDK setup at https://developer.webull.com/apis/docs/sdk/. If your account is eligible and you have authorized **sandbox** credentials, install the official SDK locally, then set `WEBULL_SANDBOX_APP_KEY`, `WEBULL_SANDBOX_APP_SECRET`, and `WEBULL_SANDBOX_ACCOUNT_ID` in the local environment. Run `python -m nexus.webull_paper`. It configures the US sandbox host before calling account list, requires an exact CASH account match, and reads balances/positions. No order methods are exposed. Mocked tests only; no connection or Canadian eligibility has been verified. Keep credentials on your own machine; never send them to ChatGPT or commit them. No SDK is required for the normal local application.

All other launch commands and the isolated v0.3 autonomous demo remain supported. This release is not production-ready and does not satisfy the full v1.0 specification.

## v0.5 research increment (candidate)
Use API docs `POST /api/historical/research` with explicit ticker, source, CAD/USD currency, OHLCV CSV, candidates and `mode` (`single` or `walk_forward`). No synthetic fallback. `GET /api/historical/strategies` lists all 20 research hypotheses. Walk-forward folds use chronological training, embargo, and disjoint test windows, with isolated marked-equity risk gates and a recorded data/evidence hash. Results are persisted in experiments, never in the five trading portfolios. CAD is a denomination label for each independent experiment, not FX accounting. Research-only; no live execution, real data verification, or strategy approval. This candidate does not complete v0.5 or v1.0.

The Historical research dashboard now supports CSV upload, strategy selection, historical experiment comparison, equity visualization, saved experiment retrieval and JSON export. This is an API/JavaScript syntax-tested local interface, not a browser-rendered production dashboard.

## Persistent historical paper runner (v0.6 candidate)
Use `/api/historical-paper/start` with explicit source, symbol, CSV, currency, strategy and mode (`observation` or `experiment` with `experimental=true`). Advance via `/api/historical-paper/{id}/step`, or `python -m nexus.worker --historical-run ID`. Pause, resume and cancel are available via `/control`. The separate virtual ledger persists across restart, uses prior volume and next-opening fills, conservative protective exits and replay-local loss checks. It cannot touch the primary portfolios or send broker orders. Historical prices and evidence are user supplied, not independently verified. Residual fills are cancelled; no full market calendar or FX conversion. Schema v5 is additive.

## Local scanner, reporting and optional advisory model
`POST /api/scanner/research` accepts up to 20 explicitly sourced OHLCV datasets, freezes their as-of evidence and evaluates independent symbol jobs concurrently. It is not a live market scanner; score counts matching research hypotheses only. `GET /api/reports/portfolio` and `python -m nexus.reporting --output report.json` provide reconciliation and separate historical-run summaries. For optional local Ollama, install and run Ollama on the same machine, set `NEXUS_ENABLE_OLLAMA=1`, and call `/api/ai/local/advisory` with a locally installed model, question and research context. Loopback only, no cloud fallback, no order authority; mock-tested only. No email delivery, paid AI or externally authenticated feed is enabled.

The pending-order gateway also supports opt-in `limit_gtc` residual orders. It keeps per-fill records and conservative remaining cash/risk reserves; lots have separate protective exits. Any filled lot exiting cancels the residual, as does expiry or halt. Existing `limit` and `market` behavior stays unchanged. This remains an opening-only synthetic liquidity approximation, not an actual exchange matching engine.

The local dashboard now includes Historical paper trading, Research scanner, Risk & reconciliation, and Local AI advisory. Report email is explicitly opt-in: set `NEXUS_SMTP_HOST`, `NEXUS_SMTP_USER`, `NEXUS_SMTP_PASSWORD`, `NEXUS_REPORT_FROM`, `NEXUS_REPORT_TO` and optionally `NEXUS_SMTP_PORT` locally, then `python -m nexus.reporting --email`. SMTP uses TLS with certificate verification; only mock tests, no delivery performed. Schedule this CLI using an OS scheduler if desired. Keep secrets local. UI tests cover route/markup and JavaScript syntax; full browser behavior not independently validated.

## Synchronized independent shadow portfolios and strategy review
`POST /api/shadow/start` creates 2–8 independent equal-capital historical paper portfolios on one frozen dataset. `/api/shadow/{id}/step` advances all members atomically; `/control` pauses, resumes or cancels them. Individual members cannot be stepped or controlled separately. A strategy-code fingerprint prevents continuation under changed rules. `/api/learning/review` compares two completed, strictly disjoint chronological leagues with the same configuration: selection is based only on training; the chosen candidate is compared to the fixed champion in holdout. Each holdout is consumed once. Reviews are append-only and research-only, never automatically promoted. Generated test fixtures are not market validation.

## Persisted independent research agents
Create a frozen-input batch with `/api/agent-batches/start`, then drain through `/api/agent-batches/{id}/drain` or `python -m nexus.agent_queue BATCH_ID --workers 4`. Twenty-five independently leased role jobs use up to eight worker threads and compute outside the SQLite write lock. The chief adjudicator waits for all other jobs, expired leases recover, stale results are fenced and three failed attempts stop the batch. Nine evidence-dependent roles remain blocked without imported evidence. This is separate from the existing synthetic autonomous execution queue; no agent can submit orders.

## Risk scenario analysis and scheduled report checks
`POST /api/risk/scenario` values explicitly supplied positions and cash in a chosen CAD/USD base currency using a timestamped user-supplied USD/CAD rate. It rejects stale/future inputs, calculates sector/currency exposures, matched-interval local-currency correlations and separate stress scenarios. This is research valuation, not a new multi-currency execution ledger or automated sector cap. For report scheduling, configure SMTP or Telegram locally and run `python -m nexus.notifications --channel email --hour 18` (or `telegram`) from an OS scheduler, default America/Vancouver. A persistent per-channel/day reservation suppresses repeat deliveries even after uncertain failures. Telegram requires `NEXUS_TELEGRAM_TOKEN` and `NEXUS_TELEGRAM_CHAT`; no external sends have been verified. Delivery history is read-only via `/api/reports/dispatch-history`.

The existing local browser interface now has 20 sections, including independent Shadow portfolios, Strategy learning, Agent workers and Portfolio scenarios. It is still a lightweight HTML/JS UI, not a Next.js application. Chromium smoke verification covers the new shadow and independent agent workflows as well as previous pages.

Optional local two-factor session mode is documented in SECURITY.md; the Settings section has a token + authenticator sign-in and logout. No default secrets are created. This does not authorize public deployment.

## Optional authorized market watch and paid advisory
`NEXUS_ENABLE_MARKET_WATCH=1` and `NEXUS_AV_ENTITLEMENT=delayed` or `realtime` enable the local Alpha Vantage intraday poller when you have the matching subscription and data rights. See https://www.alphavantage.co/documentation/. Run `python -m nexus.market_watch AAPL MSFT --entitlement delayed --seconds 60` locally, or manually poll from Research scanner. Request reservations, spacing and daily caps are local; stale data clears signals. Requested entitlement and estimated bar availability are not independently verified. The feed never trades.
Optional paid OpenAI advisory uses the Responses API (https://developers.openai.com/api/reference/resources/responses/methods/create), disabled by default. Set `NEXUS_ENABLE_OPENAI=1`, `OPENAI_API_KEY`, `NEXUS_OPENAI_MODEL`, `NEXUS_OPENAI_MONTHLY_CENTS`, `NEXUS_OPENAI_INPUT_USD_PER_MILLION` and `NEXUS_OPENAI_OUTPUT_USD_PER_MILLION` locally. Every request requires explicit context-transmission and cost consent; no tool calls, automatic retry or automatic fallback. The local cost reservation is an estimate based on configured prices and input/output bounds, not a guarantee of provider billing. Review actual usage and set provider-side billing controls. Both adapters have mock contract tests only; no actual subscription or cloud requests were made.

## Current release status
See [RELEASE_STATUS.md](RELEASE_STATUS.md) for the consolidated verified v0.12 local milestone, integration limitations and remaining v1.0 release blockers.

## Separate CAD/USD paper execution ledger
`/api/currency-ledger/start` opens independent virtual CAD and USD wallets; `/mark` advances a user-supplied timestamped valuation snapshot, `/exchange` explicitly exchanges cash (10 bps simulated spread), `/buy` and `/sell` simulate whole-share fills at the committed mark with one native-currency dollar fee per fill. FIFO partial exits retain native and base-currency costs. Persistent idempotent journal and cash/share reconciliation. Entry gates enforce 0.5% planned trade risk, 10% position, 25% sector, 15% correlated/unknown pair, 3% planned open risk, 2% daily loss and 10% drawdown. The simulation clock is not wall-clock execution. Stops/targets are planned brackets, not automatic orders in this manual ledger; no price freshness guarantee, settlement, corporate actions, taxes, broker execution or full FX cash attribution. Existing five portfolios remain unchanged. All inputs are unverified user-supplied research data.

Optional multi-user local RBAC is available with viewer, researcher and operator permissions, independent token/TOTP accounts and server-enforced route allowlists; see SECURITY.md. This does not make public hosting safe.

The CAD/USD paper ledger dashboard includes account creation, timestamped marks, FX conversion, manual simulated buy/sell and reconciled journal. Docker Compose remains localhost-bound, non-root and capability-dropped, with `/healthz`. The CI container workflow checks restart persistence and restores a SQLite backup into a separate file. It does not deploy a public service or install an OS scheduler.

Synthetic autonomous entries now use the pending-order gateway at their explicitly eligible next opening, with an internal owned order, cash/risk reservation, prior-bar liquidity proxy and persisted fill record. The proposal itself is not a cash reservation until that opening; no broker connection. The historical and CAD/USD ledgers remain isolated.

## Native Next.js workbench (parallel frontend)
Start FastAPI on `127.0.0.1:8000`, then in `next-ui` run `npm install`, `npm run build`, `npm run start` (Node 20.9+). Open `http://127.0.0.1:3000`. The native React App Router workbench exposes 21 routed sections with OpenAPI-derived forms, CSV upload, tables, equity curves and JSON/CSV export. It shares the existing backend and database and supports existing local auth. External requests require explicit actions. The API bridge accepts only local hosts and a loopback backend, and keeps tokens in page memory. This is a parallel migration, not full feature/UX parity with the legacy dashboard; the legacy interface remains supported at port 8000. Browser CI validates a representative subset. Do not expose either service publicly.

## Optional PostgreSQL storage
Install `pip install -r requirements-postgres.txt`, set `NEXUS_POSTGRES_DSN` locally and optionally `NEXUS_POSTGRES_SCHEMA` (default `quant_nexus`, a dedicated schema). Run the existing API/worker commands; explicit `Store(path)` still uses SQLite. A static-SQL compatibility layer preserves integer cents, foreign keys, append-only triggers and transaction-wide per-schema advisory locks. This is a serialized single-workstation PostgreSQL alternative, not horizontally scaled execution. To copy an existing SQLite database, stop API/workers, back up the database, set the target DSN and run `python -m nexus.db_migrate /path/to/nexus.sqlite3 --schema quant_nexus`. The source is snapshotted, older schema migrated only in the copy, target must be pristine, table counts and hashes are verified atomically, login sessions are reset and the original file remains unchanged. Review output and independently reconcile before manually switching; SQLite remains default. Use a dedicated non-superuser database role, restrict access and configure PostgreSQL backup/restore separately.

## Optional distributed research orchestration
Install `pip install -r requirements-orchestration.txt`. Configure `NEXUS_REDIS_URL` and a unique `NEXUS_REDIS_NAMESPACE` per database/environment. Create an agent batch and use `/api/agent-batches/{id}/dispatch`; start one or more `python -m nexus.distributed` processes (use the same PostgreSQL schema for cross-process/host research). Redis is a bounded wake-hint queue, not the authoritative job ledger: durable SQL leases fence duplicate execution, and SQL fallback recovers lost hints. No orders are permitted. Optional `/api/agent-batches/{id}/graph` runs a LangGraph DAG: data validator first, four concurrent role groups, chief after the dependency barrier, then report. SQL persists job results across graph restarts; no LLM or paid tools. Real Redis/PostgreSQL services and LangGraph are covered in CI; this remains research orchestration, not distributed broker execution.

## Research-only automatic parameter evolution
The Strategy learning section now includes a versioned research registry. Create a per-symbol/currency profile (`/api/evolution/start`), select a candidate using only training data (`/train`) from up to 24 bounded technical-rule/ATR/target/holding-period variants, then provide a strictly later holdout (`/evaluate`). A minimum five median-bar-interval time embargo, single-use nonoverlapping holdout, 10-trade minimum in training and test, score improvement, positive net return, drawdown caps and doubled-friction stress gate apply. Explicit `auto_promote=true` changes only the research champion version if every gate passes. Subsequent training uses that version. Profiles support proposal discard, version rollback and retirement; results and version history are append-only. No existing portfolio, synthetic execution strategy or external broker is changed. User-supplied prices remain unverified; promotion is not independent market validation. Both local dashboards expose the registry.

## Managed CAD/USD paper execution
Create a currency account with `execution_mode=managed` (old accounts remain manual). Commit a synchronized `/advance` OHLCV snapshot, then `/queue` a capped entry with native-currency cash reservation, protective bracket, expiry in bars, optional trailing stop and maximum holding bars. On the next eligible snapshot, the opening price plus simulated slippage and previous-bar 1% volume proxy determine the fill; residual is cancelled. Existing portfolio risk gates are rechecked at fill. The same atomic snapshot processes gap stops, conservative stop-first ambiguity, target fills and time exits, with trailing changes effective on the next bar. Protective exits assume full liquidation, not available market liquidity; fees are capped at proceeds for tiny protective exits. All held/reserved symbols require bars, and managed accounts cannot use direct buys or marks. Explicit cancellation is available; halt cancels managed reservations at the next advance and still permits exits. Both dashboards expose these controls. No real broker transport.

## Unified multi-asset managed portfolio replay
The native Next.js CAD/USD section includes `/api/portfolio-replay/start`, `/step`, `/control` and status. A run holds up to eight exactly synchronized historical CSV assets, or explicitly synthetic DEMO fixtures, and one supplied FX observation per bar. Each step atomically processes orders and protective exits using the same CAD/USD ledger, then evaluates only the committed data prefix to queue next-opening technical signals. Account ownership prevents direct mutation; an explicit expected cursor makes retries safe. Observation mode never places orders; experiment mode requires explicit consent. End/cancel liquidates at committed marks. This is a separate paper account with per-account risk, not a migration of legacy portfolios or global cross-experiment capital. Supplied FX is assumed known at opening and constant within the bar; market provenance and session calendars are not independently verified. No broker orders.

Optional exchange-session quality audit: install `requirements-market-quality.txt`; use `/api/data-quality/audit` or Next.js Research scanner. The calendar library validates XNYS/XTSE full regular-session intraday bars against the supplied open/close label and 1/5/15/30/60-minute interval, including holidays and early closes, and reports missing/misaligned bars, zero volume and large price gaps. It requires explicit adjustment policy/source, but cannot verify provider-adjusted data or actual corporate actions. Portfolio replay can opt into this gate per historical asset via `exchange`; a failed calendar blocks that run. No provider authentication is implied.

PostgreSQL application-data backup/restore: set the DSN privately, then `python -m nexus.pg_backup snapshot /private/path/nexus.json --schema quant_nexus`; use `python -m nexus.pg_backup restore /private/path/nexus.json --schema quant_nexus_restore` for a different pristine schema. The consistent bounded snapshot excludes active sessions, preserves ordered journals and is checked against a SHA-256 digest; the restore validates schema version, table columns and contents transactionally. Never expose backup files; checksum detects corruption, not malicious modification. This is an application-level backup, not encrypted database-native backup, WAL/PITR or complete server recovery. The integration test restores a populated replay and advances it independently. Replay regression tests inject a failure after ledger mutation and run 128 repeated concurrent step requests; no production capacity claims.

The CAD/USD journal now records exact base-equity change attribution: prior native cash and holdings revalued at the new FX rate, explicit FX conversion friction, and residual security mark/execution movement (including fees/slippage/rounding). Summed attribution reconciles to current minus initial equity; existing events without this field remain explicitly unclassified. This is a sequential marked-equity attribution, not tax cost basis or a separately additive breakdown of realized security P&L. Available wallet cash excludes open reservations.

## Continuous scheduled market research
Create an initially paused schedule in Next.js Research scanner or `/api/research-schedules/start`, then explicitly resume it. With licensed market-watch settings already configured, set `NEXUS_ENABLE_RESEARCH_SCHEDULER=1` and run `python -m nexus.research_scheduler` locally. Each due schedule claims a durable fenced lease, polls the existing quota-limited adapter, ignores stale or duplicate completed-bar timestamps, creates a frozen 25-role research batch atomically, and drains persisted jobs. Pausing fences in-flight publication. Missing evidence remains blocked, and no order or paid AI is authorized. The scheduler is not a live trading service. Provider access is mock-tested only.

Optional `settlement_mode=t1` on new CAD/USD accounts locks simulated positive sale proceeds until the next exchange session; equity includes receivables, but purchases and FX conversion use only settled unreserved cash. Install `requirements-market-quality.txt`. The model assumes USD securities use XNYS and CAD use XTSE, credits at the next session date, and requires valid trade dates; it is not broker clearing, margin, or full cross-exchange settlement. Existing accounts and portfolio replay retain instant settlement. Next.js schema forms expose the new mode.

## Opt-in shared exposure budget
Next.js Risk & reconciliation exposes `/api/risk/global-exposure/configure`: explicit fixed CAD capital budget, scenario USD/CAD, selected non-replay currency accounts and optional five legacy departments, with legacy ticker-to-sector labels. The shared transaction gate checks proposed and reserved exposure at entry/reservation (including GTC residuals) against symbol, sector and planned risk caps. Missing/conflicting sector classifications fail closed. Protective exits remain available; existing accounts and independent replay runs are not automatically combined or migrated. This uses conservative cost/mark proxies and configured FX, not synchronized cross-account equity, global realized loss or market correlation. Explicitly clear to disable; default off.

The native Paper terminal supports imported OHLCV chart analysis with prefix-only EMA9/EMA21/SMA20 and volume; Evidence research supports imported per-contract options chains with quote age, bid/ask spread, liquidity screen, expiry-level put/call totals and optional European-model delta/gamma/vega based on supplied implied volatility. Data remain source-explicit and unverified; no live option chain, directional flow inference or options execution.

An explicitly authorized historical portfolio experiment may select `research_profile_id` for an asset. At run creation it resolves and freezes the active qualifying promoted version and its ATR, target ratio and hold parameters; the symbol/currency and rule fingerprint must match, and the supplied replay interval must start strictly after the version's holdout. Existing runs do not switch on registry rollback/promotion. This is later-data paper experimentation, not live execution or independent profitability evidence; the managed replay fill model differs from the research backtest. Run `python -m nexus.worker --portfolio-run RUN_ID` to advance a selected local portfolio replay until completion or pause.

## Forward-only local paper simulation
Install requirements-market-quality.txt; configure the existing licensed MarketWatch and research scheduler. Create a paused experiment in Next.js Autonomous lab (`/api/forward-paper/start`) with explicit experimental consent and confirmed provider OPEN timestamp labeling, a single USD/XNYS or CAD/XTSE asset, and separately funded virtual cash. Resume, opt in locally with `NEXUS_ENABLE_FORWARD_PAPER=1`, and run `python -m nexus.forward_worker` alongside the research scheduler. The worker consumes saved successful snapshots only, never calls a broker, and processes a proposal only at an opening strictly later than recorded decision receipt. It checks full regular-session intervals and contiguous new bars; missing data blocks and clears proposals. Protective exits use the existing modeled OHLCV rules; pause suspends monitoring; stop requires no positions or reservations. This is a single-security forward paper model, not live executable quotes or proof of data entitlement. Late received bars can model protective exits after the fact; do not interpret them as real fills. Real data connectivity is not tested.

Optional `research_profile_id` binds a new forward run to the currently eligible promoted version at each new flat-position decision. The version must match the symbol/currency and current research fingerprint, and its recorded promotion/evaluation must already exist at receipt time; the holdout must end before the signal bar. No eligible version means no new proposal. Parameters are frozen into each proposal; no new strategy can change an open position or existing proposal. This is not automatic retraining or cross-account capital allocation.

Persistent watchlists are available in Next.js Research scanner: save up to 50 explicit tickers, choose interval/entitlement, screen cached results by technical match count and relative volume. Missing, stale or failed-latest snapshots never pass. No network request or trade action is made by screening. Lists are shared within the local workspace; operator manages them, researchers may screen them.

## Optional licensed financial feeds
With an authorized Alpha Vantage key and permission to retain provider data locally, set `NEXUS_ENABLE_FINANCIAL_FEEDS=1`. The Evidence research workspace supports explicit consent-gated requests for news, EPS, company overview/income/balance/cash flow, institutional holdings, congressional/insider disclosures, US options, dividends/splits, and CPI/policy-rate series (`MACRO` symbol). See [official API documentation](https://www.alphavantage.co/documentation/). Intraday and financial requests share a persisted daily attempt budget and minimum spacing; the existing legacy daily adapter remains separate. Raw responses are bounded, saved with receipt timestamp and hash, and never silently imputed or used as historical availability. EPS estimates are summarized; ticker-matched news can be explicitly imported into existing evidence at receipt time. Other categories require reviewed normalized mappings of required fields, not automatic inferred quantities or timestamps. Provider schema/entitlement and coverage still need real-account validation. No request is made by default, no external orders, and no credentials should be placed in code or committed.

## Prospective online research learning
Forward runs now retain exact observed bars and receipt timestamps. Create a paused online-learning job for an existing matching research profile and forward run, with explicit consent, 100–500 training and holdout bars, and up to four candidate strategies. Resume and set `NEXUS_ENABLE_ONLINE_LEARNING=1`; run `python -m nexus.online_learning` locally. Training consumes new observations after job creation, freezes a candidate, and waits for holdout openings strictly after the selection time and embargo. The SQL-fenced commit and existing research gates enforce one-use holdouts, version matching and optional research-only promotion. New cycles use only later observations. Pausing fences in-flight registry commits. A stopped job is immutable; an outstanding holdout must be resolved before stopping. Historical observations before this version lack full bar payloads and are not reconstructed. No live capital allocation, real trades or independent market validation. A forward run can separately opt into the profile's qualifying promoted versions only for new flat-position decisions.
