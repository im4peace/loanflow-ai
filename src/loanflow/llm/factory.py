"""Build a provider from settings. Mock is the default; external requires explicit opt-in."""

import os
from collections.abc import Mapping

from loanflow.config import Settings
from loanflow.llm.base import LLMConfigError, LLMProvider
from loanflow.llm.external import ExternalLLMProvider
from loanflow.llm.mock import MockLLMProvider


def build_provider(settings: Settings, environ: Mapping[str, str] | None = None) -> LLMProvider:
    env = os.environ if environ is None else environ
    kind = settings.llm_provider.lower()
    if kind == "mock":
        return MockLLMProvider()
    if kind == "external":
        if not settings.llm_allow_external:
            raise LLMConfigError("external provider requires LOANFLOW_LLM_ALLOW_EXTERNAL=true")
        return ExternalLLMProvider(
            base_url=settings.llm_base_url,
            api_key=env.get("LLM_API_KEY", ""),
            model=settings.llm_model,
        )
    raise LLMConfigError(f"unknown LLM provider {kind!r}")
