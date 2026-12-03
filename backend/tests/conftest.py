import asyncio
import sys
import uuid
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.core.security import hash_password
from app.database.models import DEFAULT_USER_ID, User
from app.main import create_app
from tests.fakes import FakeEmbedder, FakeSearch, auto_llm


@pytest.fixture(scope="session")
def event_loop_policy():
    if sys.platform == "win32":
        return asyncio.WindowsSelectorEventLoopPolicy()
    return asyncio.DefaultEventLoopPolicy()


@pytest.fixture(scope="session")
def alembic_config():
    url = Settings().test_database_url
    # These tests drop tables, so refuse anything but a test database.
    assert make_url(url).database.endswith("_test")
    config = Config(Path(__file__).parents[1] / "alembic.ini")
    config.attributes["url"] = url
    return config


@pytest.fixture(scope="session")
def migrated(alembic_config):
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
    return alembic_config


@pytest.fixture
def search():
    return FakeSearch()


@pytest.fixture
def llm():
    return auto_llm()


@pytest.fixture
def embedder():
    return FakeEmbedder()


@pytest.fixture
async def app(migrated, search, llm, embedder, tmp_path):
    url = Settings().test_database_url
    app = create_app(
        Settings(database_url=url, storage_dir=tmp_path, job_mode="inline", redis_url=""),
        llm,
        search,
        embedder,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as connection:
            await connection.execute(text("TRUNCATE research_projects, documents CASCADE"))
            await connection.execute(
                text("DELETE FROM users WHERE id <> :keep"), {"keep": DEFAULT_USER_ID}
            )
        yield app


@pytest.fixture
async def client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        await sign_in(app, client)
        yield client


PASSWORD = "correct horse battery staple"
PASSWORD_HASH = hash_password(PASSWORD)  # hashing is slow, so once per test session


async def sign_in(app, client, email=None):
    email = email or f"{uuid.uuid4()}@example.test"
    async with app.state.sessions() as session:
        session.add(User(email=email, password_hash=PASSWORD_HASH))
        await session.commit()
    response = await client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return email
