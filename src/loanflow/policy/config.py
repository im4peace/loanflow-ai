"""Policy and product configuration models and TOML loaders."""

import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from loanflow.domain.errors import PolicyConfigError
from loanflow.domain.models import LoanProduct, PositiveMoney


class PolicyConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_id: str
    policy_version: str
    currency: str = "AED"
    max_dbr: Annotated[Decimal, Field(gt=0, le=1)]
    min_monthly_income: PositiveMoney
    min_age_years: int = Field(ge=18, le=100)
    max_age_at_maturity_years: int = Field(ge=18, le=120)
    min_credit_score: int = Field(ge=300, le=900)
    max_missed_payments_12m: int = Field(ge=0)
    refer_missed_payments_12m: int = Field(ge=0)
    max_income_multiple: Annotated[Decimal, Field(gt=0)]
    min_stable_employment_months: int = Field(default=6, ge=0)
    income_tolerance_pct: Annotated[Decimal, Field(ge=0, lt=1)] = Decimal("0.10")
    document_max_age_days: int = Field(
        default=90, ge=1, le=3650
    )  # older evidence is returned for refresh


def _read_toml(path: str | Path) -> dict:
    try:
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise PolicyConfigError(f"cannot read config {path}: {exc}") from exc


def load_policy(path: str | Path) -> PolicyConfig:
    try:
        cfg = PolicyConfig(**_read_toml(path))
    except ValidationError as exc:
        raise PolicyConfigError(f"invalid policy config: {exc}") from exc
    if cfg.min_age_years >= cfg.max_age_at_maturity_years:
        raise PolicyConfigError("min_age_years must be below max_age_at_maturity_years")
    return cfg


def load_products(path: str | Path) -> dict[str, LoanProduct]:
    raw = _read_toml(path).get("products")
    if not raw:
        raise PolicyConfigError("no [[products]] defined")
    products: dict[str, LoanProduct] = {}
    for item in raw:
        try:
            p = LoanProduct(**item)
        except ValidationError as exc:
            raise PolicyConfigError(f"invalid product: {exc}") from exc
        if p.product_id in products:
            raise PolicyConfigError(f"duplicate product_id {p.product_id}")
        products[p.product_id] = p
    return products
