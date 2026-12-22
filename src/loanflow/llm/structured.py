"""Structured generation: validate model output with Pydantic, retry within configured limits."""

import json
import time
from collections.abc import Callable
from typing import Generic, TypeVar

from pydantic import BaseModel, ValidationError

from loanflow.llm.base import (
    LLMError,
    LLMInvalidResponseError,
    LLMProvider,
    LLMRequest,
    LLMRetriesExhaustedError,
    TokenUsage,
)

T = TypeVar("T", bound=BaseModel)


class StructuredResult(BaseModel, Generic[T]):
    value: T
    provider: str
    model: str
    usage: TokenUsage
    latency_ms: int
    attempts: int


def _parse(text: str, model_cls: type[T]) -> T:
    try:
        return model_cls.model_validate(json.loads(text))
    except (ValueError, ValidationError) as exc:  # JSONDecodeError is a ValueError
        # Do not echo raw model text: it may contain sensitive content.
        raise LLMInvalidResponseError(f"output failed {model_cls.__name__} validation") from exc


class StructuredLLMClient:
    def __init__(
        self,
        provider: LLMProvider,
        max_retries: int = 2,
        backoff_s: float = 0.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        self.provider, self.max_retries, self.backoff_s, self._sleep = (
            provider,
            max_retries,
            backoff_s,
            sleep,
        )

    def generate(self, request: LLMRequest, model_cls: type[T]) -> StructuredResult[T]:
        usage, latency, last = TokenUsage(), 0, None
        for attempt in range(1, self.max_retries + 2):
            try:
                resp = self.provider.complete(request)
                usage, latency = usage + resp.usage, latency + resp.latency_ms
                value = _parse(resp.content, model_cls)
                return StructuredResult(
                    value=value,
                    provider=resp.provider,
                    model=resp.model,
                    usage=usage,
                    latency_ms=latency,
                    attempts=attempt,
                )
            except LLMError as exc:
                if not exc.retryable:
                    raise
                last = exc
                if attempt <= self.max_retries and self.backoff_s:
                    self._sleep(self.backoff_s * attempt)
        raise LLMRetriesExhaustedError(
            f"gave up after {self.max_retries + 1} attempts: {type(last).__name__}"
        )
