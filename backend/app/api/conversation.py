import uuid
from datetime import date, datetime

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app.api.deps import CurrentUser, Session
from app.api.sources import Project
from app.database.models import Conversation, Feedback, Report
from app.llm.base import LLMError
from app.retrieval.embeddings import ModelError
from app.retrieval.search import Retriever
from app.services import chat, knowledge

router = APIRouter(prefix="/api/research/{project_id}", tags=["conversation"])


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: str
    content: str
    citations: list[dict]
    created_at: datetime


class Ask(BaseModel):
    content: str = Field(min_length=2, max_length=1000)


class RelatedOut(BaseModel):
    claim_id: uuid.UUID
    statement: str
    status: str
    project_id: uuid.UUID
    project_title: str
    checked_at: datetime | None
    source_title: str
    publisher: str
    url: str | None
    published_at: date | None
    similarity: float


class FeedbackIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str = Field("", max_length=2000)


class FeedbackOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rating: int
    comment: str
    version: int


# ---- asking about the research


@router.get("/conversation", response_model=list[MessageOut])
async def history(project: Project, session: Session, user: CurrentUser):
    convo = await session.scalar(
        select(Conversation).where(
            Conversation.project_id == project.id, Conversation.user_id == user.id
        )
    )
    return await chat.messages(session, convo.id) if convo else []


@router.post("/conversation/messages", response_model=list[MessageOut])
async def ask(body: Ask, project: Project, session: Session, user: CurrentUser, request: Request):
    """Answers from this project's stored sources only. Each quote is checked against them."""
    await session.close()  # no connection held during the model call
    state = request.app.state
    try:
        asked, replied = await chat.ask(
            state.sessions,
            state.llm,
            Retriever(state.sessions, state.embedder),
            project,
            user.id,
            " ".join(body.content.replace("\x00", "").split()),
        )
    except chat.ChatError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (LLMError, ModelError) as exc:
        raise HTTPException(503, str(exc)) from exc
    return [asked, replied]


@router.delete("/conversation", status_code=204)
async def clear(project: Project, session: Session, user: CurrentUser):
    await session.execute(
        delete(Conversation).where(
            Conversation.project_id == project.id, Conversation.user_id == user.id
        )
    )
    await session.commit()


# ---- the knowledge base


@router.get("/related", response_model=list[RelatedOut])
async def related(project: Project, session: Session, request: Request):
    """Checked findings from your other questions, with the date they were checked."""
    await session.close()
    try:
        return await knowledge.related(
            request.app.state.sessions, request.app.state.embedder, project
        )
    except ModelError as exc:
        raise HTTPException(503, str(exc)) from exc


# ---- report feedback


async def _latest_report(session, project_id) -> Report:
    report = await session.scalar(
        select(Report)
        .where(Report.project_id == project_id)
        .order_by(Report.version.desc())
        .limit(1)
    )
    if report is None:
        raise HTTPException(404, "There is no report yet. Run the research first.")
    return report


@router.get("/feedback", response_model=FeedbackOut | None)
async def get_feedback(project: Project, session: Session, user: CurrentUser):
    report = await _latest_report(session, project.id)
    row = await session.scalar(
        select(Feedback).where(Feedback.report_id == report.id, Feedback.user_id == user.id)
    )
    return (
        FeedbackOut(rating=row.rating, comment=row.comment, version=report.version) if row else None
    )


@router.post("/feedback", response_model=FeedbackOut)
async def give_feedback(body: FeedbackIn, project: Project, session: Session, user: CurrentUser):
    """Rates the latest report version. Rating again replaces your earlier rating."""
    report = await _latest_report(session, project.id)
    comment = " ".join(body.comment.replace("\x00", "").split())
    await session.execute(
        insert(Feedback)
        .values(
            id=uuid.uuid4(),
            report_id=report.id,
            user_id=user.id,
            rating=body.rating,
            comment=comment,
        )
        .on_conflict_do_update(
            constraint="uq_feedback_report_user",
            set_={"rating": body.rating, "comment": comment, "created_at": func.now()},
        )
    )
    await session.commit()
    return FeedbackOut(rating=body.rating, comment=comment, version=report.version)
