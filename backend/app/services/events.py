import asyncio
import time
import uuid
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import agent_var
from app.database.models import AgentRun, ResearchEvent
from app.llm import stats
from app.llm.base import LLMError
from app.tools.base import SearchError

TERMINAL = (
    "research_completed",
    "research_failed",
    "research_cancelled",
    "research_interrupted",
)


class Signal:
    """Wakes the live streams of one process. The database holds the events themselves."""

    def __init__(self):
        self._waiters: dict[uuid.UUID, set[asyncio.Event]] = {}

    @asynccontextmanager
    async def subscribe(self, project_id: uuid.UUID):
        event = asyncio.Event()
        self._waiters.setdefault(project_id, set()).add(event)
        try:
            yield event
        finally:
            group = self._waiters[project_id]
            group.discard(event)
            if not group:
                del self._waiters[project_id]

    async def wake(self, project_id: uuid.UUID) -> None:
        for event in self._waiters.get(project_id, ()):
            event.set()


@dataclass
class RunRecord:
    output: dict | None = None
    tokens: int = 0


class Recorder:
    """Saves one run's events and agent activity, in order."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        signal: Signal,
        project_id: uuid.UUID,
        stopping: Callable[[], bool] = lambda: False,
    ):
        # True while the process shuts down: a step cut off then was interrupted, not cancelled.
        self._stopping = stopping
        self._sessions = sessions
        self._signal = signal
        self._project_id = project_id
        # Ids are assigned before commit. Without this, a reader could see 6 before 5 and skip 5.
        self._lock = asyncio.Lock()

    async def emit(self, event_type: str, **payload) -> None:
        async with self._lock, self._sessions() as session:
            session.add(
                ResearchEvent(project_id=self._project_id, event_type=event_type, payload=payload)
            )
            await session.commit()
        await self._signal.wake(self._project_id)

    @asynccontextmanager
    async def agent(self, name: str, task_id: uuid.UUID | None = None, task: str | None = None):
        run_id, start = uuid.uuid4(), time.monotonic()
        async with self._sessions() as session:
            session.add(
                AgentRun(
                    id=run_id,
                    project_id=self._project_id,
                    task_id=task_id,
                    agent_name=name,
                    status="running",
                    started_at=datetime.now(UTC),
                )
            )
            await session.commit()
        payload = {"agent": name}
        if task_id:
            payload |= {"task_id": str(task_id), "task": task}
        await self.emit("agent_started", **payload)
        record = RunRecord()
        status, error = "completed", None
        agent_token, stats_token = agent_var.set(name), stats.current.set({})
        try:
            yield record
        except (LLMError, SearchError) as exc:
            status, error = "failed", str(exc)
            raise
        except asyncio.CancelledError:
            status = "interrupted" if self._stopping() else "cancelled"
            raise
        except Exception:
            status, error = "failed", "Unexpected error."
            raise
        finally:
            calls = stats.current.get()
            stats.current.reset(stats_token)
            agent_var.reset(agent_token)
            if calls:
                record.output = {**(record.output or {}), "llm": calls}
            async with self._sessions() as session:
                await session.execute(
                    update(AgentRun)
                    .where(AgentRun.id == run_id)
                    .values(
                        status=status,
                        error=error,
                        output=record.output,
                        tokens_used=record.tokens,
                        execution_time=time.monotonic() - start,
                    )
                )
                await session.commit()
            if status != "cancelled":
                await self.emit(f"agent_{status}", **payload)
