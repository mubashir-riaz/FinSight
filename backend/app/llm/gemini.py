"""Google Gemini LLM provider built on the official `google-genai` SDK."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import ValidationError

from app.config import Settings
from app.llm.base import (
    LLMOutputError,
    LLMProvider,
    LLMRateLimitError,
    LLMUpstreamError,
    ModelT,
)

logger = logging.getLogger(__name__)

PROVIDER_NAME = "Gemini"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
AUTH_STATUS = frozenset({401, 403})


class GeminiLLMProvider(LLMProvider):
    """Calls Gemini structured output via `client.aio.models.generate_content`."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = DEFAULT_MODEL,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        backoff_seconds: float = 1.0,
        temperature: float = 0.2,
        client: Any | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._max_retries = max_retries
        self._backoff_seconds = backoff_seconds
        self._temperature = temperature
        self._sleep = sleep
        self._owns_client = client is None
        if client is not None:
            self._client = client
        else:
            http_options = types.HttpOptions(timeout=int(timeout_seconds * 1000))
            self._client = genai.Client(api_key=api_key, http_options=http_options)

    @classmethod
    def from_settings(cls, settings: Settings) -> GeminiLLMProvider:
        """Build a provider from settings; raises MissingApiKeyError if GEMINI_API_KEY is unset."""
        api_key = settings.require_key("gemini_api_key")
        return cls(
            api_key,
            model=settings.gemini_model,
            timeout_seconds=settings.gemini_timeout_seconds,
            max_retries=settings.gemini_max_retries,
            temperature=settings.gemini_temperature,
        )

    async def aclose(self) -> None:
        if not self._owns_client:
            return
        aio = getattr(self._client, "aio", None)
        if aio is not None and hasattr(aio, "aclose"):
            await aio.aclose()
        if hasattr(self._client, "close"):
            self._client.close()

    async def generate_structured(
        self,
        prompt: str,
        schema: type[ModelT],
        *,
        system_instruction: str | None = None,
    ) -> ModelT:
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=schema,
            system_instruction=system_instruction,
            temperature=self._temperature,
        )

        attempt = 0
        while True:
            try:
                response = await self._client.aio.models.generate_content(
                    model=self._model,
                    contents=prompt,
                    config=config,
                )
            except genai_errors.APIError as exc:
                status = getattr(exc, "code", None)
                if status in RETRYABLE_STATUS and attempt < self._max_retries:
                    await self._wait_before_retry(f"HTTP {status}", attempt)
                    attempt += 1
                    continue
                raise self._map_api_error(exc) from None
            except (httpx.TransportError, TimeoutError) as exc:
                if attempt < self._max_retries:
                    await self._wait_before_retry(type(exc).__name__, attempt)
                    attempt += 1
                    continue
                raise LLMUpstreamError(
                    PROVIDER_NAME,
                    f"Gemini request failed due to {type(exc).__name__}.",
                ) from None
            except Exception as exc:
                raise LLMUpstreamError(
                    PROVIDER_NAME,
                    f"Unexpected Gemini client error ({type(exc).__name__}): {self._redact(exc)}",
                ) from None

            return self._parse_response(response, schema)

    async def _wait_before_retry(self, cause: str, attempt: int) -> None:
        delay = self._backoff_seconds * (2**attempt)
        logger.warning(
            "Gemini (%s): %s; retrying in %.1fs (retry %d of %d)",
            self._model,
            cause,
            delay,
            attempt + 1,
            self._max_retries,
        )
        await self._sleep(delay)

    def _map_api_error(self, exc: genai_errors.APIError) -> LLMRateLimitError | LLMUpstreamError:
        status = getattr(exc, "code", None)
        detail = self._redact(getattr(exc, "message", None) or str(exc))
        if status == 429:
            return LLMRateLimitError(
                PROVIDER_NAME,
                "Gemini rate limit or quota reached (HTTP 429). Try again later.",
            )
        if status in AUTH_STATUS:
            return LLMUpstreamError(
                PROVIDER_NAME,
                f"Gemini rejected the request (HTTP {status}). "
                "Check GEMINI_API_KEY and project permissions.",
            )
        return LLMUpstreamError(
            PROVIDER_NAME,
            f"Gemini API error (HTTP {status or 'unknown'}): {detail}",
        )

    def _parse_response(self, response: Any, schema: type[ModelT]) -> ModelT:
        raw_text = getattr(response, "text", None)
        if not isinstance(raw_text, str) or not raw_text.strip():
            raise LLMOutputError(
                PROVIDER_NAME,
                f"Gemini returned an empty response for {schema.__name__}.",
                raw_output=raw_text if isinstance(raw_text, str) else None,
            )
        try:
            return schema.model_validate_json(raw_text)
        except ValidationError as exc:
            raise LLMOutputError(
                PROVIDER_NAME,
                f"Gemini output did not match {schema.__name__} "
                f"({exc.error_count()} validation errors).",
                raw_output=raw_text,
            ) from None

    def _redact(self, text: object) -> str:
        return str(text).replace(self._api_key, "***") if self._api_key else str(text)
