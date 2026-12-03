import asyncio
import uuid

import pytest
from sqlalchemy import select, text, update

from app.database.models import AgentRun, ResearchProject, ResearchTask
from app.services.runner import ResearchRunner
from tests.fakes import FINISHED
from tests.test_workflow import TaskSearch, create, event_types


@pytest.fixture
def search():
    return TaskSearch()


def restart(app, **options) -> ResearchRunner:
    """A new process: same database and checkpoints, nothing in memory."""
    old = app.state.runner
    app.state.runner = ResearchRunner(
        app.state.sessions,
        app.state.llm,
        app.state.search,
        app.state.embedder,
        checkpointer=old._checkpointer,
        **options,
    )
    return app.state.runner


async def until(condition, timeout=10.0):
    async with asyncio.timeout(timeout):
        while not await condition():
            await asyncio.sleep(0.02)


async def activity(client, pid):
    return (await client.get(f"/api/research/{pid}/agents")).json()


async def stop_during_analysis(client, app, llm):
    """Starts a run and stops its process while the analyst is waiting on the model."""
    started, plain = asyncio.Event(), llm.generate

    async def slow(**kw):
        if kw["schema"].__name__ == "Analysis":
            started.set()
            await asyncio.sleep(60)
        return await plain(**kw)

    llm.generate = slow
    pid = await create(client, llm)
    await client.post(f"/api/research/{pid}/start")
    await asyncio.wait_for(started.wait(), 10)
    await app.state.runner.stop()
    llm.generate = plain
    return pid


async def test_a_stopped_run_continues_where_it_stopped(client, app, llm, search):
    pid = await stop_during_analysis(client, app, llm)
    paused = await activity(client, pid)
    assert paused["status"] == "running"  # stopped, not failed: it waits to be continued
    assert "interrupted" in {r["status"] for r in paused["runs"]}
    searches = list(search.order)

    runner = restart(app)
    assert await runner.recover(stale_after=0) == [uuid.UUID(pid)]
    await runner.wait(uuid.UUID(pid))

    done = await activity(client, pid)
    assert done["status"] in FINISHED
    assert search.order == searches  # the web was not searched again
    assert [t["key"] for t in done["tasks"]] == ["task_1", "task_2", "task_3"]
    assert [r["agent_name"] for r in done["runs"]].count("planner") == 1
    assert "research_resumed" in await event_types(client, pid)
    claims = (await client.get(f"/api/research/{pid}/evidence")).json()
    assert [len(t["claims"]) for t in claims] == [1, 1, 1]  # no duplicates from the first attempt


async def test_finished_runs_leave_no_saved_steps(client, app, llm):
    pid = await create(client, llm)
    await client.post(f"/api/research/{pid}/start")
    await app.state.runner.wait(uuid.UUID(pid))
    async with app.state.engine.connect() as c:
        run_id = await c.scalar(
            select(ResearchProject.run_id).where(ResearchProject.id == uuid.UUID(pid))
        )
        left = await c.scalar(
            text("SELECT count(*) FROM langgraph.checkpoints WHERE thread_id = :t"),
            {"t": str(run_id)},
        )
    assert left == 0


async def test_runs_that_keep_stopping_wait_for_the_user(client, app, llm):
    pid = await stop_during_analysis(client, app, llm)
    runner = restart(app, max_resumes=0)
    assert await runner.recover(stale_after=0) == []
    paused = await activity(client, pid)
    assert paused["status"] == "interrupted" and "Resume it" in paused["error"]
    assert (await event_types(client, pid))[-1] == "research_interrupted"

    assert (await client.post(f"/api/research/{pid}/resume")).status_code == 202
    await runner.wait(uuid.UUID(pid))
    assert (await activity(client, pid))["status"] in FINISHED


async def test_only_interrupted_runs_can_be_resumed(client, llm):
    pid = await create(client, llm)
    assert (await client.post(f"/api/research/{pid}/resume")).status_code == 409


async def test_tokens_from_before_the_stop_still_count(client, app, llm):
    pid = await stop_during_analysis(client, app, llm)
    async with app.state.sessions() as session:
        await session.execute(
            update(AgentRun)
            .where(AgentRun.project_id == uuid.UUID(pid), AgentRun.agent_name == "planner")
            .values(tokens_used=10**6)
        )
        await session.commit()
    runner = restart(app)
    await runner.recover(stale_after=0)
    await runner.wait(uuid.UUID(pid))
    done = await activity(client, pid)
    names = [r["agent_name"] for r in done["runs"] if r["status"] == "completed"]
    assert "analyst" not in names and "token budget" in done["error"]


async def test_a_run_held_by_a_live_process_is_left_alone(client, app, llm, search):
    search.gate = asyncio.Event()
    pid = await create(client, llm)
    await client.post(f"/api/research/{pid}/start")
    first = app.state.runner
    other = restart(app)
    assert await other.recover() == []  # its heartbeat is fresh
    search.gate.set()
    await first.wait(uuid.UUID(pid))


async def test_a_process_that_loses_its_run_stops_quietly(client, app, llm, search):
    search.gate = asyncio.Event()
    runner = restart(app, heartbeat=0.05)
    pid = await create(client, llm)
    await client.post(f"/api/research/{pid}/start")
    async with app.state.sessions() as session:  # another worker took it over
        await session.execute(
            update(ResearchProject)
            .where(ResearchProject.id == uuid.UUID(pid))
            .values(worker_id="someone-else")
        )
        await session.commit()
    await until(lambda: asyncio.sleep(0, result=runner.active == 0))
    project = await activity(client, pid)
    assert project["status"] == "running"  # the new owner records the end, not this process
    search.gate.set()


async def test_cancel_a_run_nobody_holds(client, app, llm):
    pid = await stop_during_analysis(client, app, llm)
    restart(app)
    response = await client.post(f"/api/research/{pid}/cancel")
    assert response.status_code == 200 and response.json()["status"] == "cancelled"
    assert (await event_types(client, pid))[-1] == "research_cancelled"
    async with app.state.sessions() as session:
        open_ = await session.scalar(
            select(ResearchTask.id).where(
                ResearchTask.project_id == uuid.UUID(pid),
                ResearchTask.status.in_(["pending", "running"]),
            )
        )
    assert open_ is None
