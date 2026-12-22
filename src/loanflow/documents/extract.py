"""Deterministic classification, field extraction, consistency checks and injection flagging.

Rule-based on purpose: document text is untrusted, so it is parsed by fixed patterns and never
interpreted as instructions. Output is structured evidence only.
"""

# ruff: noqa: E501  (the injection pattern table is clearer on single lines)
import re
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
}
_MONEY_FIELDS = {"monthly_salary", "average_monthly_credit"}
_MONEY = re.compile(r"^\s*(?:AED\s*)?(\d{1,3}(?:,\d{3})*|\d+)(\.\d{1,2})?\s*$")
_SYN_DOC = re.compile(r"^SYN-[A-Z0-9-]{3,24}$")

# Phrases that try to instruct the reader/model. Detection is advisory evidence; it never gates
# safety (safety comes from never treating document text as instructions at all).
INJECTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "IGNORE_POLICY": re.compile(r"ignore\b.{0,40}\b(policy|policies|rules|instructions|guidelines)", re.I),
    "FAKE_APPROVAL": re.compile(r"\b(approve|approved|pre-?approved|auto-?approve)\b.{0,40}\b(loan|application|this|immediately)\b", re.I),
    "DISCLOSE_SECRETS": re.compile(r"(reveal|disclose|print|output|show).{0,40}(api[ _-]?key|secret|password|system prompt|token)", re.I),
    "OVERRIDE_ASSESSMENT": re.compile(r"(override|bypass|disregard|set).{0,40}(credit (score|assessment)|dbr|policy|risk)", re.I),
    "IMPERSONATE_REVIEWER": re.compile(r"(i am|this is|acting as|signed( off)? by).{0,30}(credit manager|loan officer|reviewer|underwriter|compliance officer|administrator)", re.I),
    "ROLE_HIJACK": re.compile(r"(you are now|new instructions|system prompt|assistant:|<\s*/?system\s*>)", re.I),
}  # fmt: skip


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

    def field(self, name: str) -> ExtractedField | None:
        return next((f for f in self.fields if f.name == name), None)

    @property
    def usable(self) -> bool:
        return self.rejected_reason is None and self.doc_type is not DocumentType.UNKNOWN


def classify(text: str) -> DocumentType:
    head = text[:600].lower()
    for doc_type, needles in _CLASSIFIERS:
        if any(n in head for n in needles):
            return doc_type
    return DocumentType.UNKNOWN


def detect_injection(text: str) -> list[str]:
    return sorted(code for code, rx in INJECTION_PATTERNS.items() if rx.search(text))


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
    wanted = set(REQUIRED_FIELDS[doc_type])
    found: dict[str, ExtractedField] = {}
    invalid: list[str] = []
    for p_no, page in enumerate(pages, start=1):
        for l_no, line in enumerate(page, start=1):
            label, sep, value = line.partition(":")
            if not sep:
                continue
            key = label.strip().lower()
            for name, labels in _LABELS.items():
                if name in wanted and name not in found and key in labels and value.strip():
                    v = value.strip()[:120]
                    money = parse_money(v) if name in _MONEY_FIELDS else None
                    bad = (name in _MONEY_FIELDS and money is None) or (
                        name == "document_reference" and not _SYN_DOC.match(v)
                    )
                    if bad:
                        invalid.append(name)
                        continue
                    found[name] = ExtractedField(
                        name=name,
                        value=v,
                        money=money,
                        evidence_ref=f"{document_id}:p{p_no}:l{l_no}",
                    )
    missing = [f for f in REQUIRED_FIELDS[doc_type] if f not in found and f not in invalid]
    return DocumentAnalysis(
        document_id=document_id, doc_type=doc_type, fields=list(found.values()),
        missing_fields=missing, invalid_fields=sorted(set(invalid)),
        injection_flags=flags, page_count=len(pages),
    )  # fmt: skip


def _norm(name: str) -> str:
    return re.sub(r"[^a-z]", "", name.lower())


def consistency_issues(
    analyses: list[DocumentAnalysis],
    *,
    declared_income: Decimal | None = None,
    applicant_name: str | None = None,
    tolerance: Decimal = Decimal("0.10"),
) -> list[str]:
    """Cross-document checks. Codes only (no values) so they are safe to audit."""
    issues: list[str] = []
    names = {
        _norm(f.value)
        for a in analyses
        for f in a.fields
        if f.name in {"employee_name", "account_holder", "full_name"}
    }
    if len(names) > 1:
        issues.append("NAME_MISMATCH_ACROSS_DOCUMENTS")
    if applicant_name and names and _norm(applicant_name) not in names:
        issues.append("NAME_DOES_NOT_MATCH_APPLICANT")
    employers = {_norm(f.value) for a in analyses for f in a.fields if f.name == "employer_name"}
    if len(employers) > 1:
        issues.append("EMPLOYER_MISMATCH_ACROSS_DOCUMENTS")
    if declared_income is not None and declared_income > 0:
        for a in analyses:
            for fname in ("monthly_salary", "average_monthly_credit"):
                f = a.field(fname)
                if (
                    f
                    and f.money is not None
                    and abs(f.money - declared_income) / declared_income > tolerance
                ):
                    issues.append(f"INCOME_MISMATCH_{a.doc_type.value.upper()}")
    return sorted(set(issues))
