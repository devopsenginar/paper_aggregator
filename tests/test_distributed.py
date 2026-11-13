"""Exercise real PostgreSQL/Redis coordination with mocked upstream HTTP."""
import asyncio
import os
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

from app.asgi import create_api
from app.search.types import SearchQuery


@pytest.fixture
def distributed(monkeypatch):
    url = os.getenv("DISTRIBUTED_TEST_DATABASE_URL")
    redis_url = os.getenv("DISTRIBUTED_TEST_REDIS_URL")
    if not url or not redis_url:
        pytest.skip("Run the Docker integration test service for PostgreSQL/Redis checks")
    assert url.endswith("/paper_aggregator_test") and redis_url.endswith("/15")
    from redis import Redis
    from app import create_app
    from app.extensions import db
    from app.search.postgres import PostgresStore
    monkeypatch.setenv("SEARCH_DATABASE_URL", url)
    monkeypatch.setenv("REDIS_URL", redis_url)
    monkeypatch.setenv("INITIALIZE_DATABASE", "true")
    monkeypatch.setenv("SEARCH_PROVIDERS", "arxiv")
    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", "")
    monkeypatch.setenv("NOTIFICATIONS_ENABLED", "false")
    monkeypatch.setenv("SEARCH_FIRST_RESULT_TIMEOUT", "0")
    config = {"TESTING": True, "SECRET_KEY": "shared-test-secret",
              "SQLALCHEMY_DATABASE_URI": url.replace("postgresql://", "postgresql+psycopg2://")}
    redis = Redis.from_url(redis_url)
    redis.flushdb()
    store = PostgresStore(url)
    legacy = create_app(config)
    with legacy.app_context():
        db.create_all()
    with store.connect() as connection:
        connection.execute("TRUNCATE users,tags,user_tags,searches,subscriptions,deliveries,mail_batches,provider_usage RESTART IDENTITY CASCADE")
    first, second = create_api(config), create_api(config)
    with TestClient(first) as a, TestClient(second) as b:
        a.post("/api/users", json={"username": "distributed", "email": "test@example.com", "password": "secure-password"})
        b.cookies.update(a.cookies)
        yield a, b, first, second, store, redis
    store.close()
    redis.flushdb()
    redis.close()


def test_replicas_share_auth_search_queue_and_worker_results(distributed, monkeypatch):
    from rq import SimpleWorker
    a, b, first, second, store, redis = distributed
    initial = a.get("/api/search?q=distributed").json()
    assert initial["loading"] and initial["papers"] == []
    shared = b.get("/api/search?q=distributed").json()
    assert shared["session_id"] == initial["session_id"] and shared["cache_hit"]
    assert first.state.search.queue.count == 1
    actual_client = httpx.AsyncClient
    def handler(request):
        return httpx.Response(200, text='''<feed xmlns="http://www.w3.org/2005/Atom"><entry>
            <id>https://arxiv.org/abs/2501.00001v1</id><title>Distributed research</title>
            <published>2025-01-02T00:00:00Z</published><author><name>Ada</name></author>
            <category term="cs.AI"/></entry></feed>''')
    def mocked_client(*args, **kwargs):
        return actual_client(*args, **kwargs, transport=httpx.MockTransport(handler))
    monkeypatch.setattr("app.worker.httpx.AsyncClient", mocked_client)
    assert SimpleWorker([first.state.search.queue], connection=redis).work(burst=True)
    result = b.get(f"/api/search/{initial['session_id']}").json()
    assert not result["loading"] and result["total"] == 1
    assert result["papers"][0]["title"] == "Distributed research"
    assert second.state.search.metrics()["providers"]["arxiv"]["calls"] == 1
    assert a.get(f"/api/search/{initial['session_id']}").json()["papers"] == result["papers"]
    # Losing the API process leaves the worker-owned result available to another replica.
    asyncio.run(first.state.search.close())
    assert b.get(f"/api/search/{initial['session_id']}").status_code == 200


def test_postgres_reservations_are_atomic_between_connections(distributed):
    _, _, _, _, store, _ = distributed
    def reserve(_):
        return store.reserve_provider_call("integration-budget", 3)
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sum(pool.map(reserve, range(12))) == 3


def test_queue_admission_limit_is_shared_across_api_replicas(distributed):
    a, b, first, second, _, _ = distributed
    first.state.search.queue_limit = second.state.search.queue_limit = 1
    assert a.get("/api/search?q=one").status_code == 200
    rejected = b.get("/api/search?q=two")
    assert rejected.status_code == 503 and rejected.headers["Retry-After"] == "3"
    assert first.state.search.queue.count == 1


def test_provider_pacing_is_shared_between_worker_instances(distributed):
    from app.search.coordination import ProviderLock
    from app.search.providers import Transport
    _, _, _, _, _, _ = distributed
    async def run():
        times = []
        def handler(request):
            times.append(time.monotonic())
            return httpx.Response(200)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            transports = [Transport(client, .25), Transport(client, .25)]
            for transport in transports:
                transport.lock = ProviderLock(os.environ["REDIS_URL"], "integration-pacing", transport)
            await asyncio.gather(*(transport.get("https://example.org") for transport in transports))
            assert times[1] - times[0] >= .24
    asyncio.run(run())


def test_subscriptions_and_mail_ledger_use_shared_postgres(distributed):
    a, b, first, second, store, _ = distributed
    result = a.post("/api/saved-searches", json={"name": "Distributed", "query": {"q": "distributed"}})
    assert result.status_code == 201
    assert b.get("/api/saved-searches").json()[0]["id"] == result.json()["id"]
    notifier = first.state.notifications
    sid, token = notifier.save(1, "Email", SearchQuery(q="email"), consent=True)
    batch = notifier.reserve(sid, {"text": "test"}, 1, ["doi:test"])
    assert batch
    with second.state.search.store.connect() as connection:
        assert connection.execute("SELECT batch FROM deliveries WHERE owner=? AND paper_key=?", (1, "doi:test")).fetchone()["batch"] == batch
    assert second.state.notifications.token_action(token, "unsubscribe", True)
    assert not next(row for row in notifier.subscriptions(1) if row["id"] == sid)["enabled"]
