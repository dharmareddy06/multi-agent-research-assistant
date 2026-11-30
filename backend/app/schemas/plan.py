from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, Field, model_validator

SourceType = Literal["government", "academic", "official", "news", "community", "web"]


def _clean(value: str) -> str:
    value = " ".join(value.replace("\x00", "").split())
    if not value:
        raise ValueError("must not be blank")
    return value


Text = Annotated[str, AfterValidator(_clean)]


class Objective(BaseModel):
    id: Text = Field(max_length=40)
    topic: Text = Field(max_length=200)
    question: Text = Field(max_length=600)
    search_query: Text = Field(max_length=300)
    priority: Literal["high", "medium", "low"]
    expected_evidence: list[Text] = Field(max_length=8)
    source_types: list[SourceType] = Field(max_length=6)
    depends_on: list[Text] = Field(max_length=8)


class ResearchPlan(BaseModel):
    topic: Text = Field(max_length=300)
    objectives: list[Objective] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        ids = [o.id for o in self.objectives]
        if len(set(ids)) != len(ids):
            raise ValueError("objective ids must be unique")
        queries = [o.search_query.casefold() for o in self.objectives]
        if len(set(queries)) != len(queries):
            raise ValueError("search queries must not repeat")
        for o in self.objectives:
            if unknown := set(o.depends_on) - set(ids):
                raise ValueError(f"{o.id} depends on unknown objectives: {sorted(unknown)}")
        waiting = {o.id: set(o.depends_on) for o in self.objectives}
        while waiting:
            ready = {i for i, deps in waiting.items() if not deps}
            if not ready:
                raise ValueError("objective dependencies form a cycle")
            waiting = {i: deps - ready for i, deps in waiting.items() if i not in ready}
        return self
