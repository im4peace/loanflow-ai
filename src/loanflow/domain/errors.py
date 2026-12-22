class LoanFlowError(Exception):
    """Base class for LoanFlow errors."""


class InvalidFinancialInputError(LoanFlowError, ValueError):
    """A financial calculation received an invalid input."""


class PolicyConfigError(LoanFlowError, ValueError):
    """A policy or product configuration file is invalid."""
