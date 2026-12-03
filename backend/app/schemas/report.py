import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SectionDraft(BaseModel):
    text: str


class SynthesisDraft(BaseModel):
    summary: str
    background: str
    comparative: str
    outlook: str
    conclusion: str


class ReviewIssue(BaseModel):
    type: Literal["writing", "verification", "missing_evidence"]
    section: str
    description: str
    instruction: str


class ReviewDraft(BaseModel):
    approved: bool
    issues: list[ReviewIssue]


class SectionOut(BaseModel):
    id: str
    heading: str
    level: int
    editable: bool
    content: str  # with [C1] tokens: what an editor changes
    display: str  # markdown with numbered reference links


class ReferenceOut(BaseModel):
    number: int
    source_id: uuid.UUID
    title: str
    publisher: str
    url: str | None
    published_at: str | None
    retrieved_at: datetime
    pages: list[int]


class ClaimRef(BaseModel):
    token: str
    statement: str
    status: str


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version: int
    versions: int
    origin: str
    created_at: datetime
    review: dict | None
    sections: list[SectionOut]
    references: list[ReferenceOut]
    claims: list[ClaimRef]


class SectionEdit(BaseModel):
    content: str = Field(max_length=8000)


class SectionRegenerate(BaseModel):
    instruction: str = Field("", max_length=500)
