from loanflow.domain.errors import LoanFlowError


class PersistenceError(LoanFlowError):
    pass


class NotFoundError(PersistenceError):
    pass


class DuplicateRecordError(PersistenceError):
    """A unique identifier or idempotency key already exists."""


class ConcurrencyError(PersistenceError):
    """Optimistic-concurrency check failed: the row changed since it was read."""


class MigrationError(PersistenceError):
    pass
