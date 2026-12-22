from collections.abc import Callable, Iterator

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from loanflow.api.errors import ApiError
from loanflow.api.state import AppState
from loanflow.auth.service import AuthContext

_bearer = HTTPBearer(auto_error=False, description="Opaque session token from POST /auth/login")

# role -> capabilities. Authorization is decided here on the server, never from client input.
CAPS: dict[str, frozenset[str]] = {
    "loan_operations": frozenset(
        {"app:create", "app:run", "doc:upload", "sim:configure", "view:own"}
    ),
    "credit_underwriter": frozenset(
        {"view:all", "decide:approve", "decide:decline", "decide:return", "eval:read", "eval:raise"}
    ),
    "risk_reviewer": frozenset(
        {
            "view:all",
            "decide:decline",
            "decide:return",
            "eval:read",
            "eval:raise",
            "eval:decide",
            "model:decide",
        }
    ),
    "auditor": frozenset({"view:all", "audit:read", "audit:verify", "audit:export", "eval:read"}),
    "administrator": frozenset(
        {
            "view:all",
            "app:run",
            "sim:configure",
            "user:manage",
            "audit:read",
            "audit:verify",
            "audit:export",
            "audit:checkpoint",
            "eval:read",
            "eval:raise",
            "model:request",
        }  # fmt: skip
    ),  # no decide:* -- administrators never inherit underwriting authority
}


def get_state(request: Request) -> AppState:
    return request.app.state.loanflow


def locked(state: AppState = Depends(get_state)) -> Iterator[None]:
    """SQLite uses one shared connection, so requests are serialised. Documented limitation."""
    state.lock.acquire()
    try:
        yield
    finally:
        state.lock.release()


def current_ctx(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    state: AppState = Depends(get_state),
    _: None = Depends(locked),
) -> AuthContext:
    return state.auth.authenticate(creds.credentials if creds else None)


def require(*caps: str) -> Callable[..., AuthContext]:
    """Dependency factory: the caller needs at least one of ``caps``."""

    def dep(ctx: AuthContext = Depends(current_ctx), state: AppState = Depends(get_state)):
        if not CAPS[ctx.user.role] & set(caps):
            from loanflow.domain.enums import AuditEventType

            state.svc.audit.record(
                AuditEventType.ACCESS_DENIED, ctx.principal, None,
                {"required": sorted(caps), "role": ctx.user.role},
            )  # fmt: skip
            raise ApiError(403, "FORBIDDEN", f"role {ctx.user.role!r} may not perform this action")
        return ctx

    return dep


def can(ctx: AuthContext, cap: str) -> bool:
    return cap in CAPS[ctx.user.role]
