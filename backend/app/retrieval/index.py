import uuid

from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import Document, Source, SourceChunk
from app.retrieval.chunking import chunk
from app.retrieval.embeddings import Embedder

BATCH = 64


async def index_project(
    sessions: async_sessionmaker[AsyncSession], embedder: Embedder, project_id: uuid.UUID
) -> dict[str, int]:
    """Chunks and embeds every source that has no chunks yet."""
    async with sessions() as session:
        rows = (
            await session.execute(
                select(Source.id, Source.extracted_text, Document.page_starts)
                .outerjoin(Document, Document.id == Source.document_id)
                .where(
                    Source.project_id == project_id,
                    ~exists().where(SourceChunk.source_id == Source.id),
                )
            )
        ).all()
    total = 0
    for source_id, text, page_starts in rows:
        chunks = chunk(text, page_starts or None)
        values = []
        for i in range(0, len(chunks), BATCH):
            batch = chunks[i : i + BATCH]
            vectors = await embedder.embed([text[c.start : c.end] for c in batch])
            values += [
                {
                    "id": uuid.uuid4(),
                    "source_id": source_id,
                    "position": i + n,
                    "content": text[c.start : c.end],
                    "embedding": v,
                    "start_offset": c.start,
                    "end_offset": c.end,
                    "page_number": c.page,
                }
                for n, (c, v) in enumerate(zip(batch, vectors, strict=True))
            ]
        if values:
            # All of a source's chunks or none, so a cancelled run never leaves half.
            async with sessions() as session:
                await session.execute(insert(SourceChunk).on_conflict_do_nothing(), values)
                await session.commit()
        total += len(values)
    return {"sources": len(rows), "chunks": total}
