import logging
import math
from datetime import date
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_random_exponential,
)

from app.core.config import Settings
from app.tools.base import (
    Extraction,
    SearchError,
    SearchHit,
    SearchTransientError,
    Topic,
)

log = logging.getLogger(__name__)

MAX_QUERY = 400  # Conservative; Tavily documents no limit.
MAX_RESULTS = 20
MAX_URLS = 20
MAX_RETRY_AFTER = 60.0


class TavilyProvider:
    """Uses the REST API: the SDK hides Retry-After and runs keyless when no key is set."""

    name = "tavily"

    def __init__(self, settings: Settings, transport=None, wait=None):
        key = settings.tavily_api_key.get_secret_value().strip()
        self.configured = bool(key)
        self._attempts = settings.search_max_attempts
        self._backoff = wait or wait_random_exponential(multiplier=1, max=20)
        self._client = httpx.AsyncClient(
            base_url="https://api.tavily.com",
            headers={"Authorization": f"Bearer {key}"} if key else {},
            timeout=settings.search_timeout_seconds,
            transport=transport,
        )

    async def search(
        self, query: str, *, topic: Topic, limit: int, start: date | None, end: date | None
    ) -> list[SearchHit]:
        body: dict[str, Any] = {
            "query": shorten(query),
            "topic": topic,
            "search_depth": "basic",
            "max_results": min(limit, MAX_RESULTS),
            "include_published_date": True,
        }
        if start:
            body["start_date"] = start.isoformat()
        if end:
            body["end_date"] = end.isoformat()
        hits = []
        for item in _items(await self._post("/search", body), "results"):
            url = item.get("url")
            if not isinstance(url, str):
                continue
            score = item.get("score")
            score = float(score) if isinstance(score, int | float) else 0.0
            hits.append(
                SearchHit(
                    url=url,
                    title=str(item.get("title") or url),
                    snippet=str(item.get("content") or ""),
                    score=min(max(score, 0.0), 1.0) if math.isfinite(score) else 0.0,
                    published_at=parse_date(item.get("published_date")),
                    topic=topic,
                )
            )
        return hits

    async def extract(self, urls: list[str]) -> Extraction:
        result = Extraction()
        for i in range(0, len(urls), MAX_URLS):
            batch = urls[i : i + MAX_URLS]
            try:
                data = await self._post(
                    "/extract",
                    {
                        "urls": batch,
                        "extract_depth": "basic",
                        "format": "markdown",
                        "include_published_date": True,
                    },
                )
            except SearchError:
                # Keep pages already paid for. Only a total failure is an error.
                if i == 0:
                    raise
                break
            for item in _items(data, "results"):
                url, text = item.get("url"), item.get("raw_content")
                if url in batch and isinstance(text, str):
                    result.pages[url] = text
                    if published := parse_date(item.get("published_date")):
                        result.dates[url] = published
        return result

    async def _post(self, path: str, body: dict) -> dict:
        if not self.configured:
            raise SearchError(
                "No Tavily API key. Add TAVILY_API_KEY to .env, then restart the API."
            )
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(self._attempts),
            wait=self._wait,
            retry=retry_if_exception_type(SearchTransientError),
            reraise=True,
        ):
            with attempt:
                return await self._send(path, body)
        raise AssertionError("unreachable")

    def _wait(self, retry_state) -> float:
        hint = getattr(retry_state.outcome.exception(), "retry_after", 0.0)
        return max(hint, self._backoff(retry_state))

    async def _send(self, path: str, body: dict) -> dict:
        try:
            response = await self._client.post(path, json=body)
        except httpx.HTTPError as exc:
            raise SearchTransientError("Could not reach Tavily.") from exc
        code = response.status_code
        if code == 200:
            try:
                data = response.json()
            except ValueError as exc:
                raise SearchTransientError("Tavily returned an unreadable answer.") from exc
            if not isinstance(data, dict):
                raise SearchTransientError("Tavily returned an unreadable answer.")
            return data
        log.warning("tavily error status=%s", code)
        if code == 429:
            try:
                seconds = float(response.headers.get("retry-after", ""))
            except ValueError:
                seconds = 0.0
            if seconds > MAX_RETRY_AFTER:
                raise SearchError(f"Tavily's rate limit was reached. Try again in {seconds:.0f}s.")
            error = SearchTransientError("Tavily's rate limit was reached. Try again in a minute.")
            error.retry_after = seconds
            raise error
        if code >= 500 or code == 408:
            raise SearchTransientError("Tavily is temporarily unavailable.")
        if code in (401, 403):
            raise SearchError("Tavily rejected the API key. Check TAVILY_API_KEY in .env.")
        if code in (432, 433):
            raise SearchError("Your Tavily credit limit was reached. Check your Tavily dashboard.")
        raise SearchError(f"Tavily rejected the request (HTTP {code}).")

    async def close(self) -> None:
        await self._client.aclose()


def _items(data: dict, key: str) -> list[dict]:
    items = data.get(key)
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def shorten(query: str) -> str:
    text = " ".join(query.split())
    return text if len(text) <= MAX_QUERY else text[:MAX_QUERY].rsplit(" ", 1)[0]


def parse_date(value: Any) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(value).date()
    except (ValueError, TypeError, IndexError):
        return None
