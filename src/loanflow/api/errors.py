"""One error model for every failure: {"error": {code, message, correlation_id, details?}}."""

from contextvars import ContextVar

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from loanflow.auth.service import AuthError, RateLimitedError, UserError
from loanflow.documents.errors import (
    DocumentError,
    FileTooLargeError,
    UnsupportedFileTypeError,
)
from loanflow.domain.lifecycle import InvalidTransitionError
from loanflow.evaluation.governance import GovernanceError
from loanflow.integrations.errors import IntegrationConfigError
from loanflow.persistence.errors import (
    ConcurrencyError,
    DuplicateRecordError,
    NotFoundError,
)
from loanflow.workflow.errors import AccessDeniedError, ApprovalError, StaleApprovalError

correlation_id_var: ContextVar[str] = ContextVar("correlation_id", default="-")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: list | None = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def body(code: str, message: str, details: list | None = None) -> dict:
    err: dict = {"code": code, "message": message, "correlation_id": correlation_id_var.get()}
    if details:
        err["details"] = details
    return {"error": err}


def _resp(status: int, code: str, message: str, details=None, headers=None) -> JSONResponse:
    return JSONResponse(body(code, message, details), status_code=status, headers=headers)


# exception type -> (status, code); first isinstance match wins (order matters)
_MAP: list[tuple[type[Exception], int, str]] = [
    (StaleApprovalError, 409, "STALE_RECOMMENDATION"),
    (InvalidTransitionError, 409, "INVALID_STATE_TRANSITION"),
    (ApprovalError, 409, "DECISION_REJECTED"),
    (ConcurrencyError, 409, "CONCURRENT_MODIFICATION"),
    (DuplicateRecordError, 409, "DUPLICATE"),
    (NotFoundError, 404, "NOT_FOUND"),
    (AccessDeniedError, 403, "FORBIDDEN"),
    (FileTooLargeError, 413, "FILE_TOO_LARGE"),
    (UnsupportedFileTypeError, 415, "UNSUPPORTED_FILE_TYPE"),
    (DocumentError, 400, "DOCUMENT_REJECTED"),
    (UserError, 422, "INVALID_USER"),
    (IntegrationConfigError, 422, "INVALID_SIMULATION_CONFIG"),
    (GovernanceError, 422, "GOVERNANCE_REFUSED"),
]


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(_: Request, exc: ApiError):
        return _resp(exc.status, exc.code, exc.message, exc.details)

    @app.exception_handler(AuthError)
    async def _auth(_: Request, exc: AuthError):
        return _resp(401, "UNAUTHENTICATED", str(exc), headers={"WWW-Authenticate": "Bearer"})

    @app.exception_handler(RateLimitedError)
    async def _rate(_: Request, exc: RateLimitedError):
        return _resp(429, "RATE_LIMITED", str(exc), headers={"Retry-After": str(exc.retry_after_s)})

    @app.exception_handler(RequestValidationError)
    async def _val(_: Request, exc: RequestValidationError):
        details = [
            {"field": ".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0]), "issue": e["msg"]}
            for e in exc.errors()
        ]
        return _resp(422, "VALIDATION_ERROR", "request validation failed", details)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 401: "UNAUTHENTICATED"}.get(
            exc.status_code, "HTTP_ERROR"
        )
        return _resp(exc.status_code, code, str(exc.detail))

    def _mapped(status: int, code: str):
        async def handler(_: Request, exc: Exception):
            return _resp(status, code, str(exc))

        return handler

    # one handler per class: these are answered by ExceptionMiddleware (not re-raised)
    for typ, status, code in _MAP:
        app.add_exception_handler(typ, _mapped(status, code))

    @app.exception_handler(Exception)
    async def _any(_: Request, exc: Exception):
        # never leak internals: the correlation id lets an operator find the log line
        return _resp(500, "INTERNAL_ERROR", "unexpected server error")
