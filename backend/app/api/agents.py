import asyncio
import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select

from app.agents.supervisor import DONE
from app.api.sources import Project, Session
from app.database.models import AgentRun, ResearchEvent, ResearchTask, TaskSource
from app.schemas.agent import ActivityOut, AgentRunOut, TaskOut
from app.schemas.research import ResearchOut
from app.services.events import TERMINAL
from app.services.jobs import QueueError

router = APIRouter(prefix="/api/research/{project_id}", tags=["agents"])
HEARTBEAT = 15.0


@router.post("/start", status_code=202, response_model=ResearchOut)
async def start(project: Project, session: Session, request: Request):
    project_id = project.id
    await session.rollback()  # release the read before the runner writes; expires `project`
    try:
        started = await request.app.state.runner.start(project_id)
    except QueueError as exc:
        raise HTTPException(503, str(exc)) from exc
    if not started:
        raise HTTPException(409, "This research is already running.")
    await session.refresh(project)
    return project


@router.post("/resume", status_code=202, response_model=ResearchOut)
async def resume(project: Project, session: Session, request: Request):
    """Continues an interrupted run from its last saved step."""
    project_id = project.id
    await session.rollback()
    try:
        resumed = await request.app.state.runner.resume(project_id)
    except QueueError as exc:
        raise HTTPException(503, str(exc)) from exc
    if not resumed:
        raise HTTPException(409, "Only interrupted research can be resumed.")
    await session.refresh(project)
    return project


@router.post("/cancel", response_model=ResearchOut)
async def cancel(project: Project, session: Session, request: Request):
    project_id = project.id
    await session.rollback()
    try:
        cancelled = await request.app.state.runner.cancel(project_id)
    except QueueError as exc:
        raise HTTPException(503, str(exc)) from exc
    if not cancelled:
        raise HTTPException(409, "This research is not running.")
    await session.refresh(project)
    return project


@router.get("/agents", response_model=ActivityOut)
async def activity(project: Project, session: Session):
    counts = dict(
        (
            await session.execute(
                select(TaskSource.task_id, func.count())
                .join(ResearchTask)
                .where(ResearchTask.project_id == project.id)
                .group_by(TaskSource.task_id)
            )
        ).all()
    )
    rows = await session.scalars(
        select(ResearchTask)
        .where(ResearchTask.project_id == project.id)
        .order_by(ResearchTask.position)
    )
    tasks = [
        TaskOut.model_validate(t).model_copy(update={"sources": counts.get(t.id, 0)}) for t in rows
    ]
    runs = await session.scalars(
        select(AgentRun)
        .where(AgentRun.project_id == project.id)
        .order_by(AgentRun.started_at, AgentRun.id)
    )
    return ActivityOut(
        status=project.status,
        error=project.error,
        started_at=project.started_at,
        finished_at=project.finished_at,
        tasks_completed=sum(t.status in DONE for t in tasks),
        tasks_total=len(tasks) or None,
        tasks=tasks,
        runs=[AgentRunOut.model_validate(r) for r in runs],
    )


@router.get("/events")
async def events(
    project: Project,
    session: Session,
    request: Request,
    last_event_id: Annotated[str | None, Header()] = None,
):
    """Replays events after Last-Event-ID, then streams new ones until the run ends."""
    after = int(last_event_id) if (last_event_id or "").isdecimal() else 0
    after = min(after, 2**63 - 1)
    running = project.status == "running"
    await session.close()  # do not hold a connection for the life of the stream
    sessions, signal = request.app.state.sessions, request.app.state.runner.signal
    if not running and not await _load(sessions, project.id, after):
        return Response(status_code=204)  # tells EventSource to stop reconnecting

    async def stream():
        position = after
        async with signal.subscribe(project.id) as changed:
            while True:
                changed.clear()  # before reading, so nothing saved meanwhile is missed
                for event in await _load(sessions, project.id, position):
                    position = event.id
                    data = json.dumps(event.payload)
                    yield f"id: {event.id}\nevent: {event.event_type}\ndata: {data}\n\n"
                    if event.event_type in TERMINAL:
                        return
                if not running:
                    return
                try:
                    await asyncio.wait_for(changed.wait(), HEARTBEAT)
                except TimeoutError:
                    yield ": waiting\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _load(sessions, project_id: uuid.UUID, after: int) -> list[ResearchEvent]:
    async with sessions() as session:
        rows = await session.scalars(
            select(ResearchEvent)
            .where(ResearchEvent.project_id == project_id, ResearchEvent.id > after)
            .order_by(ResearchEvent.id)
        )
        return list(rows)
