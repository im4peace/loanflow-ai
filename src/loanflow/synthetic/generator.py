"""Seeded, deterministic synthetic loan cases (fictional names, SYN- references)."""

import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from loanflow.domain.enums import ApplicationStatus, EmploymentStatus, LoanPurpose
from loanflow.domain.models import (
    Applicant,
    CreditReport,
    IncomeAssessment,
    LoanApplication,
    LoanProduct,
)
from loanflow.timeutil import DUBAI_TZ

FIRST = [
    "Alpha",
    "Bravo",
    "Cedar",
    "Delta",
    "Echo",
    "Falcon",
    "Garnet",
    "Harbor",
    "Indigo",
    "Jasper",
]
LAST = [
    "Testcase",
    "Sample",
    "Example",
    "Mockwell",
    "Fictiv",
    "Demoson",
    "Placeholder",
    "Synthetic",
]
NATIONALITIES = ["Synthlandian", "Examplestani", "Testovian", "Mockistani"]
EMPLOYERS = [
    "Demo Holdings LLC",
    "Sample Trading FZE",
    "Example Logistics LLC",
    "Mock Systems FZ-LLC",
]
DEFAULT_AS_OF = datetime(2026, 1, 15, 10, 0, tzinfo=DUBAI_TZ)


@dataclass(frozen=True)
class SyntheticCase:
    applicant: Applicant
    application: LoanApplication
    credit_report: CreditReport
    income_assessment: IncomeAssessment


def _uuid(rng: random.Random) -> UUID:
    return UUID(int=rng.getrandbits(128), version=4)


def _money(rng: random.Random, lo: int, hi: int, step: int = 1) -> Decimal:
    return Decimal(rng.randrange(lo, hi + 1, step)).quantize(Decimal("0.01"))


def generate_case(
    rng: random.Random, products: dict[str, LoanProduct], as_of: datetime = DEFAULT_AS_OF
) -> SyntheticCase:
    product = rng.choice(sorted(products.values(), key=lambda p: p.product_id))
    status = rng.choices(list(EmploymentStatus), weights=[70, 20, 5, 5])[0]
    income = (
        _money(rng, 3000, 60000, 100)
        if status is not EmploymentStatus.UNEMPLOYED
        else Decimal("0.00")
    )
    dob = as_of.date() - timedelta(days=int(365.25 * rng.randint(19, 66)) + rng.randint(0, 364))
    applicant = Applicant(
        applicant_id=_uuid(rng),
        full_name=f"{rng.choice(FIRST)} {rng.choice(LAST)}",
        date_of_birth=dob,
        nationality=rng.choice(NATIONALITIES),
        national_id_ref=f"SYN-{rng.randint(0, 999999):06d}",
        employment_status=status,
        employer_name=rng.choice(EMPLOYERS) if status is EmploymentStatus.SALARIED else None,
        gross_monthly_income=income,
    )
    lo = int(product.min_amount)
    hi = min(int(product.max_amount), max(lo, int(income * 24)) if income else lo)
    application = LoanApplication(
        application_id=_uuid(rng),
        applicant_id=applicant.applicant_id,
        product_id=product.product_id,
        requested_amount=_money(rng, lo, max(lo, hi), 1000),
        tenor_months=rng.randint(product.min_tenor_months, product.max_tenor_months),
        purpose=rng.choice(list(LoanPurpose)),
        status=ApplicationStatus.SUBMITTED,
        submitted_at=as_of,
    )
    credit = CreditReport(
        applicant_id=applicant.applicant_id,
        credit_score=rng.randint(450, 850),
        existing_monthly_obligations=(income * Decimal(rng.randint(0, 45)) / 100).quantize(
            Decimal("0.01")
        ),
        active_facilities=rng.randint(0, 6),
        missed_payments_12m=rng.choices([0, 1, 2, 3, 4], weights=[70, 15, 8, 4, 3])[0],
        generated_at=as_of,
    )
    assessment = IncomeAssessment(
        applicant_id=applicant.applicant_id,
        verified_monthly_income=income,
        method=rng.choice(["declared", "payslip_verified", "bank_statement_verified"]),
        income_stable=rng.random() > 0.1,
        notes="Synthetic assessment",
    )
    return SyntheticCase(applicant, application, credit, assessment)


def generate_cases(
    count: int, products: dict[str, LoanProduct], seed: int = 42, as_of: datetime = DEFAULT_AS_OF
) -> list[SyntheticCase]:
    if count < 0:
        raise ValueError("count must be non-negative")
    rng = random.Random(seed)
    return [generate_case(rng, products, as_of) for _ in range(count)]


__all__ = ["DEFAULT_AS_OF", "SyntheticCase", "generate_case", "generate_cases"]
