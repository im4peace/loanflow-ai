"""Deterministic classification, field extraction, consistency checks and injection flagging.

Rule-based on purpose: document text is untrusted, so it is parsed by fixed patterns and never
interpreted as instructions. Output is structured evidence only.
"""

# ruff: noqa: E501  (the injection pattern table is clearer on single lines)
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class DocumentType(StrEnum):
    SALARY_CERTIFICATE = "salary_certificate"
    BANK_STATEMENT = "bank_statement"
    EMPLOYMENT_LETTER = "employment_letter"
    IDENTITY_DOCUMENT = "identity_document"  # fictional, synthetic
    UNKNOWN = "unknown"


REQUIRED_FIELDS: dict[DocumentType, tuple[str, ...]] = {
    DocumentType.SALARY_CERTIFICATE: ("employee_name", "employer_name", "monthly_salary"),
    DocumentType.BANK_STATEMENT: ("account_holder", "average_monthly_credit"),
    DocumentType.EMPLOYMENT_LETTER: ("employee_name", "employer_name", "employment_start_date"),
    DocumentType.IDENTITY_DOCUMENT: ("full_name", "date_of_birth", "document_reference"),
    DocumentType.UNKNOWN: (),
}
_CLASSIFIERS: tuple[tuple[DocumentType, tuple[str, ...]], ...] = (
    (DocumentType.SALARY_CERTIFICATE, ("salary certificate",)),
    (DocumentType.BANK_STATEMENT, ("bank statement", "account statement")),
    (DocumentType.EMPLOYMENT_LETTER, ("employment letter", "letter of employment")),
    (DocumentType.IDENTITY_DOCUMENT, ("synthetic identity card", "fictional identity")),
)
_LABELS: dict[str, tuple[str, ...]] = {
    "employee_name": ("employee name",),
    "employer_name": ("employer",),
    "monthly_salary": ("monthly salary (aed)", "monthly salary"),
    "account_holder": ("account holder",),
    "average_monthly_credit": ("average monthly credit (aed)", "average monthly credit"),
    "employment_start_date": ("employment start date", "date of joining"),
    "full_name": ("full name",),
    "date_of_birth": ("date of birth",),
    "document_reference": ("document reference",),
    "issue_date": ("date of issue", "issue date", "issued on"),
    "expiry_date": ("date of expiry", "expiry date"),
}
# Read when present, never required (their absence is not a defect).
OPTIONAL_FIELDS: dict[DocumentType, tuple[str, ...]] = {
    DocumentType.SALARY_CERTIFICATE: ("issue_date",),
    DocumentType.BANK_STATEMENT: ("issue_date",),
    DocumentType.EMPLOYMENT_LETTER: ("issue_date",),
    DocumentType.IDENTITY_DOCUMENT: ("issue_date", "expiry_date"),
    DocumentType.UNKNOWN: (),
}
_DATE_FIELDS = {"date_of_birth", "employment_start_date", "issue_date", "expiry_date"}
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MONEY_FIELDS = {"monthly_salary", "average_monthly_credit"}
_MONEY = re.compile(r"^\s*(?:AED\s*)?(\d{1,3}(?:,\d{3})*|\d+)(\.\d{1,2})?\s*$")
_SYN_DOC = re.compile(r"^SYN-[A-Z0-9-]{3,24}$")

from loanflow.documents.injection import LEGACY as INJECTION_PATTERNS  # noqa: E402,F401  (kept for compatibility)
from loanflow.documents.injection import detect as _detect_injection  # noqa: E402


class ExtractedField(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    value: str
    money: Decimal | None = None
    evidence_ref: str  # "<document_id>:p<page>:l<line>"


class DocumentAnalysis(BaseModel):
    """Structured evidence from one document. Contains extracted values: handle as personal data."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document_id: str
    doc_type: DocumentType
    fields: list[ExtractedField] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    invalid_fields: list[str] = Field(default_factory=list)
    injection_flags: list[str] = Field(default_factory=list)
    page_count: int = 0
    rejected_reason: str | None = None

    def candidates(self, name: str) -> list[ExtractedField]:
        """Every value found for a field, in document order, each with its own evidence reference."""
        return [f for f in self.fields if f.name == name]

    @property
    def ambiguous_fields(self) -> list[str]:
        """Fields with two or more DIFFERENT values. No value is chosen for these."""
        return sorted(
            {
                f.name
                for f in self.fields
                if len({_value_key(c) for c in self.candidates(f.name)}) > 1
            }
        )

    @property
    def duplicate_fields(self) -> list[str]:
        """Fields repeated with the SAME value (redundant, not contradictory)."""
        out = set()
        for n in {f.name for f in self.fields}:
            c = self.candidates(n)
            if len(c) > 1 and len({_value_key(x) for x in c}) == 1:
                out.add(n)
        return sorted(out)

    def field(self, name: str) -> ExtractedField | None:
        """The field's value, or None when it is absent OR ambiguous. Never picks between conflicting values."""
        c = self.candidates(name)
        if not c or name in self.ambiguous_fields:
            return None
        return c[0]

    @property
    def usable(self) -> bool:
        return self.rejected_reason is None and self.doc_type is not DocumentType.UNKNOWN


def _value_key(f: "ExtractedField") -> str:
    return str(f.money) if f.money is not None else re.sub(r"\s+", " ", f.value.strip().lower())


def classify(text: str) -> DocumentType:
    head = text[:600].lower()
    for doc_type, needles in _CLASSIFIERS:
        if any(n in head for n in needles):
            return doc_type
    return DocumentType.UNKNOWN


def detect_injection(text: str) -> list[str]:
    """Layered detection (see documents/injection.py). Evidence for a human, not a security boundary."""
    return _detect_injection(text)


def parse_money(raw: str) -> Decimal | None:
    m = _MONEY.match(raw)
    if not m:
        return None
    try:
        return Decimal(m.group(1).replace(",", "") + (m.group(2) or "")).quantize(Decimal("0.01"))
    except InvalidOperation:  # pragma: no cover - regex guarantees digits
        return None


def analyse(document_id: str, pages: list[list[str]]) -> DocumentAnalysis:
    text = "\n".join(line for page in pages for line in page)
    doc_type = classify(text)
    flags = detect_injection(text)
    if doc_type is DocumentType.UNKNOWN:
        return DocumentAnalysis(
            document_id=document_id, doc_type=doc_type, injection_flags=flags,
            page_count=len(pages), rejected_reason="UNCLASSIFIED_DOCUMENT",
        )  # fmt: skip
    wanted = set(REQUIRED_FIELDS[doc_type]) | set(OPTIONAL_FIELDS[doc_type])
    found: list[ExtractedField] = []
    invalid: list[str] = []
    for p_no, page in enumerate(pages, start=1):
        for l_no, line in enumerate(page, start=1):
            label, sep, value = line.partition(":")
            if not sep:
                continue
            key = label.strip().lower()
            for name, labels in _LABELS.items():
                if name not in wanted or key not in labels or not value.strip():
                    continue
                v = value.strip()[:120]
                money = parse_money(v) if name in _MONEY_FIELDS else None
                bad = (
                    (name in _MONEY_FIELDS and money is None)
                    or (name == "document_reference" and not _SYN_DOC.match(v))
                    or (name in _DATE_FIELDS and not _valid_date(v))
                )
                if bad:
                    invalid.append(name)
                    continue
                # every candidate is kept: a later line is NOT discarded and an earlier one is NOT preferred
                found.append(
                    ExtractedField(
                        name=name,
                        value=v,
                        money=money,
                        evidence_ref=f"{document_id}:p{p_no}:l{l_no}",
                    )
                )
    have = {f.name for f in found}
    missing = [f for f in REQUIRED_FIELDS[doc_type] if f not in have and f not in invalid]
    return DocumentAnalysis(
        document_id=document_id, doc_type=doc_type, fields=found,
        missing_fields=missing, invalid_fields=sorted(set(invalid)),
        injection_flags=flags, page_count=len(pages),
    )  # fmt: skip


def _valid_date(v: str) -> bool:
    if not _ISO_DATE.match(v):
        return False
    try:
        date.fromisoformat(v)
    except ValueError:
        return False
    return True


def consistency_issues(
    analyses: list[DocumentAnalysis],
    *,
    declared_income: Decimal | None = None,
    applicant_name: str | None = None,
    tolerance: Decimal = Decimal("0.10"),
) -> list[str]:
    """Cross-document error CODES (no values, safe to audit). Thin wrapper over crosscheck.cross_check."""
    from loanflow.documents.crosscheck import ApplicantFacts, cross_check, error_codes

    facts = ApplicantFacts(name=applicant_name, declared_income=declared_income)
    return error_codes(cross_check(analyses, facts, tolerance=tolerance))
