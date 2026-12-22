"""Cross-document validation: identity, application and salary evidence compared field by field.

Pure and deterministic. Findings carry CODES and EVIDENCE REFERENCES only (never the compared values), so they are
safe to audit. When evidence conflicts no value is chosen: the finding is an error and the case goes to a human.
Document text stays untrusted data; nothing here is ever sent to a model.
"""

# ruff: noqa: E501
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from loanflow.documents.extract import DocumentAnalysis, DocumentType

ID_FIELDS = {"employee_name", "account_holder", "full_name"}


class CrossDocFinding(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    severity: Literal["error", "warning"]
    fields: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(
        default_factory=list
    )  # "<doc>:p<n>:l<n>" or "application:<field>"


class ApplicantFacts(BaseModel):
    """What the applicant declared on the application (compared against documents, never trusted over them)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str | None = None
    date_of_birth: date | None = None
    employer: str | None = None
    declared_income: Decimal | None = None


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _refs(analyses: list[DocumentAnalysis], names: set[str]) -> list[str]:
    return sorted({f.evidence_ref for a in analyses for f in a.fields if f.name in names})


def _date(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def cross_check(
    analyses: list[DocumentAnalysis],
    applicant: ApplicantFacts,
    *,
    as_of: date | None = None,
    tolerance: Decimal = Decimal("0.10"),
    max_document_age_days: int | None = None,
) -> list[CrossDocFinding]:
    out: list[CrossDocFinding] = []

    def add(code, severity, fields, refs):
        out.append(
            CrossDocFinding(
                code=code, severity=severity, fields=sorted(fields), evidence_refs=sorted(set(refs))
            )
        )

    # 1. duplicated and contradictory fields inside one document
    for a in analyses:
        tag = a.doc_type.value.upper()
        for name in a.ambiguous_fields:
            add(
                f"AMBIGUOUS_FIELD_{tag}_{name.upper()}",
                "error",
                [name],
                [c.evidence_ref for c in a.candidates(name)],
            )
        for name in a.duplicate_fields:
            add(
                f"DUPLICATE_FIELD_{tag}_{name.upper()}",
                "warning",
                [name],
                [c.evidence_ref for c in a.candidates(name)],
            )

    # 2. applicant identity (name) consistency across documents and against the application
    named = [(a, f) for a in analyses for f in a.fields if f.name in ID_FIELDS]
    names = {_norm(f.value) for _, f in named}
    if len(names) > 1:
        add(
            "NAME_MISMATCH_ACROSS_DOCUMENTS",
            "error",
            list(ID_FIELDS & {f.name for _, f in named}),
            [f.evidence_ref for _, f in named],
        )
    if applicant.name and names and _norm(applicant.name) not in names:
        add(
            "NAME_DOES_NOT_MATCH_APPLICANT",
            "error",
            ["full_name"],
            [f.evidence_ref for _, f in named] + ["application:full_name"],
        )

    # 3. date of birth: every identity-document value must equal the declared one
    if applicant.date_of_birth is not None:
        dobs = [f for a in analyses for f in a.fields if f.name == "date_of_birth"]
        if any(_date(f.value) != applicant.date_of_birth for f in dobs):
            add(
                "DOB_MISMATCH",
                "error",
                ["date_of_birth"],
                [f.evidence_ref for f in dobs] + ["application:date_of_birth"],
            )

    # 4. employer consistency across documents and against the application
    emp = [f for a in analyses for f in a.fields if f.name == "employer_name"]
    employers = {_norm(f.value) for f in emp}
    if len(employers) > 1:
        add(
            "EMPLOYER_MISMATCH_ACROSS_DOCUMENTS",
            "error",
            ["employer_name"],
            [f.evidence_ref for f in emp],
        )
    if applicant.employer and employers and _norm(applicant.employer) not in employers:
        add(
            "EMPLOYER_DOES_NOT_MATCH_APPLICANT",
            "error",
            ["employer_name"],
            [f.evidence_ref for f in emp] + ["application:employer_name"],
        )

    # 5. monthly salary / credits against declared income (ambiguous values are reported above, not compared)
    d = applicant.declared_income
    if d is not None and d > 0:
        for a in analyses:
            for fname in ("monthly_salary", "average_monthly_credit"):
                f = a.field(fname)
                if f and f.money is not None and abs(f.money - d) / d > tolerance:
                    add(
                        f"INCOME_MISMATCH_{a.doc_type.value.upper()}",
                        "error",
                        [fname],
                        [f.evidence_ref, "application:gross_monthly_income"],
                    )

    # 6. document dates
    if as_of is not None:
        for a in analyses:
            tag = a.doc_type.value.upper()
            for f in a.candidates("issue_date"):
                issued = _date(f.value)
                if issued and issued > as_of:
                    add(f"DOCUMENT_DATE_IN_FUTURE_{tag}", "error", ["issue_date"], [f.evidence_ref])
                elif (
                    issued
                    and max_document_age_days is not None
                    and as_of - issued > timedelta(days=max_document_age_days)
                ):
                    add(f"DOCUMENT_STALE_{tag}", "error", ["issue_date"], [f.evidence_ref])
            for f in a.candidates("expiry_date"):
                expires = _date(f.value)
                if expires and expires < as_of and a.doc_type is DocumentType.IDENTITY_DOCUMENT:
                    add("IDENTITY_DOCUMENT_EXPIRED", "error", ["expiry_date"], [f.evidence_ref])
    return sorted(out, key=lambda x: (x.code, x.evidence_refs))


def error_codes(findings: list[CrossDocFinding]) -> list[str]:
    return sorted({f.code for f in findings if f.severity == "error"})
