"""Runs research jobs from the Redis queue. Start one or more next to the API:

    uv run python -m app.worker

Stopping it with Ctrl+C hands its runs back: the next worker continues them from their last step.
"""

import asyncio
import contextlib
import logging
import time

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.loop import new_event_loop
from app.database.session import make_engine
from app.graph.checkpoint import open_checkpointer
from app.llm.factory import make_provider
from app.retrieval.embeddings import LocalEmbedder
from app.services.jobs import CANCEL, JobQueue, RedisSignal, listen
from app.services.runner import ResearchRunner
from app.tools.cache import CachedSearch
from app.tools.tavily import TavilyProvider

log = logging.getLogger("app.worker")
RECOVER_EVERY = 20.0


async def work(
    runner: ResearchRunner, queue: JobQueue, concurrency: int, *, poll: float = 5.0
) -> None:
    """Takes jobs while there is room, and continues runs whose process went silent."""
    checked = 0.0
    while True:
        try:
            if time.monotonic() - checked > RECOVER_EVERY:
                checked = time.monotonic()
                if resumed := await runner.recover():
                    log.info("continued %d interrupted runs", len(resumed))
            if runner.active >= concurrency:
                await asyncio.sleep(0.5)
                continue
            if project_id := await queue.pop(timeout=poll):
                await runner.take(project_id)
        except (RedisError, DBAPIError, OSError):
            # Redis or the database is briefly gone: wait and try again, keep running runs.
            log.warning("could not take jobs; retrying", exc_info=True)
            await asyncio.sleep(2)


async def main(settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    if not settings.redis_url:
        raise SystemExit("Set REDIS_URL in .env: the worker takes its jobs from Redis.")
    engine = make_engine(settings.database_url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    # No read timeout: waiting for a job blocks for `poll` seconds, which a timeout would cut off.
    redis = Redis.from_url(settings.redis_url, socket_timeout=None, socket_connect_timeout=5)
    llm = make_provider(settings)
    search = TavilyProvider(settings)
    if settings.search_cache_hours > 0:
        search = CachedSearch(search, redis, settings.search_cache_hours)
    signal = RedisSignal(redis)
    cancels = None
    try:
        async with open_checkpointer(settings.database_url) as saver:
            runner = ResearchRunner(
                sessions,
                llm,
                search,
                LocalEmbedder(settings),
                settings.run_token_budget,
                checkpointer=saver,
                signal=signal,
                max_resumes=settings.max_resumes,
            )
            cancels = asyncio.create_task(listen(redis, CANCEL, runner.cancel_local))
            log.info(
                "worker %s ready for %d runs at once", runner.worker_id, settings.worker_concurrency
            )
            try:
                await work(runner, JobQueue(redis), settings.worker_concurrency)
            finally:
                await runner.stop()
    finally:
        if cancels:
            cancels.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cancels
        await search.close()
        await llm.close()
        await redis.aclose()
        await engine.dispose()


if __name__ == "__main__":
    configure_logging(get_settings().log_level)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main(), loop_factory=new_event_loop)
