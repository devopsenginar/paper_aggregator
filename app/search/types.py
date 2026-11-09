"""Validated queries and provider-independent metadata (unknown stays None)."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class SearchQuery(BaseModel):
    q: str = Field(default="", max_length=500)
    field: Literal["all", "title", "abstract", "author"] = "all"
    category: str | None = Field(default=None, pattern=r"^[A-Za-z-]+(?:\.[A-Za-z]+)?$", max_length=40)
    fields_of_study: str | None = Field(default=None, max_length=100)
    date_from: date | None = None
    date_to: date | None = None
    open_access: bool | None = None
    min_citations: int | None = Field(default=None, ge=0)
    sort: Literal["relevance", "newest", "citations"] = "relevance"

    @model_validator(mode="after")
    def validate_range(self):
        self.q = " ".join(self.q.split())
        if not self.q and not self.category:
            raise ValueError("Supply a query or an arXiv category")
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from must precede date_to")
        return self


class Paper(BaseModel):
    title: str
    authors: list[str] = Field(default_factory=list)
    abstract: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    published: str | None = None
    year: int | None = None
    categories: list[str] = Field(default_factory=list)
    fields_of_study: list[str] = Field(default_factory=list)
    citation_count: int | None = None
    citation_source: str | None = None
    citation_counts: dict[str, int] = Field(default_factory=dict)
    open_access: bool | None = None
    open_access_url: str | None = None
    publication_type: str | None = None
    url: str
    source_id: str
    source: str
    sources: dict[str, str] = Field(default_factory=dict)
    source_urls: dict[str, str] = Field(default_factory=dict)
    ranks: dict[str, int] = Field(default_factory=dict)
    rrf_score: float = 0


class ProviderPage(BaseModel):
    papers: list[Paper]
    cursor: int | str | None = None
