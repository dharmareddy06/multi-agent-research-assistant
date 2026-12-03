"""Counts language model calls, retries and waits for the agent currently running."""

from contextvars import ContextVar

current: ContextVar[dict | None] = ContextVar("llm_stats", default=None)


def record(name: str, amount: float = 1) -> None:
    stats = current.get()
    if stats is not None:
        stats[name] = round(stats.get(name, 0) + amount, 2)
