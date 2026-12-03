import logging
import uuid
from dataclasses import dataclass, field

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.followup import plan_followup
from app.agents.planner import make_plan, strip_years
from app.agents.supervisor import STAGES, blocked_tasks, ready_tasks, supervisor
from app.database.models import Claim, ResearchProject, ResearchTask, Source, TaskSource
from app.graph.state import ResearchState
from app.llm.base import LLMError, LLMProvider
from app.research.citation_manager import TOKEN
from app.retrieval.embeddings import Embedder, ModelError
from app.retrieval.index import index_project
from app.retrieval.search import Retriever
from app.services.collection import collect_sources, run_limit
from app.services.documents import attach_documents
from app.services.events import Recorder
from app.services.evidence import analyze_task, check_task
from app.services.reports import (
    SYNTHESIS,
    latest,
    load,
    review_report,
    save_version,
    write_sections,
)
from app.tools.base import SearchError, SearchProvider

log = logging.getLogger(__name__)

# Follow-up rounds after the first
MAX_ROUNDS = {"quick": 0, "standard": 1, "comprehensive": 2}
FOLLOWUP_SOURCES = 3  # per follow-up task
# Claims that were never checked are worthless, so the analyst may not use the whole budget.
ANALYST_SHARE = 0.45
# Writing and review need what is left after checking.
CHECKER_SHARE = 0.75
USABLE = ("verified", "partially_supported")


@dataclass
class RunContext:
    sessions: async_sessionmaker[AsyncSession]
    llm: LLMProvider
    search: SearchProvider
    project: ResearchProject
    recorder: Recorder
    embedder: Embedder
    token_budget: int
    claimed: set[str] = field(default_factory=set)  # pages already taken by a researcher
    spent: int = 0  # language model tokens


def build_graph(ctx: RunContext, checkpointer=None):
    project, recorder = ctx.project, ctx.recorder
    retriever = Retriever(ctx.sessions, ctx.embedder)
    use_web = project.config.get("include_web", True)
    has_documents = bool(project.config.get("document_ids"))

    async def planner(state: ResearchState) -> dict:
        try:
            async with recorder.agent("planner") as run:
                result = await make_plan(ctx.llm, project.query, project.config)
                run.tokens = result.input_tokens + result.output_tokens
                ctx.spent += run.tokens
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
        tasks = [as_task(row, quota[row.position], row.key) for row in rows]
        async with ctx.sessions() as session:
            # A resumed run repeats a planner that stopped half-way: replace its tasks.
            await session.execute(
                delete(ResearchTask).where(
                    ResearchTask.project_id == project.id, ResearchTask.round == 0
                )
            )
            session.add_all(rows)
            await session.commit()
        await recorder.emit("plan_created", tasks=len(tasks))
        return {"tasks": tasks, "stage_status": {"planner": "completed"}}

    def as_task(row: ResearchTask, quota: int, root: str) -> dict:
        return {
            "id": str(row.id),
            "key": row.key,
            "root": root,  # the planned task this one serves
            "name": row.task_name,
            "query": row.search_query,
            "source_types": row.source_types,
            "depends_on": row.depends_on,
            "quota": quota,
        }

    async def researcher(task: dict) -> dict:
        task_id = uuid.UUID(task["id"])
        if not use_web:
            await set_task(task_id, "completed")
            return {"task_results": {task["key"]: {"status": "completed", "pages": []}}}
        outcome = {"status": "failed", "pages": [], "error": None}
        await set_task(task_id, "running")
        try:
            async with recorder.agent("web_researcher", task_id, task["name"]) as run:
                topics = ("general", "news") if "news" in task["source_types"] else ("general",)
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
        merged = results | {t["key"]: {"status": "skipped", "pages": []} for t in skipped}
        update_ = {"task_results": {t["key"]: merged[t["key"]] for t in skipped}}
        if len(merged) < len(tasks):
            return update_
        # Link last, so a page shared by several tasks is credited to all of them.
        linked = 0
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
                for source_id in ids:
                    await session.execute(
                        insert(TaskSource)
                        .values(task_id=uuid.UUID(t["id"]), source_id=source_id)
                        .on_conflict_do_nothing()
                    )
                    linked += 1
            await session.commit()
        if not has_documents and not any(r["status"] == "completed" for r in merged.values()):
            reason = next((r["error"] for r in merged.values() if r.get("error")), "")
            return update_ | {
                "stage_status": {"researchers": "failed"},
                "error": f"Every research task failed. {reason}".strip(),
            }
        if not linked and not has_documents:
            return update_ | {
                "stage_status": {"researchers": "failed"},
                "error": "No usable sources were found.",
            }
        return update_ | {"stage_status": {"researchers": "completed"}}

    async def documents(state: ResearchState) -> dict:
        """Indexes every source, then finds what the uploaded documents say about each task."""
        try:
            async with recorder.agent("indexer") as run:
                async with ctx.sessions() as session:
                    await attach_documents(session, project.id)
                run.output = await index_project(ctx.sessions, ctx.embedder, project.id)
            if has_documents:
                async with recorder.agent("document_researcher") as run:
                    run.output = await search_documents(state["tasks"])
        except ModelError as exc:
            return {"stage_status": {"documents": "failed"}, "error": str(exc)}
        async with ctx.sessions() as session:
            linked = set(
                await session.scalars(
                    select(TaskSource.task_id).where(
                        TaskSource.task_id.in_([uuid.UUID(t["id"]) for t in state["tasks"]])
                    )
                )
            )
        if not linked:
            return {
                "stage_status": {"documents": "failed"},
                "error": "Nothing relevant to the question was found in the documents.",
            }
        served = {t["root"] for t in state["tasks"] if uuid.UUID(t["id"]) in linked}
        done = {
            t["root"]
            for t in state["tasks"]
            if state["task_results"][t["key"]]["status"] == "completed"
        }
        return {
            "stage_status": {"documents": "completed"},
            "empty_tasks": sorted(done - served),
        }

    async def search_documents(tasks: list[dict]) -> dict:
        passages, pages = 0, set()
        for t in tasks:
            found = await retriever.search(
                project.id, f"{t['name']}. {t['query']}", documents_only=True, limit=6, per_source=3
            )
            passages += len(found)
            pages |= {(p.document_id, p.page) for p in found if p.page}
            async with ctx.sessions() as session:
                for source_id in {p.source_id for p in found}:
                    await session.execute(
                        insert(TaskSource)
                        .values(task_id=uuid.UUID(t["id"]), source_id=source_id)
                        .on_conflict_do_nothing()
                    )
                await session.commit()
        return {"passages": passages, "pages": len(pages)}

    async def each_task(state: ResearchState, agent: str, work, done: list[str], budget: float):
        """One model call per task, in turn: the token limit leaves nothing to gain from more."""
        finished, errors, stopped = list(done), [], False
        for t in state["tasks"]:
            if t["key"] in finished:
                continue
            if ctx.spent >= budget:
                stopped = True
                break
            try:
                async with recorder.agent(agent, uuid.UUID(t["id"]), t["name"]) as run:
                    run.output, run.tokens = await work(
                        ctx.sessions, ctx.llm, retriever, uuid.UUID(t["id"])
                    )
                    ctx.spent += run.tokens
            except LLMError as exc:
                errors.append(str(exc))
            finished.append(t["key"])
        return finished, errors, stopped

    async def analyst(state: ResearchState) -> dict:
        before = state["analyzed_tasks"]
        done, errors, stopped = await each_task(
            state, "analyst", analyze_task, before, ctx.token_budget * ANALYST_SHARE
        )
        update_ = {"analyzed_tasks": done, "notes": limits("analysis", errors, stopped)}
        if errors and len(errors) == len(done) - len(before) and state["research_round"] == 0:
            return update_ | {
                "stage_status": {"analyst": "failed"},
                "error": f"The analysis failed. {errors[0]}",
            }
        return update_ | {"stage_status": {"analyst": "completed"}}

    async def fact_checker(state: ResearchState) -> dict:
        before = state["checked_tasks"]
        done, errors, stopped = await each_task(
            state | {"tasks": [t for t in state["tasks"] if t["key"] in state["analyzed_tasks"]]},
            "fact_checker",
            check_task,
            before,
            ctx.token_budget * CHECKER_SHARE,
        )
        roots = {t["id"]: t["root"] for t in state["tasks"]}
        async with ctx.sessions() as session:
            good = await session.scalars(
                select(Claim.task_id)
                .where(Claim.project_id == project.id, Claim.verification_status.in_(USABLE))
                .distinct()
            )
            supported = {roots[str(i)] for i in good if str(i) in roots}
        missing = sorted(set(roots.values()) - supported)
        update_ = {
            "checked_tasks": done,
            "unsupported_roots": missing,
            "evidence_sufficient": not missing,
            "budget_exhausted": stopped
            or "budget" in state["notes"]
            or ctx.spent >= ctx.token_budget * CHECKER_SHARE,
            "notes": limits("fact checking", errors, stopped),
        }
        if errors and len(errors) == len(done) - len(before) and state["research_round"] == 0:
            return update_ | {
                "stage_status": {"fact_checker": "failed"},
                "error": f"Fact checking failed. {errors[0]}",
            }
        return update_ | {"stage_status": {"fact_checker": "completed"}}

    def limits(stage: str, errors: list[str], stopped: bool) -> dict[str, str]:
        notes = {}
        if errors:
            notes[stage] = f"{stage.capitalize()} failed for {len(errors)} tasks. {errors[0]}"
        if stopped:
            notes["budget"] = (
                "The token budget for this run was used up before everything was done."
            )
        return notes

    async def prepare_followup(state: ResearchState) -> dict:
        give_up = {"max_rounds": state["research_round"]}
        if not use_web:
            return give_up
        missing = set(state["unsupported_roots"])
        async with ctx.sessions() as session:
            rows = list(
                await session.scalars(
                    select(ResearchTask)
                    .where(ResearchTask.project_id == project.id)
                    .order_by(ResearchTask.position)
                )
            )
        root_of = {t["key"]: t["root"] for t in state["tasks"]}
        originals = {r.key: r for r in rows if r.key in missing}
        request = [
            {
                "task": key,
                "question": row.question,
                "tried": [r.search_query for r in rows if root_of.get(r.key) == key],
                "gaps": (row.analysis or {}).get("gaps", []),
            }
            for key, row in originals.items()
        ]
        try:
            async with recorder.agent("planner") as run:
                result = await plan_followup(ctx.llm, project.query, request)
                run.tokens = result.input_tokens + result.output_tokens
                ctx.spent += run.tokens
                run.output = result.data.model_dump(mode="json")
        except LLMError as exc:
            return give_up | {"notes": {"followup": f"No follow-up search was planned. {exc}"}}
        tried = {r.search_query.casefold() for r in rows}
        number = state["research_round"] + 1
        new = []
        for q in result.data.queries:
            query = strip_years(" ".join(q.search_query.replace("\x00", "").split()), project.query)
            row = originals.pop(q.task, None)  # at most one per task
            if row is None or not query or query.casefold() in tried:
                continue
            tried.add(query.casefold())
            new.append(
                ResearchTask(
                    id=uuid.uuid4(),
                    project_id=project.id,
                    key=f"{row.key}_followup_{number}",
                    position=len(rows) + len(new),
                    task_name=row.task_name,
                    question=row.question,
                    search_query=query[:300],
                    priority=row.priority,
                    expected_evidence=row.expected_evidence,
                    source_types=row.source_types,
                    depends_on=[],
                    assigned_agent="web_researcher",
                    round=number,
                )
            )
        if not new:
            return give_up
        added = [as_task(r, FOLLOWUP_SOURCES, r.key.rsplit("_followup_", 1)[0]) for r in new]
        async with ctx.sessions() as session:
            await session.execute(
                delete(ResearchTask).where(
                    ResearchTask.project_id == project.id, ResearchTask.round == number
                )
            )
            session.add_all(new)
            await session.commit()
        await recorder.emit("plan_created", tasks=len(new), round=number)
        return {
            "tasks": state["tasks"] + added,
            "research_round": number,
            "stage_status": dict.fromkeys(STAGES[1:], "pending"),
        }

    async def writer(state: ResearchState) -> dict:
        try:
            async with recorder.agent("writer") as run:
                async with ctx.sessions() as session:
                    current = await latest(session, project.id)
                    material, claim_map = await load(session, project.id)
                kept = (
                    {}
                    if current is None or not state["rewrite"]
                    else {s["id"]: s["content"] for s in current.sections}
                )
                sections, run.tokens, by_code = await write_sections(
                    ctx.llm, material, kept, state["rewrite"]
                )
                ctx.spent += run.tokens
                async with ctx.sessions() as session:
                    row = await save_version(
                        session, material, claim_map, sections, "generated", by_code=by_code
                    )
                run.output = {"version": row.version, "sections": len(sections)}
        except LLMError as exc:
            return {
                "stage_status": {"writer": "failed"},
                "notes": {"writer": f"The report could not be written. {exc}"},
            }
        await recorder.emit("report_created", version=row.version)
        return {"stage_status": {"writer": "completed"}, "rewrite": {}}

    async def reviewer(state: ResearchState) -> dict:
        cycles = state["review_cycles"] + 1
        if ctx.spent >= ctx.token_budget:
            return {
                "stage_status": {"reviewer": "completed"},
                "review_cycles": cycles,
                "review_result": {"approved": False, "issues": []},
                "budget_exhausted": True,
                "notes": {
                    "budget": "The token budget was used up, so the report was not reviewed."
                },
            }
        try:
            async with recorder.agent("reviewer") as run:
                async with ctx.sessions() as session:
                    row = await latest(session, project.id)
                    material, _ = await load(session, project.id, row.claim_map)
                    sections = {s["id"]: s["content"] for s in row.sections}
                    result, run.tokens = await review_report(ctx.llm, material, sections)
                    ctx.spent += run.tokens
                    row.review = result
                    await session.commit()
                run.output = {"approved": result["approved"], "issues": len(result["issues"])}
        except LLMError as exc:
            return {
                "stage_status": {"reviewer": "completed"},
                "review_cycles": cycles,
                "review_result": {"approved": False, "issues": []},
                "notes": {"reviewer": f"The report was not reviewed. {exc}"},
            }
        return {
            "stage_status": {"reviewer": "completed"},
            "review_cycles": cycles,
            "review_result": result,
        }

    async def prepare_revision(state: ResearchState) -> dict:
        """Sends each review issue to the earliest stage that can fix it."""
        issues = state["review_result"]["issues"]
        rewrite = {i["section"]: i["instruction"][:300] for i in issues if i["type"] == "writing"}
        roots = {
            i["section"].removeprefix("findings-")
            for i in issues
            if i["type"] == "missing_evidence" and i["section"].startswith("findings-")
        }
        stages = {"writer": "pending", "reviewer": "pending"}
        update_: dict = {"notes": {}}
        if roots and use_web and state["research_round"] < state["max_rounds"]:
            update_ |= {"unsupported_roots": sorted(roots), "evidence_sufficient": False}
        else:
            for i in issues:
                if i["type"] == "missing_evidence":
                    rewrite[i["section"]] = "Say clearly that the evidence does not answer this."
                    update_["notes"][f"gap {i['section']}"] = i["description"][:300]
        doubted = [i["section"] for i in issues if i["type"] == "verification"]
        if doubted:
            async with ctx.sessions() as session:
                row = await latest(session, project.id)
                texts = {s["id"]: s["content"] for s in row.sections}
                tokens = {t for sid in doubted for t in TOKEN.findall(texts.get(sid, ""))}
                ids = [uuid.UUID(row.claim_map[t]) for t in tokens if t in row.claim_map]
                tasks = set(
                    await session.scalars(
                        update(Claim)
                        .where(Claim.id.in_(ids))
                        .values(verification_status="unchecked", issues=[])
                        .returning(Claim.task_id)
                    )
                )
                await session.commit()
            keys = {t["key"] for t in state["tasks"] if uuid.UUID(t["id"]) in tasks}
            update_["checked_tasks"] = [k for k in state["checked_tasks"] if k not in keys]
            stages["fact_checker"] = "pending"
            rewrite |= {sid: "Rewrite using only claims that passed checking." for sid in doubted}
        # Changed findings change the synthesis too.
        if any(s.startswith("findings-") for s in rewrite) or roots:
            rewrite |= {s: rewrite.get(s, "") for s in SYNTHESIS}
        for key in roots:
            rewrite.setdefault(f"findings-{key}", "Use the new evidence.")
        return update_ | {"rewrite": rewrite or {"summary": ""}, "stage_status": stages}

    async def set_task(task_id: uuid.UUID, status: str, error: str | None = None) -> None:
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
                Send("researcher", t) for t in ready_tasks(state["tasks"], state["task_results"])
            ]
        return step

    graph = StateGraph(ResearchState)
    graph.add_node("supervisor", lambda state: {})
    graph.add_node("planner", planner)
    graph.add_node("researcher", researcher)
    graph.add_node("collect_results", collect_results)
    graph.add_edge(START, "supervisor")
    nodes = [documents, analyst, fact_checker, prepare_followup, writer, reviewer, prepare_revision]
    for node in nodes:
        graph.add_node(node.__name__, node)
        graph.add_edge(node.__name__, "supervisor")
    graph.add_conditional_edges(
        "supervisor", route, ["planner", "researcher", *(n.__name__ for n in nodes), END]
    )
    graph.add_edge("planner", "supervisor")
    graph.add_edge("researcher", "collect_results")
    graph.add_edge("collect_results", "supervisor")
    return graph.compile(checkpointer=checkpointer)


def initial_state(project: ResearchProject, stop_after: str | None = None) -> ResearchState:
    return {
        "stop_after": stop_after,
        "research_id": str(project.id),
        "user_query": project.query,
        "tasks": [],
        "stage_status": {},
        "task_results": {},
        "empty_tasks": [],
        "analyzed_tasks": [],
        "checked_tasks": [],
        "unsupported_roots": [],
        "research_round": 0,
        "max_rounds": MAX_ROUNDS[project.config["research_depth"]],
        "evidence_sufficient": False,
        "budget_exhausted": False,
        "notes": {},
        "rewrite": {},
        "review_result": {},
        "review_cycles": 0,
        "error": None,
    }
