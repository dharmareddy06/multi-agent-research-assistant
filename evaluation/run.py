"""Compares the single-agent baseline with the planned, parallel workflow.

Makes real Groq and Tavily calls. Run from the project folder:

    uv run --directory backend python ../evaluation/run.py --questions q01

Writes to TEST_DATABASE_URL, so saved research is not touched. Topic coverage is keyword
matching: it shows what was collected, not whether the sources are right.
"""

import argparse
import asyncio
import json
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.core.loop import new_event_loop
from app.database.models import (
    DEFAULT_USER_ID,
    AgentRun,
    ResearchProject,
    ResearchTask,
    Source,
    TaskSource,
)
from app.database.session import make_engine
from app.llm.factory import make_provider
from app.research.source_manager import AUTHORITY
from app.retrieval.embeddings import LocalEmbedder
from app.services.collection import collect_sources
from app.services.runner import ResearchRunner
from app.tools.base import SearchError
from app.tools.tavily import TavilyProvider


class Counting:
    """Counts successful requests and pages. Not billed credits."""

    name, configured = "tavily", True

    def __init__(self, inner):
        self.inner, self.searches, self.pages = inner, 0, 0

    async def search(self, *args, **kwargs):
        hits = await self.inner.search(*args, **kwargs)
        self.searches += 1
        return hits

    async def extract(self, urls):
        result = await self.inner.extract(urls)
        self.pages += len(result.pages)
        return result


async def evaluate(item, mode, sessions, llm, tavily, embedder):
    search = Counting(tavily)
    project = ResearchProject(
        id=uuid.uuid4(),
        user_id=DEFAULT_USER_ID,
        title=item["id"],
        query=item["query"],
        config={
            "research_depth": item["depth"],
            "source_limit": 15,
            "source_types": [],
            "time_range": None,
        },
    )
    async with sessions() as session:
        session.add(project)
        await session.commit()
    start, error, tasks, per_task, tokens = time.monotonic(), None, [], [], 0
    try:
        if mode == "baseline":
            await collect_sources(sessions, search, project)
        else:
            runner = ResearchRunner(
                sessions, llm, search, embedder, Settings().run_token_budget
            )
            await runner.start(project.id)
            await runner.wait(project.id)
    except SearchError as exc:
        error = f"{type(exc).__name__}: {exc}"
    seconds = time.monotonic() - start
    async with sessions() as session:
        sources = list(
            await session.scalars(select(Source).where(Source.project_id == project.id))
        )
        if mode != "baseline":
            row = await session.get(ResearchProject, project.id, populate_existing=True)
            error = error or row.error
            tasks = list(
                await session.scalars(
                    select(ResearchTask).where(ResearchTask.project_id == project.id)
                )
            )
            for t in tasks:
                links = await session.scalars(
                    select(TaskSource.source_id).where(TaskSource.task_id == t.id)
                )
                per_task.append(len(list(links)))
            tokens = sum(
                await session.scalars(
                    select(AgentRun.tokens_used).where(AgentRun.project_id == project.id)
                )
            )
        # Otherwise the next mode would reuse these pages from the 24-hour cache.
        await session.execute(delete(ResearchProject).where(ResearchProject.id == project.id))
        await session.commit()
    texts = [f"{s.title} {s.extracted_text}".lower() for s in sources]
    covered = [sum(any(w in t for w in group) for t in texts) for group in item["expected_topics"]]
    total = len(sources)
    return {
        "question": item["id"],
        "mode": mode,
        "error": error,
        "sources": total,
        "publishers": len({s.publisher for s in sources}),
        "high_authority": sum(AUTHORITY[s.source_type] == "high" for s in sources),
        "low_authority": sum(AUTHORITY[s.source_type] == "low" for s in sources),
        "topics_covered": f"{sum(c >= 2 for c in covered)}/{len(covered)}",
        "tasks": [t.search_query for t in tasks],
        "tasks_completed": sum(t.status == "completed" for t in tasks),
        "sources_per_task": per_task,
        "searches": search.searches,
        "pages_extracted": search.pages,
        "tokens": tokens,
        "seconds": round(seconds, 1),
    }


async def main(ids):
    settings = Settings()
    questions = json.loads((ROOT / "evaluation/datasets/questions.json").read_text("utf-8"))
    chosen = [q for q in questions if q["id"] in ids]
    if len(chosen) != len(set(ids)):
        sys.exit(f"Unknown question id. Available: {', '.join(q['id'] for q in questions)}")
    engine = make_engine(settings.test_database_url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    llm, tavily = make_provider(settings), TavilyProvider(settings)
    embedder = LocalEmbedder(settings)
    results = []
    try:
        for item in chosen:
            for mode in ("baseline", "parallel"):
                results.append(await evaluate(item, mode, sessions, llm, tavily, embedder))
                print(json.dumps(results[-1], indent=2, ensure_ascii=False))
    finally:
        await llm.close()
        await tavily.close()
        await engine.dispose()
    path = ROOT / f"evaluation/reports/{datetime.now(UTC):%Y%m%d-%H%M%S}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        json.dumps({"model": llm.model, "results": results}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print("Saved", path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--questions", nargs="+", default=["q01"])
    args = parser.parse_args()
    asyncio.run(main(args.questions), loop_factory=new_event_loop)
