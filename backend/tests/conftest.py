import asyncio
import sys
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.core.config import Settings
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
    app = create_app(Settings(database_url=url, storage_dir=tmp_path), llm, search, embedder)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as connection:
            await connection.execute(text("TRUNCATE research_projects, documents CASCADE"))
        yield app


@pytest.fixture
async def client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
