"""Focused search checks with HTTP mocks; no live quotas required."""
import asyncio
import json
import sqlite3
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.asgi import create_api
from app.search.providers import Arxiv, SemanticScholar, Transport
from app.search.ranking import arxiv_id, fuse
from app.search.store import Store
from app.search.types import Paper, SearchQuery


def paper(source="arxiv", sid="one", **kwargs):
    return Paper(title="A sufficiently long academic research title", authors=["Ada Lovelace"], year=2025,
                 source=source, source_id=sid, sources={source: sid}, url="https://example.com/" + sid, **kwargs)


def test_normalize_merge_and_rrf():
    a = paper(doi="10.1/example", arxiv_id="2501.00001", categories=["cs.AI"], open_access=True)
    b = paper("semantic_scholar", "two", doi="10.1/example", citation_count=42, abstract="Known abstract")
    result = fuse({"arxiv": [a], "semantic_scholar": [b, b]}, SearchQuery(q="research"))
    assert len(result) == 1
    assert result[0].rrf_score == pytest.approx(2 / 61)
    assert result[0].citation_count == 42
    assert result[0].open_access is True
    assert result[0].categories == ["cs.AI"]
    assert arxiv_id("https://arxiv.org/pdf/2501.00001v2.pdf") == "2501.00001"


def test_title_match_is_conservative_and_bridge_ids_merge():
    a = paper(doi="10.1/a")
    b = paper("semantic_scholar", "two", doi="10.1/b")
    assert len(fuse({"arxiv": [a], "semantic_scholar": [b]}, SearchQuery(q="test"))) == 2
    assert len(fuse({"arxiv": [paper()], "semantic_scholar": [paper("semantic_scholar", "two")]}, SearchQuery(q="test"))) == 1
    a = paper(doi="10.1/a")
    b = paper("semantic_scholar", "two", arxiv_id="2501.00001")
    c = paper("semantic_scholar", "three", doi="10.1/a", arxiv_id="2501.00001")
    assert len(fuse({"arxiv": [a], "semantic_scholar": [b, c]}, SearchQuery(q="test"))) == 1


def test_unknown_metadata_filters_and_sort():
    unknown, known = paper(), paper(sid="known", citation_count=10, open_access=False, published="2025-01-02")
    lists = {"arxiv": [unknown, known]}
    assert len(fuse(lists, SearchQuery(q="x", min_citations=0))) == 1
    assert fuse(lists, SearchQuery(q="x", open_access=False))[0].source_id == "known"
    assert fuse(lists, SearchQuery(q="x", sort="citations"))[0].source_id == "known"
    assert len(fuse(lists, SearchQuery(q="x", date_from="2025-01-01"))) == 1


def xml_page(start, count, total=1500):
    entries = "".join(f'''<entry><id>https://arxiv.org/abs/2501.{i:05d}v1</id><title>Research result number {i}</title>
        <summary>Useful research abstract.</summary><published>2025-01-02T00:00:00Z</published>
        <author><name>Ada Lovelace</name></author><category term="cs.AI"/></entry>''' for i in range(start, start + count))
    return f'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:o="http://a9.com/-/spec/opensearch/1.1/"><o:totalResults>{total}</o:totalResults>{entries}</feed>'


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    monkeypatch.setenv("SEARCH_PROVIDERS", "arxiv,semantic_scholar")
    monkeypatch.setenv("SEARCH_DB_PATH", str(tmp_path / "search.sqlite"))
    monkeypatch.setenv("SCHEDULER_SECRET", "test-scheduler-secret")
    monkeypatch.setenv("NOTIFICATIONS_ENABLED", "false")
    calls = []
    async def handler(request):
        calls.append(request)
        params = request.url.params
        if "arxiv" in request.url.host:
            start, count = int(params["start"]), int(params["max_results"])
            return httpx.Response(200, text=xml_page(start, min(count, 1500-start)))
        await asyncio.sleep(.15)
        if request.url.path.endswith("bulk"):
            return httpx.Response(200, json={"data": [], "token": None})
        start, count = int(params["offset"]), int(params["limit"])
        data = [{"paperId": str(i), "title": f"Research result number {i}", "authors": [{"name": "Ada Lovelace"}],
                 "externalIds": {"ArXiv": f"2501.{i:05d}"}, "year": 2025, "citationCount": 100-i} for i in range(start, start+count)]
        return httpx.Response(200, json={"data": data, "next": start+count if start+count < 1000 else None})
    app = create_api({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///" + str(tmp_path / "accounts.sqlite")}, httpx.MockTransport(handler))
    with TestClient(app) as client:
        for provider in app.state.search.providers:
            provider.http.interval = 0
        client.post("/api/users", json={"username": "reader", "email": "reader@example.com", "password": "secure-password"})
        yield client, app, calls


def completed(client, sid):
    for _ in range(100):
        result = client.get(f"/api/search/{sid}").json()
        if not result["loading"]:
            return result
        time.sleep(.01)
    raise AssertionError("Search did not finish")


def test_async_sessions_cache_rrf_pagination_and_expansion(api_client):
    client, app, calls = api_client
    first = client.get("/api/search?q=research").json()
    assert first["candidates"] >= 200 and len(first["papers"]) == 20
    before = [p["source_id"] for p in first["papers"]]
    result = completed(client, first["session_id"])
    assert result["candidates"] == 300
    assert [p["source_id"] for p in result["papers"]] == before
    assert result["papers"][0]["rrf_score"] == pytest.approx(2 / 61)
    count = len(calls)
    assert client.get("/api/search?q=research").json()["cache_hit"] is True
    assert len(calls) == count
    assert len(client.get(f"/api/search/{first['session_id']}?page=2").json()["papers"]) == 20
    assert client.post(f"/api/search/{first['session_id']}/expand").status_code == 202
    result = completed(client, first["session_id"])
    assert result["candidates"] >= 500
    assert [p["source_id"] for p in result["papers"]] == before
    assert result["api_calls"] == len(calls)


def test_validation_isolation_saved_searches_and_internal_auth(api_client):
    client, app, _ = api_client
    assert client.get("/api/search?q=x&date_from=2025-01-01&date_to=2020-01-01").status_code == 422
    assert client.get("/api/search").status_code == 422
    sid = client.get("/api/search?q=research").json()["session_id"]
    assert client.get(f"/api/search/{sid}?page=0").status_code == 422
    saved = client.post("/api/saved-searches", json={"name": "Privacy", "query": {"q": "privacy"}})
    assert saved.status_code == 201 and saved.json()["email_enabled"] is False
    assert len(client.get("/api/saved-searches").json()) == 1
    client.post("/api/users", json={"username": "other", "email": "other@example.com", "password": "secure-password"})
    assert client.get(f"/api/search/{sid}").status_code == 404
    assert client.get("/api/saved-searches").json() == []
    assert client.get("/internal/metrics").status_code == 401
    assert client.post("/internal/notifications").status_code == 401
    assert client.post("/internal/notifications", headers={"Authorization": "Bearer test-scheduler-secret"}).json()["enabled"] is False
    client.post("/api/logout")
    assert client.get("/api/search?q=x").status_code == 401


def test_provider_fallback_and_both_fail(api_client):
    client, app, _ = api_client
    async def fail(*args, **kwargs):
        raise httpx.ReadTimeout("test")
    app.state.search.providers[1].fetch = fail
    first = client.get("/api/search?q=only-arxiv").json()
    result = completed(client, first["session_id"])
    assert result["papers"] and "semantic_scholar" in result["provider_errors"]
    app.state.search.providers[0].fetch = fail
    first = client.get("/api/search?q=both-fail").json()
    result = completed(client, first["session_id"])
    assert not result["papers"] and len(result["provider_errors"]) == 2


def test_provider_query_modes_and_boundaries():
    async def run():
        seen = []
        def handler(request):
            seen.append(request)
            if "arxiv" in request.url.host:
                return httpx.Response(200, text=xml_page(29990, 10, 30001))
            return httpx.Response(200, json={"data": [], "next": 1000})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            a, s = Arxiv(client), SemanticScholar(client)
            assert (await a.fetch(SearchQuery(q="learning", sort="newest", date_from="2025-01-01"), 29990, 200)).cursor is None
            assert seen[-1].url.params["max_results"] == "10"
            assert seen[-1].url.params["sortBy"] == "submittedDate"
            assert "submittedDate:" in seen[-1].url.params["search_query"]
            assert (await s.fetch(SearchQuery(q="learning"), 900, 200)).cursor is None
            assert seen[-1].url.params["limit"] == "100"
            s.http.interval = 0
            await s.fetch(SearchQuery(q="learning", sort="citations"))
            assert seen[-1].url.path.endswith("/bulk")
            assert seen[-1].url.params["sort"] == "citationCount:desc"
            assert "limit" not in seen[-1].url.params
    asyncio.run(run())


def test_rate_limit_retry_after_and_retries():
    async def run():
        times = []
        def handler(request):
            times.append(time.monotonic())
            return httpx.Response(429, headers={"Retry-After": "0"}) if len(times) == 1 else httpx.Response(200)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            transport = Transport(client, 3)
            await transport.get("https://example.com")
            assert times[1] - times[0] >= 3
            assert transport.calls == 2 and transport.successes == 1
    asyncio.run(run())


def test_cache_expiry_is_not_extended_by_reads(tmp_path):
    store = Store(tmp_path / "cache.sqlite")
    state = {"id": "s", "owner": 1, "key": "k", "expires": time.time() - 1}
    store.save(state, 1200)
    assert store.load("s", 1) is None


def test_store_upgrades_legacy_sqlite_subscriptions(tmp_path):
    path = tmp_path / "legacy.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE subscriptions (
            id TEXT PRIMARY KEY, owner INTEGER NOT NULL, name TEXT NOT NULL, query TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 0, consent_at REAL, email TEXT, token TEXT NOT NULL,
            last_check REAL NOT NULL DEFAULT 0
        )""")
        db.execute(
            """INSERT INTO subscriptions(id,owner,name,query,token)
            VALUES('old',1,'Legacy','{}','token')"""
        )

    store = Store(path)
    with store.connect() as db:
        row = db.execute(
            "SELECT last_attempt,follows_account_email,created FROM subscriptions WHERE id=?",
            ("old",),
        ).fetchone()

    assert row["last_attempt"] == 0
    assert row["follows_account_email"] == 1
    assert row["created"] == 1


def test_consent_unsubscribe_quota_and_resend_idempotency(api_client, monkeypatch):
    client, app, _ = api_client
    notifications = app.state.notifications
    sid, token = notifications.save(1, "Test", SearchQuery(q="research"), consent=True)
    assert "form" in client.get(f"/notifications/confirm/{token}").text
    assert notifications.subscriptions(1)[0]["enabled"] == 1
    assert client.post(f"/notifications/confirm/{token}").status_code == 200
    assert notifications.subscriptions(1)[0]["enabled"] == 1
    assert client.post(f"/notifications/unsubscribe/{token}").status_code == 200
    assert notifications.subscriptions(1)[0]["enabled"] == 0
    assert client.post("/notifications/confirm/bad-token").status_code == 404
    monkeypatch.setenv("RESEND_DAILY_BUDGET", "1")
    batch = notifications.reserve(sid, {"text": "test"}, 1, ["doi:one"])
    assert batch and notifications.reserve(sid, {}) is None
    with notifications.store.connect() as db:
        assert db.execute("SELECT count(*) FROM deliveries").fetchone()[0] == 1
    seen = []
    async def run():
        def handler(request):
            seen.append(request.headers["idempotency-key"])
            return httpx.Response(200, json={"id": "message"})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            notifications.client = c
            assert await notifications.send(batch)
            assert not await notifications.send(batch)
    asyncio.run(run())
    assert seen == [batch]


def test_digest_is_not_repeated_and_email_change_disables_it(api_client):
    client, app, calls = api_client
    notifications = app.state.notifications
    sid, token = notifications.save(1, "New papers", SearchQuery(q="research"), consent=True)
    with notifications.store.connect() as db:
        db.execute("UPDATE subscriptions SET consent_at=? WHERE id=?", (1704067200, sid))
    client.post(f"/notifications/confirm/{token}")
    notifications.enabled, notifications.key, notifications.sender = True, "fake-key", "test@example.com"
    sent = []
    async def fake_post(*args, **kwargs):
        sent.append(kwargs["json"])
        return httpx.Response(200, request=httpx.Request("POST", "https://api.resend.com/emails"), json={"id": "fake"})
    notifications.client.post = fake_post
    headers = {"Authorization": "Bearer test-scheduler-secret"}
    assert client.post("/internal/notifications", headers=headers).json()["sent"] == 1
    assert client.post("/internal/notifications", headers=headers).json()["sent"] == 0
    with notifications.store.connect() as db:
        # Force another eligible run, with the exact same snapshot/papers.
        db.execute("UPDATE subscriptions SET last_attempt=0 WHERE id=?", (sid,))
    assert client.post("/internal/notifications", headers=headers).json()["sent"] == 1  # next unseen digest
    assert sent[0]["text"] != sent[1]["text"]
    client.patch("/api/users/1", json={"email": "changed@example.com"})
    with notifications.store.connect() as db:
        db.execute("UPDATE subscriptions SET last_attempt=0 WHERE id=?", (sid,))
    assert client.post("/internal/notifications", headers=headers).json()["sent"] == 0
    assert notifications.subscriptions(1)[0]["enabled"] == 0


def test_evaluation_metrics_have_known_values():
    from tools.evaluate import quality
    assert quality(["a", "b"], {"a": 2, "b": 1}) == {"precision_at_10": .2, "ndcg_at_10": 1.0}
