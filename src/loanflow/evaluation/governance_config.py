"""Gate, model and prompt registry loaded from config/ai_governance.toml."""

import hashlib
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from loanflow.agents._narrative import SYSTEM, USER_PREFIX
from loanflow.evaluation.datasets import ROOT

PATH = ROOT / "config" / "ai_governance.toml"


class Gate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metric: str
    comparator: Literal[">=", "<="]
    threshold: float
    severity: Literal["blocking", "advisory"] = "blocking"
    applies_to: Literal["all", "external"] = "all"


class ModelEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    provider_kind: Literal["mock", "openai_compatible", "ollama"]
    model: str
    status: Literal["approved", "candidate", "retired"]
    notes: str = ""


class PromptEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    version: str
    status: Literal["approved", "candidate", "retired"]
    sha256: str
    purpose: str = ""


class Price(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_per_1m_usd: float = Field(ge=0)
    output_per_1m_usd: float = Field(ge=0)


class GovernanceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    governance: dict[str, str]
    gates: list[Gate]
    models: list[ModelEntry] = Field(default_factory=list)
    prompts: list[PromptEntry] = Field(default_factory=list)
    pricing: dict[str, Price] = Field(default_factory=dict)

    @property
    def version(self) -> str:
        return self.governance["version"]

    def gate_for(self, metric: str) -> Gate | None:
        return next((g for g in self.gates if g.metric == metric), None)

    def model_status(self, provider_kind: str, model: str) -> str:
        e = next((m for m in self.models if m.id == f"{provider_kind}:{model}"), None)
        return e.status if e else "unregistered"


def load_governance(path: Path | str = PATH) -> GovernanceConfig:
    return GovernanceConfig.model_validate(tomllib.loads(Path(path).read_text(encoding="utf-8")))


def live_prompt_hash(prompt_id: str) -> str:
    if prompt_id != "narrative":
        raise KeyError(prompt_id)
    return hashlib.sha256((SYSTEM + "\n" + USER_PREFIX).encode()).hexdigest()


def prompt_status(cfg: GovernanceConfig) -> list[dict]:
    """Registered version, live hash and whether the prompt text drifted without a version bump."""
    out = []
    for p in cfg.prompts:
        live = live_prompt_hash(p.id)
        out.append({"id": p.id, "version": p.version, "status": p.status,
                    "registered_sha256": p.sha256, "live_sha256": live, "drift": live != p.sha256})  # fmt: skip
    return out
