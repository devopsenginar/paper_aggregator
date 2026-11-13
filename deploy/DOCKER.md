# Docker deployment and scaling

The Compose stack runs seven service roles, plus a one-shot initializer:

```mermaid
flowchart LR
    Browser --> Gateway[Nginx :5100]
    Gateway --> API[API replicas]
    API --> PostgreSQL
    API --> Redis[Redis / RQ]
    Redis --> Workers[Search worker replicas]
    Workers --> PostgreSQL
    Workers --> Providers[arXiv / OpenAlex / Crossref / S2]
    API --> Notifications[Notification service]
    Scheduler --> Notifications
    Notifications --> PostgreSQL
    Notifications --> Redis
    Notifications --> Resend
```

| Service | Default instances | Responsibility |
| --- | ---: | --- |
| `gateway` | 1 | Same-origin HTTP entrypoint, dynamic DNS discovery and balancing across API replicas |
| `api` | 2 | Account/profile/UI routes, search submission and polling, subscription management |
| `search-worker` | 2 | Execute queued retrieval, deduplication and ranking |
| `notifications` | 1 | Serialize initial digests and scheduled email work |
| `scheduler` | 1 | Trigger notification checks every 300 seconds |
| `postgres` | 1 | Accounts, snapshots, subscriptions, delivery ledger and request budgets |
| `redis` | 1 | Durable RQ queue, distributed provider locks, pacing and cooldowns |
| `migrate` | exits after success | Initialize tables and import the SQLite snapshots once |

All Python services use the same non-root application image. Database and Redis
ports are private to the Docker network. Only the gateway publishes a port,
bound to `127.0.0.1` by default. Internal scheduler/metrics endpoints are not
exposed through the gateway. Readiness checks test database and Redis access.

## Start

On this machine, Docker Desktop uses the `desktop-linux` context. The system
Docker Engine uses `default`; their images, containers and volumes are separate.
Select Desktop before managing the application in its UI:

```sh
docker context use desktop-linux
```

```sh
python3 tools/docker_env.py
docker compose --env-file .env.docker up -d --build --wait
```

Open http://localhost:5100. Existing account passwords continue to work.
The generated `.env.docker` contains random deployment secrets, is ignored by
Git, has mode 0600, and is preserved when the generator is run again. Keep it
with your backup: replacing its database password does not rotate an existing
PostgreSQL role automatically.

Provider credentials and other existing settings can remain in `.env`.
`.env.docker` overrides values that it contains. Email is disabled in the new
deployment until `NOTIFICATIONS_ENABLED=true` is explicitly configured there.
Configure `RESEND_API_KEY`, `RESEND_FROM` and a reachable `PUBLIC_BASE_URL` before
enabling delivery. The scheduler observes the existing per-subscription cadence;
it does not change the email retry behavior discussed in the inspection.

## Existing data and persistence

On the first startup, the initializer reads `instance/accounts.sqlite` and
`instance/search.sqlite` through a read-only bind mount. It imports accounts,
password hashes, tags, searches, subscriptions, tokens, delivery history and
provider budgets into a new PostgreSQL volume in one import transaction.
The SQLite source files are not modified. Missing source snapshots produce a
fresh database. Subsequent startups find the bootstrap marker and keep the
PostgreSQL data. A nonempty, unmarked account database is rejected rather than
overwritten.

Take the seed files from one consistent, stopped installation or use SQLite's
backup API first. Account and search snapshots must belong to the same dataset.
Containers do not continuously synchronize SQLite and PostgreSQL.

The named volumes `paper-aggregator_postgres_data` and
`paper-aggregator_redis_data` survive container replacement and `compose down`.
Avoid `down -v` when keeping data. Redis uses AOF persistence and `noeviction`;
memory exhaustion rejects new work rather than silently deleting locks/jobs.

Example account/search database backup:

```sh
mkdir -p backups
docker compose --env-file .env.docker exec -T postgres \
  pg_dump -U aggregator paper_aggregator > backups/paper-aggregator.sql
```

The dump contains private account/subscription data; keep it outside Git.

## Scale the application

```sh
docker compose --env-file .env.docker up -d --wait \
  --scale api=3 --scale search-worker=3
```

Nginx refreshes Docker DNS as replicas change. Cookies share a signing secret;
accounts and search snapshots are shared, so sticky sessions are unnecessary.
API restarts do not cancel worker-owned search jobs. PostgreSQL advisory locks
serialize updates to each search's viewed prefix and subscription creation.

RQ runs one retrieval job per worker container. Redis locks serialize each
provider across all workers and carry the next allowed request time, including
`Retry-After`, between processes. Adding workers does **not** multiply an API
key's quota. The persisted OpenAlex daily budget remains global in PostgreSQL.
The distributed queue admits at most `SEARCH_QUEUE_LIMIT=8` active/queued searches
by default. `SEARCH_CONCURRENCY` applies to the original local mode; in Docker,
worker replica count controls retrieval concurrency. `SEARCH_FIRST_RESULT_TIMEOUT`
defaults to 8 seconds; a queued search can return a loading response and finish
through the existing browser polling flow.

Keep `notifications` and `scheduler` at one instance. The existing email lock
is local to the sender process. This is horizontal scaling of the API/search
tiers on one Docker host, not a highly available database or multi-host cluster.
PostgreSQL, Redis and the gateway remain single instances. Provider quotas and
the Docker host's CPU/RAM still bound throughput. Monitor before raising replica
counts or the queue bound.

## Verify and inspect

```sh
docker compose --env-file .env.docker ps
curl --fail http://localhost:5100/ready
docker compose --env-file .env.docker logs --tail=100 search-worker
```

Run the existing suite plus real PostgreSQL/Redis integration checks in an
isolated test database and Redis database 15. All upstream HTTP is mocked:

```sh
# Once per PostgreSQL volume; skip if the test database already exists.
docker compose --env-file .env.docker exec postgres \
  createdb -U aggregator paper_aggregator_test

docker compose --env-file .env.docker \
  -f docker-compose.yml -f docker-compose.test.yml build tests
docker compose --env-file .env.docker \
  -f docker-compose.yml -f docker-compose.test.yml run --rm tests
```

Integration tests cover cross-replica cookies/search snapshots, RQ execution,
provider pacing across instances, concurrent budget reservations, and shared
subscription/delivery data. The test fixture refuses the deployment database
and Redis database 0.

## Native Linux engine firewall (not Docker Desktop)

The application now runs in Docker Desktop. The rules below are only needed
when explicitly deploying to this host's native `default` engine. Desktop runs
the Docker bridge in its VM and does not require these host rules.

This host uses a default-drop nftables `inet filter` forwarding chain and a
NetBird-managed resolver. Docker's own iptables rules alone do not permit its
bridge traffic through that separate chain. A stable bridge name, `br-paperagg`,
lets the following optional helper scope exceptions to this stack:

```sh
python3 tools/docker_network.py
```

It permits traffic within this bridge, outbound TCP 80/443 and replies, and
DNS to the host's current IPv4 resolver. It runs a temporary Alpine container
with host networking and `NET_ADMIN` to add the named rules. It does not change
the host's chain policies or NetBird configuration. Rules are runtime-only;
reapply after a reboot/firewall reload, or incorporate equivalent rules into
your host's managed firewall configuration. The helper is specific to hosts
with those existing chains and is unnecessary on a standard Docker host.

For native-engine builds on this host, `BUILD_NETWORK=host` allows image builds
to use the host resolver. The Desktop deployment uses `BUILD_NETWORK=default`.
Application services continue using their Docker bridge.

References: [RQ queues](https://python-rq.org/docs/),
[Compose readiness dependencies](https://docs.docker.com/compose/how-tos/startup-order/),
[Redis distributed locks](https://redis.readthedocs.io/en/stable/lock.html).
