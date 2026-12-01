import uuid

from pydantic import BaseModel


class EvidenceOut(BaseModel):
    id: uuid.UUID
    stance: str
    passage: str
    start_offset: int
    end_offset: int
    page_number: int | None
    source_id: uuid.UUID
    source_title: str
    publisher: str
    url: str | None


class ClaimOut(BaseModel):
    id: uuid.UUID
    statement: str
    kind: str
    verification_status: str
    issues: list[str]
    evidence: list[EvidenceOut]


class TaskEvidenceOut(BaseModel):
    task_id: uuid.UUID
    task_name: str
    question: str
    round: int
    contradictions: list[str]
    gaps: list[str]
    claims: list[ClaimOut]
