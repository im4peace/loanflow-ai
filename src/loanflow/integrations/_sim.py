import hashlib


def ref(prefix: str, applicant_ref: str) -> str:
    """Deterministic synthetic reference derived from the (synthetic) subject reference."""
    return f"{prefix}-{hashlib.sha256(applicant_ref.encode()).hexdigest()[:8].upper()}"
