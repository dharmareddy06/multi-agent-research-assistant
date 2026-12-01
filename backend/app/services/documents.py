import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import DEFAULT_USER_ID, Document, ProjectDocument, Source
from app.research.source_manager import content_hash

MAX_BYTES = 20 * 1024 * 1024
PARSE_SECONDS = 60
BACKEND = Path(__file__).resolve().parents[2]
TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
    "md": "text/markdown",
}


class DocumentError(Exception):
    """Message is safe to show to the user."""


@dataclass(frozen=True)
class Parsed:
    text: str
    page_starts: list[int]


def file_kind(filename: str, data: bytes) -> str:
    """The type must match the content, whatever the browser claims."""
    kind = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if kind not in TYPES:
        raise DocumentError("Upload a PDF, DOCX, TXT or MD file.")
    matches = {
        "pdf": b"%PDF-" in data[:1024],
        "docx": data.startswith(b"PK\x03\x04"),
    }.get(kind, b"\x00" not in data)
    if not matches:
        raise DocumentError(f"This file is not a valid {kind.upper()} file.")
    return kind


def safe_name(filename: str) -> str:
    name = re.split(r"[\\/]", filename)[-1]
    name = "".join(c for c in name if c.isprintable()).strip()
    return name[-150:] or "document"


def _scrub(text: str) -> str:
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    return text.encode("utf-8", "replace").decode("utf-8")


def _parse(kind: str, path: Path) -> Parsed:
    # A hostile file can crash or hang a parser. Keep that, and our API keys, out of its reach.
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "TEMP", "TMP") if k in os.environ}
    try:
        done = subprocess.run(
            [sys.executable, "-m", "app.tools.document_parser", kind, str(path)],
            capture_output=True,
            timeout=PARSE_SECONDS,
            cwd=BACKEND,
            env=env,
            check=False,
        )
        result = json.loads(done.stdout) if done.returncode == 0 else {}
    except subprocess.TimeoutExpired as exc:
        raise DocumentError("This file took too long to read.") from exc
    except ValueError:
        result = {}
    if "error" in result:
        raise DocumentError(result["error"])
    if "pages" in result:
        text, starts = "", []
        for page in result["pages"]:
            starts.append(len(text))
            text += _scrub(page).strip() + "\n\n"
    elif "text" in result:
        text, starts = _scrub(result["text"]).strip(), []
    else:
        raise DocumentError("This file could not be read.")
    if len(re.findall(r"\w", text)) < 20:
        raise DocumentError("No readable text was found. Scanned pages need OCR first.")
    return Parsed(text, starts)


async def save_document(
    session: AsyncSession, storage: Path, filename: str, data: bytes
) -> tuple[Document, bool]:
    """Returns the document and whether it is new."""
    if len(data) > MAX_BYTES:
        raise DocumentError("Files can be at most 20 MB.")
    name = safe_name(filename)
    kind = file_kind(name, data)
    digest = hashlib.sha256(data).hexdigest()
    same = select(Document).where(
        Document.user_id == DEFAULT_USER_ID, Document.content_hash == digest
    )
    if existing := await session.scalar(same):
        return existing, False
    await session.rollback()  # no open transaction while parsing
    folder = storage / "documents"
    document_id = uuid.uuid4()
    path = folder / f"{document_id}.{kind}"  # never a name the uploader chose
    await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
    await asyncio.to_thread(path.write_bytes, data)
    kept = False
    try:
        parsed = await asyncio.to_thread(_parse, kind, path)
        inserted = await session.scalar(
            insert(Document)
            .values(
                id=document_id,
                user_id=DEFAULT_USER_ID,
                filename=name,
                mime_type=TYPES[kind],
                content_hash=digest,
                storage_path=path.name,
                page_count=len(parsed.page_starts) or None,
                extracted_text=parsed.text,
                page_starts=parsed.page_starts,
            )
            .on_conflict_do_nothing()
            .returning(Document.id)
        )
        await session.commit()
        kept = inserted is not None
        document = await session.scalar(same)
        return document, kept
    finally:
        if not kept:
            await asyncio.to_thread(path.unlink, missing_ok=True)


async def attach_documents(session: AsyncSession, project_id: uuid.UUID) -> int:
    """Makes each of the project's documents one of its sources. Safe to repeat."""
    rows = list(
        await session.scalars(
            select(Document)
            .join(ProjectDocument, ProjectDocument.document_id == Document.id)
            .where(ProjectDocument.project_id == project_id)
        )
    )
    have = set(
        await session.scalars(
            select(Source.document_id).where(
                Source.project_id == project_id, Source.document_id.is_not(None)
            )
        )
    )
    for doc in rows:
        if doc.id in have:
            continue
        await session.execute(
            insert(Source)
            .values(
                id=uuid.uuid4(),
                project_id=project_id,
                document_id=doc.id,
                title=doc.filename,
                publisher="Uploaded document",
                retrieved_at=doc.created_at,
                source_type="document",
                snippet="",
                extracted_text=doc.extracted_text,
                content_hash=content_hash(doc.extracted_text),
            )
            .on_conflict_do_nothing()
        )
    await session.commit()
    return len(rows)
