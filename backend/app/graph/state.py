from typing import Annotated, TypedDict


def merge_by_id(left: dict, right: dict) -> dict:
    return {**left, **right}


class ResearchState(TypedDict):
    """References only. Page text stays in the database."""

    research_id: str
    user_query: str
    tasks: list[dict]
    stage_status: Annotated[dict[str, str], merge_by_id]
    task_results: Annotated[dict[str, dict], merge_by_id]
    empty_tasks: list[str]  # completed, but found no usable source
    checked_tasks: list[str]  # keys the fact checker has finished
    analyzed_tasks: list[str]
    unsupported_roots: list[str]  # original tasks that have no checked evidence
    research_round: int
    max_rounds: int
    evidence_sufficient: bool
    budget_exhausted: bool
    notes: Annotated[dict[str, str], merge_by_id]  # limitations to disclose
    rewrite: dict[str, str]  # report sections to write again, with instructions; empty: all
    review_result: dict
    review_cycles: int
    stop_after: str | None  # evaluation only: end after this stage
    error: str | None
