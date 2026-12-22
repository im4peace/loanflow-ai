"""Authentication for the API boundary (demo-grade deployment, production-grade primitives).

Argon2id password hashing (argon2-cffi), opaque 256-bit random session tokens stored only as
SHA-256 digests, server-side expiry and revocation, DB-backed login rate limiting and audited
auth events. No custom cryptography. See docs/AUTHENTICATION_AND_RBAC.md for limits.
"""
