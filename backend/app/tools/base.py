from dataclasses import dataclass, field
from datetime import date
from typing import Literal, Protocol

Topic = Literal["general", "news"]


class SearchError(Exception):
    """Message is safe to show to the user."""


class SearchTransientError(SearchError):
    """Worth retrying."""

    retry_after: float = 0.0


@dataclass(frozen=True)
class SearchHit:
    url: str
    title: str
    snippet: str
    score: float
    published_at: date | None
    topic: Topic


@dataclass(frozen=True)
class Extraction:
    pages: dict[str, str] = field(default_factory=dict)  # url -> text
    dates: dict[str, date] = field(default_factory=dict)


class SearchProvider(Protocol):
    name: str
    configured: bool

    async def search(
        self, query: str, *, topic: Topic, limit: int, start: date | None, end: date | None
    ) -> list[SearchHit]: ...

    async def extract(self, urls: list[str]) -> Extraction: ...

    async def close(self) -> None: ...
