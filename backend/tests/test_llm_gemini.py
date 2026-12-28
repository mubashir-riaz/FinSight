from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from google.genai import errors as genai_errors
from pydantic import BaseModel

from app.config import MissingApiKeyError, Settings
from app.llm.base import LLMOutputError, LLMRateLimitError, LLMUpstreamError
from app.llm.gemini import GeminiLLMProvider

TEST_GEMINI_KEY = "gemini-secret-key-xyz"


class SampleOutput(BaseModel):
    answer: str
    score: float


class StubGenAIClient:
    """Minimal stand-in for `google.genai.Client` exposing `aio.models.generate_content`."""

    def __init__(self, outcomes: list[Any]) -> None:
        self._outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=self._generate_content))

    async def _generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _api_error(code: int, message: str = "error") -> genai_errors.APIError:
    return genai_errors.APIError(code, {"error": {"message": message, "status": "ERROR"}})


@pytest.mark.anyio
async def test_gemini_provider_parses_structured_output():
    stub = StubGenAIClient([SimpleNamespace(text='{"answer": "ok", "score": 0.95}')])
    provider = GeminiLLMProvider(
        TEST_GEMINI_KEY, model="gemini-3.5-flash-lite", temperature=0.1, client=stub
    )

    result = await provider.generate_structured(
        "Evaluate data", SampleOutput, system_instruction="Be factual."
    )
    assert result == SampleOutput(answer="ok", score=0.95)
    assert len(stub.calls) == 1
    call = stub.calls[0]
    assert call["model"] == "gemini-3.5-flash-lite"
    assert call["contents"] == "Evaluate data"
    assert call["config"].response_mime_type == "application/json"
    assert call["config"].response_schema is SampleOutput
    assert call["config"].system_instruction == "Be factual."
    assert call["config"].temperature == pytest.approx(0.1)


@pytest.mark.anyio
async def test_gemini_provider_maps_errors(sleep_calls):
    async def no_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)

    # 401 auth error -> LLMUpstreamError mentioning GEMINI_API_KEY, key redacted, not retried
    stub_auth = StubGenAIClient([_api_error(401, f"Bad key {TEST_GEMINI_KEY}")])
    provider = GeminiLLMProvider(TEST_GEMINI_KEY, client=stub_auth, sleep=no_sleep)
    with pytest.raises(LLMUpstreamError) as exc_info:
        await provider.generate_structured("hi", SampleOutput)
    assert len(stub_auth.calls) == 1
    assert "GEMINI_API_KEY" in str(exc_info.value)
    assert TEST_GEMINI_KEY not in str(exc_info.value)

    # 429 rate limit exhausted -> LLMRateLimitError
    stub_429 = StubGenAIClient([_api_error(429), _api_error(429)])
    provider = GeminiLLMProvider(TEST_GEMINI_KEY, max_retries=1, client=stub_429, sleep=no_sleep)
    with pytest.raises(LLMRateLimitError):
        await provider.generate_structured("hi", SampleOutput)
    assert len(stub_429.calls) == 2

    # 500 server error exhausted -> LLMUpstreamError
    stub_500 = StubGenAIClient([_api_error(500, "internal"), _api_error(500, "internal")])
    provider = GeminiLLMProvider(TEST_GEMINI_KEY, max_retries=1, client=stub_500, sleep=no_sleep)
    with pytest.raises(LLMUpstreamError, match="HTTP 500"):
        await provider.generate_structured("hi", SampleOutput)

    # Network timeout -> LLMUpstreamError
    stub_timeout = StubGenAIClient([httpx.ReadTimeout("timeout")])
    provider = GeminiLLMProvider(
        TEST_GEMINI_KEY, max_retries=0, client=stub_timeout, sleep=no_sleep
    )
    with pytest.raises(LLMUpstreamError, match="ReadTimeout"):
        await provider.generate_structured("hi", SampleOutput)

    # Empty response -> LLMOutputError
    stub_empty = StubGenAIClient([SimpleNamespace(text="   ")])
    provider = GeminiLLMProvider(TEST_GEMINI_KEY, client=stub_empty, sleep=no_sleep)
    with pytest.raises(LLMOutputError, match="empty response"):
        await provider.generate_structured("hi", SampleOutput)

    # Invalid JSON / schema mismatch -> LLMOutputError
    stub_bad = StubGenAIClient([SimpleNamespace(text='{"answer": "missing score"}')])
    provider = GeminiLLMProvider(TEST_GEMINI_KEY, client=stub_bad, sleep=no_sleep)
    with pytest.raises(LLMOutputError, match="did not match SampleOutput"):
        await provider.generate_structured("hi", SampleOutput)


@pytest.mark.anyio
async def test_gemini_provider_retries_and_recovers(sleep_calls):
    async def no_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)

    stub = StubGenAIClient(
        [
            _api_error(429, "rate limit"),
            _api_error(503, "temporarily unavailable"),
            SimpleNamespace(text='{"answer": "recovered", "score": 1.0}'),
        ]
    )
    provider = GeminiLLMProvider(
        TEST_GEMINI_KEY, max_retries=2, backoff_seconds=0.5, client=stub, sleep=no_sleep
    )
    result = await provider.generate_structured("prompt", SampleOutput)
    assert result.answer == "recovered"
    assert len(stub.calls) == 3
    assert sleep_calls == [0.5, 1.0]


def test_gemini_provider_from_settings_requires_key(make_settings):
    with pytest.raises(MissingApiKeyError, match="GEMINI_API_KEY"):
        GeminiLLMProvider.from_settings(make_settings())


@pytest.mark.live
@pytest.mark.anyio
async def test_gemini_live_smoke():
    """Minimal real Gemini structured-output smoke test (requires GEMINI_API_KEY)."""
    settings = Settings()
    if not settings.gemini_api_key or not settings.gemini_api_key.get_secret_value().strip():
        pytest.skip("GEMINI_API_KEY not set")
    async with GeminiLLMProvider.from_settings(settings) as provider:
        result = await provider.generate_structured(
            "Return JSON with answer='ok' and score=1.0.",
            SampleOutput,
            system_instruction="Return strictly valid JSON matching the requested schema.",
        )
    assert isinstance(result, SampleOutput)
    assert result.answer
