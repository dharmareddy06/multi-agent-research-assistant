from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy import func, select

from app.agents.writer import write_findings, write_synthesis
from app.api.sources import Project, Session
from app.database.models import Report
from app.llm.base import LLMError
from app.schemas.report import ReportOut, SectionEdit, SectionRegenerate
from app.services.reports import (
    STATUS_WORDS,
    SYNTHESIS,
    ReportError,
    latest,
    load,
    render,
    save_version,
    section_check,
    to_markdown,
)

router = APIRouter(prefix="/api/research/{project_id}/report", tags=["reports"])


async def _current(session, project):
    row = await latest(session, project.id)
    if row is None:
        raise HTTPException(404, "There is no report yet. Run the research first.")
    return row


def _not_running(project) -> None:
    if project.status == "running":
        raise HTTPException(409, "Wait for the research to finish before changing the report.")


async def _out(session, project, row) -> ReportOut:
    material, _ = await load(session, project.id, row.claim_map)
    rendered = render(material, row)
    versions = await session.scalar(
        select(func.count()).select_from(Report).where(Report.project_id == project.id)
    )
    return ReportOut(
        id=row.id,
        version=row.version,
        versions=versions,
        origin=row.origin,
        created_at=row.created_at,
        review=row.review,
        sections=rendered["sections"],
        references=rendered["references"],
        claims=[
            {"token": t, "statement": c.statement, "status": STATUS_WORDS[c.verification_status]}
            for t, c in material.usable().items()
        ],
    )


@router.get("", response_model=ReportOut)
async def get(project: Project, session: Session):
    return await _out(session, project, await _current(session, project))


@router.get("/export")
async def export(project: Project, session: Session, format: Annotated[Literal["md"], Query()]):
    """Markdown. For PDF, the report page prints to PDF in the browser."""
    row = await _current(session, project)
    material, _ = await load(session, project.id, row.claim_map)
    body = to_markdown(render(material, row), project.title, row.version)
    return Response(
        body,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="report-v{row.version}.md"'},
    )


async def _save(session, project, row, sid: str, text: str, origin: str) -> ReportOut:
    sections = {s["id"]: s["content"] for s in row.sections}
    if sid not in sections:
        raise HTTPException(404, "This section cannot be changed.")
    material, _ = await load(session, project.id, row.claim_map)
    if problems := section_check(material, sid, text):
        raise HTTPException(422, " ".join(problems))
    sections[sid] = text
    try:
        new = await save_version(
            session,
            material,
            row.claim_map,
            sections,
            origin,
            by_code={s["id"] for s in row.sections if s.get("by_code")} - {sid},
        )
    except ReportError as exc:
        raise HTTPException(409, str(exc)) from exc
    return await _out(session, project, new)


@router.patch("/sections/{section_id}", response_model=ReportOut)
async def edit(section_id: str, body: SectionEdit, project: Project, session: Session):
    _not_running(project)
    row = await _current(session, project)
    return await _save(session, project, row, section_id, body.content.strip(), "edited")


@router.post("/sections/{section_id}/regenerate", response_model=ReportOut)
async def regenerate(
    section_id: str, body: SectionRegenerate, project: Project, session: Session, request: Request
):
    _not_running(project)
    row = await _current(session, project)
    sections = {s["id"]: s["content"] for s in row.sections}
    if section_id not in sections:
        raise HTTPException(404, "This section cannot be changed.")
    material, _ = await load(session, project.id, row.claim_map)
    llm = request.app.state.llm
    await session.close()  # no open transaction during the model call
    try:
        if section_id.startswith("findings-"):
            key = section_id.removeprefix("findings-")
            task = next(t for t in material.tasks if t.key == key)
            claims = material.usable(key)
            if not claims:
                raise HTTPException(422, "No supported claim exists for this question.")
            result = await write_findings(
                llm, project.query, task.question, material.for_writer(claims), body.instruction
            )
            text = result.data.text
        else:
            usable = material.usable()
            if not usable:
                raise HTTPException(422, "No supported claim exists for this report.")
            result = await write_synthesis(
                llm,
                project.query,
                {t.task_name: sections.get(f"findings-{t.key}", "") for t in material.tasks},
                [{"id": t, "statement": c.statement, "kind": c.kind} for t, c in usable.items()],
                f"{section_id}: {body.instruction}" if body.instruction else "",
            )
            text = getattr(result.data, section_id)
    except LLMError as exc:
        raise HTTPException(503, str(exc)) from exc
    assert section_id.startswith("findings-") or section_id in SYNTHESIS
    return await _save(session, project, row, section_id, text.strip(), "regenerated")
