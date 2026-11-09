"""OpenAlex and Crossref adapters; no SDK, models, or extra dependencies."""
import os
import re
from datetime import datetime, timezone
from html import unescape
from xml.etree import ElementTree as ET

from app.search.providers import ProviderError, Transport
from app.search.ranking import arxiv_id, doi
from app.search.types import Paper, ProviderPage


def plain_text(value):
    if not value:
        return None
    try:
        value = " ".join(ET.fromstring("<root>" + value + "</root>").itertext())
    except ET.ParseError:
        value = re.sub(r"<[^>]*>", " ", value)
    return " ".join(unescape(value).split()) or None


def abstract_from_index(index):
    return " ".join(word for _, word in sorted((position, word) for word, positions in (index or {}).items() for position in positions)) or None


class OpenAlex:
    name = "openalex"
    FIELDS = "id,doi,title,authorships,abstract_inverted_index,publication_date,publication_year,open_access,cited_by_count,locations,primary_topic,type"

    def __init__(self, client, store=None):
        self.key = os.getenv("OPENALEX_API_KEY") or os.getenv("OPEN_ALEX_API_KEY", "")
        self.http = Transport(client, max(1, float(os.getenv("OPENALEX_INTERVAL", "1"))))
        self.store = store
        self.daily_limit = min(900, max(0, int(os.getenv("OPENALEX_DAILY_REQUEST_LIMIT", "500")))) if self.key else 50
        if store:
            self.http.before_request = self.reserve_request

    def reserve_request(self):
        if not self.store.reserve_provider_call(self.name, self.daily_limit):
            now = datetime.now(timezone.utc)
            reset = 86400 - (now.hour * 3600 + now.minute * 60 + now.second)
            raise ProviderError("Local daily OpenAlex request budget exhausted", "daily_budget", reset)

    def skip_reason(self, query):
        if query.field not in ("all", "title"):
            return "This field requires an exact provider capability; using other sources"
        if not query.q:
            return "Exact arXiv category search uses arXiv"

    async def fetch(self, query, cursor=0, count=100):
        filters = []
        if query.date_from:
            filters.append(f"from_publication_date:{query.date_from}")
        if query.date_to:
            filters.append(f"to_publication_date:{query.date_to}")
        if query.open_access is not None:
            filters.append("is_oa:" + str(query.open_access).lower())
        if query.min_citations:
            filters.append(f"cited_by_count:>{query.min_citations - 1}")
        params = {"search.title" if query.field == "title" else "search": query.q,
                  "per_page": min(100, count), "select": self.FIELDS,
                  "sort": {"relevance": "relevance_score:desc", "newest": "publication_date:desc", "citations": "cited_by_count:desc"}[query.sort]}
        if self.key:
            params["cursor"] = cursor or "*"
        else:
            params["page"] = int(cursor or 1)
        if filters:
            params["filter"] = ",".join(filters)
        response = await self.http.get("https://api.openalex.org/works", params=params,
            headers={"Authorization": "Bearer " + self.key} if self.key else {})
        body = response.json()
        papers = []
        rows = body.get("results", [])
        for row in rows:
            title = plain_text(row.get("title"))
            if not title:
                continue
            locations = row.get("locations") or []
            aid = next((arxiv_id(url) for loc in locations for url in [loc.get("landing_page_url"), loc.get("pdf_url")] if url and re.search(r"https?://(?:www\.)?arxiv\.org/(abs|pdf)/", url)), None)
            access = row.get("open_access") or {}
            topic = row.get("primary_topic") or {}
            fields = [part["display_name"] for key in ("domain", "field", "subfield") if (part := topic.get(key)) and part.get("display_name")]
            sid = row["id"]
            url = row.get("doi") or access.get("oa_url") or sid
            citations = row.get("cited_by_count")
            papers.append(Paper(title=title, abstract=abstract_from_index(row.get("abstract_inverted_index")),
                authors=[a["author"]["display_name"] for a in row.get("authorships") or [] if (a.get("author") or {}).get("display_name")],
                doi=doi(row.get("doi")), arxiv_id=aid, published=row.get("publication_date"), year=row.get("publication_year"),
                fields_of_study=fields, citation_count=citations, citation_source=self.name if citations is not None else None,
                citation_counts={self.name: citations} if citations is not None else {}, open_access=access.get("is_oa"),
                open_access_url=access.get("oa_url"), publication_type=row.get("type"),
                url=url, source_id=sid, source=self.name, sources={self.name: sid}, source_urls={self.name: sid}))
        meta = body.get("meta", {})
        if self.key:
            next_cursor = meta.get("next_cursor") if rows else None
        else:
            next_cursor = None  # bounded keyless fallback; use a verified key for cursor paging
        return ProviderPage(papers=papers, cursor=next_cursor)


class Crossref:
    name = "crossref"
    FIELDS = "DOI,title,abstract,author,published,issued,is-referenced-by-count,type"

    def __init__(self, client):
        self.http = Transport(client, max(.5, float(os.getenv("CROSSREF_INTERVAL", ".5"))))
        self.mailto = os.getenv("CROSSREF_MAILTO", "")

    def skip_reason(self, query):
        if query.field == "abstract":
            return "Crossref does not support abstract-only search"
        if not query.q:
            return "Exact arXiv category search uses arXiv"

    async def fetch(self, query, cursor=0, count=100):
        size = min(count, 1000)
        params = {{"all": "query", "title": "query.title", "author": "query.author"}[query.field]: query.q,
                  "rows": size, "order": "desc", "select": self.FIELDS,
                  "sort": {"relevance": "relevance", "newest": "published", "citations": "is-referenced-by-count"}[query.sort]}
        if query.sort == "newest":
            # Crossref rejects date sorting with a cursor; bounded offset paging is supported.
            offset = int(cursor or 0)
            if offset >= 10000:
                return ProviderPage(papers=[])
            size = min(size, 10000 - offset)
            params.update(offset=offset, rows=size)
        else:
            params["cursor"] = cursor or "*"
        filters = []
        if query.date_from:
            filters.append(f"from-pub-date:{query.date_from}")
        if query.date_to:
            filters.append(f"until-pub-date:{query.date_to}")
        if filters:
            params["filter"] = ",".join(filters)
        if self.mailto:
            params["mailto"] = self.mailto
        response = await self.http.get("https://api.crossref.org/works", params=params)
        body = response.json()["message"]
        rows, papers = body.get("items", []), []
        for row in rows:
            title = plain_text(" ".join(row.get("title") or []))
            identifier = doi(row.get("DOI"))
            if not title or not identifier:
                continue
            parts = (row.get("published") or row.get("issued") or {}).get("date-parts", [[]])[0]
            published = None
            if len(parts) >= 3:
                try:
                    published = datetime(*parts[:3]).date().isoformat()
                except ValueError:
                    pass
            count = row.get("is-referenced-by-count")
            url = "https://doi.org/" + identifier
            authors = [" ".join(filter(None, (a.get("given"), a.get("family")))) or a.get("name", "") for a in row.get("author") or []]
            papers.append(Paper(title=title, abstract=plain_text(row.get("abstract")), authors=[a for a in authors if a],
                doi=identifier, published=published, year=parts[0] if parts else None,
                citation_count=count, citation_source=self.name if count is not None else None,
                citation_counts={self.name: count} if count is not None else {}, publication_type=row.get("type"),
                url=url, source=self.name, source_id=identifier, sources={self.name: identifier}, source_urls={self.name: url}))
        # Crossref may return a cursor even on the terminal page.
        if query.sort == "newest":
            end = offset + len(rows)
            token = end if len(rows) == size and end < 10000 else None
        else:
            token = body.get("next-cursor") if len(rows) == size else None
        return ProviderPage(papers=papers, cursor=token if token != cursor else None)
