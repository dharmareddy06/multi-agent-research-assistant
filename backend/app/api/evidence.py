from fastapi import APIRouter
from sqlalchemy import select

from app.api.sources import Project, Session
from app.database.models import (
    Claim,
    ClaimEvidence,
    Evidence,
    ResearchTask,
    Source,
    SourceChunk,
)
from app.schemas.evidence import ClaimOut, EvidenceOut, TaskEvidenceOut

router = APIRouter(prefix="/api/research/{project_id}", tags=["evidence"])


@router.get("/evidence", response_model=list[TaskEvidenceOut])
async def evidence(project: Project, session: Session):
    """Claim, evidence, source and exact passage, from stored records only."""
    rows = await session.execute(
        select(
            ClaimEvidence.claim_id,
            ClaimEvidence.stance,
            Evidence,
            SourceChunk.page_number,
            Source.title,
            Source.publisher,
            Source.url,
        )
        .join(Evidence, Evidence.id == ClaimEvidence.evidence_id)
        .join(SourceChunk, SourceChunk.id == Evidence.chunk_id)
        .join(Source, Source.id == Evidence.source_id)
        .join(Claim, Claim.id == ClaimEvidence.claim_id)
        .where(Claim.project_id == project.id)
        .order_by(ClaimEvidence.stance.desc(), Evidence.id)
    )
    by_claim: dict = {}
    for claim_id, stance, e, page, title, publisher, url in rows:
        by_claim.setdefault(claim_id, []).append(
            EvidenceOut(
                id=e.id,
                stance=stance,
                passage=e.supporting_passage,
                start_offset=e.start_offset,
                end_offset=e.end_offset,
                page_number=page,
                source_id=e.source_id,
                source_title=title,
                publisher=publisher,
                url=url,
            )
        )
    claims: dict = {}
    for c in await session.scalars(
        select(Claim).where(Claim.project_id == project.id).order_by(Claim.position)
    ):
        claims.setdefault(c.task_id, []).append(
            ClaimOut(
                id=c.id,
                statement=c.statement,
                kind=c.kind,
                verification_status=c.verification_status,
                issues=c.issues,
                evidence=by_claim.get(c.id, []),
            )
        )
    tasks = await session.scalars(
        select(ResearchTask)
        .where(ResearchTask.project_id == project.id, ResearchTask.analysis.is_not(None))
        .order_by(ResearchTask.position)
    )
    return [
        TaskEvidenceOut(
            task_id=t.id,
            task_name=t.task_name,
            question=t.question,
            round=t.round,
            contradictions=t.analysis["contradictions"],
            gaps=t.analysis["gaps"],
            claims=claims.get(t.id, []),
        )
        for t in tasks
    ]
