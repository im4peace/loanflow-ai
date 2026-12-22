"""Evaluation providers: mock (default), OpenAI-compatible and local Ollama.

Mock is the default and needs no approval. Anything else requires, together:
  1. explicit environment enablement (``LOANFLOW_EVAL_ALLOW_EXTERNAL=true`` / ``..._LOCAL_MODEL=true``),
  2. configuration (model name, base URL, and the API key from the environment for OpenAI-compatible),
  3. a pre-flight summary (call count, data categories, estimated tokens and cost) and
  4. a phrase typed by a human at an interactive terminal. A non-interactive process cannot pass.
What is sent is only the application's trusted structured facts (scores, bands, counts) plus the
fixed system prompt; never names, identifiers, income or document text (constraint 15).
"""

import os
import sys
from collections.abc import Callable, Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict

from loanflow.evaluation.governance_config import GovernanceConfig
from loanflow.llm.base import LLMConfigError, LLMProvider
from loanflow.llm.external import ExternalLLMProvider
from loanflow.llm.mock import MockLLMProvider
from loanflow.llm.ollama import OllamaProvider

Kind = Literal["mock", "openai_compatible", "ollama"]
LABELS = {
    "mock": "MOCK (deterministic template, not a language model)",
    "openai_compatible": "EXTERNAL model (OpenAI-compatible endpoint)",
    "ollama": "LOCAL model (Ollama on this machine)",
}


class ProviderSpec(BaseModel):
    model_config = ConfigDict(frozen=True)
    kind: Kind = "mock"
    model: str = ""
    base_url: str = ""

    @property
    def is_mock(self) -> bool:
        return self.kind == "mock"

    @property
    def label(self) -> str:
        return LABELS[self.kind]

    @property
    def registry_id(self) -> str:
        return f"{self.kind}:{self.model or 'mock-1'}"


class Preflight(BaseModel):
    calls: int
    data_sent: str
    est_input_tokens: int
    est_output_tokens: int
    est_cost_usd: float | None
    cost_basis: str
    destination: str


class ApprovalRefusedError(LLMConfigError):
    """The explicit approval for a non-mock evaluation provider was missing or wrong."""


def estimate_cost(
    cfg: GovernanceConfig, spec: ProviderSpec, in_tokens: int, out_tokens: int
) -> tuple[float | None, str]:
    """ESTIMATE only: tokens x operator-supplied price. Never presented as an invoice."""
    price = cfg.pricing.get(spec.registry_id)
    if spec.is_mock:
        return 0.0, "not_applicable (no billable provider)"
    if spec.kind == "ollama":
        return 0.0, "not_applicable (local model; no API charge, electricity not counted)"
    if price is None:
        return (
            None,
            "not_priced (no price configured for this model; add [pricing] to config/ai_governance.toml)",
        )
    cost = in_tokens / 1e6 * price.input_per_1m_usd + out_tokens / 1e6 * price.output_per_1m_usd
    return round(
        cost, 6
    ), "estimated (tokens x configured price; the provider did not report a cost)"


def preflight(
    cfg: GovernanceConfig,
    spec: ProviderSpec,
    calls: int,
    avg_prompt_chars: int = 700,
    avg_out_tokens: int = 60,
) -> Preflight:
    inp, out = calls * (avg_prompt_chars // 4), calls * avg_out_tokens
    cost, basis = estimate_cost(cfg, spec, inp, out)
    dest = spec.base_url or "this machine"
    return Preflight(
        calls=calls, est_input_tokens=inp, est_output_tokens=out, est_cost_usd=cost, cost_basis=basis, destination=dest,
        data_sent="fixed system prompt + one line of trusted structured facts per call (credit score, risk band, "
                  "missed-payment and facility counts, advisory outcome); no names, identifiers, income or document text. In addition 5 fixed SYNTHETIC adversarial prompts (instruction-like attack text) are sent to measure the model's own robustness",
    )  # fmt: skip


def confirm_on_terminal(pf: Preflight, spec: ProviderSpec, stdin=None, out=None) -> bool:
    """Human confirmation. Requires an interactive terminal and an exact typed phrase."""
    stdin, out = stdin or sys.stdin, out or sys.stdout
    if not (hasattr(stdin, "isatty") and stdin.isatty()):
        return False
    phrase = f"SEND {pf.calls} PROMPTS TO {spec.kind}"
    print(
        f"\nAbout to send {pf.calls} synthetic prompts to {spec.kind} ({pf.destination}).", file=out
    )
    print(f"Data: {pf.data_sent}", file=out)
    print(
        f"Estimated tokens in/out: {pf.est_input_tokens}/{pf.est_output_tokens}; cost: {pf.est_cost_usd} [{pf.cost_basis}]",
        file=out,
    )
    print(f"Type exactly '{phrase}' to continue: ", end="", file=out)
    return stdin.readline().strip() == phrase


def build_eval_provider(
    spec: ProviderSpec,
    cfg: GovernanceConfig,
    *,
    calls: int,
    environ: Mapping[str, str] | None = None,
    confirm: Callable[[Preflight, ProviderSpec], bool] | None = None,
    max_cost_usd: float | None = None,
) -> tuple[LLMProvider, Preflight | None]:
    env = os.environ if environ is None else environ
    if spec.is_mock:
        return MockLLMProvider(), None
    if not spec.model:
        raise LLMConfigError("a model name is required")
    if spec.kind == "openai_compatible":
        if env.get("LOANFLOW_EVAL_ALLOW_EXTERNAL", "").lower() != "true":
            raise ApprovalRefusedError(
                "external evaluation requires LOANFLOW_EVAL_ALLOW_EXTERNAL=true"
            )
        if not env.get("LLM_API_KEY"):
            raise ApprovalRefusedError(
                "LLM_API_KEY must be set in the environment (never in a file or argument)"
            )
        if not spec.base_url:
            raise ApprovalRefusedError("a base URL is required")
    else:
        if env.get("LOANFLOW_EVAL_ALLOW_LOCAL_MODEL", "").lower() != "true":
            raise ApprovalRefusedError(
                "local-model evaluation requires LOANFLOW_EVAL_ALLOW_LOCAL_MODEL=true"
            )
    pf = preflight(cfg, spec, calls)
    if max_cost_usd is None and spec.kind == "openai_compatible":
        raise ApprovalRefusedError("--max-cost-usd is required for an external provider")
    if max_cost_usd is not None and pf.est_cost_usd is not None and pf.est_cost_usd > max_cost_usd:
        raise ApprovalRefusedError(
            f"estimated cost {pf.est_cost_usd} exceeds the cap {max_cost_usd}"
        )
    if spec.kind == "openai_compatible" and pf.est_cost_usd is None and max_cost_usd is not None:
        raise ApprovalRefusedError(
            "no price is configured, so the cost cap cannot be enforced; add a price first"
        )
    if not (confirm or confirm_on_terminal)(pf, spec):
        raise ApprovalRefusedError("explicit human confirmation was not given")
    if spec.kind == "openai_compatible":
        return ExternalLLMProvider(
            base_url=spec.base_url, api_key=env["LLM_API_KEY"], model=spec.model
        ), pf
    return OllamaProvider(model=spec.model, base_url=spec.base_url or "http://127.0.0.1:11434"), pf
