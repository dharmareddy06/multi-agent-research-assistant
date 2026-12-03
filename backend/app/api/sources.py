import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import defer

from app.api.deps import CurrentUser, Session
from app.database.models import ResearchProject, Source
from app.schemas.source import SourceDetail, SourceOut
from app.services.research import get_project

router = APIRouter(prefix="/api/research/{project_id}", tags=["sources"])


async def owned_project(
    project_id: uuid.UUID, session: Session, user: CurrentUser
) -> ResearchProject:
    # Another user's project answers 404, the same as one that does not exist.
    project = await get_project(session, user.id, project_id)
    if project is None:
        raise HTTPException(404, "Research project not found.")
    return project


Project = Annotated[ResearchProject, Depends(owned_project)]


@router.get("/sources", response_model=list[SourceOut])
async def index(project: Project, session: Session):
    rows = await session.scalars(
        select(Source)
        .options(defer(Source.extracted_text))
        .where(Source.project_id == project.id)
        .order_by(Source.relevance_score.desc().nulls_first(), Source.id)
    )
    return list(rows)


@router.get("/sources/{source_id}", response_model=SourceDetail)
async def detail(source_id: uuid.UUID, project: Project, session: Session):
    source = await session.scalar(
        select(Source).where(Source.id == source_id, Source.project_id == project.id)
    )
    if source is None:
        raise HTTPException(404, "Source not found.")
    return source
