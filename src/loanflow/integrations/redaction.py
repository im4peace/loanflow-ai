"""Redaction of integration payloads before they are logged or shown in traces."""

import re
from typing import Any

SENSITIVE_KEYS = {
    "full_name", "date_of_birth", "nationality", "employer_name", "declared_monthly_income",
    "verified_monthly_income", "full_name_on_file", "national_id_ref", "applicant_ref",
    "content_b64", "filename", "credit_score", "total_outstanding_balance",
    "total_monthly_repayment", "outstanding_balance", "monthly_repayment",
}  # fmt: skip
_SYN_REF = re.compile(r"\bSYN-(?:[A-Z]+-)?[A-Z0-9]{4,}\b")
_SECRET = re.compile(
    r"(?i)(bearer\s+\S+|sk-[A-Za-z0-9_\-]{8,}|(api[_-]?key|secret|token|password)\s*[=:]\s*\S+)"
)
REDACTED = "[REDACTED]"


def redact(obj: Any) -> Any:
    """Return a copy safe for logs: sensitive keys blanked, strings scrubbed of refs and secrets."""
    if isinstance(obj, dict):
        return {k: (REDACTED if k in SENSITIVE_KEYS else redact(v)) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        return _SYN_REF.sub("SYN-***", _SECRET.sub(REDACTED, obj))
    return obj
