import logging
import uuid
from dataclasses import dataclass, field

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.planner import make_plan
from app.agents.supervisor import blocked_tasks, ready_tasks, supervisor
from app.database.models import ResearchProject, ResearchTask, Source, TaskSource
from app.graph.state import ResearchState
from app.llm.base import LLMError, LLMProvider
from app.services.collection import collect_sources, run_limit
from app.services.events import Recorder
from app.tools.base import SearchError, SearchProvider

log = logging.getLogger(__name__)


@dataclass
class RunContext:
    sessions: async_sessionmaker[AsyncSession]
    llm: LLMProvider
    search: SearchProvider
    project: ResearchProject
    recorder: Recorder
    claimed: set[str] = field(
        default_factory=set
    )  # pages already taken by a researcher


def build_graph(ctx: RunContext):
    project, recorder = ctx.project, ctx.recorder

    async def planner(state: ResearchState) -> dict:
        try:
            async with recorder.agent("planner") as run:
                result = await make_plan(ctx.llm, project.query, project.config)
                run.tokens = result.input_tokens + result.output_tokens
                run.output = result.data.model_dump(mode="json")
        except LLMError as exc:
            return {
                "stage_status": {"planner": "failed"},
                "error": f"Planning failed: {exc}",
            }

        objectives = result.data.objectives
        # Per run: sources from an earlier run must not starve a new plan.
        room = run_limit(project.config)
        base, extra = divmod(room, len(objectives))
        order = sorted(
            range(len(objectives)),
            key=lambda i: ("high", "medium", "low").index(objectives[i].priority),
        )
        quota = {i: base + (n < extra) for n, i in enumerate(order)}
        rows = [
            ResearchTask(
                id=uuid.uuid4(),
                project_id=project.id,
                key=o.id,
                position=i,
                task_name=o.topic,
                question=o.question,
                search_query=o.search_query,
                priority=o.priority,
                expected_evidence=o.expected_evidence,
                source_types=o.source_types,
                depends_on=o.depends_on,
                assigned_agent="web_researcher",
            )
            for i, o in enumerate(objectives)
        ]
        tasks = [
            {
                "id": str(row.id),
                "key": row.key,
                "name": row.task_name,
                "query": row.search_query,
                "source_types": row.source_types,
                "depends_on": row.depends_on,
                "quota": quota[row.position],
            }
            for row in rows
        ]
        async with ctx.sessions() as session:
            session.add_all(rows)
            await session.commit()
        await recorder.emit("plan_created", tasks=len(tasks))
        return {"tasks": tasks, "stage_status": {"planner": "completed"}}

    async def researcher(task: dict) -> dict:
        task_id = uuid.UUID(task["id"])
        outcome = {"status": "failed", "pages": [], "error": None}
        await set_task(task_id, "running")
        try:
            async with recorder.agent("web_researcher", task_id, task["name"]) as run:
                topics = (
                    ("general", "news")
                    if "news" in task["source_types"]
                    else ("general",)
                )
                result = await collect_sources(
                    ctx.sessions,
                    ctx.search,
                    project,
                    query=task["query"],
                    topics=topics,
                    limit=task["quota"],
                    claimed=ctx.claimed,
                )
                run.output = result.public()
            outcome |= {"status": "completed", "pages": result.pages}
        except SearchError as exc:
            outcome["error"] = str(exc)
        except Exception:
            # One broken task must not end the others.
            log.exception("research task failed")
            outcome["error"] = "An unexpected error stopped this task."
        await set_task(task_id, outcome["status"], outcome["error"])
        return {"task_results": {task["key"]: outcome}}

    async def collect_results(state: ResearchState) -> dict:
        """Runs once each time a batch of parallel researchers has finished."""
        tasks, results = state["tasks"], state["task_results"]
        skipped = blocked_tasks(tasks, results)
        for t in skipped:
            await set_task(
                uuid.UUID(t["id"]),
                "skipped",
                "A task this one depends on did not complete.",
            )
            await recorder.emit("task_skipped", task_id=t["id"])
        merged = results | {
            t["key"]: {"status": "skipped", "pages": []} for t in skipped
        }
        update_ = {"task_results": {t["key"]: merged[t["key"]] for t in skipped}}
        if len(merged) < len(tasks):
            return update_
        # Link last, so a page shared by several tasks is credited to all of them.
        linked = 0
        empty = []
        async with ctx.sessions() as session:
            for t in tasks:
                ids = list(
                    await session.scalars(
                        select(Source.id).where(
                            Source.project_id == project.id,
                            Source.canonical_url.in_(merged[t["key"]]["pages"]),
                        )
                    )
                )
                if not ids and merged[t["key"]]["status"] == "completed":
                    empty.append(t["key"])
                for source_id in ids:
                    await session.execute(
                        insert(TaskSource)
                        .values(task_id=uuid.UUID(t["id"]), source_id=source_id)
                        .on_conflict_do_nothing()
                    )
                    linked += 1
            await session.commit()
        if not any(r["status"] == "completed" for r in merged.values()):
            reason = next((r["error"] for r in merged.values() if r.get("error")), "")
            return update_ | {
                "stage_status": {"researchers": "failed"},
                "error": f"Every research task failed. {reason}".strip(),
            }
        if not linked:
            return update_ | {
                "stage_status": {"researchers": "failed"},
                "error": "No usable sources were found.",
            }
        return update_ | {
            "stage_status": {"researchers": "completed"},
            "empty_tasks": empty,
        }

    async def set_task(
        task_id: uuid.UUID, status: str, error: str | None = None
    ) -> None:
        async with ctx.sessions() as session:
            await session.execute(
                update(ResearchTask)
                .where(ResearchTask.id == task_id)
                .values(status=status, error=error)
            )
            await session.commit()

    def route(state: ResearchState):
        step = supervisor(state)
        if step == "finish":
            return END
        if step == "researchers":
            return [
                Send("researcher", t)
                for t in ready_tasks(state["tasks"], state["task_results"])
            ]
        return step

    graph = StateGraph(ResearchState)
    graph.add_node("supervisor", lambda state: {})
    graph.add_node("planner", planner)
    graph.add_node("researcher", researcher)
    graph.add_node("collect_results", collect_results)
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges("supervisor", route, ["planner", "researcher", END])
    graph.add_edge("planner", "supervisor")
    graph.add_edge("researcher", "collect_results")
    graph.add_edge("collect_results", "supervisor")
    return graph.compile()


def initial_state(project: ResearchProject) -> ResearchState:
    return {
        "research_id": str(project.id),
        "user_query": project.query,
        "tasks": [],
        "stage_status": {},
        "task_results": {},
        "empty_tasks": [],
        "error": None,
    }
