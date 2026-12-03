"""Worker mode against a real Redis. Skipped when Redis is not running.

Uses Redis database 15 and empties it, so it never touches the app's queue in database 0.
"""

import asyncio
import contextlib
import uuid

import httpx
import pytest
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text

from app.core.config import Settings
from app.database.models import DEFAULT_USER_ID
from app.main import create_app
from app.services.jobs import CANCEL, JobQueue, RedisSignal, listen
from app.services.runner import ResearchRunner
from app.tools.cache import CachedSearch
from app.worker import work
from tests.conftest import sign_in
from tests.fakes import FINISHED, FakeSearch, hit
from tests.test_workflow import TaskSearch, create, event_types

REDIS = "redis://127.0.0.1:6379/15"


@pytest.fixture
def search():
    return TaskSearch()


@pytest.fixture
async def redis():
    client = Redis.from_url(REDIS)
    try:
        await client.ping()
    except (RedisError, OSError):
        await client.aclose()
        pytest.skip("Redis is not running")
    await client.flushdb()
    yield client
    await client.flushdb()
    await client.aclose()


def settings(tmp_path, **changes):
    base = Settings(
        database_url=Settings().test_database_url,
        storage_dir=tmp_path,
        job_mode="worker",
        redis_url=REDIS,
        search_cache_hours=0,
    )
    return base.model_copy(update=changes)


@pytest.fixture
async def api(migrated, search, llm, embedder, tmp_path, redis):
    app = create_app(settings(tmp_path), llm, search, embedder)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as connection:
            await connection.execute(text("TRUNCATE research_projects, documents CASCADE"))
            await connection.execute(
                text("DELETE FROM users WHERE id <> :keep"), {"keep": DEFAULT_USER_ID}
            )
        yield app


@pytest.fixture
async def client(api):
    transport = httpx.ASGITransport(app=api)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        await sign_in(api, client)
        yield client


@contextlib.asynccontextmanager
async def worker(api, redis, **options):
    """A worker as its own process would build it: its own runner and its own Redis signal."""
    runner = ResearchRunner(
        api.state.sessions,
        api.state.llm,
        api.state.search,
        api.state.embedder,
        checkpointer=api.state.runner._checkpointer,
        signal=RedisSignal(redis),
        **options,
    )
    tasks = [
        asyncio.create_task(work(runner, JobQueue(redis), 2, poll=0.1)),
        asyncio.create_task(listen(redis, CANCEL, runner.cancel_local)),
    ]
    await asyncio.sleep(0.2)  # let the cancel subscription start
    try:
        yield runner
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await runner.stop()


async def status(client, pid):
    return (await client.get(f"/api/research/{pid}/agents")).json()


async def finished(client, pid, timeout=20):
    async with asyncio.timeout(timeout):
        while (body := await status(client, pid))["status"] == "running":
            await asyncio.sleep(0.05)
    return body


async def test_the_api_queues_and_a_worker_runs(api, client, redis, llm):
    pid = await create(client, llm)
    assert (await client.post(f"/api/research/{pid}/start")).status_code == 202
    assert await redis.llen("rp:jobs") == 1  # the API itself runs nothing
    assert api.state.runner.active == 0
    async with worker(api, redis):
        stream = asyncio.create_task(event_types(client, pid))
        body = await finished(client, pid)
        assert body["status"] in FINISHED
        # Events saved by the worker reach the API's live stream through Redis.
        events = await asyncio.wait_for(stream, 10)
        assert events[0] == "research_started" and events[-1] == "research_completed"


async def test_cancel_reaches_the_worker(api, client, redis, llm, search):
    search.gate = asyncio.Event()
    pid = await create(client, llm)
    async with worker(api, redis) as runner:
        await client.post(f"/api/research/{pid}/start")
        async with asyncio.timeout(10):
            while not search.order:
                await asyncio.sleep(0.02)
        response = await client.post(f"/api/research/{pid}/cancel")
        assert response.json()["status"] == "cancelled"
        assert runner.active == 0
    search.gate.set()


async def test_a_queued_run_can_be_cancelled_before_any_worker_takes_it(api, client, redis, llm):
    pid = await create(client, llm)
    await client.post(f"/api/research/{pid}/start")
    response = await client.post(f"/api/research/{pid}/cancel")
    assert response.json()["status"] == "cancelled"
    async with worker(api, redis) as runner:
        await asyncio.sleep(0.5)
        assert runner.active == 0  # the stale job is ignored
    assert (await status(client, pid))["status"] == "cancelled"


async def test_a_stopped_worker_hands_its_run_to_the_next(api, client, redis, llm):
    started, plain = asyncio.Event(), llm.generate

    async def slow(**kw):
        if kw["schema"].__name__ == "Analysis" and not started.is_set():
            started.set()
            await asyncio.sleep(60)
        return await plain(**kw)

    llm.generate = slow
    pid = await create(client, llm)
    await client.post(f"/api/research/{pid}/start")
    async with worker(api, redis):
        await asyncio.wait_for(started.wait(), 10)
    assert (await status(client, pid))["status"] == "running"
    async with worker(api, redis):  # finds the released run on its first check
        body = await finished(client, pid)
    assert body["status"] in FINISHED
    assert "research_resumed" in await event_types(client, pid)


async def test_queue_down_fails_the_run_clearly(migrated, llm, embedder, tmp_path):
    app = create_app(
        settings(tmp_path, redis_url="redis://127.0.0.1:1/0"), llm, TaskSearch(), embedder
    )
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
            await sign_in(app, c)
            pid = await create(c, llm)
            response = await c.post(f"/api/research/{pid}/start")
            assert response.status_code == 503 and "Redis" in response.json()["detail"]
            body = await status(c, pid)
            assert body["status"] == "failed" and "Redis" in body["error"]


async def test_search_results_are_cached(redis):
    inner = FakeSearch()
    inner.hits["general"] = [hit("https://a.com", 0.7)]
    cached = CachedSearch(inner, redis, hours=1)
    args = {"topic": "general", "limit": 20, "start": None, "end": None}
    first = await cached.search("q", **args)
    second = await cached.search("q", **args)
    assert first == second and len(inner.searched) == 1
    await cached.search("other", **args)
    assert len(inner.searched) == 2
    assert 0 < await redis.ttl(next(iter(await redis.keys("rp:search:*")))) <= 3600


async def test_cache_failure_falls_back_to_searching():
    inner = FakeSearch()
    inner.hits["general"] = [hit("https://a.com")]
    broken = Redis.from_url("redis://127.0.0.1:1/0")
    cached = CachedSearch(inner, broken, hours=1)
    hits = await cached.search("q", topic="general", limit=5, start=None, end=None)
    assert [h.url for h in hits] == ["https://a.com"]
    await broken.aclose()


async def test_the_worker_survives_a_redis_outage(api, redis):
    class Flaky:
        def __init__(self):
            self.calls = 0

        async def pop(self, timeout):
            self.calls += 1
            if self.calls == 1:
                raise RedisError("connection reset")
            await asyncio.sleep(timeout)

    runner = ResearchRunner(api.state.sessions, api.state.llm, api.state.search, api.state.embedder)
    queue = Flaky()
    loop = asyncio.create_task(work(runner, queue, 1, poll=0.05))
    async with asyncio.timeout(10):
        while queue.calls < 3:
            await asyncio.sleep(0.05)
    assert not loop.done()  # still taking jobs after the error
    loop.cancel()
    await asyncio.gather(loop, return_exceptions=True)


async def test_an_idle_subscription_does_not_reconnect(redis, caplog):
    seen = []
    idle = Redis.from_url(REDIS, socket_timeout=0.5)  # shorter than the idle period below
    task = asyncio.create_task(listen(idle, "rp:test", seen.append))
    await asyncio.sleep(1.5)
    await redis.publish("rp:test", str(uuid.UUID(int=1)))
    async with asyncio.timeout(5):
        while not seen:
            await asyncio.sleep(0.05)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await idle.aclose()
    assert seen == [uuid.UUID(int=1)]
    assert "lost the Redis subscription" not in caplog.text
