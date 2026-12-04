import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import CurrentUser, Session
from app.schemas.research import ResearchCreate, ResearchOut
from app.services import research

router = APIRouter(prefix="/api/research", tags=["research"])


@router.post("", status_code=201, response_model=ResearchOut)
async def create(data: ResearchCreate, session: Session, user: CurrentUser):
    try:
        return await research.create_project(session, user.id, data)
    except research.UnknownDocument as exc:
        raise HTTPException(422, "A selected document no longer exists.") from exc


@router.get("", response_model=list[ResearchOut])
async def index(
    session: Session,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
):
    projects = await research.list_projects(session, user.id, limit, offset)
    with_report = await research.with_reports(session, [p.id for p in projects])
    return [
        ResearchOut.model_validate(p).model_copy(update={"has_report": p.id in with_report})
        for p in projects
    ]


@router.get("/{project_id}", response_model=ResearchOut)
async def detail(project_id: uuid.UUID, session: Session, user: CurrentUser):
    project = await research.get_project(session, user.id, project_id)
    if project is None:
        raise HTTPException(404, "Research project not found.")
    return project
