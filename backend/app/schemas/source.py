import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, computed_field

from app.research.source_manager import AUTHORITY


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    url: str | None
    document_id: uuid.UUID | None
    title: str
    publisher: str
    author: str | None
    published_at: date | None
    retrieved_at: datetime
    source_type: str
    relevance_score: float | None
    snippet: str

    @computed_field
    @property
    def authority(self) -> Literal["high", "medium", "low"]:
        return AUTHORITY[self.source_type]


class SourceDetail(SourceOut):
    extracted_text: str
