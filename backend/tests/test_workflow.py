import asyncio
import uuid

import pytest
from sqlalchemy import text

from app.llm.base import LLMError
from app.tools.base import SearchError
from tests.fakes import FINISHED, FakeSearch, hit
from tests.test_planner import objective, plan

QUERY = "How is generative AI changing software engineering?"


class TaskSearch(FakeSearch):
    """Answers by query, so each task can behave differently."""

    def __init__(self):
        super().__init__()
        self.by_query, self.order = {}, []
        self.live = self.peak = 0

    async def search(self, query, *, topic, limit, start, end):
        self.order.append((query, topic))
        self.live += 1
        self.peak = max(self.peak, self.live)
        try:
            await asyncio.sleep(0.02)
            if self.gate:
                await self.gate.wait()
        finally:
            self.live -= 1
        outcome = self.by_query.get(query, [hit(f"https://site.com/{query.replace(' ', '-')}")])
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def search():
    return TaskSearch()


async def create(client, llm, *objectives, **config):
    llm.responses["ResearchPlan"] = plan(*(objectives or [objective(n) for n in (1, 2, 3)]))
    return (await client.post("/api/research", json={"query": QUERY, **config})).json()["id"]


async def run(client, app, pid):
    assert (await client.post(f"/api/research/{pid}/start")).status_code == 202
    await app.state.runner.wait(uuid.UUID(pid))
    return (await client.get(f"/api/research/{pid}/agents")).json()


async def event_types(client, pid, after=None):
    headers = {"last-event-id": after} if after else {}
    body = (await client.get(f"/api/research/{pid}/events", headers=headers)).text
    return [x[7:] for x in body.splitlines() if x.startswith("event: ")]


async def test_full_run(client, app, llm):
    pid = await create(client, llm)
    activity = await run(client, app, pid)
    assert activity["status"] in FINISHED and activity["error"] is None
    assert (activity["tasks_completed"], activity["tasks_total"]) == (3, 3)
    assert [t["sources"] for t in activity["tasks"]] == [1, 1, 1]
    names = [r["agent_name"] for r in activity["runs"]]
    assert names == (
        ["planner"]
        + ["web_researcher"] * 3
        + ["indexer"]
        + ["analyst"] * 3
        + ["fact_checker"] * 3
        + ["writer", "reviewer"]
    )
    assert all(r["status"] == "completed" and r["output"] for r in activity["runs"])
    assert len((await client.get(f"/api/research/{pid}/sources")).json()) == 3
    events = await event_types(client, pid)
    assert events[:4] == ["research_started", "agent_started", "agent_completed", "plan_created"]
    assert events[-1] == "research_completed"


async def test_researchers_run_in_parallel_but_capped(client, app, llm, search):
    search.gate = asyncio.Event()
    pid = await create(client, llm, *[objective(n) for n in range(5)])
    await client.post(f"/api/research/{pid}/start")
    async with asyncio.timeout(10):
        while search.live < 3:
            await asyncio.sleep(0.01)
    await asyncio.sleep(0.3)  # time for a fourth to start, if nothing stops it
    assert search.peak == 3
    search.gate.set()
    await app.state.runner.wait(uuid.UUID(pid))
    assert search.peak == 3 and len(search.order) == 5


async def test_dependencies_wait(client, app, llm, search):
    pid = await create(client, llm, objective(1, [3]), objective(2), objective(3))
    await run(client, app, pid)
    queries = [q for q, _ in search.order]
    assert set(queries[:2]) == {"query 2", "query 3"} and queries[2] == "query 1"


async def test_failed_task_skips_dependents_only(client, app, llm, search):
    search.by_query["query 1"] = SearchError("limit reached")
    pid = await create(
        client, llm, objective(1), objective(2, [1]), objective(3, [2]), objective(4)
    )
    activity = await run(client, app, pid)
    assert [t["status"] for t in activity["tasks"]] == ["failed", "skipped", "skipped", "completed"]
    assert activity["tasks"][0]["error"] == "limit reached"
    assert activity["status"] in FINISHED and "3 of 4" in activity["error"]


async def test_unexpected_error_stays_in_its_task(client, app, llm, search):
    search.by_query["query 1"] = RuntimeError("secret detail")
    pid = await create(client, llm)
    activity = await run(client, app, pid)
    assert [t["status"] for t in activity["tasks"]] == ["failed", "completed", "completed"]
    assert "secret" not in str(activity)


async def test_planner_failure_ends_the_run(client, app, llm, search):
    pid = await create(client, llm)

    async def fail(**_):
        raise LLMError("quota")

    llm.generate = fail
    activity = await run(client, app, pid)
    assert activity["status"] == "failed" and "quota" in activity["error"]
    assert activity["tasks_total"] is None and search.order == []
    assert (await event_types(client, pid))[-1] == "research_failed"


async def test_planner_crash_ends_the_run(client, app, llm):
    pid = await create(client, llm)
    del llm.responses["ResearchPlan"]
    activity = await run(client, app, pid)
    assert activity["status"] == "failed" and "KeyError" not in activity["error"]


async def test_all_tasks_failing_fails_the_run(client, app, llm, search):
    for n in (1, 2, 3):
        search.by_query[f"query {n}"] = SearchError("no credits")
    activity = await run(client, app, await create(client, llm))
    assert activity["status"] == "failed" and "no credits" in activity["error"]


async def test_no_sources_fails_the_run(client, app, llm, search):
    for n in (1, 2, 3):
        search.by_query[f"query {n}"] = []
    activity = await run(client, app, await create(client, llm))
    assert activity["status"] == "failed" and "No usable sources" in activity["error"]


async def test_shared_page_is_fetched_once_and_credited_to_each_task(client, app, llm, search):
    for n in (1, 2, 3):
        search.by_query[f"query {n}"] = [hit("https://site.com/shared")]
    activity = await run(client, app, await create(client, llm))
    assert search.extracted == ["https://site.com/shared"]
    assert [t["sources"] for t in activity["tasks"]] == [1, 1, 1]


async def test_source_limit_is_shared_with_spares_to_high_priority(client, app, llm, search):
    for n in (1, 2, 3):
        search.by_query[f"query {n}"] = [hit(f"https://s{n}.com/{i}") for i in range(9)]
    pid = await create(
        client, llm, objective(1), objective(2), objective(3, priority="high"), source_limit=4
    )
    activity = await run(client, app, pid)
    assert [t["sources"] for t in activity["tasks"]] == [1, 1, 2]


async def test_news_search_only_when_planned(client, app, llm, search):
    pid = await create(client, llm, objective(1, source_types=["news"]), objective(2), objective(3))
    await run(client, app, pid)
    assert sorted(search.order) == [
        ("query 1", "general"), ("query 1", "news"), ("query 2", "general"), ("query 3", "general")
    ]  # fmt: skip


async def test_rerun_replaces_the_plan_and_keeps_sources(client, app, llm, search):
    pid = await create(client, llm)
    await run(client, app, pid)
    activity = await run(client, app, pid)
    assert activity["tasks_total"] == 3 and len(activity["runs"]) == 13
    assert [t["sources"] for t in activity["tasks"]] == [1, 1, 1]
    assert len(search.extracted) == 3
    assert (await event_types(client, pid)).count("research_started") == 1


async def test_earlier_sources_do_not_starve_a_new_plan(client, app, llm, search):
    pid = await create(client, llm, source_limit=3)
    await run(client, app, pid)
    for n in (1, 2, 3):
        search.by_query[f"query {n}"] = [hit(f"https://new{n}.com/")]
    activity = await run(client, app, pid)
    assert [t["sources"] for t in activity["tasks"]] == [1, 1, 1]
    assert len((await client.get(f"/api/research/{pid}/sources")).json()) == 6


async def test_task_without_sources_is_disclosed(client, app, llm, search):
    search.by_query["query 2"] = []
    activity = await run(client, app, await create(client, llm))
    assert activity["status"] in FINISHED
    assert "1 of 3 research tasks found no usable sources" in activity["error"]


async def test_double_start_is_refused(client, app, llm, search):
    search.gate = asyncio.Event()
    pid = await create(client, llm)
    codes = await asyncio.gather(*(client.post(f"/api/research/{pid}/start") for _ in range(4)))
    assert sorted(r.status_code for r in codes) == [202, 409, 409, 409]
    search.gate.set()
    await app.state.runner.wait(uuid.UUID(pid))


async def test_cancel(client, app, llm, search):
    search.gate = asyncio.Event()
    pid = await create(client, llm)
    assert (await client.post(f"/api/research/{pid}/cancel")).status_code == 409
    await client.post(f"/api/research/{pid}/start")
    while not search.order:
        await asyncio.sleep(0.01)
    response = await client.post(f"/api/research/{pid}/cancel")
    assert response.status_code == 200 and response.json()["status"] == "cancelled"
    activity = (await client.get(f"/api/research/{pid}/agents")).json()
    assert {t["status"] for t in activity["tasks"]} == {"cancelled"}
    assert "running" not in {r["status"] for r in activity["runs"]}
    assert (await event_types(client, pid))[-1] == "research_cancelled"
    search.gate.set()
    assert (await run(client, app, pid))["status"] in FINISHED  # it can run again


async def test_cancel_right_after_start(client, app, llm):
    pid = await create(client, llm)
    assert await app.state.runner.start(uuid.UUID(pid))
    assert await app.state.runner.cancel(uuid.UUID(pid))
    assert (await client.get(f"/api/research/{pid}")).json()["status"] == "cancelled"


async def test_shutdown_and_recovery(client, app, llm, search):
    search.gate = asyncio.Event()
    pid = await create(client, llm)
    await client.post(f"/api/research/{pid}/start")
    while not search.order:
        await asyncio.sleep(0.01)
    await app.state.runner.stop()
    activity = (await client.get(f"/api/research/{pid}/agents")).json()
    assert activity["status"] == "failed" and "Start it again" in activity["error"]
    # A process that was killed leaves rows behind.
    async with app.state.engine.begin() as c:
        await c.execute(text("UPDATE research_projects SET status = 'running'"))
        await c.execute(text("UPDATE research_tasks SET status = 'running'"))
    await app.state.runner.recover()
    activity = (await client.get(f"/api/research/{pid}/agents")).json()
    assert activity["status"] == "failed"
    assert {t["status"] for t in activity["tasks"]} == {"cancelled"}


async def test_events_replay_after_last_id(client, app, llm):
    pid = await create(client, llm)
    assert (await client.get(f"/api/research/{pid}/events")).status_code == 204  # never run
    await run(client, app, pid)
    body = (await client.get(f"/api/research/{pid}/events")).text
    ids = [line[4:] for line in body.splitlines() if line.startswith("id: ")]
    assert [int(i) for i in ids] == sorted({int(i) for i in ids})
    assert len(await event_types(client, pid, ids[2])) == len(ids) - 3
    done = await client.get(f"/api/research/{pid}/events", headers={"last-event-id": ids[-1]})
    assert done.status_code == 204
    for junk in ("abc", "-1", "9" * 30):
        r = await client.get(f"/api/research/{pid}/events", headers={"last-event-id": junk})
        assert r.status_code in (200, 204)


async def test_stream_follows_a_running_job_to_its_end(client, app, llm, search):
    search.gate = asyncio.Event()
    pid = await create(client, llm)
    await client.post(f"/api/research/{pid}/start")
    stream = asyncio.create_task(event_types(client, pid))
    await asyncio.sleep(0.2)
    assert not stream.done()
    search.gate.set()
    events = await asyncio.wait_for(stream, 10)
    assert events[0] == "research_started" and events[-1] == "research_completed"


@pytest.mark.parametrize("method,path", [("post", "start"), ("post", "cancel"),
                                         ("get", "agents"), ("get", "events")])  # fmt: skip
async def test_unknown_project(client, method, path):
    url = f"/api/research/{uuid.uuid4()}/{path}"
    assert (await getattr(client, method)(url)).status_code == 404
