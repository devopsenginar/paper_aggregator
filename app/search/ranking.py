"""Conservative identifier/title deduplication and reciprocal rank fusion."""
import re
import unicodedata
from itertools import count

from app.search.types import Paper, SearchQuery


def doi(value):
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip(), flags=re.I).lower() if value else None


def arxiv_id(value):
    return re.sub(r"v\d+$", "", re.sub(r"^.*?arxiv\.org/(?:abs|pdf)/|^arxiv:", "", value, flags=re.I).removesuffix(".pdf")) if value else None


def text_key(value):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold()))


def aliases(p):
    keys = {f"source:{source}:{sid}" for source, sid in p.sources.items()}
    if p.doi:
        keys.add("doi:" + p.doi)
    if p.arxiv_id:
        keys.add("arxiv:" + p.arxiv_id)
    return keys


def merge(a, b):
    for field in ("doi", "arxiv_id", "published", "year", "open_access_url", "publication_type"):
        if getattr(a, field) is None:
            setattr(a, field, getattr(b, field))
    if a.open_access is None or b.open_access is True:
        a.open_access = b.open_access
    a.citation_counts.update(b.citation_counts)
    for p in (a, b):
        if p.citation_count is not None:
            a.citation_counts.setdefault(p.citation_source or p.source, p.citation_count)
    a.citation_source = next((source for source in ("openalex", "semantic_scholar", "crossref", *a.citation_counts) if source in a.citation_counts), None)
    a.citation_count = a.citation_counts.get(a.citation_source)
    if len(b.abstract or "") > len(a.abstract or ""):
        a.abstract = b.abstract
    for field in ("authors", "categories", "fields_of_study"):
        setattr(a, field, list(dict.fromkeys(getattr(a, field) + getattr(b, field))))
    a.sources.update(b.sources)
    a.source_urls.update(b.source_urls)
    for source, rank in b.ranks.items():
        a.ranks[source] = min(a.ranks.get(source, rank), rank)
    return a


def fuse(lists: dict[str, list[Paper]], query: SearchQuery) -> list[Paper]:
    groups, index, titles = {}, {}, {}
    ids = count()
    for source, papers in lists.items():
        for rank, original in enumerate(papers, 1):
            p = original.model_copy(deep=True)
            if p.citation_count is not None and not p.citation_counts:
                p.citation_counts = {p.citation_source or source: p.citation_count}
                p.citation_source = p.citation_source or source
            p.ranks = {source: rank}
            keys = aliases(p)
            matches = {index[key] for key in keys if key in index}
            title = text_key(p.title)
            # Exact long title + same first author/year; conflicting IDs never title-match.
            for gid in titles.get(title, []) if len(title) >= 30 else []:
                if gid not in groups:
                    continue
                other = groups[gid]
                if (p.year and p.year == other.year and p.authors and other.authors
                        and text_key(p.authors[0]) == text_key(other.authors[0])
                        and not (p.doi and other.doi and p.doi != other.doi)
                        and not (p.arxiv_id and other.arxiv_id and p.arxiv_id != other.arxiv_id)):
                    matches.add(gid)
            gid = min(matches) if matches else next(ids)
            for old in sorted(matches):
                other = groups.pop(old)
                p = merge(p, other)
                for key in aliases(other):
                    index[key] = gid
            groups[gid] = p
            for key in aliases(p):
                index[key] = gid
            titles.setdefault(title, []).append(gid)
    result = []
    for p in groups.values():
        p.rrf_score = sum(1 / (60 + rank) for rank in p.ranks.values())
        if query.category and query.category not in p.categories:
            continue
        if query.fields_of_study and query.fields_of_study not in p.fields_of_study:
            continue
        if query.open_access is not None and p.open_access is not query.open_access:
            continue
        if query.min_citations is not None and (p.citation_count is None or p.citation_count < query.min_citations):
            continue
        if query.date_from or query.date_to:
            # A year alone cannot prove an exact day boundary.
            published = (p.published or "")[:10]
            if len(published) != 10:
                continue
            if query.date_from and published < query.date_from.isoformat():
                continue
            if query.date_to and published > query.date_to.isoformat():
                continue
        result.append(p)
    if query.sort == "newest":
        return sorted(result, key=lambda p: (p.published or str(p.year or ""), p.rrf_score), reverse=True)
    if query.sort == "citations":
        return sorted(result, key=lambda p: (p.citation_count is not None, p.citation_count or 0, p.rrf_score), reverse=True)
    return sorted(result, key=lambda p: (-p.rrf_score, p.title.casefold(), p.source_id))


def stable_order(previous: list[Paper], ranked: list[Paper]) -> list[Paper]:
    """Freeze existing positions while merging new metadata; append new discoveries."""
    lookup = {key: i for i, p in enumerate(ranked) for key in aliases(p)}
    used, ordered = set(), []
    for old in previous:
        match = next((lookup[k] for k in aliases(old) if k in lookup), None)
        if match is not None and match not in used:
            ranked[match].source = old.source
            ranked[match].source_id = old.source_id
            ranked[match].url = old.url
            ordered.append(ranked[match])
            used.add(match)
    return ordered + [p for i, p in enumerate(ranked) if i not in used]
