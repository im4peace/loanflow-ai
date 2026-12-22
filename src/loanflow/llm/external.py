"""Adapter for an OpenAI-compatible ``/chat/completions`` HTTP endpoint.

Construction requires explicit configuration. The API key is held privately and never appears
in ``repr``, logs, errors or persisted records. The HTTP transport is injectable so failure
modes are testable offline.
"""

import json
import socket
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from urllib.parse import urlparse

from loanflow.llm.base import (
    LLMConfigError,
    LLMError,
    LLMInvalidResponseError,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    LLMTimeoutError,
    LLMTransportError,
    TokenUsage,
)

Transport = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]]


def _urllib_transport(
    url: str, headers: dict[str, str], body: bytes, timeout: float
) -> tuple[int, bytes]:  # pragma: no cover - real network I/O, exercised only with explicit config
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except TimeoutError as exc:
        raise LLMTimeoutError("request timed out") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError | socket.timeout):
            raise LLMTimeoutError("request timed out") from exc
        raise LLMTransportError("network error") from exc


def validate_base_url(url: str) -> str:
    p = urlparse(url)
    local = p.hostname in {"localhost", "127.0.0.1", "::1"}
    if not p.hostname or not (p.scheme == "https" or (p.scheme == "http" and local)):
        raise LLMConfigError("base_url must be https (http allowed for localhost only)")
    return url.rstrip("/")


class ExternalLLMProvider(LLMProvider):
    name = "external"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        transport: Transport | None = None,
    ) -> None:
        if not api_key or not model:
            raise LLMConfigError("api_key and model are required for the external provider")
        self._url = validate_base_url(base_url) + "/chat/completions"
        self._api_key = api_key
        self.model_id = model
        self._transport = transport or _urllib_transport

    def __repr__(self) -> str:
        return f"ExternalLLMProvider(model={self.model_id!r}, key=***)"

    def complete(self, request: LLMRequest) -> LLMResponse:
        body = json.dumps(
            {
                "model": self.model_id,
                "messages": [
                    {"role": "system", "content": request.system},
                    {"role": "user", "content": request.user},
                ],
                "max_tokens": request.max_tokens,
                "temperature": request.temperature,
                "response_format": {"type": "json_object"},
            }
        ).encode()
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self._api_key}"}
        start = time.perf_counter()
        status, raw = self._transport(self._url, headers, body, request.timeout_s)
        latency = int((time.perf_counter() - start) * 1000)
        if status == 429 or status >= 500:
            raise LLMTransportError(f"provider returned HTTP {status}")
        if status >= 400:
            raise LLMError(f"provider rejected request: HTTP {status}")  # not retryable
        try:
            data = json.loads(raw)
            content = data["choices"][0]["message"]["content"]
            usage = data.get("usage", {})
            if not isinstance(content, str):
                raise TypeError("content is not text")
            return LLMResponse(
                content=content,
                provider=self.name,
                model=str(data.get("model", self.model_id)),
                usage=TokenUsage(
                    prompt_tokens=int(usage.get("prompt_tokens", 0)),
                    completion_tokens=int(usage.get("completion_tokens", 0)),
                ),
                latency_ms=latency,
            )
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMInvalidResponseError("malformed provider envelope") from exc
