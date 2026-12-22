"""Case intake and material amendments."""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID, uuid4

from loanflow.domain.enums import ApplicationStatus, AuditEventType
from loanflow.domain.models import Applicant, CreditReport, IncomeAssessment, LoanApplication
from loanflow.persistence.container import Repositories
from loanflow.persistence.errors import DuplicateRecordError, NotFoundError
from loanflow.workflow.audit import AuditLogger
from loanflow.workflow.checkpoint import CheckpointStore
from loanflow.workflow.errors import ApprovalError
from loanflow.workflow.identity import SYSTEM, Principal
from loanflow.workflow.lifecycle_service import LifecycleService

S = ApplicationStatus
_REOPEN = {S.ASSESSMENT_IN_PROGRESS, S.PENDING_UNDERWRITING, S.PENDING_HUMAN_REVIEW}


@dataclass(frozen=True)
class CaseFile:
    applicant: Applicant
    application: LoanApplication
    credit_report: CreditReport | None = None
    income_assessment: IncomeAssessment | None = None


class CaseService:
    def __init__(
        self, repos: Repositories, lifecycle: LifecycleService, audit: AuditLogger
    ) -> None:
        self.repos, self.lifecycle, self.audit = repos, lifecycle, audit
        self.checkpoints = CheckpointStore(repos)

    def submit(self, case: CaseFile) -> UUID:
        """Persist a DRAFT case atomically, then submit it. Idempotent failure on duplicates."""
        app = case.application.model_copy(update={"status": S.DRAFT})
        with self.repos.db.transaction():
            self._ensure_applicant(case.applicant)
            self.repos.applications.add(app)
            if case.credit_report:
                self.repos.case_data.put_credit_report(case.credit_report)
            if case.income_assessment:
                self.repos.case_data.put_income_assessment(case.income_assessment)
            self.audit.record(
                AuditEventType.APPLICATION_SUBMITTED,
                SYSTEM,
                app.application_id,
                {"product_id": app.product_id, "tenor_months": app.tenor_months},
            )
            self.lifecycle.transition(app.application_id, S.SUBMITTED, SYSTEM, "submitted")
        return app.application_id

    def _ensure_applicant(self, applicant: Applicant) -> None:
        """A returning applicant may open another application; their stored data must not differ."""
        try:
            stored = self.repos.applicants.get(applicant.applicant_id)
        except NotFoundError:
            self.repos.applicants.add(applicant)
            return
        if stored != applicant:
            raise DuplicateRecordError("applicant id exists with different data")

    def amend(
        self,
        application_id: UUID,
        principal: Principal = SYSTEM,
        *,
        requested_amount: Decimal | None = None,
        tenor_months: int | None = None,
        credit_report: CreditReport | None = None,
        income_assessment: IncomeAssessment | None = None,
    ) -> None:
        """Apply a material change. Any in-flight assessment or recommendation becomes stale."""
        with self.repos.db.transaction():
            app, version = self.repos.applications.get(application_id)
            if app.status in {S.APPROVED, S.REJECTED}:
                raise ApprovalError("a decided application cannot be amended")
            changes = {}
            if requested_amount is not None:
                changes["requested_amount"] = requested_amount
            if tenor_months is not None:
                changes["tenor_months"] = tenor_months
            if changes:
                updated = LoanApplication.model_validate({**app.model_dump(), **changes})
                self.repos.applications.update_material(updated, version)
            if credit_report:
                self.repos.case_data.put_credit_report(credit_report)
            if income_assessment:
                self.repos.case_data.put_income_assessment(income_assessment)
            fields = sorted(changes)
            fields += ["credit_report"] if credit_report else []
            fields += ["income_assessment"] if income_assessment else []
            self.audit.record(
                AuditEventType.MATERIAL_CHANGE, principal, application_id, {"fields": fields}
            )
            if app.status in _REOPEN:
                self.lifecycle.transition(application_id, S.VALIDATING, SYSTEM, "material change")
                cp = self.checkpoints.load(application_id)
                self.checkpoints.reset(application_id, cp[0].correlation_id if cp else str(uuid4()))
            elif app.status is S.RETURNED_FOR_INFORMATION:
                self.lifecycle.transition(
                    application_id, S.SUBMITTED, SYSTEM, "information supplied"
                )
                self.checkpoints.reset(application_id, str(uuid4()))
