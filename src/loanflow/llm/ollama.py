"""Optional local Ollama provider (``/api/chat``). Localhost only; no API key; evaluation use.

Synthetic evaluation data stays on this machine, but running it still needs explicit
configuration (see ``evaluation.providers``). The transport is injectable for offline tests.
"""

import json
import time
from urllib.parse import urlparse

from loanflow.llm.base import (
    LLMConfigError,
    LLMError,
    LLMInvalidResponseError,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    LLMTransportError,
    TokenUsage,
)
from loanflow.llm.external import Transport, _urllib_transport


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(
        self,
        *,
        model: str,
        base_url: str = "http://127.0.0.1:11434",
        transport: Transport | None = None,
    ) -> None:
        p = urlparse(base_url)
        if p.scheme != "http" or p.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise LLMConfigError("the Ollama provider accepts a localhost http URL only")
        if not model:
            raise LLMConfigError("a model name is required")
        self.model_id = model
        self._url = base_url.rstrip("/") + "/api/chat"
        self._transport = transport or _urllib_transport

    def complete(self, request: LLMRequest) -> LLMResponse:
        body = json.dumps(
            {
                "model": self.model_id,
                "stream": False,
                "format": "json",
                "messages": [
                    {"role": "system", "content": request.system},
                    {"role": "user", "content": request.user},
                ],
                "options": {"temperature": request.temperature, "num_predict": request.max_tokens},
            }
        ).encode()
        start = time.perf_counter()
        status, raw = self._transport(
            self._url, {"Content-Type": "application/json"}, body, request.timeout_s
        )
        latency = int((time.perf_counter() - start) * 1000)
        if status == 429 or status >= 500:
            raise LLMTransportError(f"provider returned HTTP {status}")
        if status >= 400:
            raise LLMError(f"provider rejected request: HTTP {status}")
        try:
            data = json.loads(raw)
            content = data["message"]["content"]
            if not isinstance(content, str):
                raise TypeError("content is not text")
            return LLMResponse(
                content=content,
                provider=self.name,
                model=str(data.get("model", self.model_id)),
                usage=TokenUsage(
                    prompt_tokens=int(data.get("prompt_eval_count", 0)),
                    completion_tokens=int(data.get("eval_count", 0)),
                ),
                latency_ms=latency,
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise LLMInvalidResponseError("malformed provider envelope") from exc
