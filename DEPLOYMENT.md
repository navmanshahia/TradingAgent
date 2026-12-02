# Deployment
Follow README local setup. Dockerfile and compose.yaml from baseline retained; bind host port to loopback only. Docker build not executed. Before migration, stop old server or use SQLite backup API; keep a separate copy of the database. To rollback, restore pre-upgrade database with original v0.1 source. Never expose this build publicly; production deployment requires identity, TLS, security review, backups and monitoring.

## Worker (v0.3)
Start API with `python -m uvicorn nexus.api:app --host 127.0.0.1 --port 8000`, then `python -m nexus.worker --interval 0.5` from another terminal with the same NEXUS_DB and venv. One worker per database. Use UI start/step/pause/resume/cancel. Ctrl-C stops worker; restart resumes persisted state if running. `python -m nexus.demo` uses a temporary database. `python -m nexus.backup backup.sqlite3` makes a consistent backup and verifies integrity; stop both services before restoring the file. Docker optional worker profile (`docker compose --profile worker up --build`) added but not tested. No public deployment until authentication and security are complete.

## v0.4
Normal local startup unchanged; migration v4 is additive. Back up previous database before upgrading. Optional read-only Webull SDK diagnostic and SEC configuration are documented in README.md. No paid APIs necessary. Browser and production deployment not verified.
