import uuid

import pytest
from alembic import command
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.database.models import ResearchProject
from app.llm.fake import FakeProvider
from app.main import create_app

QUERY = "How is generative AI changing software engineering?"


def test_migrations_match_models(migrated):
    command.check(migrated)


async def test_create_list_and_read(client):
    body = {"query": f"  {QUERY} ", "time_range": {"from": "2023-01-01", "to": "2026-11-30"}}
    created = await client.post("/api/research", json=body)
    assert created.status_code == 201
    project = created.json()
    assert project["query"] == QUERY
    assert project["status"] == "draft"
    assert project["config"]["time_range"] == body["time_range"]
    assert (await client.get("/api/research")).json() == [project]
    assert (await client.get(f"/api/research/{project['id']}")).json() == project


async def test_list_is_newest_first_and_paged(client):
    ids = [
        (await client.post("/api/research", json={"query": f"{QUERY} {n}"})).json()["id"]
        for n in range(3)
    ]
    page = (await client.get("/api/research?limit=2&offset=1")).json()
    assert [p["id"] for p in page] == ids[::-1][1:]


@pytest.mark.parametrize(
    "body",
    [
        {"query": "short"},
        {"query": " " * 30},
        {"query": "x" * 4001},
        {"query": QUERY + "\x00"},
        {"query": QUERY, "research_depth": "extreme"},
        {"query": QUERY, "source_limit": 0},
        {"query": QUERY, "unknown": 1},
        {"query": QUERY, "time_range": {"from": "2026-01-01", "to": "2023-01-01"}},
    ],
)
async def test_invalid_requests_save_nothing(client, body):
    assert (await client.post("/api/research", json=body)).status_code == 422
    assert (await client.get("/api/research")).json() == []


async def test_missing_project(client):
    assert (await client.get(f"/api/research/{uuid.uuid4()}")).status_code == 404


async def test_other_users_projects_are_hidden(client, app):
    from app.database.models import User

    async with app.state.sessions() as session:
        user = User(email=f"{uuid.uuid4()}@example.invalid")
        session.add(user)
        await session.flush()
        project = ResearchProject(user_id=user.id, title="t", query="q", config={})
        session.add(project)
        await session.commit()
        project_id = project.id
    assert (await client.get("/api/research")).json() == []
    assert (await client.get(f"/api/research/{project_id}")).status_code == 404


async def test_database_rejects_unknown_status(app):
    from app.database.models import DEFAULT_USER_ID

    async with app.state.sessions() as session:
        session.add(
            ResearchProject(user_id=DEFAULT_USER_ID, title="t", query="q", config={}, status="nope")
        )
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_status(client):
    body = (await client.get("/api/system/status")).json()
    assert body["database"]["ok"] and body["database"]["pgvector"]
    assert body["llm"]["provider"] == "fake"


async def test_llm_check(client):
    assert (await client.post("/api/system/llm-test")).json()["ok"] is True


async def test_foreign_origin_is_rejected(client):
    bad = {"origin": "https://evil.example"}
    assert (await client.post("/api/system/llm-test", headers=bad)).status_code == 403
    good = {"origin": "http://localhost:3000"}
    assert (await client.post("/api/system/llm-test", headers=good)).status_code == 200


async def test_unknown_host_is_rejected(client):
    response = await client.get("/api/research", headers={"host": "evil.example"})
    assert response.status_code == 400


async def test_database_down_is_reported():
    import httpx

    down = "postgresql+psycopg://x:x@127.0.0.1:1/x"
    app = create_app(Settings(database_url=down), FakeProvider())
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
            # Without a cookie the answer is 401; with one, checking it needs the database.
            assert (await c.get("/api/research")).status_code == 401
            c.cookies.set("rp_session", "anything")
            assert (await c.get("/api/system/status")).status_code == 503
            assert (await c.get("/api/research")).status_code == 503
