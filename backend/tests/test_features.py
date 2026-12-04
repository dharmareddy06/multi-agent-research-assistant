import json

import httpx
import pytest

from app.llm.base import LLMError
from tests.conftest import PASSWORD, sign_in
from tests.fakes import auto_chat
from tests.test_workflow import QUERY, TaskSearch, create, run


@pytest.fixture
def search():
    return TaskSearch()


async def researched(client, app, llm, **config):
    pid = await create(client, llm, **config)
    await run(client, app, pid)
    return pid


async def other_client(app):
    transport = httpx.ASGITransport(app=app)
    client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
    await sign_in(app, client)
    return client


# ---- asking about the research


async def test_answers_cite_exact_quotes_from_the_sources(client, app, llm):
    pid = await researched(client, app, llm)
    response = await client.post(
        f"/api/research/{pid}/conversation/messages", json={"content": "What changed?"}
    )
    assert response.status_code == 200, response.text
    asked, replied = response.json()
    assert asked["role"] == "user" and replied["role"] == "assistant"
    assert replied["content"] == "One source says this [1]."
    [citation] = replied["citations"]
    assert citation["number"] == 1 and citation["title"]
    sources = {s["id"]: s for s in (await client.get(f"/api/research/{pid}/sources")).json()}
    source_id = citation["source_id"]
    detail = (await client.get(f"/api/research/{pid}/sources/{source_id}")).json()
    assert citation["quote"] in detail["extracted_text"] and source_id in sources
    history = (await client.get(f"/api/research/{pid}/conversation")).json()
    assert [m["role"] for m in history] == ["user", "assistant"]


async def test_invented_quotes_and_unknown_passages_are_dropped(client, app, llm):
    def lie(prompt):
        answer = auto_chat(prompt)
        answer["answer"] = "Salaries tripled [P1] and hiring stopped [P99]."
        answer["citations"] = [
            {"passage": "P1", "quote": "Salaries tripled for every engineer in India"},
            {"passage": "P99", "quote": "one two three four five six"},
        ]
        return answer

    pid = await researched(client, app, llm)
    llm.responses["ChatAnswer"] = lie
    replied = (
        await client.post(f"/api/research/{pid}/conversation/messages", json={"content": "Pay?"})
    ).json()[1]
    assert replied["citations"] == [] and "[" not in replied["content"]


async def test_earlier_messages_are_sent_as_context(client, app, llm):
    prompts = []

    def record(prompt):
        prompts.append(json.loads(prompt))
        return auto_chat(prompt)

    pid = await researched(client, app, llm)
    llm.responses["ChatAnswer"] = record
    for text in ("First question?", "And then?"):
        await client.post(f"/api/research/{pid}/conversation/messages", json={"content": text})
    assert prompts[1]["earlier_messages"][0] == {"role": "user", "content": "First question?"}
    assert prompts[1]["question"] == "And then?"


async def test_nothing_relevant_needs_no_model_call(client, app, llm, embedder):
    pid = await researched(client, app, llm)

    def fail(_):
        raise AssertionError("the model should not be asked")

    async def unrelated(query, texts):
        return [-20.0] * len(texts)

    llm.responses["ChatAnswer"] = fail
    embedder.rerank = unrelated  # both models now call every passage unrelated
    reply = await client.post(
        f"/api/research/{pid}/conversation/messages", json={"content": "offtopic offtopic"}
    )
    assert reply.json()[1]["content"].startswith("Nothing in this research")


async def test_chat_needs_research_first(client, llm):
    pid = await create(client, llm)
    response = await client.post(
        f"/api/research/{pid}/conversation/messages", json={"content": "Anything?"}
    )
    assert response.status_code == 409 and "Run the research first" in response.json()["detail"]


async def test_model_failure_is_reported_and_nothing_saved(client, app, llm):
    pid = await researched(client, app, llm)

    def fail(_):
        raise LLMError("rate limit")

    llm.responses["ChatAnswer"] = fail
    response = await client.post(
        f"/api/research/{pid}/conversation/messages", json={"content": "Hello?"}
    )
    assert response.status_code == 503
    assert (await client.get(f"/api/research/{pid}/conversation")).json() == []


async def test_conversations_are_private_and_can_be_cleared(client, app, llm):
    pid = await researched(client, app, llm)
    await client.post(f"/api/research/{pid}/conversation/messages", json={"content": "Hi there"})
    other = await other_client(app)
    assert (await other.get(f"/api/research/{pid}/conversation")).status_code == 404
    await other.aclose()
    assert (await client.delete(f"/api/research/{pid}/conversation")).status_code == 204
    assert (await client.get(f"/api/research/{pid}/conversation")).json() == []


@pytest.mark.parametrize("content", ["", "x", "y" * 1001])
async def test_question_length_is_checked(client, app, llm, content):
    pid = await researched(client, app, llm)
    response = await client.post(
        f"/api/research/{pid}/conversation/messages", json={"content": content}
    )
    assert response.status_code == 422


# ---- earlier research


async def test_related_findings_come_from_your_other_questions(client, app, llm, search):
    # Pages about the question itself, so the earlier findings are similar to a new question.
    search.texts = {f"https://site.com/query-{n}": f"{QUERY} " * 20 for n in (1, 2, 3)}
    first = await researched(client, app, llm)
    second = await create(client, llm)
    found = (await client.get(f"/api/research/{second}/related")).json()
    assert found and {f["project_id"] for f in found} == {first}
    item = found[0]
    assert item["statement"] and item["status"] in ("verified", "partially_supported")
    assert item["checked_at"] and item["source_title"]
    # Never your own question, and never another account's research.
    assert (await client.get(f"/api/research/{first}/related")).json() == []
    other = await other_client(app)
    theirs = await create(other, llm)
    assert (await other.get(f"/api/research/{theirs}/related")).json() == []
    await other.aclose()


# ---- report feedback


async def test_feedback_on_the_latest_report(client, app, llm):
    pid = await researched(client, app, llm)
    assert (await client.get(f"/api/research/{pid}/feedback")).json() is None
    saved = await client.post(
        f"/api/research/{pid}/feedback", json={"rating": 4, "comment": " Useful \x00 summary "}
    )
    assert saved.json() == {"rating": 4, "comment": "Useful summary", "version": 1}
    again = await client.post(f"/api/research/{pid}/feedback", json={"rating": 2})
    assert again.json()["rating"] == 2
    assert (await client.get(f"/api/research/{pid}/feedback")).json()["rating"] == 2
    metrics = (await client.get("/api/metrics")).json()
    assert metrics["avg_rating"] == 2 and metrics["ratings"] == 1


@pytest.mark.parametrize(
    "body", [{"rating": 0}, {"rating": 6}, {"rating": 3, "comment": "x" * 2001}]
)
async def test_feedback_is_validated(client, app, llm, body):
    pid = await researched(client, app, llm)
    assert (await client.post(f"/api/research/{pid}/feedback", json=body)).status_code == 422


async def test_no_feedback_without_a_report(client, llm):
    pid = await create(client, llm)
    assert (
        await client.post(f"/api/research/{pid}/feedback", json={"rating": 5})
    ).status_code == 404


# ---- account settings


async def test_change_password(client, app):
    other = await other_client(app)  # a second account, unaffected
    url = "/api/auth/password"
    wrong = await client.post(url, json={"current_password": "nope", "new_password": "x" * 12})
    assert wrong.status_code == 403
    short = await client.post(url, json={"current_password": PASSWORD, "new_password": "short"})
    assert short.status_code == 422
    ok = await client.post(url, json={"current_password": PASSWORD, "new_password": "n" * 14})
    assert ok.status_code == 204
    assert (await client.get("/api/auth/me")).status_code == 200  # this browser stays in
    email = (await client.get("/api/auth/me")).json()["email"]
    old = await client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert old.status_code == 401
    assert (await other.get("/api/auth/me")).status_code == 200
    await other.aclose()


async def test_change_password_signs_out_other_browsers(client, app):
    email = (await client.get("/api/auth/me")).json()["email"]
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as second:
        await second.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        assert (await second.get("/api/auth/me")).status_code == 200
        await client.post(
            "/api/auth/password", json={"current_password": PASSWORD, "new_password": "n" * 14}
        )
        assert (await second.get("/api/auth/me")).status_code == 401


async def test_sign_out_everywhere(client, app):
    assert (await client.post("/api/auth/logout-all")).status_code == 204
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_wrong_current_password_is_rate_limited(client):
    for _ in range(10):
        await client.post(
            "/api/auth/password", json={"current_password": "nope", "new_password": "x" * 12}
        )
    blocked = await client.post(
        "/api/auth/password", json={"current_password": PASSWORD, "new_password": "x" * 12}
    )
    assert blocked.status_code == 429


# ---- research options and the question list


async def test_only_known_source_types_are_accepted(client):
    bad = await client.post("/api/research", json={"query": QUERY, "source_types": ["blogs"]})
    assert bad.status_code == 422
    good = await client.post(
        "/api/research", json={"query": QUERY, "source_types": ["government", "news"]}
    )
    assert good.json()["config"]["source_types"] == ["government", "news"]


async def test_question_list_marks_reports(client, app, llm):
    done = await researched(client, app, llm)
    draft = await create(client, llm)
    listed = {p["id"]: p["has_report"] for p in (await client.get("/api/research")).json()}
    assert listed == {done: True, draft: False}
