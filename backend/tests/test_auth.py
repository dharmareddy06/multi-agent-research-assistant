import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, update

from app.api.auth import LoginLimiter
from app.core.security import token_digest
from app.database.models import User, UserSession
from tests.conftest import PASSWORD, PASSWORD_HASH, sign_in
from tests.pdf import make_pdf

QUERY = "How is generative AI changing software engineering?"


@pytest.fixture
async def anonymous(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/api/research"),
        ("post", "/api/research"),
        ("get", f"/api/research/{uuid.uuid4()}"),
        ("get", f"/api/research/{uuid.uuid4()}/sources"),
        ("post", f"/api/research/{uuid.uuid4()}/start"),
        ("get", f"/api/research/{uuid.uuid4()}/events"),
        ("get", f"/api/research/{uuid.uuid4()}/report"),
        ("get", "/api/documents"),
        ("get", "/api/system/status"),
        ("post", "/api/system/llm-test"),
        ("get", "/api/auth/me"),
    ],
)
async def test_everything_needs_sign_in(anonymous, method, path):
    response = await getattr(anonymous, method)(path)
    assert response.status_code == 401


async def test_sign_in_sets_a_safe_cookie(app, anonymous):
    email = await sign_in(app, anonymous, "Someone@Example.test")
    assert email == "Someone@Example.test"
    me = await anonymous.get("/api/auth/me")
    assert me.json() == {"email": "Someone@Example.test"}  # stored as given; matched lowercased


async def test_cookie_flags(app, anonymous):
    email = f"{uuid.uuid4()}@example.test"
    async with app.state.sessions() as session:
        session.add(User(email=email, password_hash=PASSWORD_HASH))
        await session.commit()
    response = await anonymous.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    raw = response.headers["set-cookie"].lower()
    assert "httponly" in raw and "samesite=lax" in raw and "path=/" in raw
    assert "secure" not in raw  # local development serves plain HTTP


async def test_wrong_password_and_unknown_email_look_the_same(app, anonymous):
    email = await sign_in(app, httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                 base_url="http://testserver"))  # fmt: skip
    wrong = await anonymous.post("/api/auth/login", json={"email": email, "password": "nope"})
    unknown = await anonymous.post(
        "/api/auth/login", json={"email": "ghost@example.test", "password": "nope"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert "set-cookie" not in wrong.headers


async def test_placeholder_user_cannot_sign_in(anonymous):
    response = await anonymous.post(
        "/api/auth/login", json={"email": "local@researchpilot.invalid", "password": ""}
    )
    assert response.status_code == 401


async def test_repeated_failures_are_blocked(app, anonymous):
    email = await sign_in(app, httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                 base_url="http://testserver"))  # fmt: skip
    for _ in range(10):
        await anonymous.post("/api/auth/login", json={"email": email, "password": "nope"})
    # Even the right password is refused until the window passes.
    blocked = await anonymous.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert blocked.status_code == 429


def test_limiter_forgets_old_failures():
    now = [0.0]
    limiter = LoginLimiter(attempts=2, window=60, clock=lambda: now[0])
    limiter.fail(("a",))
    limiter.fail(("a",))
    assert limiter.blocked(("a",)) and not limiter.blocked(("b",))
    now[0] = 61
    assert not limiter.blocked(("a",))


async def test_sign_out_ends_the_session(client):
    assert (await client.get("/api/auth/me")).status_code == 200
    token = client.cookies.get("rp_session")
    assert (await client.post("/api/auth/logout")).status_code == 204
    # The server forgets the token, so a copied cookie stops working too.
    client.cookies.set("rp_session", token)
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_expired_session_is_refused(client, app):
    token = client.cookies.get("rp_session")
    async with app.state.sessions() as session:
        await session.execute(
            update(UserSession)
            .where(UserSession.id == token_digest(token))
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await session.commit()
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_tokens_are_stored_only_as_digests(client, app):
    token = client.cookies.get("rp_session")
    async with app.state.sessions() as session:
        ids = list(await session.scalars(select(UserSession.id)))
    assert token not in ids and token_digest(token) in ids


async def test_users_cannot_see_each_others_work(client, app, llm):
    from tests.test_planner import objective, plan

    llm.responses["ResearchPlan"] = plan(*[objective(n) for n in (1, 2, 3)])
    mine = (await client.post("/api/research", json={"query": QUERY})).json()["id"]
    doc = (
        await client.post("/api/documents/upload", files={"file": ("a.pdf", make_pdf("x " * 60))})
    ).json()["id"]
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as other:
        await sign_in(app, other)
        assert (await other.get("/api/research")).json() == []
        assert (await other.get("/api/documents")).json() == []
        for path in ("", "/sources", "/agents", "/evidence", "/report", "/events"):
            assert (await other.get(f"/api/research/{mine}{path}")).status_code == 404
        assert (await other.post(f"/api/research/{mine}/start")).status_code == 404
        assert (await other.delete(f"/api/documents/{doc}")).status_code == 404
        # Another user's document cannot be attached to your own question either.
        body = {"query": QUERY, "document_ids": [doc]}
        assert (await other.post("/api/research", json=body)).status_code == 422
