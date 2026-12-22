"""Cross-document validation: structured findings with evidence refs; conflicts are never silently resolved."""

from datetime import date
from decimal import Decimal

from loanflow.documents.crosscheck import ApplicantFacts, cross_check, error_codes
from loanflow.documents.extract import analyse
from loanflow.documents.pdf import extract_pdf_text
from tests.unit.test_documents import make_pdf

SAL = [
    "SALARY CERTIFICATE (SYNTHETIC)",
    "Employee Name: Alpha Testcase",
    "Employer: Demo Holdings LLC",
    "Monthly Salary (AED): 20,000.00",
]
IDC = [
    "SYNTHETIC IDENTITY CARD",
    "Full Name: Alpha Testcase",
    "Date of Birth: 1990-06-01",
    "Document Reference: SYN-ID-123456",
]
ME = ApplicantFacts(
    name="Alpha Testcase",
    date_of_birth=date(1990, 6, 1),
    employer="Demo Holdings LLC",
    declared_income=Decimal("20000"),
)
TODAY = date(2026, 12, 22)


def run(sal=SAL, idc=IDC, me=ME, **kw):
    a = [
        analyse("s", extract_pdf_text(make_pdf(sal)).pages),
        analyse("i", extract_pdf_text(make_pdf(idc)).pages),
    ]
    return cross_check(a, me, as_of=TODAY, max_document_age_days=90, **kw)


def test_clean_documents_have_no_findings():
    assert run() == []


def test_dob_mismatch_has_evidence_refs_but_no_values():
    f = run(idc=[*IDC[:2], "Date of Birth: 1970-01-01", IDC[3]])
    codes = error_codes(f)
    assert codes == ["DOB_MISMATCH"]
    assert "i:p1:l3" in f[0].evidence_refs and "application:date_of_birth" in f[0].evidence_refs
    assert "1970" not in f[0].model_dump_json() and "1990" not in f[0].model_dump_json()


def test_two_different_salaries_are_ambiguous_and_never_resolved():
    f = run(sal=[*SAL, "Monthly Salary (AED): 80,000.00"])
    assert "AMBIGUOUS_FIELD_SALARY_CERTIFICATE_MONTHLY_SALARY" in error_codes(f)
    assert not any(
        x.code.startswith("INCOME_MISMATCH") for x in f
    )  # no value was picked to compare
    assert len(next(x for x in f if x.code.startswith("AMBIGUOUS")).evidence_refs) == 2


def test_identical_repeat_is_only_a_warning():
    f = run(sal=[*SAL, "Monthly Salary (AED): 20000.00"])
    assert error_codes(f) == [] and [x.code for x in f] == [
        "DUPLICATE_FIELD_SALARY_CERTIFICATE_MONTHLY_SALARY"
    ]


def test_identity_employer_and_income_findings():  # identity card still names the applicant, so only the cross-document mismatch fires
    f = run(
        sal=[
            "SALARY CERTIFICATE (SYNTHETIC)",
            "Employee Name: Someone Else",
            "Employer: Other LLC",
            "Monthly Salary (AED): 45,000.00",
        ]
    )
    assert {
        "NAME_MISMATCH_ACROSS_DOCUMENTS",
        "EMPLOYER_DOES_NOT_MATCH_APPLICANT",
        "INCOME_MISMATCH_SALARY_CERTIFICATE",
    } <= set(error_codes(f))


def test_income_tolerance_boundary():
    on_edge = [*SAL[:3], "Monthly Salary (AED): 22,000.00"]  # exactly +10%
    over = [*SAL[:3], "Monthly Salary (AED): 22,000.01"]
    assert error_codes(run(sal=on_edge)) == [] and error_codes(run(sal=over)) == [
        "INCOME_MISMATCH_SALARY_CERTIFICATE"
    ]


def test_document_dates_future_stale_and_expired():
    assert "DOCUMENT_DATE_IN_FUTURE_SALARY_CERTIFICATE" in error_codes(
        run(sal=[*SAL, "Date of Issue: 2026-12-23"])
    )
    assert error_codes(run(sal=[*SAL, "Date of Issue: 2026-12-22"])) == []
    assert error_codes(run(sal=[*SAL, "Date of Issue: 2026-09-23"])) == []  # exactly 90 days old
    assert "DOCUMENT_STALE_SALARY_CERTIFICATE" in error_codes(
        run(sal=[*SAL, "Date of Issue: 2026-09-22"])
    )
    assert "IDENTITY_DOCUMENT_EXPIRED" in error_codes(run(idc=[*IDC, "Date of Expiry: 2026-12-21"]))
    assert (
        error_codes(run(idc=[*IDC, "Date of Expiry: 2026-12-22"])) == []
    )  # valid through the day itself


def test_conflicting_dob_values_within_the_identity_document():
    f = run(idc=[*IDC, "Date of Birth: 1991-01-01"])
    assert "AMBIGUOUS_FIELD_IDENTITY_DOCUMENT_DATE_OF_BIRTH" in error_codes(
        f
    ) and "DOB_MISMATCH" in error_codes(f)


def test_findings_are_deterministic_and_sorted():
    assert run(sal=[*SAL, "Monthly Salary (AED): 80,000.00"]) == run(
        sal=[*SAL, "Monthly Salary (AED): 80,000.00"]
    )
