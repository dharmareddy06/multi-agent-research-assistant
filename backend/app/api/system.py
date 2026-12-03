import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import current_user
from app.llm.base import LLMError

router = APIRouter(prefix="/api/system", tags=["system"], dependencies=[Depends(current_user)])
log = logging.getLogger(__name__)


class LLMCheck(BaseModel):
    ok: bool = Field(description="Always true")
    word: Literal["ready"]


@router.get("/status")
async def status(request: Request):
    state = request.app.state
    database: dict = {"ok": False, "pgvector": None}
    try:
        async with state.engine.connect() as connection:
            database["pgvector"] = await connection.scalar(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            )
            # Fails if migrations have not been applied.
            await connection.execute(text("SELECT 1 FROM research_projects LIMIT 1"))
            database["ok"] = database["pgvector"] is not None
    except (SQLAlchemyError, OSError) as exc:
        log.warning("database check failed: %s", type(getattr(exc, "orig", None) or exc).__name__)
    return {
        "api": {"ok": True},
        "database": database,
        "search": {"provider": state.search.name, "configured": state.search.configured},
        "llm": {
            "provider": state.llm.name,
            "model": state.llm.model,
            "configured": state.llm.configured,
        },
    }


@router.post("/llm-test")
async def llm_test(request: Request):
    """Makes one small real call to the configured provider."""
    try:
        result = await request.app.state.llm.generate(
            system="You are a connectivity check. Return structured output only.",
            prompt='Set ok to true and word to "ready".',
            schema=LLMCheck,
        )
    except LLMError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {
        "ok": result.data.ok,
        "model": result.model,
        "input_tokens": result.input_tokens,
        "output_tokens": result.output_tokens,
    }
