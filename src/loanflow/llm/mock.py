"""Deterministic offline provider with scripted failures for tests."""

import json
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from loanflow.llm.base import LLMError, LLMProvider, LLMRequest, LLMResponse, TokenUsage

Handler = Callable[[LLMRequest], Any]


def _tokens(text: str) -> int:
    return max(1, len(text) // 4)  # crude, deterministic estimate (not a real tokenizer)


def narrative_handler(request: LLMRequest) -> dict[str, str]:
    """Default narrative: renders trusted facts only, so output is reproducible."""
    parts = [f"{k.replace('_', ' ')}: {v}" for k, v in sorted(request.facts.items())]
    return {"summary": ("Summary of supplied facts. " + "; ".join(parts))[:580]}


class MockLLMProvider(LLMProvider):
    """Returns canned/handler-produced JSON. ``script`` entries are consumed first, in order:
    an ``LLMError`` instance is raised, a ``str`` is returned verbatim (e.g. malformed output),
    a ``dict`` is JSON-encoded."""

    name = "mock"

    def __init__(
        self,
        handlers: dict[str, Handler] | None = None,
        script: list[Any] | None = None,
        delay_s: float = 0.0,
        model_id: str = "mock-1",
    ) -> None:
        self.model_id = model_id
        self.handlers: dict[str, Handler] = {"narrative": narrative_handler, **(handlers or {})}
        self.script = deque(script or [])
        self.delay_s = delay_s
        self.calls: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        start = time.perf_counter()
        self.calls.append(request)
        if self.delay_s:
            time.sleep(self.delay_s)
        if self.script:
            item = self.script.popleft()
        else:
            handler = self.handlers.get(request.task)
            item = handler(request) if handler else {}
        if isinstance(item, LLMError):
            raise item
        text = item if isinstance(item, str) else json.dumps(item, sort_keys=True)
        return LLMResponse(
            content=text,
            provider=self.name,
            model=self.model_id,
            usage=TokenUsage(
                prompt_tokens=_tokens(request.system + request.user),
                completion_tokens=_tokens(text),
            ),
            latency_ms=int((time.perf_counter() - start) * 1000),
        )
