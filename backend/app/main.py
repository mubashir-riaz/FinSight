import logging

from fastapi import FastAPI

from app.api import health
from app.config import Settings, get_settings


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(title="FinSight API", version="0.1.0")
    app.state.settings = settings
    app.include_router(health.router)
    return app


app = create_app()
