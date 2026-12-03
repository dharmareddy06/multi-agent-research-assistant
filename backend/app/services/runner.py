import asyncio
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import (
    DEFAULT_USER_ID,
    AgentRun,
    ResearchEvent,
    ResearchProject,
    ResearchTask,
)
from app.graph.workflow import RunContext, build_graph, initial_state
from app.llm.base import LLMProvider
from app.retrieval.embeddings import Embedder
from app.services.events import Recorder, Signal
from app.services.evidence import clear_evidence
from app.tools.base import SearchProvider

log = logging.getLogger(__name__)

MAX_PARALLEL = 3  # researchers at once
INTERRUPTED = "The API stopped during this research. Start it again."


class ResearchRunner:
    """Runs research in this process. Phase 6 moves this to a worker that can resume."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        llm: LLMProvider,
        search: SearchProvider,
        embedder: Embedder,
        token_budget: int = 100_000,
    ):
        self._sessions, self._llm, self._search = sessions, llm, search
        self._embedder, self._token_budget = embedder, token_budget
        self.signal = Signal()
        self._running: dict[uuid.UUID, asyncio.Task] = {}
        self._stopping = False

    async def recover(self) -> None:
        """Marks runs left over from a process that died."""
        async with self._sessions() as session:
            ids = list(
                await session.scalars(
                    update(ResearchProject)
                    .where(ResearchProject.status == "running")
                    .values(status="failed", error=INTERRUPTED, finished_at=datetime.now(UTC))
                    .returning(ResearchProject.id)
                )
            )
            await _close_open(session, ids)
            for project_id in ids:
                session.add(
                    ResearchEvent(
                        project_id=project_id,
                        event_type="research_failed",
                        payload={"error": INTERRUPTED},
                    )
                )
            await session.commit()

    async def start(self, project_id: uuid.UUID) -> bool:
        """False if it is already running. The status update is the lock."""
        async with self._sessions() as session:
            claimed = await session.scalar(
                update(ResearchProject)
                .where(
                    ResearchProject.id == project_id,
                    ResearchProject.user_id == DEFAULT_USER_ID,
                    ResearchProject.status != "running",
                )
                .values(
                    status="running", error=None, started_at=datetime.now(UTC), finished_at=None
                )
                .returning(ResearchProject.id)
            )
            if claimed is None:
                return False
            # A new run replaces the last one's plan, activity and claims. Sources are kept.
            await clear_evidence(session, project_id)
            for model in (AgentRun, ResearchTask, ResearchEvent):
                await session.execute(delete(model).where(model.project_id == project_id))
            session.add(
                ResearchEvent(
                    project_id=project_id,
                    event_type="research_started",
                    payload={"research_id": str(project_id)},
                )
            )
            await session.commit()
            project = await session.get(ResearchProject, project_id, populate_existing=True)
        entered = asyncio.Event()
        self._running[project_id] = asyncio.create_task(self._run(project, entered))
        # A task cancelled before its first step would never record how it ended.
        await entered.wait()
        return True

    async def cancel(self, project_id: uuid.UUID) -> bool:
        task = self._running.get(project_id)
        if task is None or not task.cancel():
            return False
        await asyncio.wait([task])
        return True

    async def wait(self, project_id: uuid.UUID) -> None:
        if task := self._running.get(project_id):
            await asyncio.wait([task])

    async def stop(self) -> None:
        self._stopping = True
        tasks = list(self._running.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks)

    async def _run(self, project: ResearchProject, entered: asyncio.Event) -> None:
        entered.set()
        recorder = Recorder(self._sessions, self.signal, project.id)
        try:
            status, error = await self._execute(project, recorder)
        except asyncio.CancelledError:
            status, error = ("failed", INTERRUPTED) if self._stopping else ("cancelled", None)
        except Exception:
            log.exception("research run failed")
            status, error = "failed", "An unexpected error stopped this research."
        # Shielded so a second cancel cannot leave the project marked as running.
        finish = asyncio.create_task(self._finish(project.id, status, error, recorder))
        while not finish.done():
            try:
                await asyncio.shield(finish)
            except asyncio.CancelledError:
                continue
            except Exception:
                log.exception("could not record the end of a run")
        self._running.pop(project.id, None)

    async def _execute(
        self, project: ResearchProject, recorder: Recorder
    ) -> tuple[str, str | None]:
        ctx = RunContext(
            self._sessions,
            self._llm,
            self._search,
            project,
            recorder,
            self._embedder,
            self._token_budget,
        )
        final = await build_graph(ctx).ainvoke(
            initial_state(project), {"max_concurrency": MAX_PARALLEL, "recursion_limit": 120}
        )
        if any(s == "failed" for k, s in final["stage_status"].items() if k != "writer"):
            return "failed", final["error"]
        unfinished = sum(r["status"] != "completed" for r in final["task_results"].values())
        total, notes = len(final["tasks"]), []
        planned = len({t["root"] for t in final["tasks"]})
        if unfinished:
            notes.append(f"{unfinished} of {total} research tasks did not complete.")
        if empty := len(final["empty_tasks"]):
            notes.append(f"{empty} of {planned} research tasks found no usable sources.")
        if missing := len(final["unsupported_roots"]):
            notes.append(f"{missing} of {planned} research questions have no supported answer.")
        notes += final["notes"].values()
        error = " ".join(notes) or None
        if final["stage_status"].get("writer") != "completed":
            return "researched", error
        if final["review_result"].get("approved") and not error:
            return "completed", None
        if not final["review_result"].get("approved"):
            error = " ".join([*notes, "The report did not pass review."])
        return "completed_with_limitations", error

    async def _finish(self, project_id, status, error, recorder: Recorder) -> None:
        async with self._sessions() as session:
            await _close_open(session, [project_id])
            await session.execute(
                update(ResearchProject)
                .where(ResearchProject.id == project_id)
                .values(status=status, error=error, finished_at=datetime.now(UTC))
            )
            await session.commit()
        kind = {"researched": "completed", "completed_with_limitations": "completed"}.get(
            status, status
        )
        await recorder.emit(f"research_{kind}", status=status, error=error)


async def _close_open(session: AsyncSession, project_ids: list[uuid.UUID]) -> None:
    for model, open_ in ((ResearchTask, ("pending", "running")), (AgentRun, ("running",))):
        await session.execute(
            update(model)
            .where(model.project_id.in_(project_ids), model.status.in_(open_))
            .values(status="cancelled")
        )
