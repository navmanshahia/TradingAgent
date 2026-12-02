# Developer review (not an independent audit)
- High: existing shared risk windows use wall-clock date rather than simulation date; isolated replay accounting required before market-driven automation.
- High: broker send/reconciliation is not implemented; a read-only SDK diagnostic does not establish safe order execution. Keep disabled.
- High: existing autonomous synthetic smoke gate does not constitute real-market validation; do not authorize market-derived automatic entries until independent validation.
- Medium: pending fill liquidity proxy and opening-only behavior are deliberately conservative abstractions, not verified matching rules; partial residual is cancelled. Real order lifecycle, fees and partial exits require further work.
- Medium: evidence availability and provenance are assertions supplied by user; as-of filtering cannot validate accuracy or detect retrospective data revisions. Historical data survivorship/coverage issues remain.
- Medium: SQLite local token/origin checks are not production authentication; no public deployment. Existing journal triggers not tamper-proof.
- Medium: actual browser testing was blocked; API and syntax checks do not prove browser functionality.
No independent third-party audit conducted. No v1.0 approval.
