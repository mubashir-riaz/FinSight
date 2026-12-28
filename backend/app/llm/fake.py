"""Deterministic fake LLM provider for offline tests."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from app.llm.base import LLMOutputError, LLMProvider, ModelT

SOURCE = "FakeLLM"

ScriptedResponse = BaseModel | dict[str, Any] | str | Exception
ResponseFactory = Callable[[str, type[BaseModel], str | None], ScriptedResponse]


@dataclass(frozen=True)
class RecordedCall:
    prompt: str
    schema: type[BaseModel]
    system_instruction: str | None


class FakeLLMProvider(LLMProvider):
    """Replays scripted responses (or invokes a factory) and records every call."""

    def __init__(
        self,
        responses: Sequence[ScriptedResponse] | None = None,
        *,
        factory: ResponseFactory | None = None,
    ) -> None:
        if responses is None and factory is None:
            raise ValueError("Provide either `responses` or `factory`.")
        self._responses = list(responses) if responses is not None else []
        self._factory = factory
        self.calls: list[RecordedCall] = []

    async def generate_structured(
        self,
        prompt: str,
        schema: type[ModelT],
        *,
        system_instruction: str | None = None,
    ) -> ModelT:
        self.calls.append(
            RecordedCall(prompt=prompt, schema=schema, system_instruction=system_instruction)
        )

        if self._factory is not None:
            item = self._factory(prompt, schema, system_instruction)
        elif self._responses:
            item = self._responses.pop(0)
        else:
            raise LLMOutputError(SOURCE, "No scripted response left in FakeLLMProvider.")

        if isinstance(item, Exception):
            raise item
        if isinstance(item, schema):
            return item
        if isinstance(item, str):
            return _validate_json(schema, item)
        if isinstance(item, dict):
            return _validate_dict(schema, item)
        raise LLMOutputError(
            SOURCE,
            f"Scripted response of type {type(item).__name__} does not match {schema.__name__}.",
        )


def _validate_json(schema: type[ModelT], raw: str) -> ModelT:
    if not raw.strip():
        raise LLMOutputError(SOURCE, f"Empty output for {schema.__name__}.", raw_output=raw)
    try:
        return schema.model_validate_json(raw)
    except ValidationError as exc:
        raise LLMOutputError(
            SOURCE,
            f"Output did not match {schema.__name__} ({exc.error_count()} validation errors).",
            raw_output=raw,
        ) from None


def _validate_dict(schema: type[ModelT], data: dict[str, Any]) -> ModelT:
    try:
        return schema.model_validate(data)
    except ValidationError as exc:
        raise LLMOutputError(
            SOURCE,
            f"Output did not match {schema.__name__} ({exc.error_count()} validation errors).",
            raw_output=str(data),
        ) from None
