import hashlib
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from loanflow.domain.enums import ActorType, AuditEventType
from loanflow.domain.errors import LoanFlowError
from loanflow.persistence.container import Repositories
from loanflow.timeutil import now_dubai
from loanflow.workflow.audit import AuditLogger
from loanflow.workflow.identity import SYSTEM, IdentityService, Principal

ROLES = ("loan_operations", "credit_underwriter", "risk_reviewer", "auditor", "administrator")
ROLE_LABELS = {
    "loan_operations": "Loan Operations User",
    "credit_underwriter": "Credit Underwriter",
    "risk_reviewer": "Risk Reviewer",
    "auditor": "Auditor",
    "administrator": "Administrator",
}
MIN_PASSWORD = 12
_FMT = "%Y-%m-%dT%H:%M:%S.%f"
_INSERT_ATTEMPT = "INSERT INTO login_attempts (subject, attempted_at, succeeded) VALUES (?, ?, "


class AuthError(LoanFlowError):
    """Authentication failed (HTTP 401). Messages are deliberately generic."""


class RateLimitedError(LoanFlowError):
    def __init__(self, retry_after_s: int) -> None:
        super().__init__("too many failed login attempts")
        self.retry_after_s = retry_after_s


class UserError(LoanFlowError):
    """Invalid user-management request."""


@dataclass(frozen=True)
class User:
    user_id: UUID
    username: str
    display_name: str
    role: str
    active: bool


@dataclass(frozen=True)
class AuthContext:
    user: User
    principal: Principal
    session_id: str
    expires_at: datetime


@dataclass(frozen=True)
class LoginResult:
    token: str
    expires_at: datetime
    user: User


def _ts(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime(_FMT)


def _parse(s: str) -> datetime:
    return datetime.strptime(s, _FMT).replace(tzinfo=UTC)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _subject(prefix: str, value: str) -> str:
    return f"{prefix}:{hashlib.sha256(value.strip().lower().encode()).hexdigest()[:16]}"


class AuthService:
    def __init__(
        self,
        repos: Repositories,
        identity: IdentityService,
        audit: AuditLogger,
        clock: Callable[[], datetime] = now_dubai,
        *,
        session_ttl_s: int = 1800,
        max_failures: int = 5,
        window_s: int = 300,
        hasher: PasswordHasher | None = None,
    ) -> None:
        self.repos, self.identity, self.audit, self.clock = repos, identity, audit, clock
        self.session_ttl, self.max_failures, self.window = session_ttl_s, max_failures, window_s
        self.hasher = hasher or PasswordHasher()  # argon2id with library defaults
        self._dummy = self.hasher.hash("not-a-real-password-for-timing")
        self.db = repos.db

    # ---------------- users ----------------
    def create_user(
        self, username: str, display_name: str, role: str, password: str, actor: Principal = SYSTEM
    ) -> User:
        username = username.strip().lower()
        if role not in ROLES:
            raise UserError(f"unknown role {role!r}")
        if (
            not (3 <= len(username) <= 40)
            or not username.replace("-", "").replace("_", "").replace(".", "").isalnum()
            or not username.isascii()
        ):
            raise UserError("username must be 3-40 ASCII letters, digits, '.', '-' or '_'")
        if len(password) < MIN_PASSWORD or password.lower() == username:
            raise UserError(f"password must be at least {MIN_PASSWORD} characters")
        uid = uuid4()
        with self.db.transaction() as c:
            if c.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
                raise UserError("username already exists")
            c.execute(
                "INSERT INTO users VALUES (?, ?, ?, ?, ?, 1, ?)",
                (str(uid), username, display_name.strip(), role, self.hasher.hash(password),
                 _ts(self.clock())),
            )  # fmt: skip
            self.audit.record(
                AuditEventType.USER_MANAGED, actor, None,
                {"action": "create", "user_id": str(uid), "role": role},
            )  # fmt: skip
        return User(uid, username, display_name.strip(), role, True)

    def _row_user(self, r) -> User:
        return User(
            UUID(r["user_id"]), r["username"], r["display_name"], r["role"], bool(r["active"])
        )

    def list_users(self) -> list[User]:
        rows = self.db.conn.execute("SELECT * FROM users ORDER BY username").fetchall()
        return [self._row_user(r) for r in rows]

    def set_active(self, user_id: UUID, active: bool, actor: Principal) -> None:
        with self.db.transaction() as c:
            n = c.execute(
                "UPDATE users SET active = ? WHERE user_id = ?", (int(active), str(user_id))
            ).rowcount
            if not n:
                raise UserError("user not found")
            if not active:  # deactivation revokes live sessions immediately
                c.execute(
                    "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                    (_ts(self.clock()), str(user_id)),
                )
            self.audit.record(
                AuditEventType.USER_MANAGED, actor, None,
                {"action": "activate" if active else "deactivate", "user_id": str(user_id)},
            )  # fmt: skip

    # ---------------- login / sessions ----------------
    def _failures(self, subject: str) -> list[datetime]:
        cutoff = _ts(self.clock() - timedelta(seconds=self.window))
        last_ok = self.db.conn.execute(
            "SELECT MAX(attempted_at) m FROM login_attempts WHERE subject = ? AND succeeded = 1",
            (subject,),
        ).fetchone()["m"]
        since = max(cutoff, last_ok or cutoff)
        rows = self.db.conn.execute(
            "SELECT attempted_at FROM login_attempts "
            "WHERE subject = ? AND succeeded = 0 AND attempted_at > ? ORDER BY attempted_at",
            (subject, since),
        ).fetchall()
        return [_parse(r["attempted_at"]) for r in rows]

    def _check_rate(self, subjects: list[str]) -> None:
        for s in subjects:
            fails = self._failures(s)
            if len(fails) >= self.max_failures:
                wait = int(
                    (fails[0] + timedelta(seconds=self.window) - self.clock()).total_seconds()
                )
                raise RateLimitedError(max(wait, 1))

    def _record(self, subjects: list[str], ok: bool) -> None:
        with self.db.transaction() as c:
            for s in subjects:
                c.execute(
                    _INSERT_ATTEMPT + "?)",
                    (s, _ts(self.clock()), int(ok)),
                )

    def login(self, username: str, password: str, client: str = "unknown") -> LoginResult:
        uname = (username or "").strip().lower()
        subjects = [_subject("user", uname), _subject("client", client)]
        try:
            self._check_rate(subjects)
        except RateLimitedError:
            self.audit.record(
                AuditEventType.LOGIN_RATE_LIMITED, SYSTEM, None,
                {"subject": subjects[0], "client": subjects[1]},
            )  # fmt: skip
            raise
        row = self.db.conn.execute("SELECT * FROM users WHERE username = ?", (uname,)).fetchone()
        stored = row["password_hash"] if row else self._dummy  # equalise timing for unknown users
        try:
            self.hasher.verify(stored, password or "")
            good = row is not None and bool(row["active"])
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            good = False
        if not good:
            self._record(subjects, False)
            self.audit.record(
                AuditEventType.LOGIN_FAILED, SYSTEM, None,
                {"subject": subjects[0], "client": subjects[1]},  # hashed; no raw input stored
            )  # fmt: skip
            raise AuthError("invalid username or password")
        user = self._row_user(row)
        token = "lf_" + secrets.token_urlsafe(32)
        now = self.clock()
        expires = now + timedelta(seconds=self.session_ttl)
        with self.db.transaction() as c:
            c.execute(
                "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, NULL)",
                (str(uuid4()), _digest(token), str(user.user_id), _ts(now), _ts(expires)),
            )
            for s in subjects:
                c.execute(
                    _INSERT_ATTEMPT + "1)",
                    (s, _ts(now)),
                )
            self.audit.record(
                AuditEventType.LOGIN_SUCCEEDED,
                Principal(
                    ActorType.HUMAN, user.username
                ),  # unverified marker: not a decision principal
                None,
                {"user_id": str(user.user_id), "role": user.role},
            )
        return LoginResult(token, expires, user)

    def _reject(self, why: str) -> AuthError:
        self.audit.record(AuditEventType.SESSION_REJECTED, SYSTEM, None, {"reason": why})
        return AuthError("invalid or expired session")

    def authenticate(self, token: str | None) -> AuthContext:
        if not token or not token.startswith("lf_") or len(token) > 200:
            raise self._reject("malformed")
        row = self.db.conn.execute(
            "SELECT s.session_id, s.expires_at, s.revoked_at, u.* FROM sessions s "
            "JOIN users u ON u.user_id = s.user_id WHERE s.token_hash = ?",
            (_digest(token),),
        ).fetchone()
        if row is None:
            raise self._reject("unknown")  # forged or never issued
        if row["revoked_at"] is not None:
            raise self._reject("revoked")  # replay after logout
        expires = _parse(row["expires_at"])
        if self.clock() >= expires:
            raise self._reject("expired")
        if not row["active"]:
            raise self._reject("user_inactive")
        user = self._row_user(row)
        principal = self.identity.issue_from_authenticated(
            user.username, user.display_name, user.role
        )
        return AuthContext(user, principal, row["session_id"], expires)

    def logout(self, ctx: AuthContext) -> None:
        with self.db.transaction() as c:
            c.execute(
                "UPDATE sessions SET revoked_at = ? WHERE session_id = ? AND revoked_at IS NULL",
                (_ts(self.clock()), ctx.session_id),
            )
            self.audit.record(
                AuditEventType.LOGOUT, ctx.principal, None, {"user_id": str(ctx.user.user_id)}
            )
