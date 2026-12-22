"""Provider interface plus structured request/response models and error taxonomy."""

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LLMError(Exception):
    """Base LLM error. ``retryable`` tells the client whether another attempt may help."""

    retryable = False


class LLMConfigError(LLMError):
    """Provider misconfigured or external use not explicitly enabled."""


class LLMTimeoutError(LLMError):
    retryable = True


class LLMTransportError(LLMError):
    """Network failure, 5xx or rate limit."""

    retryable = True


class LLMInvalidResponseError(LLMError):
    """Output was not valid JSON or failed schema validation. A fresh sample may succeed."""

    retryable = True


class LLMRetriesExhaustedError(LLMError):
    pass


class TokenUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def __add__(self, other: "TokenUsage") -> "TokenUsage":
        return TokenUsage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
        )


class LLMRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    task: str = Field(min_length=1, max_length=60)  # logical task / schema name
    system: str
    user: str  # untrusted content must already be wrapped via llm.safety.wrap_untrusted
    max_tokens: int = Field(default=512, ge=1, le=8192)
    temperature: float = Field(default=0.0, ge=0, le=1)
    timeout_s: float = Field(default=30.0, gt=0, le=300)
    facts: dict[str, Any] = Field(
        default_factory=dict
    )  # trusted structured facts (mock uses these)


class LLMResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    content: str
    provider: str
    model: str
    usage: TokenUsage = TokenUsage()
    latency_ms: int = Field(default=0, ge=0)


class LLMProvider(ABC):
    name: str
    model_id: str

    @abstractmethod
    def complete(self, request: LLMRequest) -> LLMResponse:
        """Return raw model text. Must raise an ``LLMError`` subclass on failure."""
