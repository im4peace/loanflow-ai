from fastapi import APIRouter, Depends, Request

from loanflow.api.deps import CAPS, current_ctx, get_state, locked, require
from loanflow.api.schemas import LoginIn, LoginOut, UserCreateIn, UserOut
from loanflow.api.state import AppState
from loanflow.auth.service import ROLE_LABELS, AuthContext, User

router = APIRouter(prefix="/auth", tags=["auth"])
users_router = APIRouter(prefix="/users", tags=["administration"])


def user_out(u: User) -> UserOut:
    return UserOut(
        user_id=u.user_id, username=u.username, display_name=u.display_name, role=u.role,
        role_label=ROLE_LABELS[u.role], active=u.active, capabilities=sorted(CAPS[u.role]),
    )  # fmt: skip


@router.post(
    "/login", response_model=LoginOut, summary="Sign in; returns an expiring session token"
)
def login(
    body: LoginIn, request: Request, state: AppState = Depends(get_state), _: None = Depends(locked)
) -> LoginOut:
    client = request.client.host if request.client else "unknown"
    res = state.auth.login(body.username, body.password, client)
    return LoginOut(access_token=res.token, expires_at=res.expires_at, user=user_out(res.user))


@router.post("/logout", status_code=204, summary="Revoke the current session")
def logout(ctx: AuthContext = Depends(current_ctx), state: AppState = Depends(get_state)) -> None:
    state.auth.logout(ctx)


@router.get("/me", response_model=UserOut, summary="The authenticated user and capabilities")
def me(ctx: AuthContext = Depends(current_ctx)) -> UserOut:
    return user_out(ctx.user)


@users_router.get("", response_model=list[UserOut])
def list_users(
    _: AuthContext = Depends(require("user:manage")), state: AppState = Depends(get_state)
) -> list[UserOut]:
    return [user_out(u) for u in state.auth.list_users()]


@users_router.post("", response_model=UserOut, status_code=201)
def create_user(
    body: UserCreateIn,
    ctx: AuthContext = Depends(require("user:manage")),
    state: AppState = Depends(get_state),
) -> UserOut:
    u = state.auth.create_user(
        body.username, body.display_name, body.role, body.password, ctx.principal
    )
    return user_out(u)
