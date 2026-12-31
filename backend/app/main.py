import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import Engine

from app.api import analysis, companies, health, research
from app.api.errors import register_exception_handlers
from app.config import Settings, get_settings
from app.db.repository import DatabaseRunStore
from app.db.session import create_db_engine, create_session_factory, init_db
from app.workflow.store import InMemoryRunStore, RunStore

logger = logging.getLogger(__name__)


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # httpx logs full request URLs at INFO, which would include API keys in query strings.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    db_engine: Engine | None = None
    run_store: RunStore
    db_url = settings.database_url.strip() if settings.database_url else ""
    if db_url:
        db_engine = create_db_engine(db_url)
        init_db(db_engine)
        run_store = DatabaseRunStore(create_session_factory(db_engine))
        logger.info("Configured persistent DatabaseRunStore.")
    else:
        run_store = InMemoryRunStore()
        logger.info("DATABASE_URL not set; using InMemoryRunStore.")

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if db_engine is not None:
                db_engine.dispose()

    app = FastAPI(title="FinSight API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.db_engine = db_engine
    app.state.run_store = run_store
    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(companies.router)
    app.include_router(analysis.router)
    app.include_router(research.router)
    return app


app = create_app()
