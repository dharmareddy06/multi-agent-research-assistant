import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_session
from app.schemas.research import ResearchCreate, ResearchOut
from app.services import research

router = APIRouter(prefix="/api/research", tags=["research"])
Session = Annotated[AsyncSession, Depends(get_session)]


@router.post("", status_code=201, response_model=ResearchOut)
async def create(data: ResearchCreate, session: Session):
    try:
        return await research.create_project(session, data)
    except research.UnknownDocument as exc:
        raise HTTPException(422, "A selected document no longer exists.") from exc


@router.get("", response_model=list[ResearchOut])
async def index(
    session: Session,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
):
    return await research.list_projects(session, limit, offset)


@router.get("/{project_id}", response_model=ResearchOut)
async def detail(project_id: uuid.UUID, session: Session):
    project = await research.get_project(session, project_id)
    if project is None:
        raise HTTPException(404, "Research project not found.")
    return project
