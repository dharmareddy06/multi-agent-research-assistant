"""What the agents return. Limits are applied in code: rejecting a long list would waste a call."""

from typing import Literal

from pydantic import BaseModel


class Quote(BaseModel):
    passage: str
    quote: str


class ClaimDraft(BaseModel):
    statement: str
    kind: Literal["fact", "opinion", "prediction"]
    evidence: list[Quote]


class Analysis(BaseModel):
    claims: list[ClaimDraft]
    contradictions: list[str]
    gaps: list[str]


class Assessment(BaseModel):
    passage: str
    stance: Literal["supports", "contradicts", "context", "irrelevant"]
    quote: str


class ClaimCheck(BaseModel):
    claim_id: str
    assessments: list[Assessment]
    overstated: bool
    issues: list[str]


class FactCheck(BaseModel):
    results: list[ClaimCheck]


class FollowupQuery(BaseModel):
    task: str
    search_query: str


class FollowupPlan(BaseModel):
    queries: list[FollowupQuery]
