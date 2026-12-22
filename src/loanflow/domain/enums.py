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
    SUBMITTED = "submitted"
    IN_REVIEW = "in_review"
    PENDING_HUMAN_DECISION = "pending_human_decision"
    APPROVED = "approved"
    DECLINED = "declined"
    BOOKED = "booked"  # simulated booking, only after human approval
    DISBURSED = "disbursed"  # simulated disbursement
    WITHDRAWN = "withdrawn"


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
    LOAN_BOOKED = "loan_booked"
    LOAN_DISBURSED = "loan_disbursed"


class PolicySeverity(StrEnum):
    HARD = "hard"  # failing makes the application ineligible under policy
    REFER = "refer"  # failing requires human review
