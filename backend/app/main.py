import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api import agents, documents, evidence, reports, research, sources, system
from app.core.config import Settings, get_settings
from app.database.session import make_engine
from app.llm.base import LLMProvider
from app.llm.factory import make_provider
from app.retrieval.embeddings import Embedder, LocalEmbedder
from app.services.runner import ResearchRunner
from app.tools.base import SearchProvider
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
        app.state.engine = make_engine(settings.database_url)
        app.state.sessions = async_sessionmaker(app.state.engine, expire_on_commit=False)
        app.state.llm = llm or make_provider(settings)
        app.state.embedder = embedder or LocalEmbedder(settings)
        app.state.search = search or TavilyProvider(settings)
        app.state.runner = ResearchRunner(
            app.state.sessions,
            app.state.llm,
            app.state.search,
            app.state.embedder,
            settings.run_token_budget,
        )
        try:
            await app.state.runner.recover()
        except (DBAPIError, OSError):
            log.warning("database unavailable at startup")
        yield
        await app.state.runner.stop()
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
    )
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )

    @app.exception_handler(DBAPIError)
    async def database_error(request: Request, exc: DBAPIError):
        return JSONResponse(
            {"detail": "The database is unavailable. Check that it is running and migrated."}, 503
        )

    app.include_router(research.router)
    app.include_router(documents.router)
    app.include_router(evidence.router)
    app.include_router(reports.router)
    app.include_router(agents.router)
    app.include_router(sources.router)
    app.include_router(system.router)
    return app


app = create_app()
