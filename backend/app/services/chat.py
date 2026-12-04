"""Questions about a finished research project, answered only from its own stored sources."""

import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.analyst import label
from app.agents.chat import answer
from app.database.models import (
    Conversation,
    Message,
    ResearchProject,
    Source,
    SourceChunk,
)
from app.llm.base import LLMProvider
from app.research.evidence_manager import locate
from app.retrieval.search import Retriever

HISTORY = 6  # earlier messages sent with each question
PASSAGES = 6
MAX_MESSAGES = 200  # per conversation
NOTHING = "Nothing in this research's sources answers that."
Sessions = async_sessionmaker[AsyncSession]


class ChatError(Exception):
    """Message is safe to show to the user."""


async def conversation(session: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID):
    await session.execute(
        insert(Conversation)
        .values(id=uuid.uuid4(), project_id=project_id, user_id=user_id)
        .on_conflict_do_nothing()
    )
    found = await session.scalar(
        select(Conversation).where(
            Conversation.project_id == project_id, Conversation.user_id == user_id
        )
    )
    await session.commit()
    return found


async def messages(session: AsyncSession, conversation_id: uuid.UUID) -> list[Message]:
    rows = await session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at, Message.id)
    )
    return list(rows)


async def ask(
    sessions: Sessions,
    llm: LLMProvider,
    retriever: Retriever,
    project: ResearchProject,
    user_id: uuid.UUID,
    question: str,
) -> tuple[Message, Message]:
    asked_at = datetime.now(UTC)
    async with sessions() as session:
        indexed = await session.scalar(
            select(
                exists().where(SourceChunk.source_id == Source.id, Source.project_id == project.id)
            )
        )
        if not indexed:
            raise ChatError("Run the research first: there are no indexed sources to answer from.")
        convo = await conversation(session, project.id, user_id)
        count = await session.scalar(
            select(func.count()).select_from(Message).where(Message.conversation_id == convo.id)
        )
        if count >= MAX_MESSAGES:
            raise ChatError("This conversation is full. Clear it to start a new one.")
        earlier = (await messages(session, convo.id))[-HISTORY:]

    passages = await retriever.search(project.id, question, limit=PASSAGES)
    if not passages:
        text, citations = NOTHING, []
    else:
        labelled = label(passages)
        result = await answer(
            llm,
            project.query,
            [{"role": m.role, "content": m.content} for m in earlier],
            question,
            labelled,
        )
        text, citations = _cite(result.data.answer, result.data.citations, labelled)

    # Timestamps from here, not the database: in one transaction both would get the same time,
    # and the answer could sort before its question.
    async with sessions() as session:
        asked = Message(
            conversation_id=convo.id,
            role="user",
            content=question,
            citations=[],
            created_at=asked_at,
        )
        replied = Message(
            conversation_id=convo.id,
            role="assistant",
            content=text,
            citations=citations,
            created_at=max(datetime.now(UTC), asked_at + timedelta(microseconds=1)),
        )
        session.add_all([asked, replied])
        await session.commit()
    return asked, replied


def _cite(text: str, quotes, labelled) -> tuple[str, list[dict]]:
    """Keeps only quotes found word for word in their passage, numbered in order of use."""
    kept: dict[str, dict] = {}
    for q in quotes[:8]:
        passage = labelled.get(q.passage)
        span = locate(q.quote, passage.content) if passage else None
        if span is None or q.passage in kept:
            continue
        kept[q.passage] = {
            "number": len(kept) + 1,
            "source_id": str(passage.source_id),
            "title": passage.title,
            "publisher": passage.publisher,
            "page": passage.page,
            "quote": passage.content[slice(*span)],
        }

    def renumber(match: re.Match) -> str:
        entry = kept.get(match[1])
        return f"[{entry['number']}]" if entry else ""

    text = " ".join(re.sub(r"\[(P\d+)\]", renumber, text.replace("\x00", "")).split())
    text = re.sub(r"\s+([.,;:])", r"\1", text)
    return text or NOTHING, list(kept.values())
