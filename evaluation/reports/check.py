"""Measures the latest report of every question: citations, automatic checks and review.

Read-only, and makes no API calls. From the project folder:

    uv run --directory backend python ../evaluation/reports/check.py

It counts what code can check. Whether each sentence matches the meaning of its claim still
needs a person, or the reviewer agent.
"""

import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import Settings
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.loop import new_event_loop
from app.database.models import Citation, ClaimEvidence, Report, ResearchProject
from app.database.session import make_engine
from app.research.citation_manager import TOKEN
from app.services.reports import load, section_check


async def main() -> None:
    engine = make_engine(Settings().database_url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    rows = []
    try:
        async with sessions() as session:
            latest = (
                select(Report.project_id, func.max(Report.version).label("version"))
                .group_by(Report.project_id)
                .subquery()
            )
            reports = list(
                await session.scalars(
                    select(Report).join(
                        latest,
                        (Report.project_id == latest.c.project_id)
                        & (Report.version == latest.c.version),
                    )
                )
            )
            for report in reports:
                material, _ = await load(session, report.project_id, report.claim_map)
                written = {s["id"]: s["content"] for s in report.sections}
                failing = {sid: section_check(material, sid, t) for sid, t in written.items()}
                cited = {t for text in written.values() for t in TOKEN.findall(text)}
                statuses = Counter(
                    material.claims[t].verification_status for t in cited if t in material.claims
                )
                citations = await session.scalar(
                    select(func.count())
                    .select_from(Citation)
                    .where(Citation.report_id == report.id)
                )
                # A citation whose claim and passage are not linked would be untraceable.
                broken = await session.scalar(
                    select(func.count())
                    .select_from(Citation)
                    .outerjoin(
                        ClaimEvidence,
                        (ClaimEvidence.claim_id == Citation.claim_id)
                        & (ClaimEvidence.evidence_id == Citation.evidence_id),
                    )
                    .where(Citation.report_id == report.id, ClaimEvidence.claim_id.is_(None))
                )
                title = await session.scalar(
                    select(ResearchProject.title).where(ResearchProject.id == report.project_id)
                )
                review = report.review or {}
                rows.append(
                    {
                        "question": title,
                        "version": report.version,
                        "origin": report.origin,
                        "written_sections": len(written),
                        "sections_failing_checks": sum(bool(p) for p in failing.values()),
                        "sections_written_by_code": sum(
                            bool(s.get("by_code")) for s in report.sections
                        ),
                        "claims_cited": len(cited),
                        "cited_claim_statuses": dict(statuses),
                        "citations": citations,
                        "untraceable_citations": broken,
                        "approved": review.get("approved"),
                        "review_issues": Counter(i["type"] for i in review.get("issues", [])),
                    }
                )
    finally:
        await engine.dispose()
    print(json.dumps(rows, indent=2, ensure_ascii=False))
    out = Path(__file__).parent / "quality.json"
    out.write_text(json.dumps(rows, indent=2, ensure_ascii=False), "utf-8")


if __name__ == "__main__":
    asyncio.run(main(), loop_factory=new_event_loop)
