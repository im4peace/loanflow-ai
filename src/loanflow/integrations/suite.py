"""Factory for the full set of simulated adapters. Simulation is the ONLY supported mode."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from loanflow.integrations.base import SimulationConfig
from loanflow.integrations.bureau import BureauProfile, CreditBureauAdapter
from loanflow.integrations.errors import IntegrationConfigError
from loanflow.integrations.identity import IdentityVerificationAdapter
from loanflow.integrations.income import IncomeVerificationAdapter
from loanflow.integrations.screening import ScreeningAdapter
from loanflow.timeutil import now_dubai


@dataclass
class IntegrationSuite:
    identity: IdentityVerificationAdapter
    screening: ScreeningAdapter
    bureau: CreditBureauAdapter
    income: IncomeVerificationAdapter


def build_suite(
    configs: dict[str, SimulationConfig] | None = None,
    *,
    mode: str = "simulation",
    profiles: dict[str, BureauProfile] | None = None,
    clock: Callable[[], datetime] = now_dubai,
    timeout_s: float = 1.0,
    max_retries: int = 2,
) -> IntegrationSuite:
    if mode != "simulation":
        raise IntegrationConfigError(
            f"integration mode {mode!r} is not supported: only 'simulation' exists. "
            "No live banking, bureau, identity or screening API calls are permitted."
        )
    configs = configs or {}
    common = {"clock": clock, "timeout_s": timeout_s, "max_retries": max_retries}
    return IntegrationSuite(
        identity=IdentityVerificationAdapter(configs.get("identity"), **common),
        screening=ScreeningAdapter(configs.get("screening"), **common),
        bureau=CreditBureauAdapter(configs.get("bureau"), profiles=profiles, **common),
        income=IncomeVerificationAdapter(configs.get("income"), **common),
    )
