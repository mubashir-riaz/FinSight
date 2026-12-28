import logging

from fastapi import FastAPI

from app.api import analysis, companies, health
from app.api.errors import register_exception_handlers
from app.config import Settings, get_settings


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

    app = FastAPI(title="FinSight API", version="0.1.0")
    app.state.settings = settings
    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(companies.router)
    app.include_router(analysis.router)
    return app


app = create_app()
