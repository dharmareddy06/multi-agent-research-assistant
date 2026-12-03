"""Builds, checks, stores and renders reports.

Language-model sections: summary, background, findings, comparative, outlook, conclusion.
Code writes the rest from stored records, so they cannot be invented.
"""

import uuid
from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.reviewer import review
from app.agents.writer import write_findings, write_synthesis
from app.database.models import (
    Citation,
    Claim,
    ClaimEvidence,
    Evidence,
    ResearchProject,
    ResearchTask,
    Source,
    SourceChunk,
)
from app.database.models import Report as ReportRow
from app.llm.base import LLMProvider
from app.research.citation_manager import (
    TOKEN,
    check_section,
    link_citations,
    number_sources,
)

USABLE = ("verified", "partially_supported")
SYNTHESIS = ("summary", "background", "comparative", "outlook", "conclusion")
HEADINGS = {
    "summary": "Executive summary",
    "objectives": "Research objectives",
    "methodology": "Methodology",
    "background": "Background and context",
    "findings": "Detailed findings",
    "comparative": "Comparative analysis",
    "conflicts": "Conflicting evidence",
    "limitations": "Research limitations",
    "outlook": "Future outlook",
    "conclusion": "Conclusion",
    "references": "References",
}
ORDER = ("summary", "objectives", "methodology", "background", "findings", "comparative",
         "conflicts", "limitations", "outlook", "conclusion", "references")  # fmt: skip
STATUS_WORDS = {"verified": "verified", "partially_supported": "partly supported"}
Sessions = async_sessionmaker[AsyncSession]


class ReportError(Exception):
    """Message is safe to show to the user."""


@dataclass
class Material:
    """Everything a report is built from, loaded once."""

    project: ResearchProject
    tasks: list[ResearchTask]  # the planned tasks, not follow-ups
    claims: dict[str, Claim]  # by token, usable or not
    task_of: dict[str, set[str]]  # token -> planned task keys; a repeated claim serves several
    evidence: dict[str, list[tuple[str, Evidence]]]  # token -> [(stance, evidence)]
    sources: dict[str, Source]
    pages: dict[uuid.UUID, int | None]  # evidence id -> page
    gaps: list[str] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)

    def usable(self, key: str | None = None) -> dict[str, Claim]:
        return {
            t: c
            for t, c in self.claims.items()
            if c.verification_status in USABLE and (key is None or key in self.task_of[t])
        }

    def statements(self) -> dict[str, str]:
        return {t: c.statement for t, c in self.usable().items()}

    def for_writer(self, claims: dict[str, Claim]) -> list[dict]:
        rows = []
        for token, c in claims.items():
            used = [
                self.sources[str(e.source_id)] for s, e in self.evidence[token] if s == "supports"
            ]
            rows.append(
                {
                    "id": token,
                    "statement": c.statement,
                    "kind": c.kind,
                    "status": STATUS_WORDS[c.verification_status],
                    "caveats": c.issues[:3],
                    "sources": sorted({f"{s.publisher} ({_day(s)})" for s in used}),
                }
            )
        return rows


def _day(source: Source) -> str:
    return source.published_at.isoformat() if source.published_at else "date unknown"


async def load(session: AsyncSession, project_id: uuid.UUID, claim_map: dict | None = None):
    project = await session.get(ResearchProject, project_id)
    tasks = list(
        await session.scalars(
            select(ResearchTask)
            .where(ResearchTask.project_id == project_id)
            .order_by(ResearchTask.position)
        )
    )
    planned = [t for t in tasks if t.round == 0]
    root = {t.id: t.key.split("_followup_")[0] for t in tasks}
    rows = list(
        await session.scalars(
            select(Claim)
            .where(Claim.project_id == project_id)
            .order_by(Claim.task_id, Claim.position, Claim.id)
        )
    )
    by_id = {str(c.id): c for c in rows}
    if claim_map is None:
        # Number by task order, then position, and skip repeated statements.
        position = {t.id: n for n, t in enumerate(tasks)}
        seen, claim_map = set(), {}
        for c in sorted(rows, key=lambda c: (position[c.task_id], c.position)):
            text = " ".join(c.statement.split()).casefold()
            if text not in seen:
                seen.add(text)
                claim_map[f"C{len(claim_map) + 1}"] = str(c.id)
    same: dict[str, set[str]] = {}
    for c in rows:
        same.setdefault(" ".join(c.statement.split()).casefold(), set()).add(root[c.task_id])
    claims = {t: by_id[i] for t, i in claim_map.items() if i in by_id}
    found = await session.execute(
        select(ClaimEvidence.claim_id, ClaimEvidence.stance, Evidence, SourceChunk.page_number)
        .join(Evidence, Evidence.id == ClaimEvidence.evidence_id)
        .join(SourceChunk, SourceChunk.id == Evidence.chunk_id)
        .join(Claim, Claim.id == ClaimEvidence.claim_id)
        .where(Claim.project_id == project_id)
        .order_by(ClaimEvidence.stance.desc(), Evidence.id)
    )
    token_of = {str(c.id): t for t, c in claims.items()}
    evidence: dict[str, list] = {t: [] for t in claims}
    pages = {}
    for claim_id, stance, e, page in found:
        if token := token_of.get(str(claim_id)):
            evidence[token].append((stance, e))
            pages[e.id] = page
    source_ids = {e.source_id for items in evidence.values() for _, e in items}
    sources = {
        str(s.id): s for s in await session.scalars(select(Source).where(Source.id.in_(source_ids)))
    }
    material = Material(
        project=project,
        tasks=planned,
        claims=claims,
        task_of={t: same[" ".join(c.statement.split()).casefold()] for t, c in claims.items()},
        evidence=evidence,
        sources=sources,
        pages=pages,
    )
    for t in tasks:
        analysis = t.analysis or {}
        material.gaps += [g for g in analysis.get("gaps", []) if g not in material.gaps]
        material.contradictions += [
            c for c in analysis.get("contradictions", []) if c not in material.contradictions
        ]
    return material, claim_map


NO_CLAIMS = "No claim on this question was supported by the sources found."
NO_EVIDENCE = "The research found no supported claims, so this question cannot be answered yet."


def section_check(material: Material, section_id: str, text: str) -> list[str]:
    if text in (NO_CLAIMS, NO_EVIDENCE):
        return []  # written by code, not by a model
    statements = material.statements()
    statuses = {t: c.verification_status for t, c in material.usable().items()}
    return check_section(
        text,
        statements,
        material.project.query,
        needs_citations=bool(statements),
        statuses=statuses,
    )


MAX_TRIES = 3


def _feedback(problems: list[str]) -> str:
    return "Your last attempt failed these checks; fix them: " + " ".join(problems[:4])


def _fallback(claims: dict[str, Claim]) -> str:
    """The checked claims as a plain list. Code writes it, so it passes the checks."""
    return "\n".join(
        f"- {c.statement} [{t}] ({STATUS_WORDS[c.verification_status]})" for t, c in claims.items()
    )


async def write_sections(
    llm: LLMProvider,
    material: Material,
    current: dict[str, str],
    wanted: dict[str, str],
) -> tuple[dict[str, str], int, set[str]]:
    """Writes the wanted sections ({id: instruction}) and keeps the rest.

    Each draft is checked; a failing draft is sent back with its problems, up to MAX_TRIES.
    A section that never passes is replaced by the plain list of its claims, and flagged.
    Returns sections, tokens used, and the ids written by code.
    """
    sections, tokens, by_code = dict(current), 0, set()
    for task in material.tasks:
        sid = f"findings-{task.key}"
        if sid not in wanted and sid in sections:
            continue
        claims = material.usable(task.key)
        if not claims:
            sections[sid] = NO_CLAIMS
            by_code.discard(sid)
            continue
        rows, note, feedback, text = material.for_writer(claims), wanted.get(sid, ""), "", None
        for _ in range(MAX_TRIES):
            result = await write_findings(
                llm,
                material.project.query,
                task.question,
                rows,
                " ".join(x for x in (note, feedback) if x),
            )
            tokens += _used(result)
            candidate = result.data.text.strip()
            problems = section_check(material, sid, candidate)
            if not problems:
                text = candidate
                break
            feedback = _feedback(problems)
        if text is None:
            text = _fallback(claims)
            by_code.add(sid)
        else:
            by_code.discard(sid)
        sections[sid] = text

    usable = material.usable()
    targets = {s for s in SYNTHESIS if s in wanted or s not in sections}
    if targets:
        if not usable:
            sections |= dict.fromkeys(targets, NO_EVIDENCE)
            by_code -= targets
        else:
            findings = {t.task_name: sections[f"findings-{t.key}"] for t in material.tasks}
            rows = material.for_writer(usable)
            note = " ".join(f"{s}: {wanted[s]}" for s in SYNTHESIS if wanted.get(s))
            feedback, fresh = "", {}
            for _ in range(MAX_TRIES):
                result = await write_synthesis(
                    llm,
                    material.project.query,
                    findings,
                    rows,
                    " ".join(x for x in (note, feedback) if x),
                )
                tokens += _used(result)
                fresh = result.data.model_dump()
                failing = {s: section_check(material, s, fresh[s].strip()) for s in targets}
                failing = {s: p for s, p in failing.items() if p}
                if not failing:
                    break
                feedback = " ".join(f"{s}: {_feedback(p)}" for s, p in failing.items())
            for s in targets:
                text = fresh[s].strip()
                if section_check(material, s, text):
                    sections[s] = _fallback(usable)
                    by_code.add(s)
                else:
                    sections[s] = text
                    by_code.discard(s)
    return sections, tokens, by_code


def _used(result) -> int:
    return result.input_tokens + result.output_tokens


async def save_version(
    session: AsyncSession,
    material: Material,
    claim_map: dict,
    sections: dict[str, str],
    origin: str,
    review_: dict | None = None,
    by_code: set[str] = frozenset(),
) -> ReportRow:
    version = (
        await session.scalar(
            select(func.max(ReportRow.version)).where(ReportRow.project_id == material.project.id)
        )
        or 0
    ) + 1
    row = ReportRow(
        id=uuid.uuid4(),
        project_id=material.project.id,
        version=version,
        origin=origin,
        sections=[
            {"id": k, "content": v, **({"by_code": True} if k in by_code else {})}
            for k, v in sections.items()
        ],
        claim_map=claim_map,
        review=review_,
    )
    session.add(row)
    try:
        await session.flush()  # the citations refer to it
    except IntegrityError as exc:
        await session.rollback()
        raise ReportError("The report changed meanwhile. Reload it and try again.") from exc
    cited = {t for text in sections.values() for t in TOKEN.findall(text) if t in material.claims}
    for token in cited:
        for stance, e in material.evidence[token]:
            if stance == "supports" or material.claims[token].verification_status not in USABLE:
                session.add(
                    Citation(report_id=row.id, claim_id=material.claims[token].id, evidence_id=e.id)
                )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ReportError("The report changed meanwhile. Reload it and try again.") from exc
    return row


async def review_report(
    llm: LLMProvider, material: Material, sections: dict[str, str]
) -> tuple[dict, int]:
    failed = [
        {"section": sid, "problem": p}
        for sid, text in sections.items()
        for p in section_check(material, sid, text)
    ]
    claims = [
        {"id": t, "statement": c.statement, "status": STATUS_WORDS[c.verification_status]}
        for t, c in material.usable().items()
    ]
    result = await review(llm, material.project.query, sections, claims, failed)
    known = set(sections)
    candidates = [i.model_dump() for i in result.data.issues[:5] if i.section in known]
    candidates += [
        {
            "type": "writing",
            "section": f["section"],
            "description": f["problem"],
            "instruction": f"Fix this: {f['problem']}",
        }
        for f in failed
    ]
    issues, seen = [], set()
    for issue in candidates:
        key = (issue["section"], issue["description"])
        if key not in seen:
            seen.add(key)
            issues.append(issue)
    # A failed automatic check prevents approval, whatever the model thinks.
    approved = result.data.approved and not failed and not issues
    return {
        "approved": approved,
        "issues": issues,
        "automatic_failures": len(failed),
    }, _used(result)


async def latest(session: AsyncSession, project_id: uuid.UUID) -> ReportRow | None:
    return await session.scalar(
        select(ReportRow)
        .where(ReportRow.project_id == project_id)
        .order_by(ReportRow.version.desc())
        .limit(1)
    )


def render(material: Material, row: ReportRow) -> dict:
    """Sections in reading order, with code-written ones filled in, and numbered references."""
    stored = {s["id"]: s["content"] for s in row.sections}
    claims = material.claims
    code = {
        "objectives": _objectives(material),
        "methodology": _methodology(material),
        "conflicts": _conflicts(material),
        "limitations": _limitations(material, row),
    }
    findings = [(f"findings-{t.key}", t.task_name) for t in material.tasks]
    layout: list[tuple[str, str, int, bool]] = []
    for sid in ORDER:
        if sid == "findings":
            layout.append(("findings", HEADINGS["findings"], 2, False))
            layout += [(f, name, 3, True) for f, name in findings]
        elif sid != "references":
            layout.append((sid, HEADINGS[sid], 2, sid in SYNTHESIS))
    texts = {sid: stored.get(sid, code.get(sid, "")) for sid, *_ in layout if sid != "findings"}
    texts["findings"] = ""
    order = [t for sid, *_ in layout for t in TOKEN.findall(texts[sid])]
    sources_of = {}
    for token, items in material.evidence.items():
        usable = claims[token].verification_status in USABLE
        ids = [str(e.source_id) for s, e in items if s == "supports" or not usable]
        sources_of[token] = list(dict.fromkeys(ids))[:3]
    numbered = number_sources(order, sources_of)
    sections = [
        {
            "id": sid,
            "heading": heading,
            "level": level,
            "editable": editable,
            "content": texts[sid],
            "display": link_citations(texts[sid], sources_of, numbered),
        }
        for sid, heading, level, editable in layout
    ]
    pages: dict[str, set] = {}
    for token in order:
        for stance, e in material.evidence.get(token, []):
            if material.pages.get(e.id):
                pages.setdefault(str(e.source_id), set()).add(material.pages[e.id])
    references = [
        {
            "number": n,
            "source_id": s.id,
            "title": s.title,
            "publisher": s.publisher,
            "url": s.url,
            "published_at": s.published_at.isoformat() if s.published_at else None,
            "retrieved_at": s.retrieved_at,
            "pages": sorted(pages.get(sid, [])),
        }
        for sid, n in sorted(numbered.items(), key=lambda kv: kv[1])
        for s in [material.sources[sid]]
    ]
    return {"sections": sections, "references": references}


def _objectives(m: Material) -> str:
    lines = [f"The research question was: {m.project.query}", ""]
    lines += [f"{n}. {t.task_name}: {t.question}" for n, t in enumerate(m.tasks, 1)]
    return "\n".join(lines)


def _methodology(m: Material) -> str:
    config = m.project.config
    status = Counter(c.verification_status for c in m.claims.values())
    kinds = Counter(s.source_type == "document" for s in m.sources.values())
    period = config.get("time_range") or {}
    words = {
        "verified": "verified",
        "partially_supported": "partly supported",
        "needs_revision": "in need of revision",
        "contradicted": "contradicted",
        "unsupported": "unsupported",
        "unchecked": "not checked",
    }
    counted = ", ".join(f"{n} {words[s]}" for s, n in status.most_common())
    search = (
        "Web research agents searched for each one"
        if config.get("include_web", True)
        else "The web was not searched"
    )
    if config.get("document_ids"):
        search += ", and uploaded documents were searched too"
    sentences = [
        f"A planning agent divided the question into {len(m.tasks)} research questions.",
        f"{search}.",
    ]
    if period:
        sentences.append(
            f"Sources were limited to those published from {period.get('from') or 'any date'} "
            f"to {period.get('to') or 'today'} where their date was known."
        )
    return "\n\n".join(
        [
            " ".join(sentences),
            (
                "An analysis agent read the most relevant passages for each question and extracted "
                "claims, each with a quotation copied from a stored source. A fact-checking agent then "
                "compared every claim with passages from all collected sources. Software, not the "
                "language model, decided each claim's status from those comparisons: a claim counts "
                "as verified only when two independent publishers support it."
            ),
            (
                f"This report rests on {len(m.claims)} claims ({counted or 'none'}). "
                f"The claims cite {kinds[False]} web sources and {kinds[True]} uploaded documents. "
                "Only verified and partly supported claims are used as evidence in the findings."
            ),
        ]
    )


def _conflicts(m: Material) -> str:
    items = []
    for token, c in m.claims.items():
        if c.verification_status == "contradicted":
            reason = c.issues[0] if c.issues else "Sources disagree."
            items.append(f"- {c.statement} [{token}] {reason}")
    items += [f"- {x}" for x in m.contradictions[:6]]
    if not items:
        return "No conflicting evidence was found among the checked claims."
    return "The sources disagree on the following points.\n\n" + "\n".join(items)


def _limitations(m: Material, row: ReportRow) -> str:
    items = []
    if m.project.error and "did not pass review" not in m.project.error:
        items.append(f"- {m.project.error}")
    status = Counter(c.verification_status for c in m.claims.values())
    for key, text in (
        ("partially_supported", "rest on a single independent source"),
        ("needs_revision", "were broader than their evidence and were left out"),
        ("unsupported", "had no supporting passage and were left out"),
        ("unchecked", "could not be checked and were left out"),
    ):
        if status[key]:
            items.append(f"- {status[key]} claims {text}.")
    written = sum(1 for s in row.sections if s.get("by_code"))
    if written:
        items.append(
            f"- {written} section{'s' if written > 1 else ''} written as a plain list of the "
            "checked claims, because the drafted text failed the automatic checks."
        )
    items += [f"- Gap in the evidence: {g}" for g in m.gaps[:8]]
    review_ = row.review or {}
    if row.origin != "generated":
        items.append("- This version was changed after the automatic review and was not reviewed.")
    elif review_ and not review_.get("approved"):
        items += [f"- Review issue not resolved: {i['description']}" for i in review_["issues"][:5]]
    items.append(
        "- Verified does not mean true: sources can repeat one another, and the language model "
        "can misread a passage. Check the cited passages before relying on a finding."
    )
    return "\n".join(items)


def to_markdown(rendered: dict, title: str, version: int) -> str:
    parts = [f"# {title}", "", f"Research report, version {version}.", ""]
    for s in rendered["sections"]:
        parts += [f"{'#' * s['level']} {s['heading']}", ""]
        if s["display"]:
            parts += [s["display"], ""]
    parts += ["## References", ""]
    for r in rendered["references"]:
        where = f" {r['url']}" if r["url"] else ""
        pages = f", pages {', '.join(map(str, r['pages']))}" if r["pages"] else ""
        date = r["published_at"] or "date unknown"
        parts.append(f'<a id="ref-{r["number"]}"></a>{r["number"]}. {r["title"]}. {r["publisher"]}, '
                     f"{date}{pages}.{where}")  # fmt: skip
    return "\n".join(parts).rstrip() + "\n"
