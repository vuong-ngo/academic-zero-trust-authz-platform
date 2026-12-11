"""Pydantic request/response schemas for the Unified Decision API (IF-01 / IF-05)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

EngineName = Literal["keycloak", "opa", "cedar"]
ActionName = Literal["view", "edit"]
ResourceType = Literal["syllabus", "course"]
DecisionValue = Literal["allow", "deny"]
AuthMode = Literal["lab_subject", "bearer_jwt"]


class ResourceRef(BaseModel):
    """Canonical resource reference shared across all three engines."""

    type: ResourceType
    id: str = Field(..., min_length=1, max_length=128)

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("resource.id must not be empty")
        return cleaned


class AuthorizeRequest(BaseModel):
    """Input payload for IF-01 (POST /v1/authorize)."""

    subject: str | None = Field(default=None, max_length=128)
    action: ActionName
    resource: ResourceRef
    engine: EngineName

    @field_validator("subject")
    @classmethod
    def _validate_subject(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("subject must not be blank")
        return cleaned


class CompareRequest(BaseModel):
    """Input payload for POST /v1/authorize/compare across all three engines."""

    subject: str | None = Field(default=None, max_length=128)
    action: ActionName
    resource: ResourceRef

    @field_validator("subject")
    @classmethod
    def _validate_subject(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("subject must not be blank")
        return cleaned


class AuthorizeResponse(BaseModel):
    """Standardized output payload for IF-01."""

    request_id: str
    decision: DecisionValue
    allow: bool
    reason_code: str
    reason: str
    engine: EngineName
    subject: str
    action: ActionName
    resource: ResourceRef
    auth_mode: AuthMode
    timestamp: str
    latency_ms: float
    engine_latency_ms: float
    determining_policies: list[str] = Field(default_factory=list)


class CompareEngineResult(BaseModel):
    """Per-engine outcome within POST /v1/authorize/compare."""

    engine: EngineName
    status: Literal["ok", "engine_error"]
    request_id: str
    decision: Literal["allow", "deny", "error"]
    allow: bool
    reason_code: str
    reason: str
    latency_ms: float
    engine_latency_ms: float


class CompareResponse(BaseModel):
    """Cross-engine consistency response."""

    subject: str
    action: ActionName
    resource: ResourceRef
    auth_mode: AuthMode
    consistent: bool
    results: dict[EngineName, CompareEngineResult]


class AuditLogsResponse(BaseModel):
    """Paginated response for IF-05 (GET /v1/audit/logs)."""

    total: int
    limit: int
    offset: int
    items: list[dict[str, Any]]


class EngineHealthStatus(BaseModel):
    """Readiness probe status for a downstream policy engine."""

    status: Literal["ok", "unavailable"]
    latency_ms: float
    detail: str | None = None


class HealthResponse(BaseModel):
    """Response payload for GET /health."""

    status: Literal["ok", "degraded"]
    service: str
    lab_subject_mode: bool
    engines: dict[EngineName, EngineHealthStatus]
