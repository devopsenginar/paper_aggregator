"""Shared Fieldnotes email presentation; actual paper metadata, no generated summaries."""
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit

from jinja2 import Environment, PackageLoader, select_autoescape

SOURCE_NAMES = {"arxiv": "arXiv", "openalex": "OpenAlex", "crossref": "Crossref", "semantic_scholar": "Semantic Scholar"}
templates = Environment(loader=PackageLoader("app", "templates"), autoescape=select_autoescape(["html"]))


def safe_url(value):
    parsed = urlsplit(value or "")
    return value if parsed.scheme in ("http", "https") and parsed.netloc else "#"


def paper_view(paper):
    p = paper.model_dump() if hasattr(paper, "model_dump") else dict(paper)
    try:
        published = datetime.fromisoformat(p.get("published", "").replace("Z", "+00:00")).strftime("%b %d, %Y")
    except (ValueError, AttributeError, TypeError):
        published = str(p.get("year") or "Date unavailable")
    authors = p.get("authors") or []
    return {**p, "date_label": published, "author_label": ", ".join(authors[:5]) + (f" +{len(authors)-5} more" if len(authors) > 5 else "") or "Authors unavailable",
            "abstract_preview": (p.get("abstract") or "Abstract unavailable from the current sources.")[:600] + ("…" if len(p.get("abstract") or "") > 600 else ""),
            "citation_label": SOURCE_NAMES.get(p.get("citation_source"), "source unavailable"),
            "url": safe_url(p.get("url")), "open_access_url": safe_url(p.get("open_access_url")) if p.get("open_access_url") else None,
            "source_links": [{"name": SOURCE_NAMES.get(name, name), "url": safe_url(url)} for name, url in (p.get("source_urls") or {}).items()]}


def digest_content(name, query, papers, unsubscribe, base_url):
    items = [paper_view(p) for p in papers]
    params = query.model_dump(mode="json", exclude_none=True)
    desk_url = base_url + "/?" + urlencode(params)
    context = {"name": name, "papers": items, "unsubscribe": unsubscribe, "desk_url": desk_url,
               "date": datetime.now(timezone.utc).strftime("%B %d, %Y"), "preview": f"{len(items)} new papers for {name}."}
    paragraphs = [f"FIELDNOTES — {name}", f"{len(items)} new papers · {context['date']}"]
    for p in items:
        citations = "Citations unavailable" if p.get("citation_count") is None else f"{p['citation_count']} citations ({p['citation_label']})"
        access = "Open access" if p.get("open_access") is True else "Closed access" if p.get("open_access") is False else "Access unknown"
        paragraphs.append(f"{p['title']}\n{p['author_label']}\n{p['date_label']} · {citations} · {access}\n{p['abstract_preview']}\n{p['url']}")
    paragraphs += [f"Open your research desk: {desk_url}", f"Unsubscribe: {unsubscribe}"]
    return {"subject": f"{len(items)} new papers · {name}", "text": "\n\n".join(paragraphs),
            "html": templates.get_template("email_digest.html").render(**context)}


def confirmation_content(name, link):
    return {"subject": f"Confirm your research updates · {name}",
            "text": f"FIELDNOTES\n\nConfirm email updates for {name}:\n{link}\n\nYou can unsubscribe at any time. If you did not request this, ignore this email.",
            "html": templates.get_template("email_confirm.html").render(name=name, link=link, preview=f"Confirm updates for {name}.")}


def preference_page(label, name, applied):
    return templates.get_template("email_preferences.html").render(label=label, name=name, applied=applied)
