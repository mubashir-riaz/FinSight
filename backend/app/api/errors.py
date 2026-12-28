"""Maps domain errors to HTTP responses with a clear message (no stack traces to clients)."""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.agents.errors import AgentError
from app.config import MissingApiKeyError
from app.data.errors import DataSourceError, RateLimitError, TickerNotFoundError, UpstreamError
from app.llm.base import LLMError, LLMRateLimitError

logger = logging.getLogger(__name__)

# Most specific first: the first matching class decides the status code.
ERROR_STATUS: tuple[tuple[type[Exception], int], ...] = (
    (MissingApiKeyError, 503),
    (TickerNotFoundError, 404),
    (RateLimitError, 429),
    (LLMRateLimitError, 429),
    (UpstreamError, 502),
    (DataSourceError, 502),
    (LLMError, 502),
    (AgentError, 502),
)


async def _handle(request: Request, exc: Exception) -> JSONResponse:
    status = next(code for cls, code in ERROR_STATUS if isinstance(exc, cls))
    logger.warning("%s %s -> HTTP %d: %s", request.method, request.url.path, status, exc)
    return JSONResponse(status_code=status, content={"detail": str(exc)})


def register_exception_handlers(app: FastAPI) -> None:
    for exc_class, _ in ERROR_STATUS:
        app.add_exception_handler(exc_class, _handle)
