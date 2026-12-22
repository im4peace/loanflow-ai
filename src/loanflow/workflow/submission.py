"""Duplicate-submission prevention.

Two submissions with the same applicant reference, product, amount, tenor and purpose are the
same loan request. The check and the insert share one BEGIN IMMEDIATE transaction, so concurrent
submitters (threads or processes) cannot both win. A duplicate returns the ORIGINAL application id.
"""

import hashlib
from dataclasses import dataclass
from uuid import UUID

from loanflow.domain.enums import ApplicationStatus, AuditEventType
from loanflow.domain.fingerprint import canonical_json
from loanflow.persistence.container import Repositories
from loanflow.workflow.audit import AuditLogger
from loanflow.workflow.case_service import CaseFile, CaseService
from loanflow.workflow.identity import SYSTEM

_REUSABLE = {ApplicationStatus.REJECTED}  # a rejected request may be resubmitted identically


@dataclass(frozen=True)
class SubmissionResult:
    application_id: UUID
    duplicate: bool


def dedupe_key(case: CaseFile) -> str:
    a, app = case.applicant, case.application
    material = {
        "ref": a.national_id_ref,
        "product": app.product_id,
        "amount": str(app.requested_amount),
        "tenor": app.tenor_months,
        "purpose": app.purpose.value,
    }
    return hashlib.sha256(canonical_json(material).encode()).hexdigest()


class SubmissionService:
    def __init__(self, repos: Repositories, cases: CaseService, audit: AuditLogger) -> None:
        self.repos, self.cases, self.audit = repos, cases, audit

    def submit(self, case: CaseFile) -> SubmissionResult:
        key = dedupe_key(case)
        with self.repos.db.transaction():
            existing = self.repos.dedupe.get(key)
            if existing is not None:
                status = self.repos.applications.get(existing)[0].status
                if status not in _REUSABLE:
                    self.audit.record(
                        AuditEventType.DUPLICATE_REJECTED,
                        SYSTEM,
                        existing,
                        {"original_application_id": str(existing), "status": status.value},
                    )
                    return SubmissionResult(existing, True)
            new_id = self.cases.submit(case)
            self.repos.dedupe.put(key, new_id)
        return SubmissionResult(new_id, False)
