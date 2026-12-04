"""The research knowledge base: checked findings from your earlier questions.

They are shown with their original date and source, and are never added to a new report as current
fact: what was true when checked may have changed since.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import (
    Claim,
    ClaimEvidence,
    Evidence,
    ResearchProject,
    Source,
    SourceChunk,
)
from app.retrieval.embeddings import Embedder

USABLE = ("verified", "partially_supported")
MIN_SIMILARITY = 0.35  # below this, a finding is about something else
POOL = 40


async def related(
    sessions: async_sessionmaker[AsyncSession],
    embedder: Embedder,
    project: ResearchProject,
    limit: int = 5,
) -> list[dict]:
    [vector] = await embedder.embed([project.query])
    distance = SourceChunk.embedding.cosine_distance(vector)
    async with sessions() as session:
        rows = await session.execute(
            select(
                Claim.id,
                Claim.statement,
                Claim.verification_status,
                ResearchProject.id,
                ResearchProject.title,
                ResearchProject.finished_at,
                Source.title,
                Source.publisher,
                Source.url,
                Source.published_at,
                distance,
            )
            .join(ClaimEvidence, ClaimEvidence.claim_id == Claim.id)
            .join(Evidence, Evidence.id == ClaimEvidence.evidence_id)
            .join(SourceChunk, SourceChunk.id == Evidence.chunk_id)
            .join(Source, Source.id == Evidence.source_id)
            .join(ResearchProject, ResearchProject.id == Claim.project_id)
            .where(
                ResearchProject.user_id == project.user_id,  # only your own research
                ResearchProject.id != project.id,
                Claim.verification_status.in_(USABLE),
                ClaimEvidence.stance == "supports",
            )
            .order_by(distance, Claim.id)
            .limit(POOL)
        )
        found: dict[uuid.UUID, dict] = {}
        for (claim_id, statement, status, pid, title, finished, s_title, publisher, url,
             published, dist) in rows:  # fmt: skip
            if claim_id in found or 1 - dist < MIN_SIMILARITY:
                continue
            found[claim_id] = {
                "claim_id": claim_id,
                "statement": statement,
                "status": status,
                "project_id": pid,
                "project_title": title,
                "checked_at": finished,
                "source_title": s_title,
                "publisher": publisher,
                "url": url,
                "published_at": published,
                "similarity": round(1 - dist, 3),
            }
            if len(found) == limit:
                break
    return list(found.values())
