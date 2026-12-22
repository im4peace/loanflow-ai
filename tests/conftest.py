from datetime import date
from pathlib import Path

import pytest

from loanflow.policy.config import load_policy, load_products

ROOT = Path(__file__).resolve().parents[1]
AS_OF = date(2026, 1, 15)


@pytest.fixture(scope="session")
def policy():
    return load_policy(ROOT / "config" / "policy.default.toml")


@pytest.fixture(scope="session")
def products():
    return load_products(ROOT / "config" / "products.default.toml")
