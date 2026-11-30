import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, computed_field

from app.research.source_manager import AUTHORITY


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    url: str
    title: str
    publisher: str
    author: str | None
    published_at: date | None
    retrieved_at: datetime
    source_type: str
    relevance_score: float
    snippet: str

    @computed_field
    @property
    def authority(self) -> Literal["high", "medium", "low"]:
        return AUTHORITY[self.source_type]


class SourceDetail(SourceOut):
    extracted_text: str


class CollectionFailure(BaseModel):
    url: str
    reason: str


class CollectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    found: int
    saved: int
    reused: int
    duplicates: int
    failed: list[CollectionFailure]
    warnings: list[str]
