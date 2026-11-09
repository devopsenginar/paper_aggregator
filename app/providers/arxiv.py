"""arXiv Atom API provider implementation."""

from typing import Any
import xml.etree.ElementTree as ET

import requests

from app.providers.base import PaperProvider


class ArxivProvider(PaperProvider):
    """Retrieve and normalize papers from the public arXiv API."""

    name = "arxiv"
    API_URL = "http://export.arxiv.org/api/query"
    ATOM_NAMESPACE = "http://www.w3.org/2005/Atom"
    ATOM = {"atom": ATOM_NAMESPACE}

    def fetch_latest(self, tag: str, limit: int) -> list[dict[str, Any]]:
        """Fetch the newest arXiv entries for one category.

        Args:
            tag: arXiv category, such as ``cs.AI``.
            limit: Maximum number of entries to return.

        Returns:
            Paper dictionaries with the aggregator's unified field names.
        """
        response = requests.get(
            self.API_URL,
            params={
                "search_query": f"cat:{tag}",
                "sortBy": "submittedDate",
                "sortOrder": "descending",
                "max_results": limit,
            },
            timeout=(3.05, 20),
        )
        response.raise_for_status()
        root = ET.fromstring(response.content)
        papers: list[dict[str, Any]] = []
        for entry in root.findall("atom:entry", self.ATOM):
            title = self._text(entry, "atom:title", self.ATOM)
            abstract = self._text(entry, "atom:summary", self.ATOM)
            source_id = self._text(entry, "atom:id", self.ATOM)
            published = self._text(entry, "atom:published", self.ATOM)
            authors = [
                " ".join((author.findtext("atom:name", default="", namespaces=self.ATOM)).split())
                for author in entry.findall("atom:author", self.ATOM)
            ]
            authors = [author for author in authors if author]
            link_element = entry.find("atom:link[@rel='alternate']", self.ATOM)
            if link_element is None:
                link_element = entry.find("atom:link", self.ATOM)
            url = (link_element.get("href", "").strip() if link_element is not None else "") or source_id
            papers.append(
                {
                    "title": title,
                    "authors": authors,
                    "abstract": abstract,
                    "url": url,
                    "published": published,
                    "source_id": source_id,
                    "source": self.name,
                }
            )
        return papers

    @staticmethod
    def _text(element: ET.Element, path: str, namespaces: dict[str, str]) -> str:
        """Return normalized text from an XML child, using an empty string if absent.

        Args:
            element: Parent XML element.
            path: Namespaced child path.
            namespaces: Namespace mapping used to resolve the child path.

        Returns:
            The child's whitespace-normalized text, or an empty string.
        """
        return " ".join((element.findtext(path, default="", namespaces=namespaces)).split())
