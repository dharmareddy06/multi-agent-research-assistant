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
    error: str | None
