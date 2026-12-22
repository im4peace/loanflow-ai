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


@pytest.fixture
def repos():
    from loanflow.persistence.container import Repositories

    r = Repositories.sqlite()
    yield r
    r.db.close()


@pytest.fixture
def clean_case(products):
    """A synthetic case adjusted so that it passes every policy rule."""
    from decimal import Decimal

    from loanflow.domain.enums import EmploymentStatus
    from loanflow.synthetic.generator import generate_cases

    c = generate_cases(1, products, seed=1)[0]
    a = c.applicant.model_copy(
        update={
            "date_of_birth": date(1990, 6, 1),
            "gross_monthly_income": Decimal("20000.00"),
            "employment_status": EmploymentStatus.SALARIED,
            "employer_name": "Demo Holdings LLC",
        }
    )
    app = c.application.model_copy(
        update={
            "product_id": "PL-STD",
            "requested_amount": Decimal("100000.00"),
            "tenor_months": 24,
        }
    )
    cr = c.credit_report.model_copy(
        update={
            "credit_score": 720,
            "existing_monthly_obligations": Decimal("1000.00"),
            "missed_payments_12m": 0,
        }
    )
    inc = c.income_assessment.model_copy(
        update={"verified_monthly_income": Decimal("20000.00"), "income_stable": True}
    )
    return type(c)(applicant=a, application=app, credit_report=cr, income_assessment=inc)
