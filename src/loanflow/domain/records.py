"""Operational records that are not credit-domain entities."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class IntegrationCallRecord(BaseModel):
    """One adapter invocation (including all its retries). No request payload is stored."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    call_id: UUID
    application_id: UUID
    adapter: str
    idempotency_key: str
    status: str  # succeeded | failed
    correlation_id: str
    attempts: int = Field(ge=0)
    latency_ms: int = Field(ge=0)
    error_class: str | None = None
    scenario: str = ""
    created_at: datetime


class StoredDocument(BaseModel):
    """Metadata of a stored (synthetic) document; the bytes live in a separate column."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document_id: UUID
    application_id: UUID
    safe_name: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(ge=0)
    uploaded_at: datetime
