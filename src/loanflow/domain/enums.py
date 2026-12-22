from enum import StrEnum


class EmploymentStatus(StrEnum):
    SALARIED = "salaried"
    SELF_EMPLOYED = "self_employed"
    UNEMPLOYED = "unemployed"
    RETIRED = "retired"


class LoanPurpose(StrEnum):
    PERSONAL = "personal"
    EDUCATION = "education"
    MEDICAL = "medical"
    HOME_IMPROVEMENT = "home_improvement"
    DEBT_CONSOLIDATION = "debt_consolidation"


class RateMethod(StrEnum):
    REDUCING = "reducing"  # interest on outstanding balance (annuity)
    FLAT = "flat"  # interest on original principal


class ApplicationStatus(StrEnum):
    """Lifecycle states. Transitions are defined in ``domain.lifecycle``."""

    DRAFT = "draft"
    SUBMITTED = "submitted"
    VALIDATING = "validating"
    ASSESSMENT_IN_PROGRESS = "assessment_in_progress"
    POLICY_INELIGIBLE = "policy_ineligible"
    PENDING_UNDERWRITING = "pending_underwriting"
    PENDING_HUMAN_REVIEW = "pending_human_review"
    APPROVED = "approved"  # human-authorised only; no booking in Phase 2
    REJECTED = "rejected"
    RETURNED_FOR_INFORMATION = "returned_for_information"
    FAILED = "failed"


class AgentName(StrEnum):
    ORCHESTRATOR = "loan_orchestrator"
    ONBOARDING = "customer_onboarding"
    DOCUMENT_INTELLIGENCE = "document_intelligence"
    KYC_COMPLIANCE = "kyc_compliance"
    CREDIT_ASSESSMENT = "credit_assessment"
    INCOME_AFFORDABILITY = "income_affordability"
    UNDERWRITING = "underwriting"
    LOAN_BOOKING = "loan_booking"
    AUDIT_GOVERNANCE = "audit_governance"


class ExecutionStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"


class RecommendationOutcome(StrEnum):
    """What an agent may recommend. It is advisory, never binding."""

    RECOMMEND_APPROVE = "recommend_approve"
    RECOMMEND_DECLINE = "recommend_decline"
    REFER_TO_HUMAN = "refer_to_human"


class DecisionOutcome(StrEnum):
    """Binding outcome, recordable only by a human."""

    APPROVED = "approved"
    DECLINED = "declined"
    RETURNED_FOR_INFO = "returned_for_info"


class ActorType(StrEnum):
    HUMAN = "human"
    AGENT = "agent"
    SYSTEM = "system"


class AuditEventType(StrEnum):
    APPLICATION_SUBMITTED = "application_submitted"
    AGENT_EXECUTED = "agent_executed"
    POLICY_EVALUATED = "policy_evaluated"
    RECOMMENDATION_ISSUED = "recommendation_issued"
    HUMAN_DECISION_RECORDED = "human_decision_recorded"
    STATE_TRANSITION = "state_transition"
    MATERIAL_CHANGE = "material_change"
    WORKFLOW_CHECKPOINT = "workflow_checkpoint"
    GOVERNANCE_CHECK = "governance_check"
    ACCESS_DENIED = "access_denied"
    INTEGRATION_CALLED = "integration_called"
    DOCUMENT_RECEIVED = "document_received"
    DUPLICATE_REJECTED = "duplicate_rejected"
    LOGIN_SUCCEEDED = "login_succeeded"
    LOGIN_FAILED = "login_failed"
    LOGIN_RATE_LIMITED = "login_rate_limited"
    LOGOUT = "logout"
    SESSION_REJECTED = "session_rejected"
    USER_MANAGED = "user_managed"
    SCENARIO_CONFIGURED = "scenario_configured"
    CHECKPOINT_PUBLISHED = "checkpoint_published"
    EVAL_RUN_RECORDED = "eval_run_recorded"
    EVAL_EXCEPTION_RAISED = "eval_exception_raised"
    EVAL_EXCEPTION_DECIDED = "eval_exception_decided"
    MODEL_CHANGE_REQUESTED = "model_change_requested"
    MODEL_CHANGE_DECIDED = "model_change_decided"


class PolicySeverity(StrEnum):
    HARD = "hard"  # failing makes the application ineligible under policy
    REFER = "refer"  # failing requires human review
