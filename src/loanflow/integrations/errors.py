from loanflow.domain.errors import LoanFlowError


class IntegrationError(LoanFlowError):
    """Base class. ``retryable`` says whether another attempt could plausibly succeed."""

    retryable = False


class IntegrationTimeoutError(IntegrationError):
    retryable = True


class IntegrationUnavailableError(IntegrationError):
    retryable = True


class IntegrationInvalidResponseError(IntegrationError):
    """The service answered, but the payload failed schema validation. Not retried: a
    deterministic service would return the same malformed answer."""


class IntegrationRejectedError(IntegrationError):
    """The service refused the request (a client error)."""


class CircuitOpenError(IntegrationError):
    """Calls are being short-circuited after repeated failures."""


class IntegrationConfigError(IntegrationError):
    """Invalid simulation setup, or an attempt to use a non-simulation mode."""


class BookingNotAvailableError(LoanFlowError):
    """Loan booking and disbursement do not exist in Phase 3."""
