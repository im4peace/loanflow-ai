"""Trusted identity boundary.

A HUMAN principal can only be obtained from ``IdentityService.authenticate`` (credential check)
and carries an HMAC token bound to a per-process secret that agents never receive. Constructing
``Principal(kind=HUMAN, ...)`` by hand yields an object that fails ``verify``. Decision records take
the reviewer's identity from the verified principal, never from a caller-supplied string.

Scope: an in-process boundary suitable for the demo. Real authentication (SSO/MFA, session
management) is a Phase 4 concern; see docs/AI_GOVERNANCE.md.
"""

import hashlib
import hmac
import secrets
from dataclasses import dataclass, field

from loanflow.domain.enums import ActorType, AgentName
from loanflow.workflow.errors import AccessDeniedError

# Phase 2 roles (kept for compatibility) plus the Phase 4 demonstration roles.
APPROVER_ROLES = frozenset({"loan_officer", "credit_manager", "credit_underwriter"})
# A risk reviewer may decline or return a case but can never approve one.
DECIDER_ROLES = APPROVER_ROLES | {"risk_reviewer"}
# loan_operations (intake/workflow), auditor (read-only) and administrator (user/config management)
# are deliberately NOT deciders: administrators do not inherit approval authority.
KNOWN_ROLES = DECIDER_ROLES | {"auditor", "loan_operations", "administrator"}
_ITERATIONS = 50_000


@dataclass(frozen=True)
class Principal:
    kind: ActorType
    actor_id: str
    display_name: str = ""
    role: str = ""
    token: str = field(default="", repr=False, compare=False)


@dataclass(frozen=True)
class _Reviewer:
    reviewer_id: str
    display_name: str
    role: str
    salt: bytes
    credential_hash: bytes


def _hash(credential: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", credential.encode(), salt, _ITERATIONS)


class IdentityService:
    def __init__(self, secret: bytes | None = None) -> None:
        self._secret = secret or secrets.token_bytes(32)
        self._reviewers: dict[str, _Reviewer] = {}

    def register_reviewer(
        self, reviewer_id: str, display_name: str, role: str, credential: str
    ) -> None:
        if role not in KNOWN_ROLES:
            raise ValueError(f"unknown role {role!r}")
        if len(credential) < 8:
            raise ValueError("credential too short")
        salt = secrets.token_bytes(16)
        self._reviewers[reviewer_id] = _Reviewer(
            reviewer_id, display_name, role, salt, _hash(credential, salt)
        )

    def _token(self, kind: ActorType, actor_id: str, role: str) -> str:
        msg = f"{kind.value}|{actor_id}|{role}".encode()
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()

    def authenticate(self, reviewer_id: str, credential: str) -> Principal:
        r = self._reviewers.get(reviewer_id)
        # compare even for unknown ids so timing does not reveal which ids exist
        salt = r.salt if r else b"\0" * 16
        ok = hmac.compare_digest(_hash(credential, salt), r.credential_hash if r else b"\0" * 32)
        if not r or not ok:
            raise AccessDeniedError("authentication failed")
        return Principal(
            ActorType.HUMAN, r.reviewer_id, r.display_name, r.role,
            self._token(ActorType.HUMAN, r.reviewer_id, r.role),
        )  # fmt: skip

    def issue_from_authenticated(self, actor_id: str, display_name: str, role: str) -> Principal:
        """Mint a HUMAN principal for an identity that ``auth.AuthService`` has ALREADY verified
        (password + live session). Only that service may call this; an AST test enforces it.
        The decision's identity therefore always comes from the server-side session."""
        if role not in KNOWN_ROLES:
            raise AccessDeniedError(f"unknown role {role!r}")
        return Principal(
            ActorType.HUMAN,
            actor_id,
            display_name,
            role,
            self._token(ActorType.HUMAN, actor_id, role),
        )

    def verify(self, principal: Principal) -> bool:
        """True for SYSTEM/AGENT principals (no human authority claimed) and authentic humans."""
        if principal.kind is not ActorType.HUMAN:
            return True
        expected = self._token(ActorType.HUMAN, principal.actor_id, principal.role)
        return bool(principal.token) and hmac.compare_digest(principal.token, expected)

    def require_human(self, principal: Principal, roles: frozenset[str] = KNOWN_ROLES) -> Principal:
        if principal.kind is not ActorType.HUMAN or not self.verify(principal):
            raise AccessDeniedError("an authenticated human principal is required")
        if principal.role not in roles:
            raise AccessDeniedError(f"role {principal.role!r} is not authorized for this action")
        return principal


def agent_principal(agent: AgentName) -> Principal:
    return Principal(ActorType.AGENT, agent.value)


SYSTEM = Principal(ActorType.SYSTEM, "system")
