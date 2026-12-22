"""Environment-driven settings. Contains no secrets; API keys are never stored here."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    env: str = "development"
    timezone: str = "Asia/Dubai"
    currency: str = "AED"
    policy_path: str = "config/policy.default.toml"
    products_path: str = "config/products.default.toml"
    db_path: str = "data/local/loanflow.db"
    llm_provider: str = "mock"
    llm_model: str = ""
    llm_base_url: str = ""
    llm_allow_external: bool = False  # external calls need explicit opt-in
    llm_timeout_s: float = 30.0
    llm_max_retries: int = 2

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "Settings":
        env = os.environ if environ is None else environ
        d = cls()
        return cls(
            env=env.get("LOANFLOW_ENV", d.env),
            timezone=env.get("LOANFLOW_TIMEZONE", d.timezone),
            currency=env.get("LOANFLOW_CURRENCY", d.currency),
            policy_path=env.get("LOANFLOW_POLICY_PATH", d.policy_path),
            products_path=env.get("LOANFLOW_PRODUCTS_PATH", d.products_path),
            db_path=env.get("LOANFLOW_DB_PATH", d.db_path),
            llm_provider=env.get("LOANFLOW_LLM_PROVIDER", d.llm_provider),
            llm_model=env.get("LOANFLOW_LLM_MODEL", d.llm_model),
            llm_base_url=env.get("LOANFLOW_LLM_BASE_URL", d.llm_base_url),
            llm_allow_external=env.get("LOANFLOW_LLM_ALLOW_EXTERNAL", "").lower() == "true",
            llm_timeout_s=float(env.get("LOANFLOW_LLM_TIMEOUT_S", d.llm_timeout_s)),
            llm_max_retries=int(env.get("LOANFLOW_LLM_MAX_RETRIES", d.llm_max_retries)),
        )
