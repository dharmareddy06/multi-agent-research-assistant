"""Agent and run measures, from what the database already records.

A new run replaces the previous run's activity, so these describe each question's latest run.
"""

import uuid

from sqlalchemy import Float, and_, case, distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    AgentRun,
    Feedback,
    Report,
    ResearchProject,
    ResearchTask,
)

ENDED = (
    "researched",
    "completed",
    "completed_with_limitations",
    "failed",
    "cancelled",
    "interrupted",
)
WITH_REPORT = ("completed", "completed_with_limitations")


async def compute(session: AsyncSession, user_id: uuid.UUID | None) -> dict:
    """Measures for one user, or for everyone when user_id is None (evaluation only)."""
    owned = ResearchProject.user_id == user_id if user_id else True

    statuses = dict(
        (
            await session.execute(
                select(ResearchProject.status, func.count())
                .where(owned)
                .group_by(ResearchProject.status)
            )
        ).all()
    )
    reports = await session.scalar(
        select(func.count(distinct(Report.project_id))).join(ResearchProject).where(owned)
    )
    seconds = await session.scalar(
        select(
            func.avg(
                func.extract("epoch", ResearchProject.finished_at - ResearchProject.started_at)
            )
        ).where(owned, ResearchProject.status.in_(WITH_REPORT))
    )
    ended = sum(n for s, n in statuses.items() if s in ENDED and s != "cancelled")
    succeeded = sum(statuses.get(s, 0) for s in WITH_REPORT)

    retries = func.coalesce(AgentRun.output["llm"]["retries"].astext.cast(Float), 0)
    rows = await session.execute(
        select(
            AgentRun.agent_name,
            func.count(),
            func.sum(case((AgentRun.status == "failed", 1), else_=0)),
            func.sum(case((AgentRun.status == "interrupted", 1), else_=0)),
            func.avg(AgentRun.execution_time),
            func.avg(AgentRun.tokens_used),
            func.sum(retries),
        )
        .join(ResearchProject, ResearchProject.id == AgentRun.project_id)
        .where(owned)
        .group_by(AgentRun.agent_name)
        .order_by(AgentRun.agent_name)
    )
    agents = [
        {
            "agent": name,
            "runs": runs,
            "failed": int(failed or 0),
            "interrupted": int(interrupted or 0),
            "failure_rate": round((failed or 0) / runs, 3) if runs else 0,
            "avg_seconds": round(float(avg_s), 1) if avg_s is not None else None,
            "avg_tokens": round(float(avg_t or 0)),
            "retries": int(tries or 0),
        }
        for name, runs, failed, interrupted, avg_s, avg_t, tries in rows
    ]
    tasks = await session.scalar(
        select(func.count())
        .select_from(ResearchTask)
        .join(ResearchProject)
        .where(owned, and_(ResearchTask.status == "completed"))
    )
    tokens = await session.scalar(
        select(func.coalesce(func.sum(AgentRun.tokens_used), 0))
        .join(ResearchProject, ResearchProject.id == AgentRun.project_id)
        .where(owned)
    )
    rating, ratings = (
        await session.execute(
            select(func.avg(Feedback.rating), func.count(Feedback.id))
            .join(Report, Report.id == Feedback.report_id)
            .join(ResearchProject, ResearchProject.id == Report.project_id)
            .where(owned)
        )
    ).one()
    return {
        "projects": sum(statuses.values()),
        "avg_rating": round(float(rating), 2) if rating is not None else None,
        "ratings": ratings,
        "statuses": statuses,
        "running": statuses.get("running", 0),
        "reports": reports or 0,
        "success_rate": round(succeeded / ended, 3) if ended else None,
        "avg_run_seconds": round(float(seconds)) if seconds is not None else None,
        "tokens": int(tokens),
        "tokens_per_task": round(tokens / tasks) if tasks else None,
        "agents": agents,
    }
