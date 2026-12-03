import re
import uuid
from datetime import UTC, date, datetime

from sqlalchemy import delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.analyst import MAX_CLAIMS, analyze, label
from app.agents.fact_checker import check, match_results
from app.database.models import (
    Claim,
    ClaimEvidence,
    Evidence,
    Report,
    ResearchTask,
    Source,
    SourceChunk,
    TaskSource,
)
from app.llm.base import LLMProvider
from app.research.evidence_manager import Assessed, decide, locate
from app.research.source_manager import AUTHORITY
from app.retrieval.search import Passage, Retriever
from app.schemas.analysis import Quote

ANALYST_PASSAGES = 8
CHECK_PASSAGES = 10  # in one fact-checking call
PER_CLAIM = 4

Sessions = async_sessionmaker[AsyncSession]


def _short(items: list[str], count: int = 5, size: int = 400) -> list[str]:
    cleaned = (" ".join(i.replace("\x00", "").split()) for i in items)
    return [i[:size] for i in cleaned if i][:count]


def _evidence(passage: Passage, quote: str) -> Evidence | None:
    """None unless the quote really is in the passage."""
    span = locate(quote, passage.content)
    if span is None:
        return None
    return Evidence(
        id=uuid.uuid4(),
        source_id=passage.source_id,
        chunk_id=passage.chunk_id,
        supporting_passage=passage.content[slice(*span)],
        start_offset=passage.start + span[0],
        end_offset=passage.start + span[1],
    )


async def analyze_task(
    sessions: Sessions, llm: LLMProvider, retriever: Retriever, task_id: uuid.UUID
) -> tuple[dict, int]:
    """Saves the task's claims with the analyst's quotes. Returns a summary and tokens used."""
    async with sessions() as session:
        # A resumed run repeats an analysis that stopped half-way: start it clean.
        await session.execute(delete(Claim).where(Claim.task_id == task_id))
        await session.commit()
        task = await session.get(ResearchTask, task_id)
        linked = list(
            await session.scalars(select(TaskSource.source_id).where(TaskSource.task_id == task_id))
        )
    passages = (
        await retriever.search(
            task.project_id, task.question, limit=ANALYST_PASSAGES, source_ids=linked
        )
        if linked
        else []
    )
    if not passages:
        await _save_analysis(sessions, task_id, [], ["No relevant passage was found."])
        return {"claims": 0, "passages": 0, "quotes_rejected": 0}, 0
    labelled = label(passages)
    result = await analyze(llm, task.question, task.expected_evidence, labelled)
    saved = rejected = 0
    async with sessions() as session:
        for draft in result.data.claims[:MAX_CLAIMS]:
            rows, bad = _rows(draft.evidence, labelled)
            rejected += bad
            statement = _short([draft.statement])
            if not rows or not statement:
                continue  # a claim without a real quote is not traceable
            claim = Claim(
                id=uuid.uuid4(),
                project_id=task.project_id,
                task_id=task_id,
                position=saved,
                statement=statement[0],
                kind=draft.kind,
                issues=[],
            )
            session.add(claim)
            session.add_all(rows)
            await session.flush()
            session.add_all(
                ClaimEvidence(claim_id=claim.id, evidence_id=r.id, stance="context") for r in rows
            )
            saved += 1
        await session.commit()
    # Contradictions name passages as P1, P2; readers need the publisher instead.
    names = {key: p.publisher for key, p in labelled.items()}
    contradictions = [
        re.sub(r"\bP\d+\b", lambda m: names.get(m[0], m[0]), text)
        for text in result.data.contradictions
    ]
    await _save_analysis(sessions, task_id, contradictions, result.data.gaps)
    summary = {"claims": saved, "passages": len(passages), "quotes_rejected": rejected}
    return summary, result.input_tokens + result.output_tokens


def _rows(quotes: list[Quote], labelled: dict[str, Passage]) -> tuple[list[Evidence], int]:
    rows: dict[tuple, Evidence] = {}
    bad = 0
    for q in quotes[:4]:
        passage = labelled.get(q.passage)
        row = _evidence(passage, q.quote) if passage else None
        if row is None:
            bad += 1
        else:
            rows[(row.chunk_id, row.start_offset, row.end_offset)] = row
    return list(rows.values()), bad


async def _save_analysis(
    sessions: Sessions, task_id: uuid.UUID, contradictions: list[str], gaps: list[str]
) -> None:
    async with sessions() as session:
        await session.execute(
            update(ResearchTask)
            .where(ResearchTask.id == task_id)
            .values(analysis={"contradictions": _short(contradictions), "gaps": _short(gaps)})
        )
        await session.commit()


async def _passage(session: AsyncSession, chunk_ids: list[uuid.UUID]) -> list[Passage]:
    rows = await session.execute(
        select(
            SourceChunk.id,
            SourceChunk.source_id,
            SourceChunk.content,
            SourceChunk.start_offset,
            SourceChunk.page_number,
            Source.title,
            Source.publisher,
            Source.source_type,
            Source.published_at,
            Source.document_id,
        )
        .join(Source)
        .where(SourceChunk.id.in_(chunk_ids))
    )
    return [Passage(*row) for row in rows]


async def check_task(
    sessions: Sessions,
    llm: LLMProvider,
    retriever: Retriever,
    task_id: uuid.UUID,
    today: date | None = None,
) -> tuple[dict, int]:
    """Checks the task's claims against the whole project, not only what the analyst read."""
    async with sessions() as session:
        claims = list(
            await session.scalars(
                select(Claim)
                .where(Claim.task_id == task_id, Claim.verification_status == "unchecked")
                .order_by(Claim.position)
            )
        )
        cited: dict[uuid.UUID, list[Passage]] = {}
        for claim in claims:
            chunk_ids = list(
                await session.scalars(
                    select(Evidence.chunk_id)
                    .join(ClaimEvidence)
                    .where(ClaimEvidence.claim_id == claim.id)
                )
            )
            cited[claim.id] = await _passage(session, chunk_ids)
    if not claims:
        return {"claims": 0}, 0

    pools: dict[str, list[Passage]] = {}
    for n, claim in enumerate(claims, 1):
        found = await retriever.search(
            claim.project_id, claim.statement, limit=PER_CLAIM, per_source=1
        )
        unique = {p.chunk_id: p for p in [*cited[claim.id][:2], *found]}
        pools[f"C{n}"] = list(unique.values())[:PER_CLAIM]
    # Fill the call round-robin, so every claim gets its best passages before any gets extras.
    chosen: dict[uuid.UUID, Passage] = {}
    for rank in range(PER_CLAIM):
        for pool in pools.values():
            if rank < len(pool) and len(chosen) < CHECK_PASSAGES:
                chosen[pool[rank].chunk_id] = pool[rank]
    labelled = label(list(chosen.values()))
    by_chunk = {p.chunk_id: key for key, p in labelled.items()}
    candidates = {
        key: [by_chunk[p.chunk_id] for p in pool if p.chunk_id in by_chunk]
        for key, pool in pools.items()
    }
    statements = {f"C{n}": c.statement for n, c in enumerate(claims, 1)}
    result = await check(llm, statements, labelled, candidates)
    answers = match_results(result.data, statements)
    today = today or datetime.now(UTC).date()
    summary = {"claims": len(claims), "quotes_rejected": 0, "statuses": {}}

    async with sessions() as session:
        for n, claim in enumerate(claims, 1):
            answer = answers.get(f"C{n}")
            if answer is None:
                status, issues = "unchecked", ["The fact checker did not return a result."]
            else:
                rows: dict[uuid.UUID, tuple[Evidence, str]] = {}
                for a in answer.assessments:
                    if a.stance == "irrelevant":
                        continue
                    passage = labelled.get(a.passage) if a.passage in candidates[f"C{n}"] else None
                    row = _evidence(passage, a.quote) if passage else None
                    if row is None:
                        summary["quotes_rejected"] += 1
                    else:
                        rows.setdefault(passage.chunk_id, (row, a.stance))
                sources = {p.chunk_id: p for p in labelled.values()}
                assessed = [
                    Assessed(
                        stance=stance,
                        quote=row.supporting_passage,
                        # Two uploaded files are two voices; two pages of one site are one.
                        origin=str(p.document_id) if p.document_id else p.publisher,
                        authority=AUTHORITY[p.source_type],
                        published_at=p.published_at,
                    )
                    for row, stance in rows.values()
                    for p in [sources[row.chunk_id]]
                ]
                status, issues = decide(
                    claim.statement, assessed, overstated=answer.overstated, today=today
                )
                issues += _short(answer.issues, 3)
                await session.execute(
                    delete(ClaimEvidence).where(ClaimEvidence.claim_id == claim.id)
                )
                session.add_all(row for row, _ in rows.values())
                await session.flush()
                session.add_all(
                    ClaimEvidence(claim_id=claim.id, evidence_id=row.id, stance=stance)
                    for row, stance in rows.values()
                )
            await session.execute(
                update(Claim)
                .where(Claim.id == claim.id)
                .values(verification_status=status, issues=issues)
            )
            summary["statuses"][status] = summary["statuses"].get(status, 0) + 1
        await session.execute(
            delete(Evidence).where(
                Evidence.source_id.in_(
                    select(Source.id).where(Source.project_id == claims[0].project_id)
                ),
                ~exists().where(ClaimEvidence.evidence_id == Evidence.id),
            )
        )
        await session.commit()
    return summary, result.input_tokens + result.output_tokens


async def clear_evidence(session: AsyncSession, project_id: uuid.UUID) -> None:
    await session.execute(delete(Report).where(Report.project_id == project_id))
    await session.execute(delete(Claim).where(Claim.project_id == project_id))
    await session.execute(
        delete(Evidence).where(
            Evidence.source_id.in_(select(Source.id).where(Source.project_id == project_id))
        )
    )
