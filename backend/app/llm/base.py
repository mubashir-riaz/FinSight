"""Provider-agnostic LLM interface and typed exceptions."""

from __future__ import annotations

from abc import ABC, abstractmethod
from types import TracebackType
from typing import TypeVar

from pydantic import BaseModel

ModelT = TypeVar("ModelT", bound=BaseModel)


class LLMError(Exception):
    """Base error for failures returned by an LLM provider."""

    def __init__(self, provider: str, message: str) -> None:
        super().__init__(message)
        self.provider = provider
        self.message = message


class LLMRateLimitError(LLMError):
    """The LLM provider rejected the request due to rate limits or quota exhaustion."""


class LLMOutputError(LLMError):
    """The LLM returned empty, non-JSON, or schema-invalid output."""

    def __init__(self, provider: str, message: str, *, raw_output: str | None = None) -> None:
        super().__init__(provider, message)
        self.raw_output = raw_output


class LLMUpstreamError(LLMError):
    """Authentication, network, timeout, or upstream server error from the LLM provider."""


class LLMProvider(ABC):
    """Minimal structured-output contract implemented by Gemini and test doubles."""

    @abstractmethod
    async def generate_structured(
        self,
        prompt: str,
        schema: type[ModelT],
        *,
        system_instruction: str | None = None,
    ) -> ModelT:
        """Generate an output validated against `schema`, or raise an `LLMError`."""

    async def aclose(self) -> None:
        """Release underlying HTTP/SDK resources if any."""
        return None

    async def __aenter__(self) -> LLMProvider:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()
