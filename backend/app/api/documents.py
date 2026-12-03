import asyncio
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import defer

from app.api.deps import CurrentUser, Session
from app.database.models import Document
from app.schemas.document import DocumentOut
from app.services.documents import MAX_BYTES, DocumentError, save_document

router = APIRouter(prefix="/api/documents", tags=["documents"])


async def limit_body(request: Request) -> None:
    """Runs before the form is read, so an oversized upload never reaches the disk."""
    size = request.headers.get("content-length", "")
    if not size.isdecimal():
        raise HTTPException(411, "The upload must state its size.")
    if int(size) > MAX_BYTES + 100_000:
        raise HTTPException(413, "Files can be at most 20 MB.")


@router.post(
    "/upload", status_code=201, response_model=DocumentOut, dependencies=[Depends(limit_body)]
)
async def upload(
    file: UploadFile, session: Session, user: CurrentUser, request: Request, response: Response
):
    data = await file.read(MAX_BYTES + 1)
    storage = request.app.state.settings.storage_dir
    try:
        document, new = await save_document(session, storage, user.id, file.filename or "", data)
    except DocumentError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not new:
        response.status_code = 200
    return document


@router.get("", response_model=list[DocumentOut])
async def index(session: Session, user: CurrentUser):
    rows = await session.scalars(
        select(Document)
        .options(defer(Document.extracted_text), defer(Document.page_starts))
        .where(Document.user_id == user.id)
        .order_by(Document.created_at.desc(), Document.id)
    )
    return list(rows)


@router.delete("/{document_id}", status_code=204)
async def delete(document_id: uuid.UUID, session: Session, user: CurrentUser, request: Request):
    document = await session.scalar(
        select(Document).where(Document.id == document_id, Document.user_id == user.id)
    )
    if document is None:
        raise HTTPException(404, "Document not found.")
    path = request.app.state.settings.storage_dir / "documents" / document.storage_path
    await session.delete(document)
    try:
        await session.commit()  # the database refuses while a project uses it
    except IntegrityError as exc:
        raise HTTPException(409, "A research question uses this document.") from exc
    await asyncio.to_thread(path.unlink, missing_ok=True)
