import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    key: str
    task_name: str
    question: str
    search_query: str
    priority: str
    expected_evidence: list[str]
    depends_on: list[str]
    assigned_agent: str
    status: str
    round: int
    error: str | None
    sources: int = 0


class AgentRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    task_id: uuid.UUID | None
    agent_name: str
    status: str
    output: dict | None
    error: str | None
    tokens_used: int
    started_at: datetime
    execution_time: float | None


class ActivityOut(BaseModel):
    status: str
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    tasks_completed: int
    tasks_total: int | None
    tasks: list[TaskOut]
    runs: list[AgentRunOut]
