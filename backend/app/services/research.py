import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import DEFAULT_USER_ID, ResearchProject
from app.schemas.research import ResearchCreate


def make_title(query: str) -> str:
    text = " ".join(query.split())
    return text if len(text) <= 90 else text[:89].rsplit(" ", 1)[0] + "…"


async def create_project(session: AsyncSession, data: ResearchCreate) -> ResearchProject:
    project = ResearchProject(
        user_id=DEFAULT_USER_ID,
        title=make_title(data.query),
        query=data.query,
        config=data.model_dump(mode="json", by_alias=True, exclude={"query"}),
        status="draft",
    )
    session.add(project)
    await session.commit()
    await session.refresh(project)
    return project


async def list_projects(
    session: AsyncSession, limit: int, offset: int
) -> list[ResearchProject]:
    rows = await session.scalars(
        select(ResearchProject)
        .where(ResearchProject.user_id == DEFAULT_USER_ID)
        .order_by(ResearchProject.created_at.desc(), ResearchProject.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows)


async def get_project(session: AsyncSession, project_id: uuid.UUID) -> ResearchProject | None:
    return await session.scalar(
        select(ResearchProject).where(
            ResearchProject.id == project_id, ResearchProject.user_id == DEFAULT_USER_ID
        )
    )
