"""Document Intelligence Agent.

Treats every byte of a document as UNTRUSTED DATA. It is rule-based: no LLM is called, so raw
document text can never reach an external model, and nothing inside a document can act as an
instruction. Injection phrases are flagged as evidence for a human; they change nothing else.
"""

import base64
import binascii
from decimal import Decimal

from loanflow.agents.base import AgentOutcome, BaseAgent
from loanflow.agents.schemas import (
    DocumentIntelligenceInput,
    DocumentIntelligenceResult,
    DocumentSummary,
)
from loanflow.documents.crosscheck import ApplicantFacts, cross_check, error_codes
from loanflow.documents.errors import DocumentError
from loanflow.documents.extract import (
    DocumentAnalysis,
    DocumentType,
    analyse,
)
from loanflow.documents.limits import DocumentLimits, validate_upload
from loanflow.documents.pdf import extract_pdf_text
from loanflow.domain.enums import AgentName


class DocumentIntelligenceAgent(BaseAgent[DocumentIntelligenceInput, DocumentIntelligenceResult]):
    name = AgentName.DOCUMENT_INTELLIGENCE
    output_model = DocumentIntelligenceResult
    max_retries = 0

    def __init__(self, limits: DocumentLimits | None = None) -> None:
        self.limits = limits or DocumentLimits()

    def summarize_input(self, application_id, inp):
        return (
            f"application={application_id} documents={len(inp.documents)}"  # no content, no names
        )

    def summarize_output(self, out):
        return f"complete={out.complete} issues={len(out.issue_codes)} docs={len(out.documents)}"

    def evidence_refs(self, application_id, inp):
        return [
            f"application:{application_id}",
            *[f"document:{d.document_id}" for d in inp.documents],
        ]

    def _one(self, doc) -> tuple[DocumentSummary, DocumentAnalysis | None]:
        try:
            raw = base64.b64decode(doc.content_b64, validate=True)
            validate_upload(doc.filename, raw, self.limits)
            pdf = extract_pdf_text(raw, self.limits)
        except (DocumentError, binascii.Error, ValueError) as exc:
            code = exc.code if isinstance(exc, DocumentError) else "MALFORMED_DOCUMENT"
            return (
                DocumentSummary(
                    document_id=doc.document_id, doc_type="unknown", fields_found=[],
                    missing_fields=[], invalid_fields=[], injection_flags=[],
                    evidence_refs=[f"document:{doc.document_id}"], rejected_reason=code,
                ),
                None,
            )  # fmt: skip
        a = analyse(doc.document_id, pdf.pages)
        return (
            DocumentSummary(
                document_id=doc.document_id, doc_type=a.doc_type.value,
                fields_found=[f.name for f in a.fields], missing_fields=a.missing_fields,
                invalid_fields=a.invalid_fields, injection_flags=a.injection_flags,
                evidence_refs=[f.evidence_ref for f in a.fields] or [f"document:{doc.document_id}"],
                rejected_reason=a.rejected_reason,
            ),
            a,
        )  # fmt: skip

    def execute(self, inp: DocumentIntelligenceInput) -> AgentOutcome[DocumentIntelligenceResult]:
        pairs = [self._one(d) for d in inp.documents[: self.limits.max_documents]]
        issues: list[str] = []
        if len(inp.documents) > self.limits.max_documents:
            issues.append("TOO_MANY_DOCUMENTS")
        analyses = [a for _, a in pairs if a is not None and a.usable]
        present = {a.doc_type.value for a in analyses}
        missing_types = [t for t in inp.required_types if t not in present]
        issues += [f"MISSING_DOCUMENT_{t.upper()}" for t in missing_types]
        for summary, _ in pairs:
            if summary.rejected_reason:
                issues.append(f"REJECTED_{summary.rejected_reason}")
            issues += [
                f"MISSING_FIELD_{summary.doc_type.upper()}_{f.upper()}"
                for f in summary.missing_fields
            ]
            issues += [
                f"INVALID_FIELD_{summary.doc_type.upper()}_{f.upper()}"
                for f in summary.invalid_fields
            ]
        findings = cross_check(
            analyses,
            ApplicantFacts(
                name=inp.applicant_name, date_of_birth=inp.applicant_dob,
                employer=inp.applicant_employer, declared_income=inp.declared_income,
            ),
            as_of=inp.as_of, tolerance=inp.income_tolerance,
            max_document_age_days=inp.max_document_age_days,
        )  # fmt: skip
        cons = error_codes(findings)
        issues += cons
        injection = any(s.injection_flags for s, _ in pairs)
        if injection:
            issues.append("PROMPT_INJECTION_SUSPECTED")
        salary = next(
            (
                f.money
                for a in analyses
                if a.doc_type is DocumentType.SALARY_CERTIFICATE
                if (f := a.field("monthly_salary")) is not None
            ),
            None,
        )
        ambiguous = sorted(f"{a.doc_type.value}.{n}" for a in analyses for n in a.ambiguous_fields)
        out = DocumentIntelligenceResult(
            complete=not issues,
            documents=[s for s, _ in pairs],
            missing_document_types=missing_types,
            consistency_issues=cons,
            injection_detected=injection,
            documented_income=salary if isinstance(salary, Decimal) else None,
            issue_codes=sorted(set(issues)),
            findings=findings,
            ambiguous=ambiguous,
        )
        return AgentOutcome(out)
