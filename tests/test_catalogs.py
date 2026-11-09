"""Three-source retrieval, provenance, budget and outage fallback checks."""
import asyncio
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.asgi import create_api
from app.search.catalogs import Crossref, OpenAlex
from app.search.providers import ProviderError
from app.search.store import Store
from app.search.types import Paper, ProviderPage, SearchQuery
from tests.test_search import completed, xml_page


def openalex_row(i):
    return {"id": f"https://openalex.org/W{i}", "title": f"Research result number {i}",
        "doi": f"https://doi.org/10.1234/{i}", "publication_date": "2025-01-02", "publication_year": 2025,
        "authorships": [{"author": {"display_name": "Ada Lovelace"}}],
        "abstract_inverted_index": {"Useful": [0], "research": [1]},
        "cited_by_count": 1000-i, "open_access": {"is_oa": True, "oa_url": f"https://example.org/{i}.pdf"},
        "locations": [{"landing_page_url": f"https://arxiv.org/abs/2501.{i:05d}v2"}]}


def crossref_row(i):
    return {"DOI": f"10.1234/{i}", "title": [f"Research result number {i}"],
            "abstract": "<jats:p xmlns:jats='urn:jats'>Longer &amp; useful research abstract.</jats:p>",
            "author": [{"given": "Ada", "family": "Lovelace"}], "published": {"date-parts": [[2025, 1, 2]]},
            "is-referenced-by-count": 5, "type": "journal-article"}


@pytest.fixture
def catalogs(tmp_path, monkeypatch):
    monkeypatch.setenv("SEARCH_DB_PATH", str(tmp_path / "search.sqlite"))
    monkeypatch.setenv("SEARCH_PROVIDERS", "arxiv,openalex,crossref")
    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", "")
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    monkeypatch.setenv("OPEN_ALEX_API_KEY", "test-openalex-key")
    monkeypatch.setenv("NOTIFICATIONS_ENABLED", "false")
    calls = []
    async def handler(request):
        calls.append(request)
        p = request.url.params
        if "arxiv" in request.url.host:
            return httpx.Response(200, text=xml_page(int(p["start"]), int(p["max_results"])))
        if "openalex" in request.url.host:
            assert request.headers["Authorization"] == "Bearer test-openalex-key"
            assert "api_key" not in p and "test-openalex-key" not in str(request.url)
            start = int(p["cursor"]) if p["cursor"] != "*" else 0
            count = int(p["per_page"])
            return httpx.Response(200, json={"results": [openalex_row(i) for i in range(start, start+count)],
                "meta": {"next_cursor": str(start+count), "count": 2000}})
        start = int(p["cursor"]) if p["cursor"] != "*" else 0
        count = int(p["rows"])
        return httpx.Response(200, json={"message": {"items": [crossref_row(i) for i in range(start, start+count)], "next-cursor": str(start+count)}})
    app = create_api({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///" + str(tmp_path / "accounts.sqlite")}, httpx.MockTransport(handler))
    with TestClient(app) as client:
        for p in app.state.search.providers:
            p.http.interval = 0
        client.post("/api/users", json={"username": "catalog-reader", "email": "catalog@example.com", "password": "secure-password"})
        yield client, app, calls


def test_three_sources_merge_rrf_and_preserve_citation_provenance(catalogs):
    client, app, calls = catalogs
    first = client.get("/api/search?q=research").json()
    result = completed(client, first["session_id"])
    assert result["candidates"] == 400
    assert result["total"] == 200
    assert result["provider_status"] == {"arxiv": "ok", "openalex": "ok", "crossref": "ok"}
    top = result["papers"][0]
    assert top["rrf_score"] == pytest.approx(3 / 61)
    assert len(top["sources"]) == 3
    assert top["citation_count"] == 1000 and top["citation_source"] == "openalex"
    assert top["citation_counts"] == {"crossref": 5, "openalex": 1000}
    assert top["abstract"] == "Longer & useful research abstract."
    assert top["open_access"] is True and top["open_access_url"]
    assert len(top["source_urls"]) == 3
    before = [p["arxiv_id"] for p in result["papers"]]
    client.post(f"/api/search/{result['session_id']}/expand")
    expanded = completed(client, result["session_id"])
    assert expanded["candidates"] == 800
    assert [p["arxiv_id"] for p in expanded["papers"]] == before
    assert expanded["api_calls"] == len(calls)
    assert not any("semanticscholar" in r.url.host for r in calls)


def test_openalex_failure_cools_down_but_other_sources_continue(catalogs):
    client, app, calls = catalogs
    async def fail(*args, **kwargs):
        raise ProviderError("Test quota exhausted", "rate_limited", 60)
    app.state.search.providers[1].fetch = fail
    result = client.get("/api/search?q=first-query").json()
    result = completed(client, result["session_id"])
    assert result["papers"] and result["provider_status"]["openalex"] == "error"
    result = client.get("/api/search?q=another-query").json()
    result = completed(client, result["session_id"])
    assert result["papers"] and result["provider_status"]["openalex"] == "cooldown"
    assert not any("openalex" in r.url.host for r in calls)


def test_invalid_query_does_not_block_other_queries(catalogs):
    client, app, _ = catalogs
    provider = app.state.search.providers[1]
    original = provider.fetch
    async def bad_query(*args, **kwargs):
        raise ProviderError("Bad query", "http_400", 0)
    provider.fetch = bad_query
    failed = client.get("/api/search?q=invalid-query").json()
    completed(client, failed["session_id"])
    provider.fetch = original
    other = client.get("/api/search?q=valid-query").json()
    assert completed(client, other["session_id"])["provider_status"]["openalex"] == "ok"


def test_preview_settles_into_combined_ranking_before_pages_freeze(catalogs):
    client, app, _ = catalogs
    async def late_page(*args, **kwargs):
        await asyncio.sleep(.8)
        return ProviderPage(papers=[Paper(title="Research result number 199", arxiv_id="2501.00199",
            source="openalex", source_id="https://openalex.org/W199", sources={"openalex": "https://openalex.org/W199"}, url="https://openalex.org/W199")])
    async def empty_page(*args, **kwargs):
        return ProviderPage(papers=[])
    app.state.search.providers[1].fetch = late_page
    app.state.search.providers[2].fetch = empty_page
    first = client.get("/api/search?q=preview").json()
    assert first["provisional"] is True
    assert first["papers"][0]["arxiv_id"] == "2501.00000"
    final = completed(client, first["session_id"])
    assert final["provisional"] is False
    assert final["papers"][0]["arxiv_id"] == "2501.00199"


def test_all_sources_fail_use_stale_cache_with_explicit_age(catalogs):
    client, app, _ = catalogs
    first = client.get("/api/search?q=outage").json()
    completed(client, first["session_id"])
    service = app.state.search
    state = service.store.load(first["session_id"], 1)
    state["expires"] = time.time() - 1
    state["created_at"] = time.time() - 1800
    service.store.save(state, service.ttl)
    async def fail(*args, **kwargs):
        raise ProviderError("Unavailable")
    for provider in service.providers:
        provider.fetch = fail
    fallback = client.get("/api/search?q=outage").json()
    assert fallback["stale"] is True and fallback["papers"]
    assert fallback["data_age_seconds"] >= 1800
    assert not fallback["can_expand"] and len(fallback["provider_errors"]) == 3
    assert client.get("/api/search?q=never-cached").json()["papers"] == []


def test_exact_category_skips_incompatible_sources(catalogs):
    client, app, calls = catalogs
    result = client.get("/api/search?category=cs.AI").json()
    result = completed(client, result["session_id"])
    assert result["provider_status"]["openalex"] == "unsupported"
    assert result["provider_status"]["crossref"] == "unsupported"
    assert all("arxiv" in r.url.host for r in calls)


def test_provider_sort_filters_dates_and_missing_metadata(monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "test-key")
    async def run():
        seen = []
        def handler(request):
            seen.append(request)
            if "openalex" in request.url.host:
                return httpx.Response(200, json={"results": [openalex_row(0)], "meta": {"next_cursor": "next"}})
            row = crossref_row(0)
            row["published"] = {"date-parts": [[2025]]}
            row.pop("is-referenced-by-count")
            return httpx.Response(200, json={"message": {"items": [row], "next-cursor": "same"}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            q = SearchQuery(q="research", sort="citations", min_citations=10, open_access=True, date_from="2025-01-01")
            await OpenAlex(client).fetch(q)
            assert seen[-1].url.params["sort"] == "cited_by_count:desc"
            assert "cited_by_count:>9" in seen[-1].url.params["filter"]
            assert "is_oa:true" in seen[-1].url.params["filter"]
            page = await Crossref(client).fetch(q, count=100)
            assert seen[-1].url.params["sort"] == "is-referenced-by-count"
            assert page.cursor is None
            assert page.papers[0].year == 2025 and page.papers[0].published is None
            assert page.papers[0].open_access is None and page.papers[0].citation_count is None
            await Crossref(client).fetch(SearchQuery(q="research", sort="newest"), cursor=100)
            assert seen[-1].url.params["offset"] == "100" and "cursor" not in seen[-1].url.params
    asyncio.run(run())


def test_openalex_daily_budget_persists(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENALEX_DAILY_REQUEST_LIMIT", "1")
    monkeypatch.setenv("OPENALEX_API_KEY", "test-key")
    async def run():
        store = Store(tmp_path / "usage.sqlite")
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"results": [], "meta": {}}))) as client:
            await OpenAlex(client, store).fetch(SearchQuery(q="research"))
            with pytest.raises(ProviderError, match="daily OpenAlex"):
                await OpenAlex(client, Store(store.path)).fetch(SearchQuery(q="other"))
    asyncio.run(run())
