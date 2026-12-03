import json
import uuid

import pytest
from sqlalchemy import text

from app.llm.base import LLMError
from app.research.citation_manager import check_section, link_citations, number_sources
from tests.fakes import FINISHED, auto_section, auto_synthesis
from tests.test_evidence import assert_traceable
from tests.test_planner import objective
from tests.test_workflow import TaskSearch, create, run

CLAIMS = {"C1": "Hiring fell 12% in 2025.", "C2": "Firms adopted assistants."}


@pytest.fixture
def search():
    return TaskSearch()


# ---- the deterministic check


@pytest.mark.parametrize(
    "body,problem",
    [
        ("Hiring fell 12% in 2025 [C1].", None),
        ("Hiring fell [C1].\n\n- Adoption grew [C2].\n- And fell 12% [C1].", None),
        ("Hiring fell 15% [C1].", "States 15"),
        ("Hiring fell 12% [C2].", "States 12"),
        ("Adoption grew [C2]. Hiring fell 12%.\n\nSee [C1].", "States 12"),
        ("Adoption grew [C2].\n\nHiring fell.", "cites no claim"),
        ("Adoption grew [C9].", "do not exist"),
        ("Adoption grew [1].", "one at a time"),
        ("Adoption grew [C1, C2].", "one at a time"),
        ("Adoption grew [C2]. See [here](https://evil.example).", "links"),
        ("Adoption grew [C2] <script>x</script>", "links or HTML"),
        ("## New heading\nAdoption grew [C2].", "headings"),
        ("", "empty"),
        ("Adoption grew [C2]. " * 400, "longer"),
    ],
)
def test_check_section(body, problem):
    problems = check_section(body, CLAIMS, "jobs?", needs_citations=True)
    assert (problems == []) if problem is None else any(problem in p for p in problems)


def test_numbers_from_the_question_are_allowed():
    assert check_section("Since 2023, adoption grew [C2].", CLAIMS, "since 2023?",
                         needs_citations=True) == []  # fmt: skip


def test_adjacent_citations_from_one_source_show_one_number():
    sources = {"C1": ["a"], "C2": ["a", "b"]}
    numbered = number_sources(["C1", "C2"], sources)
    assert link_citations("x [C1][C2].", sources, numbered) == "x [[1]](#ref-1)[[2]](#ref-2)."


def test_citations_are_numbered_by_first_use():
    sources = {"C1": ["a", "b"], "C2": ["b"], "C3": ["c"]}
    numbered = number_sources(["C2", "C1", "C2"], sources)
    assert numbered == {"b": 1, "a": 2}
    assert link_citations("x [C1] y [C3]", sources, numbered) == "x [[1]](#ref-1)[[2]](#ref-2) y "


# ---- in the workflow


async def report(client, pid):
    return await client.get(f"/api/research/{pid}/report")


async def test_report_is_written_reviewed_and_traceable(client, app, llm):
    pid = await create(client, llm)
    activity = await run(client, app, pid)
    assert activity["status"] == "completed" and activity["error"] is None
    body = (await report(client, pid)).json()
    assert body["version"] == 1 and body["review"]["approved"] is True
    ids = [s["id"] for s in body["sections"]]
    assert ids[:4] == ["summary", "objectives", "methodology", "background"]
    assert [i for i in ids if i.startswith("findings-")] == [
        f"findings-task_{n}" for n in (1, 2, 3)
    ]
    assert ids[-3:] == ["limitations", "outlook", "conclusion"]
    summary = body["sections"][0]
    assert "[C" in summary["content"] and "(#ref-1)" in summary["display"]
    assert body["references"][0]["number"] == 1 and body["references"][0]["url"]
    await assert_traceable(app)
    async with app.state.engine.connect() as c:
        bad = await c.scalar(text(
            "SELECT count(*) FROM citations x JOIN claim_evidence ce ON ce.claim_id = x.claim_id "
            "AND ce.evidence_id = x.evidence_id RIGHT JOIN citations y ON y.id = x.id "
            "WHERE x.id IS NULL"))  # fmt: skip
        cited = await c.scalar(text("SELECT count(*) FROM citations"))
    assert bad == 0 and cited > 0


async def test_writer_sees_only_supported_claims(client, app, llm):
    prompts = []

    def record(prompt):
        prompts.append(json.loads(prompt))
        return auto_section(prompt)

    def check(prompt):
        from tests.fakes import auto_check

        answer = auto_check(prompt)
        answer["results"][0]["assessments"] = []  # first claim of each call is unsupported
        return answer

    llm.responses["SectionDraft"] = record
    llm.responses["FactCheck"] = check
    pid = await create(client, llm, research_depth="quick")
    await run(client, app, pid)
    assert prompts == []  # nothing supported, so no findings were written by the model
    body = (await report(client, pid)).json()
    findings = [s for s in body["sections"] if s["id"].startswith("findings-")]
    assert all("No claim" in s["content"] for s in findings)
    assert body["references"] == []


async def test_failed_check_blocks_approval_and_triggers_a_rewrite(client, app, llm):
    calls = []

    def write(prompt):
        calls.append(json.loads(prompt))
        if len(calls) <= 3:
            return {"text": "Hiring collapsed by 90% everywhere."}  # no citation, invented number
        return auto_section(prompt)

    llm.responses["SectionDraft"] = write
    pid = await create(client, llm)
    activity = await run(client, app, pid)
    assert activity["status"] == "completed"
    body = (await report(client, pid)).json()
    # The writer fixes a bad draft itself, before review, so no revision cycle is needed.
    assert any("revision_request" in c for c in calls[1:])
    assert [r["agent_name"] for r in activity["runs"]].count("reviewer") == 1
    assert body["version"] == 1


async def test_review_cycles_are_capped(client, app, llm):
    llm.responses["ReviewDraft"] = {"approved": False, "issues": [
        {"type": "writing", "section": "summary", "description": "Too vague", "instruction": "Be specific"}]}  # fmt: skip
    pid = await create(client, llm)
    activity = await run(client, app, pid)
    assert activity["status"] == "completed_with_limitations"
    assert "did not pass review" in activity["error"]
    assert [r["agent_name"] for r in activity["runs"]].count("reviewer") == 2
    body = (await report(client, pid)).json()
    limitations = next(s for s in body["sections"] if s["id"] == "limitations")
    assert "Too vague" in limitations["content"]


async def test_model_approval_with_unknown_section_is_still_approved(client, app, llm):
    llm.responses["ReviewDraft"] = {"approved": True, "issues": [
        {"type": "writing", "section": "nonsense", "description": "x", "instruction": "y"}]}  # fmt: skip
    activity = await run(client, app, await create(client, llm))
    assert activity["status"] == "completed"


async def test_verification_issue_rechecks_cited_claims(client, app, llm):
    reviews = iter([
        {"approved": False, "issues": [{"type": "verification", "section": "findings-task_1",
                                        "description": "doubtful", "instruction": "recheck"}]},
        {"approved": True, "issues": []},
    ])  # fmt: skip
    llm.responses["ReviewDraft"] = lambda p: next(reviews)
    activity = await run(client, app, await create(client, llm))
    names = [r["agent_name"] for r in activity["runs"]]
    assert names.count("fact_checker") == 4 and names.count("writer") == 2
    assert activity["status"] == "completed"


async def test_missing_evidence_triggers_a_followup_search(client, app, llm, search):
    reviews = iter([
        {"approved": False, "issues": [{"type": "missing_evidence", "section": "findings-task_2",
                                        "description": "no data", "instruction": "find data"}]},
        {"approved": True, "issues": []},
    ])  # fmt: skip
    llm.responses["ReviewDraft"] = lambda p: next(reviews)
    llm.responses["FollowupPlan"] = lambda p: {"queries": [
        {"task": t["task"], "search_query": "more data"} for t in json.loads(p)["tasks"]]}  # fmt: skip
    activity = await run(client, app, await create(client, llm))
    assert [t["round"] for t in activity["tasks"]] == [0, 0, 0, 1]
    assert ("more data", "general") in search.order
    assert activity["status"] == "completed"


async def test_missing_evidence_without_rounds_is_disclosed(client, app, llm):
    reviews = iter([
        {"approved": False, "issues": [{"type": "missing_evidence", "section": "findings-task_2",
                                        "description": "no salary data", "instruction": "x"}]},
        {"approved": True, "issues": []},
    ])  # fmt: skip
    llm.responses["ReviewDraft"] = lambda p: next(reviews)
    pid = await create(client, llm, research_depth="quick")
    activity = await run(client, app, pid)
    assert (
        activity["status"] == "completed_with_limitations" and "no salary data" in activity["error"]
    )
    assert len(activity["tasks"]) == 3


async def test_writer_failure_leaves_research_without_report(client, app, llm):
    def fail(_):
        raise LLMError("quota")

    llm.responses["SectionDraft"] = fail
    pid = await create(client, llm)
    activity = await run(client, app, pid)
    assert activity["status"] == "researched" and "could not be written" in activity["error"]
    assert (await report(client, pid)).status_code == 404


async def test_reviewer_failure_is_disclosed(client, app, llm):
    def fail(_):
        raise LLMError("quota")

    llm.responses["ReviewDraft"] = fail
    activity = await run(client, app, await create(client, llm))
    assert activity["status"] == "completed_with_limitations"
    assert "not reviewed" in activity["error"]


async def test_report_is_written_even_when_the_budget_runs_out(client, app, llm):
    from app.llm.base import LLMResult

    plain = llm.generate

    async def costly(**kw):
        result = await plain(**kw)
        return LLMResult(result.data, "m", 40_000, 0)

    llm.generate = costly
    pid = await create(client, llm)
    activity = await run(client, app, pid)
    names = [r["agent_name"] for r in activity["runs"]]
    assert "writer" in names and "reviewer" not in names
    assert activity["status"] == "completed_with_limitations"
    assert (await report(client, pid)).status_code == 200


# ---- editing, regenerating, exporting


async def ready(client, app, llm):
    pid = await create(client, llm)
    await run(client, app, pid)
    return pid


async def test_edit_creates_a_checked_version(client, app, llm):
    pid = await ready(client, app, llm)
    body = (await report(client, pid)).json()
    token = body["claims"][0]["token"]
    url = f"/api/research/{pid}/report/sections/summary"
    bad = await client.patch(url, json={"content": "Hiring fell 99% everywhere."})
    assert bad.status_code == 422 and "99" in bad.json()["detail"]
    good = await client.patch(
        url, json={"content": f"One source reports an edited summary [{token}]."}
    )
    assert good.status_code == 200 and good.json()["version"] == 2
    assert good.json()["origin"] == "edited" and good.json()["review"] is None
    limitations = next(s for s in good.json()["sections"] if s["id"] == "limitations")
    assert "was not reviewed" in limitations["content"]
    for sid in ("methodology", "references", "nonsense"):
        r = await client.patch(f"/api/research/{pid}/report/sections/{sid}", json={"content": "x"})
        assert r.status_code == 404


async def test_regenerate(client, app, llm):
    pid = await ready(client, app, llm)
    prompts = []

    def record(prompt):
        prompts.append(json.loads(prompt))
        return auto_synthesis(prompt)

    llm.responses["SynthesisDraft"] = record
    url = f"/api/research/{pid}/report/sections/conclusion/regenerate"
    r = await client.post(url, json={"instruction": "Shorter"})
    assert r.status_code == 200 and r.json()["origin"] == "regenerated"
    assert prompts[0]["revision_request"] == "conclusion: Shorter"
    r = await client.post(
        f"/api/research/{pid}/report/sections/findings-task_1/regenerate", json={}
    )
    assert r.status_code == 200 and r.json()["version"] == 3


async def test_regenerated_text_must_pass_the_check(client, app, llm):
    pid = await ready(client, app, llm)
    llm.responses["SectionDraft"] = {"text": "Invented 77% figure."}
    r = await client.post(
        f"/api/research/{pid}/report/sections/findings-task_1/regenerate", json={}
    )
    assert r.status_code == 422
    assert (await report(client, pid)).json()["version"] == 1


async def test_report_cannot_change_while_running(client, app, llm, search):
    import asyncio

    pid = await ready(client, app, llm)
    search.gate = asyncio.Event()
    await client.post(f"/api/research/{pid}/start")
    r = await client.patch(f"/api/research/{pid}/report/sections/summary", json={"content": "x"})
    assert r.status_code in (404, 409)  # the old report is cleared when a run starts
    search.gate.set()
    await app.state.runner.wait(uuid.UUID(pid))


async def test_export_markdown(client, app, llm):
    pid = await ready(client, app, llm)
    r = await client.get(f"/api/research/{pid}/report/export?format=md")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    md = r.text
    assert md.startswith("# ") and "## References" in md and "(#ref-1)" in md
    assert '<a id="ref-1"></a>1.' in md
    assert (await client.get(f"/api/research/{pid}/report/export?format=pdf")).status_code == 422


async def test_no_report_before_research(client, llm):
    pid = await create(client, llm)
    assert (await report(client, pid)).status_code == 404
    assert (await client.get(f"/api/research/{uuid.uuid4()}/report")).status_code == 404


async def test_rerun_replaces_the_report(client, app, llm):
    pid = await ready(client, app, llm)
    await client.patch(f"/api/research/{pid}/report/sections/summary",
                       json={"content": (await report(client, pid)).json()["sections"][0]["content"]})  # fmt: skip
    await run(client, app, pid)
    assert (await report(client, pid)).json()["version"] == 1


async def test_claims_repeated_across_tasks_are_numbered_once(client, app, llm):
    pid = await create(client, llm, objective(1), objective(2))
    await run(client, app, pid)
    body = (await report(client, pid)).json()
    statements = [c["statement"] for c in body["claims"]]
    assert len(statements) == len(set(statements))


def test_partly_supported_claims_need_attribution():
    statuses = {"C1": "partially_supported", "C2": "verified"}
    flagged = check_section(
        "Hiring fell 12% [C1].", CLAIMS, "q", needs_citations=True, statuses=statuses
    )
    assert any("partly supported" in p for p in flagged)
    assert check_section(
        "Hiring fell 12% [C1]. One source reports it.", CLAIMS, "q",
        needs_citations=True, statuses=statuses,
    ) == []  # fmt: skip
    assert (
        check_section("Adoption grew [C2].", CLAIMS, "q", needs_citations=True, statuses=statuses)
        == []
    )


def test_overstating_a_partly_supported_claim_is_flagged():
    statuses = {"C1": "partially_supported"}
    problems = check_section(
        "Hiring is exploding [C1], one source reports.",
        CLAIMS,
        "q",
        needs_citations=True,
        statuses=statuses,
    )
    assert any("Overstates" in p for p in problems)


async def test_failed_draft_is_sent_back_with_its_problems(client, app, llm):
    calls = []

    def write(prompt):
        calls.append(json.loads(prompt))
        if len(calls) % 3 == 1:
            return {"text": "Hiring fell 99 percent."}  # uncited and invented
        return auto_section(prompt)

    llm.responses["SectionDraft"] = write
    pid = await create(client, llm)
    activity = await run(client, app, pid)
    assert activity["status"] in FINISHED
    assert "revision_request" in calls[1] and "failed these checks" in calls[1]["revision_request"]
    body = (await report(client, pid)).json()
    assert all("[C" in s["content"] for s in body["sections"] if s["id"].startswith("findings-"))
    assert (
        "written as a plain list"
        not in next(s for s in body["sections"] if s["id"] == "limitations")["content"]
    )


async def test_draft_that_never_passes_becomes_a_checked_list(client, app, llm):
    calls = []

    def write(prompt):
        calls.append(prompt)
        return {"text": "Hiring fell 99 percent."}

    llm.responses["SectionDraft"] = write
    pid = await create(client, llm)
    await run(client, app, pid)
    assert len(calls) == 9  # three attempts for each of three questions
    body = (await report(client, pid)).json()
    findings = [s for s in body["sections"] if s["id"].startswith("findings-")]
    assert all(s["content"].startswith("- ") and "[C" in s["content"] for s in findings)
    limitations = next(s for s in body["sections"] if s["id"] == "limitations")
    assert "written as a plain list" in limitations["content"]
