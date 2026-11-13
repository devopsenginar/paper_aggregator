"""Async adapters. One serialized, paced connection per provider across all queries."""
import asyncio
import os
import random
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from contextvars import ContextVar
from xml.etree import ElementTree as ET

import httpx

from app.search.ranking import arxiv_id, doi
from app.search.types import Paper, ProviderPage, SearchQuery

request_calls = ContextVar("provider_request_calls", default=None)


class ProviderError(Exception):
    def __init__(self, message, code="unavailable", retry_after=60):
        super().__init__(message)
        self.code, self.retry_after = code, retry_after


class Transport:
    def __init__(self, client: httpx.AsyncClient, interval: float, attempts: int = 3):
        self.client, self.interval, self.attempts = client, interval, attempts
        self.lock = asyncio.Lock()
        self.next_request = 0.0
        self.calls = self.successes = 0
        self.before_request = None

    async def get(self, url, **kwargs):
        async with self.lock:
            for attempt in range(self.attempts):
                await asyncio.sleep(max(0, self.next_request - time.monotonic()))
                if self.before_request:
                    self.before_request()
                self.calls += 1
                if hasattr(self.lock, "record"):
                    await self.lock.record("calls")
                counter = request_calls.get()
                if counter is not None:
                    counter[0] += 1
                try:
                    response = await self.client.get(url, **kwargs)
                    self.next_request = time.monotonic() + self.interval
                    if response.status_code == 429 or response.status_code >= 500:
                        delay = 2 ** attempt + random.random()
                        retry = response.headers.get("Retry-After")
                        if retry:
                            try:
                                delay = max(delay, float(retry))
                            except ValueError:
                                delay = max(delay, (parsedate_to_datetime(retry) - datetime.now(timezone.utc)).total_seconds())
                        self.next_request = max(self.next_request, time.monotonic() + delay)
                        if delay > 15:  # preserve cooldown, return fallback without a long request
                            raise ProviderError("Provider cooldown; retry later", "rate_limited", delay)
                        response.raise_for_status()
                    response.raise_for_status()
                    self.successes += 1
                    if hasattr(self.lock, "record"):
                        await self.lock.record("successes")
                    return response
                except (httpx.TimeoutException, httpx.NetworkError, httpx.HTTPStatusError) as exc:
                    self.next_request = max(self.next_request, time.monotonic() + self.interval)
                    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500 and exc.response.status_code != 429:
                        status = exc.response.status_code
                        raise ProviderError(f"Provider HTTP {status}", f"http_{status}", 300 if status in (401, 403) else 0) from exc
                    if attempt + 1 == self.attempts:
                        code = "rate_limited" if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429 else "unavailable"
                        raise ProviderError("Provider temporarily unavailable", code) from exc
                    self.next_request = max(self.next_request, time.monotonic() + 2 ** attempt + random.random())
        raise ProviderError("Provider unavailable")


class Arxiv:
    name = "arxiv"
    def __init__(self, client):
        self.http = Transport(client, max(3, float(os.getenv("ARXIV_INTERVAL", "3"))))

    async def fetch(self, query: SearchQuery, cursor=0, count=200):
        offset = int(cursor or 0)
        if offset >= 30000:
            return ProviderPage(papers=[])
        terms = []
        if query.q:
            field = {"all": "all", "title": "ti", "abstract": "abs", "author": "au"}[query.field]
            terms.append(" AND ".join(f'{field}:"{word}"' for word in query.q.replace('"', '').split()))
        if query.category:
            terms.append("cat:" + query.category)
        if query.date_from or query.date_to:
            low = query.date_from.strftime("%Y%m%d") if query.date_from else "00010101"
            high = query.date_to.strftime("%Y%m%d") if query.date_to else "99991231"
            terms.append(f"submittedDate:[{low}0000 TO {high}2359]")
        count = min(count, 2000, 30000 - offset)
        response = await self.http.get("https://export.arxiv.org/api/query", params={
            "search_query": " AND ".join(terms), "start": offset, "max_results": count,
            "sortBy": "submittedDate" if query.sort == "newest" else "relevance", "sortOrder": "descending",
        })
        ns = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom", "o": "http://a9.com/-/spec/opensearch/1.1/"}
        root = ET.fromstring(response.content)
        papers = []
        for entry in root.findall("a:entry", ns):
            def value(path):
                return " ".join(entry.findtext(path, "", ns).split())
            url = value("a:id").replace("http://", "https://")
            if "/api/errors" in url:
                raise ProviderError("arXiv rejected the query")
            published = value("a:published") or None
            papers.append(Paper(title=value("a:title"), abstract=value("a:summary") or None,
                authors=[" ".join(a.findtext("a:name", "", ns).split()) for a in entry.findall("a:author", ns)],
                doi=doi(value("x:doi")), arxiv_id=arxiv_id(url), published=published,
                year=int(published[:4]) if published else None,
                categories=[c.attrib["term"] for c in entry.findall("a:category", ns)],
                open_access=True, open_access_url=url, url=url, source_id=url, source=self.name, sources={self.name: url}, source_urls={self.name: url}))
        total = int(root.findtext("o:totalResults", str(offset + len(papers)), ns))
        end = offset + len(papers)
        return ProviderPage(papers=papers, cursor=end if papers and end < min(total, 30000) else None)


class SemanticScholar:
    name = "semantic_scholar"
    FIELDS = "title,abstract,authors,externalIds,publicationDate,year,fieldsOfStudy,citationCount,isOpenAccess,url"

    def __init__(self, client):
        rps = float(os.getenv("S2_RPS", "1"))
        if rps <= 0:
            raise ValueError("S2_RPS must be positive")
        self.http = Transport(client, 1 / rps)
        self.key = os.getenv("SEMANTIC_SCHOLAR_API_KEY", "")
        if os.getenv("COMMERCIAL_MODE", "false").lower() == "true" and os.getenv("S2_COMMERCIAL_LICENSE_CONFIRMED", "false").lower() != "true":
            self.disabled = True
        else:
            self.disabled = False

    async def fetch(self, query: SearchQuery, cursor=0, count=100):
        if self.disabled:
            raise ProviderError("Semantic Scholar requires commercial license clearance")
        # S2 does not support arXiv field syntax; do not pretend this is exact field search.
        if query.field != "all":
            raise ProviderError("Semantic Scholar does not support this field-specific search")
        bulk = query.sort != "relevance"
        if not bulk and int(cursor or 0) >= 1000:
            return ProviderPage(papers=[])
        params = {"query": query.q or query.category, "fields": self.FIELDS}
        if bulk:
            params["sort"] = "publicationDate:desc" if query.sort == "newest" else "citationCount:desc"
            if cursor:
                params["token"] = cursor
        else:
            params.update(offset=int(cursor or 0), limit=min(count, 100, 1000 - int(cursor or 0)))
        if query.date_from or query.date_to:
            params["publicationDateOrYear"] = f"{query.date_from or ''}:{query.date_to or ''}"
        if query.min_citations is not None:
            params["minCitationCount"] = query.min_citations
        if query.open_access is True:
            params["openAccessPdf"] = ""
        if query.fields_of_study:
            params["fieldsOfStudy"] = query.fields_of_study
        response = await self.http.get("https://api.semanticscholar.org/graph/v1/paper/search" + ("/bulk" if bulk else ""),
            params=params, headers={"x-api-key": self.key} if self.key else {})
        body = response.json()
        papers = []
        for row in body.get("data", []):
            ids = row.get("externalIds") or {}
            sid = row["paperId"]
            papers.append(Paper(title=row["title"], abstract=row.get("abstract"),
                authors=[a["name"] for a in row.get("authors") or []], doi=doi(ids.get("DOI")), arxiv_id=arxiv_id(ids.get("ArXiv")),
                published=row.get("publicationDate"), year=row.get("year"), fields_of_study=row.get("fieldsOfStudy") or [],
                citation_count=row.get("citationCount"), open_access=row.get("isOpenAccess"),
                url=row.get("url") or f"https://www.semanticscholar.org/paper/{sid}",
                source=self.name, source_id=sid, sources={self.name: sid}, source_urls={self.name: row.get("url") or f"https://www.semanticscholar.org/paper/{sid}"}))
        next_cursor = body.get("token") if bulk else body.get("next")
        if not bulk and next_cursor is not None and int(next_cursor) >= 1000:
            next_cursor = None
        return ProviderPage(papers=papers, cursor=next_cursor)


def configured_providers(client, store):
    from app.search.catalogs import Crossref, OpenAlex
    names = os.getenv("SEARCH_PROVIDERS", "arxiv,openalex,crossref").split(",")
    if os.getenv("SEMANTIC_SCHOLAR_API_KEY") and "semantic_scholar" not in names:
        names.append("semantic_scholar")
    factories = {"arxiv": Arxiv, "openalex": lambda c: OpenAlex(c, store), "crossref": Crossref, "semantic_scholar": SemanticScholar}
    names = list(dict.fromkeys(n.strip() for n in names if n.strip()))
    if not names or any(n not in factories for n in names):
        raise ValueError("SEARCH_PROVIDERS must name supported search providers")
    providers = [factories[name](client) for name in names]
    if url := os.getenv("REDIS_URL"):
        from app.search.coordination import ProviderLock
        for provider in providers:
            provider.http.lock = ProviderLock(url, provider.name, provider.http)
    return providers
