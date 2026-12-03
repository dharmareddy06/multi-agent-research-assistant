import asyncio
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func
from sqlalchemy import select as sql_select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import ResearchProject, Source
from app.research.source_manager import (
    MIN_TEXT,
    clean_markdown,
    clean_text,
    content_hash,
    select,
)
from app.schemas.research import TimeRange
from app.tools.base import Extraction, SearchError, SearchProvider, Topic

MAX_PAGES_PER_TASK = 10
CACHE_AGE = timedelta(hours=24)
DEPTH_CAP = {"quick": 5, "standard": 15, "comprehensive": 50}


@dataclass
class CollectionResult:
    found: int = 0
    saved: int = 0
    reused: int = 0
    duplicates: int = 0
    failed: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Canonical URLs relevant to the query, whether saved now, earlier or by another task.
    pages: list[str] = field(default_factory=list)

    def public(self) -> dict:
        return {k: v for k, v in asdict(self).items() if k != "pages"}


def run_limit(config: dict) -> int:
    return min(config["source_limit"], DEPTH_CAP[config["research_depth"]])


async def source_room(sessions: async_sessionmaker[AsyncSession], project: ResearchProject) -> int:
    async with sessions() as session:
        saved = await session.scalar(
            sql_select(func.count())
            .select_from(Source)
            .where(Source.project_id == project.id, Source.url.is_not(None))
        )
    return max(run_limit(project.config) - saved, 0)


async def collect_sources(
    sessions: async_sessionmaker[AsyncSession],
    search: SearchProvider,
    project: ResearchProject,
    *,
    query: str | None = None,
    topics: tuple[Topic, ...] | None = None,
    limit: int | None = None,
    claimed: set[str] | None = None,
) -> CollectionResult:
    """With no options, searches the question itself: the single-agent baseline.

    `claimed` is shared by parallel tasks so that no page is fetched twice.
    """
    config = project.config
    depth = config["research_depth"]
    time_range = TimeRange.model_validate(config.get("time_range") or {})
    result = CollectionResult()

    async with sessions() as session:
        known = set(
            await session.scalars(
                sql_select(Source.canonical_url).where(
                    Source.project_id == project.id, Source.url.is_not(None)
                )
            )
        )
    room = await source_room(sessions, project) if limit is None else limit
    if room <= 0 and limit is None:
        result.warnings.append("This question already has its maximum number of sources.")
        return result

    # No database connection is held during network calls.
    topics = topics or (("general",) if depth == "quick" else ("general", "news"))
    # Ask for spares: some pages will be duplicates or fail to extract.
    outcomes = await asyncio.gather(
        *(
            search.search(
                query or project.query, topic=t, limit=20, start=time_range.from_, end=time_range.to
            )
            for t in topics
        ),
        return_exceptions=True,
    )
    hits = []
    errors = []
    for topic, outcome in zip(topics, outcomes, strict=True):
        if isinstance(outcome, SearchError):
            errors.append(outcome)
            result.warnings.append(f"The {topic} search failed: {outcome}")
        elif isinstance(outcome, BaseException):
            raise outcome
        else:
            hits += outcome
    if len(errors) == len(topics):
        raise errors[0]
    result.found = len(hits)

    ranked = select(
        hits,
        known=set(),
        allowed_types=set(config.get("source_types") or []),
        start=time_range.from_,
        end=time_range.to,
    )
    claimed = set() if claimed is None else claimed
    fresh = [c for c in ranked if c.canonical not in known and c.canonical not in claimed][:room]
    claimed.update(c.canonical for c in fresh)  # no await since the check above
    chosen = {c.canonical for c in fresh}
    result.pages = [
        c.canonical for c in ranked[:MAX_PAGES_PER_TASK] if c.canonical not in chosen
    ] + sorted(chosen)
    candidates = fresh

    async with sessions() as session:
        cached = {
            row.canonical_url: row
            for row in await session.scalars(
                sql_select(Source)
                .join(ResearchProject)
                .where(
                    # Pages are reused only within one account.
                    ResearchProject.user_id == project.user_id,
                    Source.canonical_url.in_([c.canonical for c in candidates]),
                    Source.retrieved_at > datetime.now(UTC) - CACHE_AGE,
                )
                .order_by(Source.retrieved_at)
            )
        }
    urls = [c.hit.url for c in candidates if c.canonical not in cached]
    try:
        extraction = await search.extract(urls) if urls else Extraction()
    except SearchError as exc:
        if not cached:
            raise
        extraction = Extraction()
        result.warnings.append(f"Page extraction failed: {exc}")

    now = datetime.now(UTC)
    rows = []
    for candidate in candidates:
        hit, old = candidate.hit, cached.get(candidate.canonical)
        published: date | None
        if old:
            text, published = old.extracted_text, hit.published_at or old.published_at
        else:
            text = clean_markdown(clean_text(extraction.pages.get(hit.url, "")))
            published = hit.published_at or extraction.dates.get(hit.url)
        if len(text) < MIN_TEXT:
            result.failed.append({"url": hit.url, "reason": "No readable text could be extracted."})
            continue
        if published and (
            (time_range.from_ and published < time_range.from_)
            or (time_range.to and published > time_range.to)
        ):
            result.failed.append({"url": hit.url, "reason": "Published outside the date range."})
            continue
        row = {
            "id": uuid.uuid4(),
            "project_id": project.id,
            "url": hit.url,
            "canonical_url": candidate.canonical,
            "title": clean_text(hit.title)[:500] or hit.url,
            "publisher": candidate.publisher,
            "published_at": published,
            # A reused page keeps the time it was really fetched.
            "retrieved_at": old.retrieved_at if old else now,
            "source_type": candidate.source_type,
            "relevance_score": hit.score,
            "snippet": clean_text(hit.snippet)[:2000],
            "extracted_text": text,
            "content_hash": content_hash(text),
        }
        rows.append((row, old is not None))

    async with sessions() as session:
        for row, reused in rows:
            # Covers the same URL and the same text under another URL.
            inserted = await session.scalar(
                insert(Source).values(row).on_conflict_do_nothing().returning(Source.id)
            )
            if inserted is None:
                result.duplicates += 1
            else:
                result.saved += 1
                result.reused += reused
        await session.commit()
    return result
