# Authentication and RBAC (Phase 4)

**Scope: a local demonstration.** The controls below are real (they are enforced server-side and tested), but the
deployment model is a single-host, single-process SQLite demo. It is not an enterprise identity platform.

## Design
| Concern | Implementation |
|---|---|
| Password storage | **Argon2id** via `argon2-cffi` (library defaults). No custom cryptography anywhere. |
| Sessions | Opaque random token (`lf_` + `secrets.token_urlsafe(32)`, 256 bits). Only its **SHA-256 digest** is stored. Absolute expiry (default 30 min, `LOANFLOW_SESSION_TTL_S`), revocation on logout and on user deactivation. |
| Transport of the token | `Authorization: Bearer ...` header only. No cookies, hence no CSRF surface. |
| Forged credentials | An unknown/malformed token is rejected (`401`) and audited as `session_rejected`. Tokens cannot be derived from anything the client holds. |
| Replay | A token is dead after logout/expiry/deactivation (tested: replay after logout returns `401`). |
| Login throttling | 5 failures per username **and** per client address in a 5-minute window → `429` with `Retry-After`; a correct password during lockout is still refused. Counters live in the database, so they survive restarts. |
| Enumeration / timing | Same error message for unknown user and wrong password; a dummy Argon2 verification equalises timing for unknown users. |
| Audit of auth events | `login_succeeded`, `login_failed`, `login_rate_limited`, `logout`, `session_rejected`, `access_denied`, `user_managed`. Failed-login rows store a **hashed** subject, never the typed username or password. |
| Decision identity | `ApprovalService.decide` receives the `Principal` minted from the **server-side session** (`IdentityService.issue_from_authenticated`, callable only from `auth/service.py`; AST-tested). The request body has no reviewer field (`extra="forbid"` rejects one). |
| Minimum password | 12 characters. |

## Roles and capabilities
| Capability | Loan Operations | Credit Underwriter | Risk Reviewer | Auditor | Administrator |
|---|:-:|:-:|:-:|:-:|:-:|
| Create applications, upload documents | ✔ | | | | |
| Run / resume workflow | ✔ | | | | ✔ |
| View applications | own only | all | all | all | all |
| Approve | | ✔ | | | |
| Reject / return for information | | ✔ | ✔ | | |
| Read audit log, verify chain, export | | | | ✔ | ✔ |
| Publish audit checkpoint | | | | | ✔ |
| Configure simulated integrations | ✔ | | | | ✔ |
| Manage users | | | | | ✔ |
| View evaluation results (`eval:read`) | | ✔ | ✔ | ✔ | ✔ |
| Raise an exception for a failed gate (`eval:raise`) | | ✔ | ✔ | | ✔ |
| Decide an exception (`eval:decide`), decide a model change (`model:decide`) | | | ✔ (not the raiser / requester) | | |
| Request a model change (`model:request`) | | | | | ✔ |

* **An administrator does not inherit underwriting authority.** There is no `decide:*` capability on the administrator,
  loan-operations or auditor roles (unit-tested), and `ApprovalService` independently refuses an `APPROVED` outcome from any
  role outside `APPROVER_ROLES`.
* **Application-level access control.** Loan Operations users see only applications they created. Another user's
  application id answers `404` (not `403`, so existence is not revealed) and the attempt is audited. The same scoping applies to
  lists, metrics, executions and integration calls.
* Authorization is evaluated in `api/deps.py` on every request; the UI hides actions the role cannot take but is never relied on.

## Local demo credentials
Nothing is hard-coded and nothing is committed.
```bash
python scripts/setup_demo.py           # creates 5 accounts with fresh random passwords
# passwords: data/local/demo_credentials.txt   (git-ignored; never reuse these anywhere)
python scripts/setup_demo.py --reset   # delete the local database and regenerate everything
```
Accounts: `ops.demo`, `underwriter.demo`, `risk.demo`, `auditor.demo`, `admin.demo`.

## Known limitations of demo authentication
* Single process, one shared SQLite connection (requests are serialised); no horizontal scale.
* No MFA, no password reset/rotation flow, no account lockout notifications, no per-device session list.
* Rate limiting keys on the socket address, which is meaningless behind a proxy; there is no CAPTCHA or IP reputation.
* No TLS termination in the box. **Run on localhost only** (the server refuses a non-loopback bind unless
  `--i-understand-this-is-not-hardened` is passed). Do not expose a writable demo instance to the internet.
* Tokens are bearer secrets held in Streamlit session memory; anyone who obtains one can use it until expiry.
* The audit log and the checkpoint store share a host (see `docs/AUDIT_AND_TRACEABILITY.md`).

## Path to enterprise SSO (not implemented)
1. Replace `AuthService.login` with an **OIDC authorization-code + PKCE** flow against the bank's IdP (Entra ID, Okta, Keycloak);
   validate ID/access tokens (signature, `iss`, `aud`, `exp`, `nonce`) with a maintained library; keep the opaque-session facade or
   accept the IdP's access tokens directly.
2. Map IdP groups to the five roles; keep capabilities in `api/deps.py` so authorization stays in one place.
3. Enforce MFA and conditional access at the IdP; use short-lived tokens with refresh and back-channel logout.
4. Move sessions, rate limits and the audit anchor to shared infrastructure (Postgres/Redis, WORM storage) and put the API
   behind a TLS-terminating gateway with WAF and per-tenant isolation.
5. Provision users with SCIM; remove the local `users` table and demo setup script.
