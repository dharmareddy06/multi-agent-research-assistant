import logging
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api import (
    agents,
    auth,
    conversation,
    documents,
    evidence,
    metrics,
    reports,
    research,
    sources,
    system,
)
from app.api.auth import LoginLimiter
from app.core.config import Settings, get_settings
from app.database.session import make_engine
from app.graph.checkpoint import open_checkpointer
from app.llm.base import LLMProvider
from app.llm.factory import make_provider
from app.retrieval.embeddings import Embedder, LocalEmbedder
from app.services.events import Signal
from app.services.jobs import JobQueue, RedisSignal
from app.services.runner import ResearchRunner
from app.tools.base import SearchProvider
from app.tools.cache import CachedSearch
from app.tools.tavily import TavilyProvider

log = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    llm: LLMProvider | None = None,
    search: SearchProvider | None = None,
    embedder: Embedder | None = None,
) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.login_limiter = LoginLimiter()
        app.state.engine = make_engine(settings.database_url)
        app.state.sessions = async_sessionmaker(app.state.engine, expire_on_commit=False)
        app.state.llm = llm or make_provider(settings)
        app.state.embedder = embedder or LocalEmbedder(settings)
        redis = Redis.from_url(settings.redis_url) if settings.redis_url else None
        app.state.search = search or TavilyProvider(settings)
        if redis is not None and search is None and settings.search_cache_hours > 0:
            app.state.search = CachedSearch(app.state.search, redis, settings.search_cache_hours)
        worker_mode = settings.job_mode == "worker"
        if worker_mode and redis is None:
            raise RuntimeError("JOB_MODE=worker needs REDIS_URL.")
        signal = RedisSignal(redis) if worker_mode else Signal()
        stack = AsyncExitStack()
        checkpointer = None
        try:
            checkpointer = await stack.enter_async_context(open_checkpointer(settings.database_url))
        except Exception:
            log.warning("database unavailable at startup: runs cannot resume", exc_info=True)
        app.state.runner = ResearchRunner(
            app.state.sessions,
            app.state.llm,
            app.state.search,
            app.state.embedder,
            settings.run_token_budget,
            checkpointer=checkpointer,
            signal=signal,
            queue=JobQueue(redis) if worker_mode else None,
            max_resumes=settings.max_resumes,
        )
        if worker_mode:
            await signal.start()  # workers run research; this process only listens
        else:
            try:
                # Nothing else runs research in inline mode, so every running one is ours.
                await app.state.runner.recover(stale_after=0)
            except (DBAPIError, OSError):
                log.warning("database unavailable at startup")
        yield
        await app.state.runner.stop()
        if worker_mode:
            await signal.stop()
        await stack.aclose()
        if redis is not None:
            await redis.aclose()
        await app.state.search.close()
        await app.state.llm.close()
        await app.state.engine.dispose()

    app = FastAPI(title="ResearchPilot AI", lifespan=lifespan)

    @app.middleware("http")
    async def reject_foreign_origins(request: Request, call_next):
        # CORS alone does not stop another website from sending side-effecting requests.
        origin = request.headers.get("origin")
        if (
            request.method not in ("GET", "HEAD", "OPTIONS")
            and origin is not None
            and origin != settings.frontend_origin
        ):
            return JSONResponse({"detail": "Origin not allowed."}, 403)
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_origin],
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
        allow_credentials=True,  # the session cookie
    )
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )

    @app.exception_handler(DBAPIError)
    async def database_error(request: Request, exc: DBAPIError):
        return JSONResponse(
            {"detail": "The database is unavailable. Check that it is running and migrated."}, 503
        )

    app.include_router(auth.router)
    app.include_router(research.router)
    app.include_router(documents.router)
    app.include_router(evidence.router)
    app.include_router(reports.router)
    app.include_router(agents.router)
    app.include_router(sources.router)
    app.include_router(conversation.router)
    app.include_router(metrics.router)
    app.include_router(system.router)
    return app


app = create_app()
