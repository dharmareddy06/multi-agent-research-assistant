import uuid
from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


class TimeRange(BaseModel):
    from_: date | None = Field(None, alias="from")
    to: date | None = None

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.from_ and self.to and self.from_ > self.to:
            raise ValueError("time_range.from must not be after time_range.to")
        return self


class ResearchConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    research_depth: Literal["quick", "standard", "comprehensive"] = "standard"
    source_limit: int = Field(15, ge=1, le=50)
    source_types: list[
        Literal["government", "academic", "official", "news", "web", "community"]
    ] = Field(default_factory=list, max_length=6)
    time_range: TimeRange | None = None
    include_web: bool = True
    document_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)


class ResearchCreate(ResearchConfig):
    # NUL cannot be stored in PostgreSQL text columns.
    query: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=10, max_length=4000, pattern=r"^[^\x00]*$"
        ),
    ]

    @model_validator(mode="after")
    def has_sources(self) -> Self:
        if not self.include_web and not self.document_ids:
            raise ValueError("Choose web search, at least one document, or both")
        return self


class ResearchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    query: str
    config: dict
    status: str
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    has_report: bool = False
