import dataclasses
import hashlib
import json
import logging
from datetime import date

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.tools.base import Extraction, SearchHit, SearchProvider, Topic

log = logging.getLogger(__name__)


class CachedSearch:
    """Remembers search results in Redis, so reruns spend no search credits on the same query.

    Pages are already reused from the database, so only searches are cached here.
    """

    def __init__(self, inner: SearchProvider, redis: Redis, hours: float):
        self._inner, self._redis, self._seconds = inner, redis, int(hours * 3600)
        self.name, self.configured = inner.name, inner.configured

    async def search(
        self, query: str, *, topic: Topic, limit: int, start: date | None, end: date | None
    ) -> list[SearchHit]:
        request = {"q": query, "topic": topic, "limit": limit, "start": str(start), "end": str(end)}
        key = "rp:search:" + hashlib.sha256(json.dumps(request).encode()).hexdigest()
        try:
            if cached := await self._redis.get(key):
                return [_hit(item) for item in json.loads(cached)]
        except (RedisError, OSError, ValueError, TypeError):
            log.warning("search cache unavailable")
        hits = await self._inner.search(query, topic=topic, limit=limit, start=start, end=end)
        try:
            body = json.dumps([dataclasses.asdict(h) for h in hits], default=str)
            await self._redis.set(key, body, ex=self._seconds)
        except (RedisError, OSError):
            log.warning("search cache unavailable")
        return hits

    async def extract(self, urls: list[str]) -> Extraction:
        return await self._inner.extract(urls)

    async def close(self) -> None:
        await self._inner.close()


def _hit(item: dict) -> SearchHit:
    day = item.get("published_at")
    return SearchHit(
        url=item["url"],
        title=item["title"],
        snippet=item["snippet"],
        score=float(item["score"]),
        published_at=date.fromisoformat(day) if day and day != "None" else None,
        topic=item["topic"],
    )
