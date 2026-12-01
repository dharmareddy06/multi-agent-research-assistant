import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.database.models import ResearchProject, Source
from app.database.session import get_session
from app.schemas.source import SourceDetail, SourceOut
from app.services.research import get_project

router = APIRouter(prefix="/api/research/{project_id}", tags=["sources"])
Session = Annotated[AsyncSession, Depends(get_session)]


async def owned_project(project_id: uuid.UUID, session: Session) -> ResearchProject:
    project = await get_project(session, project_id)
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
