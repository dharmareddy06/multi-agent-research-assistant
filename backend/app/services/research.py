import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Document,
    ProjectDocument,
    Report,
    ResearchProject,
)
from app.schemas.research import ResearchCreate


def make_title(query: str) -> str:
    text = " ".join(query.split())
    return text if len(text) <= 90 else text[:89].rsplit(" ", 1)[0] + "…"


class UnknownDocument(Exception):
    pass


async def create_project(
    session: AsyncSession, user_id: uuid.UUID, data: ResearchCreate
) -> ResearchProject:
    wanted = set(data.document_ids)
    found = set(
        await session.scalars(
            select(Document.id).where(Document.user_id == user_id, Document.id.in_(wanted))
        )
    )
    if wanted - found:
        raise UnknownDocument
    project = ResearchProject(
        id=uuid.uuid4(),
        user_id=user_id,
        title=make_title(data.query),
        query=data.query,
        config=data.model_dump(mode="json", by_alias=True, exclude={"query"}),
        status="draft",
    )
    session.add(project)
    await session.flush()
    session.add_all(ProjectDocument(project_id=project.id, document_id=d) for d in wanted)
    await session.commit()
    await session.refresh(project)
    return project


async def list_projects(
    session: AsyncSession, user_id: uuid.UUID, limit: int, offset: int
) -> list[ResearchProject]:
    rows = await session.scalars(
        select(ResearchProject)
        .where(ResearchProject.user_id == user_id)
        .order_by(ResearchProject.created_at.desc(), ResearchProject.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows)


async def get_project(
    session: AsyncSession, user_id: uuid.UUID, project_id: uuid.UUID
) -> ResearchProject | None:
    return await session.scalar(
        select(ResearchProject).where(
            ResearchProject.id == project_id, ResearchProject.user_id == user_id
        )
    )


async def with_reports(session: AsyncSession, project_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    if not project_ids:
        return set()
    rows = await session.scalars(
        select(Report.project_id).where(Report.project_id.in_(project_ids)).distinct()
    )
    return set(rows)
