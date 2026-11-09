# Async search and notifications (2026-11-09)

The production entrypoint is now `app.asgi:create_api --factory` (one Uvicorn
worker). It mounts the existing Flask factory at `/` after its own async search
routes. Account/profile/tag REST contracts and signed Flask cookies remain.
The `paper-aggregator run` CLI also launches ASGI. Flask-only CLI stays for
`init-db`; it does not expose the new search API.

Defaults: SQLite accounts in Flask instance directory, WAL SQLite search,
metadata snapshots, saved searches and mail ledger. A configured PostgreSQL
account database is still supported with the production extra; the search
store remains SQLite. No data migration from PostgreSQL is automatic.

Search modules: `search/types.py`, `providers.py`, `ranking.py`, `store.py`,
`service.py`. `notifications.py` owns double opt-in, preferences, budgets and
Resend. Providers share one bounded AsyncClient, but each has a global serial
pacing lock. Multiple processes/replicas sharing a key are unsupported until
rate coordination is added. arXiv>=3 s; S2_RPS must match the granted key quota.

GET /api/search uses validated query/filter parameters. The first successful
source can return before the other finishes; session polling continues.
Original provider list positions determine RRF k=60 after conservative
identifier/title deduplication and metadata merging. Only served positions
freeze; unseen positions can be recomputed. POST /expand follows stored
provider cursor/token without re-fetching preceding pages. Defaults 200/100,
page size 20, cap 3000. S2 date/citation modes use fixed bulk batches up to1000.
Snapshots expire at the original TTL; reading does not extend freshness.

Notification sending is off by default. Saving with consent triggers an email
confirmation only when configured; POST on its unguessable link activates.
Unsubscribe and email changes disable sends. Delivery aliases per user and
mail batch idempotency prevent repeats. Batches older than23 h stay for manual
review. Broader/newer mail candidates expand only up to the same configured
pool limit; a capped backlog does not advance its watermark. Notifications
must be invoked over HTTPS using the scheduler Bearer secret.

`.memory/` documents predating this note describe the preserved legacy Flask
and three VM deployment. README.md and this note supersede their runtime,
provider, cache, and default deployment guidance. Old Terraform is unchanged
and still starts Flask; the ASGI systemd unit/Compose are the MVP path.

Tests: old Flask smoke suite + `tests/test_search.py` HTTP mocks. Offline quality
method and 20 queries live in `evaluation/`; actual relevance needs independent
human judgments. No synthetic quality claims are accepted.

## 2026-11-09 — OpenAlex/Crossref extension
Default sources: arXiv 200 + OpenAlex 100 + Crossref 100, all parallel. S2 is
optional when its key is configured. `catalogs.py` supplies the two adapters.
OPEN_ALEX_API_KEY is accepted alongside OPENALEX_API_KEY; keys use Bearer
headers. OpenAlex requests have a persisted SQLite UTC daily count (default500,
including retries). No paid rerank/semantic/content operations are requested.
Provider failures cool down60 s (auth300 s). An all-provider outage can use
same-owner/query data up to24 h old, explicitly stale and never emailed.
Citations retain per-source counts and choose OpenAlex>S2>Crossref, never sum.
UI shows provider status, source links, OA URL and citation provenance.
Crossref newest uses bounded offset pagination because its live API rejects
published-date sorts combined with cursor; relevance/citations use cursors.
Source-list cache versioning prevents reuse of old two-source snapshots.
