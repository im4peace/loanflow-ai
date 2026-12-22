from loanflow.domain.errors import LoanFlowError


class AccessDeniedError(LoanFlowError):
    """Caller is not an authenticated principal with the required role."""


class ApprovalError(LoanFlowError):
    """An approval request is invalid for the application's current state."""


class StaleApprovalError(ApprovalError):
    """The recommendation or the application changed since the reviewer saw it."""


class DecisionRequiresApprovalServiceError(LoanFlowError):
    """Binding decisions can only be applied through ApprovalService."""
