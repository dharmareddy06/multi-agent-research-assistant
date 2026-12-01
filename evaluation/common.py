"""Shared setup for the evaluations. They use TEST_DATABASE_URL, never saved research."""

import sys
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.database.models import DEFAULT_USER_ID, ResearchProject, Source
from app.database.session import make_engine
from app.research.source_manager import content_hash

CONFIG = {
    "research_depth": "standard",
    "source_limit": 15,
    "source_types": [],
    "time_range": None,
}


@asynccontextmanager
async def database():
    engine = make_engine(Settings().test_database_url)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


@asynccontextmanager
async def corpus(sessions, texts: dict[str, str]):
    """A temporary project with one source per text. Yields its id and names by source id."""
    project_id, names = uuid.uuid4(), {}
    async with sessions() as session:
        session.add(
            ResearchProject(
                id=project_id,
                user_id=DEFAULT_USER_ID,
                title="eval",
                query="eval",
                config=CONFIG,
                status="draft",
            )
        )
        await session.flush()
        for name, text in texts.items():
            source_id = uuid.uuid4()
            names[source_id] = name
            session.add(
                Source(
                    id=source_id,
                    project_id=project_id,
                    url=f"https://{name}.example/",
                    canonical_url=f"https://{name}.example/",
                    title=name,
                    publisher=f"{name}.example",
                    retrieved_at=datetime.now(UTC),
                    source_type="web",
                    relevance_score=0.5,
                    snippet="",
                    extracted_text=text,
                    content_hash=content_hash(text),
                )
            )
        await session.commit()
    try:
        yield project_id, names
    finally:
        async with sessions() as session:
            await session.execute(delete(ResearchProject).where(ResearchProject.id == project_id))
            await session.commit()
