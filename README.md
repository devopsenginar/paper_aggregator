# Research Paper Aggregator

Search arXiv, OpenAlex, and Crossref from one web interface. Create an account to follow arXiv topics, save filtered searches, and opt in to email digests of new matches. Semantic Scholar is optional.

A single Uvicorn worker serves the FastAPI search and notification APIs alongside the Flask account, profile, and web UI. SQLite stores accounts by default and keeps search sessions, subscriptions, provider usage, and delivery history in a separate database.

## Quick start

Run these commands from the repository root with Python 3.11 or newer.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
cp -n .env.example .env
# Set SECRET_KEY in .env to a long, randomly generated value.
python run.py
```

Open [the web app](http://localhost:5000/) and create an account or sign in. Startup initializes the databases and seeds the built-in arXiv tags. The installed CLI can also start the app with `paper-aggregator run --port 5000`.

| Path | Purpose |
| --- | --- |
| `/` | Sign-in and research workspace |
| `/profile` | Account settings and followed arXiv topics |
| `/docs` | FastAPI search and notification API |
| `/swagger-ui` | Flask account and tag API |
| `/api/health` | Public health check |

### Docker Compose

Run Compose after preparing `.env`.

```sh
docker compose up --build -d
```

Open [the Docker app](http://localhost:5100/). Set `APP_PORT` to change the host port. The container listens on port 5000 and stores both SQLite databases in the `paper_data` volume mounted at `/data`.

## Search and ranking

- Search by keyword or exact arXiv category. Filter by date range, open-access status, or minimum citations. Title, author, and abstract searches use the providers that implement those fields. The API also accepts `fields_of_study` for exact matching against available metadata.
- Relevance search initially targets 200 arXiv, 100 OpenAlex, and 100 Crossref candidates. With Semantic Scholar enabled, it targets another 100 from that source. The initial response can be provisional while providers are still working. The interface polls for updates, then enables pagination with 20 results per page by default.
- **Discover more papers** continues from available provider cursors. The default candidate limit is 3,000. During expansion, already displayed positions stay stable while metadata and the remaining order can update.
- Deduplication uses source IDs, normalized DOIs, and versionless arXiv IDs. An exact long title, first author, and publication year can also match records when any identifiers shared by the two records agree.
- Relevance uses reciprocal rank fusion with `k=60`. **Newest first** and **Most cited** use the corresponding provider sort where available and order the retrieved results by date or citation count. Citation counts remain separate in `citation_counts`. The displayed count prefers OpenAlex, then Semantic Scholar, then Crossref. Missing metadata stays unknown and cannot satisfy an exact filter.
- The cache is scoped to the signed-in user, provider list, and normalized query and filters. A provider failure leaves other sources available. If all applicable sources fail, the service can show a labeled cached snapshot up to 24 hours old. Those results are excluded from expansion and email digests.

### Search and saved-search API

These endpoints use the same Flask session cookie as the web app. Poll the returned `session_id` while `loading` is true, and request expansion when `can_expand` is true.

```text
GET    /api/search?q=federated%20learning&sort=relevance
GET    /api/search/{session_id}?page=2&page_size=20
POST   /api/search/{session_id}/expand
GET    /api/saved-searches
POST   /api/saved-searches
POST   /api/saved-searches/{id}/pause
POST   /api/saved-searches/{id}/resume
DELETE /api/saved-searches/{id}
```

A saved search takes a name and a query object.

```json
{
  "name": "Federated learning",
  "query": {"q": "federated learning", "sort": "relevance"}
}
```

For email delivery, send `"email_consent": true` and optionally a separate `email`. If omitted, the app uses the account address.

## Configuration

Copy [.env.example](.env.example) for the full list of settings.

| Setting | Behavior |
| --- | --- |
| `SECRET_KEY`, `SESSION_COOKIE_SECURE` | Session signing key and secure-cookie setting. Set the latter to `true` when serving over HTTPS. |
| `DATABASE_URL`, `SEARCH_DB_PATH` | Local defaults are `instance/accounts.sqlite` and `instance/search.sqlite`. |
| `PORT`, `APP_PORT` | Local development and Compose host ports, defaulting to 5000 and 5100. |
| `SEARCH_PROVIDERS` | Defaults to `arxiv,openalex,crossref`. The app automatically adds `semantic_scholar` when its API key is set. |
| `ARXIV_CANDIDATES`, `OPENALEX_CANDIDATES`, `CROSSREF_CANDIDATES`, `S2_CANDIDATES`, `MAX_CANDIDATES` | Initial provider targets and total candidate cap. The app clamps the total cap to 1,000–10,000. |
| `SEARCH_CACHE_TTL`, `MAX_CACHE_SESSIONS`, `SEARCH_CONCURRENCY` | Default cache lifetime of 1,200 seconds, 200 stored search sessions, and two concurrent searches. |
| `OPENALEX_API_KEY` or `OPEN_ALEX_API_KEY` | Enables OpenAlex cursor pagination. Keyless searches use the first page only. |
| `OPENALEX_DAILY_REQUEST_LIMIT` | Local UTC daily request budget. Defaults to 500 attempts with a key. Keyless requests use a fixed limit of 50. Retries count toward the budget. |
| `ARXIV_INTERVAL`, `OPENALEX_INTERVAL`, `CROSSREF_INTERVAL` | Minimum spacing between requests to each source. Defaults are 3, 1, and 0.5 seconds respectively. |
| `CROSSREF_MAILTO`, `PROVIDER_USER_AGENT` | Optional contact email for Crossref and the user agent sent to providers. |
| `SEMANTIC_SCHOLAR_API_KEY`, `S2_RPS` | Optional Semantic Scholar API key and request pacing. Defaults to 1 request per second. |
| `COMMERCIAL_MODE`, `S2_COMMERCIAL_LICENSE_CONFIRMED` | In commercial mode, Semantic Scholar requests require the license-confirmation flag. |
| `NOTIFICATIONS_ENABLED`, `RESEND_API_KEY`, `RESEND_FROM` | Enable email delivery and configure the Resend sender. Delivery is disabled by default. |
| `PUBLIC_BASE_URL`, `SCHEDULER_SECRET` | Base URL for email links and Bearer secret for internal endpoints. |
| `NOTIFICATION_INTERVAL`, `RESEND_DAILY_BUDGET`, `RESEND_MONTHLY_BUDGET` | The default minimum interval between scheduled attempts for a subscription is 86,400 seconds. Local send budgets default to 90 per day and 2,700 per month, which are also the maximums. |

Semantic Scholar uses a separate bulk endpoint for date and citation sorting. Its fixed batches can return up to 1,000 records at a time, so `S2_CANDIDATES` controls the initial relevance target only.

For PostgreSQL accounts, install `python -m pip install '.[production]'` and set `DATABASE_URL` to the PostgreSQL connection string. Search and notification data stays in SQLite. Migrate existing accounts separately when switching account database backends. The supplied Compose setup explicitly selects SQLite for both databases.

## Email digests

**Save search** keeps a reusable search on the research shelf. **Follow this topic** opts the submitted address into email and attempts to send the first digest immediately when delivery is configured and there are new matches. The opt-in takes effect upon submission and leaves the profile address unchanged.

Users can pause, resume, or remove a subscription from the research shelf and unsubscribe from a digest. Following the same query with the same address reuses the subscription. Changing the account email stops delivery to subscriptions tied to the previous profile address. Each account can have up to 20 saved searches and subscriptions combined.

To enable delivery, verify a sender domain in Resend and set `NOTIFICATIONS_ENABLED=true`, `RESEND_API_KEY`, `RESEND_FROM`, `PUBLIC_BASE_URL`, and `SCHEDULER_SECRET`. Use the public HTTPS origin for email links. Configure an external scheduler or cron job to make the following request.

```text
POST https://YOUR_HOST/internal/notifications
Authorization: Bearer YOUR_SCHEDULER_SECRET
```

A run handles up to 20 due subscriptions. Scheduled digests search newest first, starting from the last completed check or the time the user opted in. Digests include up to 20 matching papers and both HTML and plain-text versions. SQLite records previously reserved papers for each account and counts reserved batches against the send budget. Retries reuse the original Resend idempotency key and stop once a batch is 23 hours old. See the [sample HTML digest](artifacts/email-preview.html).

## Deployment and data

For a single VM, install the app under `/opt/paper-aggregator` with its virtual environment at `/opt/paper-aggregator/.venv`. The [systemd service](deploy/paper-aggregator.service) runs as `paperapp`, reads `/etc/paper-aggregator.env`, and defaults to SQLite under `/var/lib/paper-aggregator`. Run one Uvicorn worker and one replica so provider pacing and notification locks stay in one process. Use persistent storage, back up both databases with SQLite's backup mechanism, and serve public traffic through an HTTPS reverse proxy.

The repository also includes three-VM teaching setups for [Google Cloud Terraform](terraform/) and [OrbStack](Taskfile.yml). Both use Nginx, the Uvicorn systemd service, and a separate PostgreSQL database for accounts. Their environment file overrides the unit's SQLite account default, while search and notification state stays on the backend VM. [systemd environment-file precedence](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html#EnvironmentFile=)

The private repository tracks starter snapshots at `instance/accounts.sqlite` and `instance/search.sqlite`. They contain account and subscription data. A local run with default paths uses these files directly. Compose initializes its own volume unless the snapshots are explicitly restored there. Git tracks the snapshots as binary files. To exchange a fresh snapshot, use SQLite's backup mechanism and agree on which copy to restore. Keep the snapshots private and share real `.env` values separately.

## Tests and evaluation

```sh
python -m pytest -q
node --check app/static/app.js
node --check app/static/profile.js
```

The [20-query evaluation](evaluation/README.md) compares Semantic Scholar alone with the arXiv and Semantic Scholar RRF ranking. It records cold and warm latency, cache hits, provider HTTP success, CPU usage, and peak memory. Human judgments are required to compute Precision@10 and nDCG@10. The [default-provider smoke results](evaluation/catalogs-2026-11-09-smoke.json) cover source behavior for arXiv, OpenAlex, and Crossref.

`GET /internal/metrics` uses the same scheduler Bearer secret and reports in-process request and provider counts, cache hit ratio, and p50/p95 latency for up to the last 1,000 search and page responses.

## Code map

| Path | Responsibility |
| --- | --- |
| [app/asgi.py](app/asgi.py) | FastAPI entry point and Flask mount |
| [app/routes/](app/routes/) | Flask accounts, followed topics, and health route |
| [app/search/](app/search/) | Provider adapters, ranking, search sessions, and SQLite storage |
| [app/notifications.py](app/notifications.py) | Subscriptions, digest scheduling, and delivery |
| [app/email_content.py](app/email_content.py) | HTML and plain-text email content |
| [app/templates/](app/templates/) and [app/static/](app/static/) | Web UI and email templates |

See the [work log](WORK_LOG.md) for implementation history and earlier validation results.
