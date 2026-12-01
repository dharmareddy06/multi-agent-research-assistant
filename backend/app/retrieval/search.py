import uuid
from dataclasses import dataclass, replace
from datetime import date

from sqlalchemy import Select, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import Source, SourceChunk
from app.retrieval.embeddings import Embedder

POOL = 30
RERANK = 20
RRF_K = 60
# The reranker orders well, but its scores are not calibrated: relevant passages can score -10.
# So a passage is dropped only when both models call it unrelated. See evaluation/retrieval.
MIN_SCORE = -9.0
MIN_SIMILARITY = 0.22


@dataclass(frozen=True)
class Passage:
    chunk_id: uuid.UUID
    source_id: uuid.UUID
    content: str
    start: int
    page: int | None
    title: str
    publisher: str
    source_type: str
    published_at: date | None
    document_id: uuid.UUID | None
    similarity: float = 0.0
    score: float = 0.0


def fuse(*rankings: list[uuid.UUID]) -> list[uuid.UUID]:
    """Reciprocal Rank Fusion."""
    scores: dict[uuid.UUID, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking, 1):
            scores[key] = scores.get(key, 0.0) + 1 / (RRF_K + rank)
    return sorted(scores, key=lambda k: (-scores[k], str(k)))


class Retriever:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], embedder: Embedder):
        self._sessions, self._embedder = sessions, embedder

    async def search(
        self,
        project_id: uuid.UUID,
        query: str,
        *,
        limit: int = 8,
        source_ids: list[uuid.UUID] | None = None,
        documents_only: bool = False,
        per_source: int = 2,
        mode: str = "reranked",  # vector, keyword and hybrid exist for evaluation
    ) -> list[Passage]:
        def scoped(statement: Select) -> Select:
            statement = statement.join(Source).where(Source.project_id == project_id)
            if source_ids is not None:
                statement = statement.where(Source.id.in_(source_ids))
            if documents_only:
                statement = statement.where(Source.document_id.is_not(None))
            return statement

        [vector] = await self._embedder.embed([query])
        async with self._sessions() as session:
            # Any word may match: plain full-text search would require all of them.
            tsquery = await session.scalar(
                text("SELECT replace(plainto_tsquery('english', :q)::text, '&', '|')"), {"q": query}
            )
            by_vector, by_words = [], []
            if mode != "keyword":
                by_vector = list(
                    await session.scalars(
                        scoped(select(SourceChunk.id))
                        .order_by(
                            SourceChunk.embedding.cosine_distance(vector), SourceChunk.id
                        )
                        .limit(POOL)
                    )
                )
            if mode != "vector" and tsquery:
                match = func.to_tsquery(text("'simple'"), tsquery)
                by_words = list(
                    await session.scalars(
                        scoped(select(SourceChunk.id))
                        .where(SourceChunk.tsv.op("@@")(match))
                        .order_by(func.ts_rank_cd(SourceChunk.tsv, match).desc(), SourceChunk.id)
                        .limit(POOL)
                    )
                )
            order = fuse(by_vector, by_words)[:RERANK]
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
                    1 - SourceChunk.embedding.cosine_distance(vector),
                )
                .join(Source)
                .where(SourceChunk.id.in_(order))
            )
            found = {row[0]: Passage(*row) for row in rows}
        passages = [found[key] for key in order if key in found]
        if mode == "reranked":
            scores = await self._embedder.rerank(query, [p.content for p in passages])
            passages = [replace(p, score=s) for p, s in zip(passages, scores, strict=True)]
            passages = [
                p for p in passages if p.score >= MIN_SCORE or p.similarity >= MIN_SIMILARITY
            ]
            passages.sort(key=lambda p: -p.score)
        taken: dict[uuid.UUID, int] = {}
        result = []
        for p in passages:
            if taken.get(p.source_id, 0) < per_source:
                taken[p.source_id] = taken.get(p.source_id, 0) + 1
                result.append(p)
        return result[:limit]
