"""Runs research, here (inline mode) or in a worker that the API hands jobs to.

A run is claimed by one process at a time (worker_id), which reports a heartbeat. LangGraph saves
the workflow after every step, so a run whose process stops is continued from its last step by
the next process that finds it: the API at startup in inline mode, or any worker.
"""

import asyncio
import logging
import os
import socket
import uuid
from datetime import UTC, datetime, timedelta

from langgraph.checkpoint.base import BaseCheckpointSaver
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import project_var, run_var
from app.database.models import AgentRun, ResearchEvent, ResearchProject, ResearchTask
from app.graph.workflow import RunContext, build_graph, initial_state
from app.llm.base import LLMProvider
from app.retrieval.embeddings import Embedder
from app.services.events import Recorder, Signal
from app.services.evidence import clear_evidence
from app.services.jobs import JobQueue
from app.tools.base import SearchProvider

log = logging.getLogger(__name__)

MAX_PARALLEL = 3  # researchers at once
HEARTBEAT_SECONDS = 10.0
STALE_SECONDS = 45.0  # a run whose process has been silent this long is taken over


class ResearchRunner:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        llm: LLMProvider,
        search: SearchProvider,
        embedder: Embedder,
        token_budget: int = 100_000,
        *,
        checkpointer: BaseCheckpointSaver | None = None,
        signal: Signal | None = None,
        queue: JobQueue | None = None,
        max_resumes: int = 2,
        heartbeat: float = HEARTBEAT_SECONDS,
    ):
        self._sessions, self._llm, self._search = sessions, llm, search
        self._embedder, self._token_budget = embedder, token_budget
        self._checkpointer = checkpointer
        # With a queue, this process (the API) hands runs to workers instead of running them.
        self._queue = queue
        self._max_resumes, self._heartbeat = max_resumes, heartbeat
        self.signal = signal or Signal()
        self.worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        self._running: dict[uuid.UUID, asyncio.Task] = {}
        self._lost: set[uuid.UUID] = set()  # runs another process took over
        self._stopping = False

    @property
    def active(self) -> int:
        return len(self._running)

    # ---- starting, resuming, cancelling

    async def start(self, project_id: uuid.UUID) -> bool:
        """False if it is already running. The status update is the lock."""
        now = datetime.now(UTC)
        async with self._sessions() as session:
            previous = await session.scalar(
                select(ResearchProject.run_id).where(ResearchProject.id == project_id)
            )
            claimed = await session.scalar(
                update(ResearchProject)
                .where(ResearchProject.id == project_id, ResearchProject.status != "running")
                .values(
                    status="running",
                    error=None,
                    started_at=now,
                    finished_at=None,
                    run_id=uuid.uuid4(),
                    worker_id=None,
                    heartbeat_at=now,
                    resume_count=0,
                )
                .returning(ResearchProject.id)
            )
            if claimed is None:
                return False
            # A new run replaces the last one's plan, activity, claims and report. Sources stay.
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
        await self._forget(previous)
        await self._dispatch(project_id)
        return True

    async def resume(self, project_id: uuid.UUID) -> bool:
        """Continues an interrupted run from its last saved step. False if it is not interrupted."""
        async with self._sessions() as session:
            claimed = await session.scalar(
                update(ResearchProject)
                .where(ResearchProject.id == project_id, ResearchProject.status == "interrupted")
                .values(
                    status="running",
                    error=None,
                    finished_at=None,
                    worker_id=None,
                    heartbeat_at=func.now(),
                    resume_count=0,
                )
                .returning(ResearchProject.id)
            )
            await session.commit()
        if claimed is None:
            return False
        await self._dispatch(project_id)
        return True

    async def _dispatch(self, project_id: uuid.UUID) -> None:
        if self._queue is None:
            await self.take(project_id)
            return
        try:
            await self._queue.push(project_id)
        except Exception as exc:
            await self._finish(project_id, "failed", str(exc), None)
            raise

    async def cancel(self, project_id: uuid.UUID) -> bool:
        if task := self._running.get(project_id):
            task.cancel()
            await asyncio.wait([task])
            return True
        # Waiting in the queue, or left behind by a stopped process: nobody is running it.
        async with self._sessions() as session:
            idle = await session.scalar(
                update(ResearchProject)
                .where(
                    ResearchProject.id == project_id,
                    ResearchProject.status == "running",
                    ResearchProject.worker_id.is_(None),
                )
                .values(status="cancelled", finished_at=func.now())
                .returning(ResearchProject.run_id)
            )
            await session.commit()
        if idle is not None:
            await self._finish(project_id, "cancelled", None, None, status_set=True, run_id=idle)
            return True
        if self._queue is None or not await self._is_running(project_id):
            return False
        await self._queue.cancel(project_id)
        for _ in range(40):  # the worker usually stops within a second
            await asyncio.sleep(0.5)
            if not await self._is_running(project_id):
                break
        return True

    async def cancel_local(self, project_id: uuid.UUID) -> None:
        """Called by a worker when the API publishes a cancel."""
        if task := self._running.get(project_id):
            task.cancel()

    async def _is_running(self, project_id: uuid.UUID) -> bool:
        async with self._sessions() as session:
            status = await session.scalar(
                select(ResearchProject.status).where(ResearchProject.id == project_id)
            )
        return status == "running"

    # ---- taking over runs

    async def take(self, project_id: uuid.UUID, stale_after: float = STALE_SECONDS) -> bool:
        """Claims the run and starts it here. False if another process holds it."""
        async with self._sessions() as session:
            project = await session.scalar(
                update(ResearchProject)
                .where(
                    ResearchProject.id == project_id,
                    ResearchProject.status == "running",
                    or_(
                        ResearchProject.worker_id.is_(None),
                        ResearchProject.heartbeat_at
                        < datetime.now(UTC) - timedelta(seconds=stale_after),
                    ),
                )
                .values(worker_id=self.worker_id, heartbeat_at=func.now())
                .returning(ResearchProject)
            )
            await session.commit()
        if project is None or project_id in self._running:
            return False
        self._lost.discard(project_id)
        entered = asyncio.Event()
        self._running[project_id] = asyncio.create_task(self._run(project, entered))
        # A task cancelled before its first step would never record how it ended.
        await entered.wait()
        return True

    async def recover(self, stale_after: float = STALE_SECONDS) -> list[uuid.UUID]:
        """Continues runs that lost their process: a crash, a restart or a sleeping laptop."""
        async with self._sessions() as session:
            orphans = list(
                await session.scalars(
                    select(ResearchProject.id).where(
                        ResearchProject.status == "running",
                        or_(
                            ResearchProject.worker_id.is_(None),
                            ResearchProject.heartbeat_at
                            < datetime.now(UTC) - timedelta(seconds=stale_after),
                        ),
                    )
                )
            )
        resumed = []
        for project_id in orphans:
            if project_id in self._running:
                continue
            async with self._sessions() as session:
                count = await session.scalar(
                    update(ResearchProject)
                    .where(ResearchProject.id == project_id, ResearchProject.status == "running")
                    .values(resume_count=ResearchProject.resume_count + 1)
                    .returning(ResearchProject.resume_count)
                )
                await session.commit()
            if count is None:
                continue
            if count > self._max_resumes:
                await self._interrupt(project_id, count - 1)
                continue
            if await self.take(project_id, stale_after):
                resumed.append(project_id)
        return resumed

    async def _interrupt(self, project_id: uuid.UUID, times: int) -> None:
        message = (
            f"This research stopped {times} times while running and was not continued again. "
            "Resume it when the problem is fixed."
        )
        async with self._sessions() as session:
            await _close_open(session, [project_id], "interrupted")
            await session.execute(
                update(ResearchProject)
                .where(ResearchProject.id == project_id)
                .values(status="interrupted", error=message, worker_id=None)
            )
            await session.commit()
        await Recorder(self._sessions, self.signal, project_id).emit(
            "research_interrupted", status="interrupted", error=message
        )

    async def wait(self, project_id: uuid.UUID) -> None:
        if task := self._running.get(project_id):
            await asyncio.wait([task])

    async def stop(self) -> None:
        """Stops every run here without ending it: another process continues it later."""
        self._stopping = True
        tasks = list(self._running.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks)

    # ---- running

    async def _run(self, project: ResearchProject, entered: asyncio.Event) -> None:
        entered.set()
        project_var.set(str(project.id))
        run_var.set(str(project.run_id))
        recorder = Recorder(
            self._sessions, self.signal, project.id, stopping=lambda: self._stopping
        )
        beat = asyncio.create_task(self._beat(project.id, asyncio.current_task()))
        result: tuple[str, str | None] | None = None
        try:
            result = await self._execute(project, recorder)
        except asyncio.CancelledError:
            if project.id in self._lost:
                result = None  # another process owns it now
            elif self._stopping:
                result = ("release", None)
            else:
                result = ("cancelled", None)
        except Exception:
            log.exception("research run failed")
            result = ("failed", "An unexpected error stopped this research.")
        finally:
            beat.cancel()
        if result is not None:
            status, error = result
            # Shielded so a second cancel cannot leave the project half recorded.
            done = asyncio.create_task(
                self._release(project.id)
                if status == "release"
                else self._finish(project.id, status, error, recorder, run_id=project.run_id)
            )
            while not done.done():
                try:
                    await asyncio.shield(done)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    log.exception("could not record the end of a run")
        self._running.pop(project.id, None)

    async def _beat(self, project_id: uuid.UUID, task: asyncio.Task) -> None:
        while True:
            await asyncio.sleep(self._heartbeat)
            try:
                async with self._sessions() as session:
                    held = await session.scalar(
                        update(ResearchProject)
                        .where(
                            ResearchProject.id == project_id,
                            ResearchProject.worker_id == self.worker_id,
                            ResearchProject.status == "running",
                        )
                        .values(heartbeat_at=func.now())
                        .returning(ResearchProject.id)
                    )
                    await session.commit()
            except (DBAPIError, OSError):
                log.warning("could not record a heartbeat")
                continue
            if held is None:
                # Cancelled elsewhere, or taken over after a long pause: stop without recording.
                self._lost.add(project_id)
                task.cancel()
                return

    async def _execute(
        self, project: ResearchProject, recorder: Recorder
    ) -> tuple[str, str | None]:
        async with self._sessions() as session:
            spent = await session.scalar(
                select(func.coalesce(func.sum(AgentRun.tokens_used), 0)).where(
                    AgentRun.project_id == project.id
                )
            )
        ctx = RunContext(
            self._sessions,
            self._llm,
            self._search,
            project,
            recorder,
            self._embedder,
            self._token_budget,
        )
        ctx.spent = spent  # tokens used before an interruption still count
        graph = build_graph(ctx, self._checkpointer)
        config = {
            "configurable": {"thread_id": str(project.run_id)},
            "max_concurrency": MAX_PARALLEL,
            "recursion_limit": 150,
        }
        saved = await graph.aget_state(config) if self._checkpointer else None
        if saved is not None and saved.next:
            await self._prepare_resume(project.id)
            await recorder.emit("research_resumed")
            log.info("resuming research")
            final = await graph.ainvoke(None, config)
        elif saved is not None and saved.values:
            final = saved.values  # finished, but stopped before the end was recorded
        else:
            log.info("starting research")
            final = await graph.ainvoke(initial_state(project), config)
        return outcome(final)

    async def _prepare_resume(self, project_id: uuid.UUID) -> None:
        """Steps cut off mid-way run again from their start, so their half-done rows go."""
        async with self._sessions() as session:
            await session.execute(
                update(AgentRun)
                .where(AgentRun.project_id == project_id, AgentRun.status == "running")
                .values(status="interrupted")
            )
            await session.execute(
                update(ResearchTask)
                .where(ResearchTask.project_id == project_id, ResearchTask.status == "running")
                .values(status="pending")
            )
            await session.commit()

    async def _release(self, project_id: uuid.UUID) -> None:
        async with self._sessions() as session:
            await session.execute(
                update(ResearchProject)
                .where(
                    ResearchProject.id == project_id,
                    ResearchProject.worker_id == self.worker_id,
                )
                .values(worker_id=None)
            )
            await session.execute(
                update(AgentRun)
                .where(AgentRun.project_id == project_id, AgentRun.status == "running")
                .values(status="interrupted")
            )
            await session.commit()
        log.info("released research for another process to continue")

    async def _finish(
        self,
        project_id: uuid.UUID,
        status: str,
        error: str | None,
        recorder: Recorder | None,
        *,
        status_set: bool = False,
        run_id: uuid.UUID | None = None,
    ) -> None:
        async with self._sessions() as session:
            await _close_open(session, [project_id])
            if not status_set:
                await session.execute(
                    update(ResearchProject)
                    .where(ResearchProject.id == project_id)
                    .values(status=status, error=error, finished_at=func.now(), worker_id=None)
                )
            await session.commit()
        kind = {"researched": "completed", "completed_with_limitations": "completed"}.get(
            status, status
        )
        recorder = recorder or Recorder(self._sessions, self.signal, project_id)
        await recorder.emit(f"research_{kind}", status=status, error=error)
        await self._forget(run_id)

    async def _forget(self, run_id: uuid.UUID | None) -> None:
        """A finished run needs no saved steps."""
        if self._checkpointer is None or run_id is None:
            return
        try:
            await self._checkpointer.adelete_thread(str(run_id))
        except Exception:
            log.warning("could not delete saved steps", exc_info=True)


def outcome(final: dict) -> tuple[str, str | None]:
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


async def _close_open(
    session: AsyncSession, project_ids: list[uuid.UUID], status: str = "cancelled"
) -> None:
    for model, open_ in ((ResearchTask, ("pending", "running")), (AgentRun, ("running",))):
        await session.execute(
            update(model)
            .where(model.project_id.in_(project_ids), model.status.in_(open_))
            .values(status=status)
        )
