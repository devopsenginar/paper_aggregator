# Multi-service Docker deployment

The root Compose file now runs Nginx, replicated API and RQ search workers,
one notification sender, one scheduler, PostgreSQL and Redis. A one-shot
initializer imports the existing SQLite snapshots read-only on first startup.
This supersedes the old single-container Compose description; standalone
SQLite mode remains available and retains its original behavior.

See `deploy/DOCKER.md` for setup, scaling, test isolation and host networking.
No inspection-driven authentication/ranking/email-retry fixes were requested.
Email confirmation and existing delivery deduplication behavior are preserved.

Distributed search adds `search/postgres.py`, `coordination.py`, `distributed.py`
and `worker.py`. PostgreSQL holds all durable state and atomic quota budgets.
Redis/RQ holds jobs, distributed provider pacing locks and cooldowns. API replicas
share secrets and snapshots; search results do not depend on sticky sessions.
The notification sender remains a singleton because its delivery lock is local.

Use `docker compose --env-file .env.docker ...`. Secret generation is idempotent
and does not modify `.env`. Never commit either secrets file or database dumps.

The active deployment was moved to Docker Desktop (`desktop-linux`) after the
user reported that its UI did not show the native engine's containers. Always
check the Docker context. The old `default` engine's stack is stopped; its
volumes are retained for rollback. The current PostgreSQL database was copied
into Desktop before startup. Desktop uses default build networking and needs
no host firewall exceptions.
