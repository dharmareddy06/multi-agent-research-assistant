"""Deterministic routing. Reads state, never writes it."""

from app.graph.state import ResearchState

DONE = ("completed", "failed", "skipped")
MAX_REVIEW_CYCLES = 2


def ready_tasks(tasks: list[dict], results: dict[str, dict]) -> list[dict]:
    """Unfinished tasks whose dependencies all completed."""
    return [
        t
        for t in tasks
        if t["key"] not in results
        and all(results.get(d, {}).get("status") == "completed" for d in t["depends_on"])
    ]


def blocked_tasks(tasks: list[dict], results: dict[str, dict]) -> list[dict]:
    """Unfinished tasks that can never run, including through a chain of dependencies."""
    bad = {key for key, r in results.items() if r["status"] in ("failed", "skipped")}
    blocked: dict[str, dict] = {}
    changed = True
    while changed:
        changed = False
        for t in tasks:
            if t["key"] not in results and t["key"] not in blocked and bad & set(t["depends_on"]):
                blocked[t["key"]] = t
                bad.add(t["key"])
                changed = True
    return list(blocked.values())


STAGES = ("planner", "researchers", "documents", "analyst", "fact_checker")


def supervisor(state: ResearchState) -> str:
    stages = state["stage_status"]
    # Evaluation runs part of the workflow to compare it with simpler designs.
    if (stop := state.get("stop_after")) and stages.get(stop) == "completed":
        return "finish"
    if state["budget_exhausted"]:
        # The report is the point of the run, so it is still written, but not reviewed.
        return "writer" if stages.get("writer", "pending") == "pending" else "finish"
    for stage in STAGES:
        status = stages.get(stage, "pending")
        if status == "failed":
            return "finish"
        if status == "pending":
            return stage
    if not state["evidence_sufficient"] and state["research_round"] < state["max_rounds"]:
        return "prepare_followup"
    for stage in ("writer", "reviewer"):
        status = stages.get(stage, "pending")
        if status == "failed":
            return "finish"
        if status == "pending":
            return stage
    review = state["review_result"]
    if review.get("approved") or state["review_cycles"] >= MAX_REVIEW_CYCLES:
        return "finish"
    return "prepare_revision"
