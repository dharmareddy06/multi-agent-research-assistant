"""JSON logs. Every line written during a run carries its project, run and agent."""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

project_var: ContextVar[str | None] = ContextVar("project_id", default=None)
run_var: ContextVar[str | None] = ContextVar("run_id", default=None)
agent_var: ContextVar[str | None] = ContextVar("agent", default=None)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, var in (("project_id", project_var), ("run_id", run_var), ("agent", agent_var)):
            if (value := var.get()) is not None:
                entry[key] = value
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    """For the API and worker processes. Tests keep pytest's own logging."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers[:] = []
        logger.propagate = True
    # Third-party request logs would print every model and search call.
    for name in ("httpx", "httpcore", "groq"):
        logging.getLogger(name).setLevel(logging.WARNING)
