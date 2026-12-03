import json
import logging

import httpx
import pytest

from app.agents.supervisor import supervisor
from app.core.logging import JsonFormatter, agent_var, project_var
from app.llm import stats
from tests.conftest import sign_in
from tests.test_groq import Answer, Completions, api_error, provider, reply
from tests.test_workflow import TaskSearch, create, run


@pytest.fixture
def search():
    return TaskSearch()


async def test_metrics_describe_your_runs_only(client, app, llm):
    pid = await create(client, llm)
    await run(client, app, pid)
    body = (await client.get("/api/metrics")).json()
    assert body["projects"] == 1 and body["reports"] == 1 and body["running"] == 0
    assert body["success_rate"] == 1.0 and body["avg_run_seconds"] is not None
    assert body["tokens"] == body["tokens_per_task"] == 0  # the fake model reports no tokens
    agents = {a["agent"]: a for a in body["agents"]}
    assert {"planner", "web_researcher", "analyst", "fact_checker", "writer", "reviewer"} <= set(
        agents
    )
    assert agents["web_researcher"]["runs"] == 3 and agents["web_researcher"]["failed"] == 0

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as other:
        await sign_in(app, other)
        empty = (await other.get("/api/metrics")).json()
        assert empty["projects"] == 0 and empty["agents"] == [] and empty["success_rate"] is None


def test_evaluation_can_stop_after_a_stage():
    state = {
        "stage_status": {"planner": "completed", "researchers": "completed"},
        "stop_after": "researchers",
        "budget_exhausted": False,
    }
    assert supervisor(state) == "finish"
    assert supervisor(state | {"stop_after": None, "evidence_sufficient": True,
                               "research_round": 0, "max_rounds": 0}) == "documents"  # fmt: skip


async def test_retries_are_counted_for_the_agent():
    token = stats.current.set({})
    try:
        await provider(Completions(api_error(429), reply('{"value": 1}'))).generate(
            system="s", prompt="p", schema=Answer
        )
        counted = stats.current.get()
    finally:
        stats.current.reset(token)
    assert counted["calls"] == 2 and counted["retries"] == 1


def test_log_lines_carry_the_run():
    record = logging.LogRecord("app", logging.INFO, __file__, 1, "starting research", None, None)
    tokens = project_var.set("p-1"), agent_var.set("writer")
    try:
        line = json.loads(JsonFormatter().format(record))
    finally:
        project_var.reset(tokens[0])
        agent_var.reset(tokens[1])
    assert line["message"] == "starting research" and line["level"] == "info"
    assert line["project_id"] == "p-1" and line["agent"] == "writer"
