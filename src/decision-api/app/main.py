"""FastAPI Unified Decision API (IF-01) and Audit/Metrics Interface (IF-05)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import time
from typing import Any
import uuid

from fastapi import FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import JSONResponse
import httpx

from app.audit import AuditLogger
from app.config import Settings
from app.engines import (
    CedarEngineAdapter,
    EngineUnavailableError,
    KeycloakEngineAdapter,
    OpaEngineAdapter,
    PolicyEngine,
)
from app.models import (
    AuditLogsResponse,
    AuthMode,
    AuthorizeRequest,
    AuthorizeResponse,
    CompareEngineResult,
    CompareRequest,
    CompareResponse,
    EngineHealthStatus,
    EngineName,
    HealthResponse,
    ResourceRef,
)
from app.reasons import resolve_reason_message

TokenVerifier = Callable[[str], Awaitable[str]]
ENGINE_ORDER: tuple[EngineName, ...] = ("keycloak", "opa", "cedar")


class InvalidBearerTokenError(RuntimeError):
    """Raised when a supplied Bearer JWT fails Keycloak verification."""


def _make_keycloak_userinfo_verifier(
    client: httpx.AsyncClient,
    settings: Settings,
) -> TokenVerifier:
    userinfo_url = f"{settings.keycloak_url}/realms/{settings.keycloak_realm}/protocol/openid-connect/userinfo"

    async def verify(token: str) -> str:
        try:
            response = await client.get(
                userinfo_url,
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.HTTPError as exc:
            raise EngineUnavailableError("keycloak", f"userinfo transport error: {exc.__class__.__name__}") from exc

        if response.status_code in (401, 403):
            raise InvalidBearerTokenError("Bearer token rejected by Keycloak userinfo")
        if response.status_code != 200:
            raise EngineUnavailableError("keycloak", f"userinfo returned HTTP {response.status_code}")

        try:
            claims = response.json()
        except ValueError as exc:
            raise EngineUnavailableError("keycloak", "invalid userinfo JSON") from exc

        subject = str(claims.get("preferred_username") or claims.get("sub") or "").strip()
        if not subject:
            raise InvalidBearerTokenError("Bearer token missing subject claim")
        return subject

    return verify


def create_app(
    *,
    settings: Settings | None = None,
    adapters: dict[str, PolicyEngine] | None = None,
    audit_logger: AuditLogger | None = None,
    token_verifier: TokenVerifier | None = None,
) -> FastAPI:
    """Create a configured FastAPI application (supports dependency injection for tests)."""
    cfg = settings or Settings.from_env()
    logger = audit_logger or AuditLogger(cfg.audit_log_path)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        logger.log_path.parent.mkdir(parents=True, exist_ok=True)
        if adapters is not None:
            application.state.adapters = adapters
            application.state.http_client = None
            application.state.token_verifier = token_verifier
            yield
            return

        timeout = httpx.Timeout(cfg.engine_timeout_seconds)
        limits = httpx.Limits(max_connections=64, max_keepalive_connections=32)
        async with httpx.AsyncClient(timeout=timeout, limits=limits) as client:
            application.state.http_client = client
            application.state.adapters = {
                "keycloak": KeycloakEngineAdapter(
                    client,
                    base_url=cfg.keycloak_url,
                    realm=cfg.keycloak_realm,
                    audience_client_id=cfg.keycloak_client_id,
                    token_client_id=cfg.keycloak_token_client_id,
                    lab_user_password=cfg.lab_user_password,
                    refresh_margin_seconds=cfg.keycloak_token_refresh_margin_seconds,
                ),
                "opa": OpaEngineAdapter(client, cfg.opa_url),
                "cedar": CedarEngineAdapter(client, cfg.cedar_url),
            }
            application.state.token_verifier = token_verifier or _make_keycloak_userinfo_verifier(client, cfg)
            yield

    application = FastAPI(
        title="Academic Zero-Trust Authorization Decision API",
        description=(
            "Unified Decision API (IF-01) and Audit/Metrics interface (IF-05) comparing "
            "Keycloak Authorization Services, OPA, and Cedar on SRS-TTTN-K6."
        ),
        version="1.0.0",
        lifespan=lifespan,
    )
    application.state.settings = cfg
    application.state.audit_logger = logger

    async def resolve_subject(
        body_subject: str | None,
        authorization: str | None,
    ) -> tuple[str, AuthMode, str | None]:
        if authorization:
            scheme, _, token = authorization.strip().partition(" ")
            if scheme.lower() != "bearer" or not token.strip():
                raise HTTPException(
                    status_code=401,
                    detail={
                        "error": "AUTH_INVALID_TOKEN",
                        "reason": resolve_reason_message("AUTH_INVALID_TOKEN", allow=False),
                    },
                )
            verifier: TokenVerifier | None = getattr(application.state, "token_verifier", None)
            if verifier is None:
                raise HTTPException(
                    status_code=503,
                    detail={
                        "error": "ENGINE_UNAVAILABLE",
                        "reason": resolve_reason_message("ENGINE_UNAVAILABLE", allow=False),
                    },
                )
            try:
                verified_subject = await verifier(token.strip())
            except InvalidBearerTokenError as exc:
                raise HTTPException(
                    status_code=401,
                    detail={
                        "error": "AUTH_INVALID_TOKEN",
                        "reason": resolve_reason_message("AUTH_INVALID_TOKEN", allow=False),
                    },
                ) from exc
            except EngineUnavailableError as exc:
                raise HTTPException(
                    status_code=503,
                    detail={
                        "error": "ENGINE_UNAVAILABLE",
                        "reason": resolve_reason_message("ENGINE_UNAVAILABLE", allow=False),
                    },
                ) from exc
            return verified_subject, "bearer_jwt", token.strip()

        if not cfg.lab_subject_mode:
            raise HTTPException(
                status_code=401,
                detail={
                    "error": "AUTH_INVALID_TOKEN",
                    "reason": resolve_reason_message("AUTH_INVALID_TOKEN", allow=False),
                },
            )
        if not body_subject:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": "AUTH_SUBJECT_REQUIRED",
                    "reason": resolve_reason_message("AUTH_SUBJECT_REQUIRED", allow=False),
                },
            )
        return body_subject, "lab_subject", None

    async def evaluate_single(
        *,
        engine_name: EngineName,
        subject: str,
        action: str,
        resource: ResourceRef,
        auth_mode: AuthMode,
        bearer_token: str | None,
    ) -> tuple[AuthorizeResponse | None, dict[str, Any]]:
        request_id = str(uuid.uuid4())
        timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        adapter: PolicyEngine = application.state.adapters[engine_name]
        e2e_start = time.perf_counter()

        try:
            result = await adapter.evaluate(
                subject=subject,
                action=action,
                resource_type=resource.type,
                resource_id=resource.id,
                bearer_token=bearer_token,
            )
        except EngineUnavailableError as exc:
            e2e_ms = round((time.perf_counter() - e2e_start) * 1000.0, 3)
            reason = resolve_reason_message("ENGINE_UNAVAILABLE", allow=False)
            audit_entry = {
                "request_id": request_id,
                "timestamp": timestamp,
                "subject": subject,
                "action": action,
                "resource": resource.model_dump(),
                "decision": "error",
                "allow": False,
                "reason_code": "ENGINE_UNAVAILABLE",
                "reason": reason,
                "engine": engine_name,
                "auth_mode": auth_mode,
                "status": "engine_error",
                "error_detail": exc.detail,
                "latency_ms": e2e_ms,
                "engine_latency_ms": e2e_ms,
            }
            await logger.append(audit_entry)
            return None, audit_entry

        e2e_ms = round((time.perf_counter() - e2e_start) * 1000.0, 3)
        reason = resolve_reason_message(result.reason_code, allow=result.allow)
        response = AuthorizeResponse(
            request_id=request_id,
            decision="allow" if result.allow else "deny",
            allow=result.allow,
            reason_code=result.reason_code,
            reason=reason,
            engine=engine_name,
            subject=subject,
            action=action,
            resource=resource,
            auth_mode=auth_mode,
            timestamp=timestamp,
            latency_ms=e2e_ms,
            engine_latency_ms=result.engine_latency_ms,
            determining_policies=result.determining_policies,
        )
        audit_entry = {
            "request_id": request_id,
            "timestamp": timestamp,
            "subject": subject,
            "action": action,
            "resource": resource.model_dump(),
            "decision": response.decision,
            "allow": response.allow,
            "reason_code": response.reason_code,
            "reason": response.reason,
            "engine": engine_name,
            "auth_mode": auth_mode,
            "status": "ok",
            "latency_ms": response.latency_ms,
            "engine_latency_ms": response.engine_latency_ms,
            "determining_policies": response.determining_policies,
        }
        await logger.append(audit_entry)
        return response, audit_entry

    @application.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        engine_statuses: dict[EngineName, EngineHealthStatus] = {}
        checks = await asyncio.gather(
            *(application.state.adapters[name].health_check() for name in ENGINE_ORDER)
        )
        for name, (healthy, latency_ms, detail) in zip(ENGINE_ORDER, checks, strict=True):
            engine_statuses[name] = EngineHealthStatus(
                status="ok" if healthy else "unavailable",
                latency_ms=latency_ms,
                detail=detail,
            )
        return HealthResponse(
            status="ok" if all(healthy for healthy, _, _ in checks) else "degraded",
            service="decision-api",
            lab_subject_mode=cfg.lab_subject_mode,
            engines=engine_statuses,
        )

    @application.get("/ready", response_model=HealthResponse)
    async def readiness(response: Response) -> HealthResponse:
        status = await health()
        if status.status == "degraded":
            response.status_code = 503
        return status

    @application.post("/v1/authorize", response_model=AuthorizeResponse)
    async def authorize(
        payload: AuthorizeRequest,
        authorization: str | None = Header(default=None),
    ) -> Any:
        subject, auth_mode, bearer_token = await resolve_subject(payload.subject, authorization)
        response, audit_entry = await evaluate_single(
            engine_name=payload.engine,
            subject=subject,
            action=payload.action,
            resource=payload.resource,
            auth_mode=auth_mode,
            bearer_token=bearer_token,
        )
        if response is None:
            return JSONResponse(
                status_code=503,
                content={
                    "error": "ENGINE_UNAVAILABLE",
                    "request_id": audit_entry["request_id"],
                    "engine": payload.engine,
                    "reason_code": "ENGINE_UNAVAILABLE",
                    "reason": audit_entry["reason"],
                },
            )
        return response

    @application.post("/v1/authorize/compare", response_model=CompareResponse)
    async def authorize_compare(
        payload: CompareRequest,
        authorization: str | None = Header(default=None),
    ) -> CompareResponse:
        subject, auth_mode, bearer_token = await resolve_subject(payload.subject, authorization)
        results: dict[EngineName, CompareEngineResult] = {}
        decisions: set[str] = set()
        any_error = False

        for name in ENGINE_ORDER:
            resp, entry = await evaluate_single(
                engine_name=name,
                subject=subject,
                action=payload.action,
                resource=payload.resource,
                auth_mode=auth_mode,
                bearer_token=bearer_token,
            )
            if resp is None:
                any_error = True
                results[name] = CompareEngineResult(
                    engine=name,
                    status="engine_error",
                    request_id=entry["request_id"],
                    decision="error",
                    allow=False,
                    reason_code="ENGINE_UNAVAILABLE",
                    reason=entry["reason"],
                    latency_ms=entry["latency_ms"],
                    engine_latency_ms=entry["engine_latency_ms"],
                )
            else:
                decisions.add(resp.decision)
                results[name] = CompareEngineResult(
                    engine=name,
                    status="ok",
                    request_id=resp.request_id,
                    decision=resp.decision,
                    allow=resp.allow,
                    reason_code=resp.reason_code,
                    reason=resp.reason,
                    latency_ms=resp.latency_ms,
                    engine_latency_ms=resp.engine_latency_ms,
                )

        return CompareResponse(
            subject=subject,
            action=payload.action,
            resource=payload.resource,
            auth_mode=auth_mode,
            consistent=(not any_error and len(decisions) == 1),
            results=results,
        )

    @application.get("/v1/audit/logs", response_model=AuditLogsResponse)
    async def get_audit_logs(
        engine: EngineName | None = Query(default=None),
        decision: str | None = Query(default=None),
        subject: str | None = Query(default=None),
        request_id: str | None = Query(default=None),
        status: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
    ) -> AuditLogsResponse:
        total, items = logger.query_logs(
            engine=engine,
            decision=decision,
            subject=subject,
            request_id=request_id,
            status=status,
            limit=limit,
            offset=offset,
        )
        return AuditLogsResponse(total=total, limit=limit, offset=offset, items=items)

    @application.get("/v1/metrics")
    async def get_metrics() -> dict[str, Any]:
        return logger.compute_metrics()

    return application


app = create_app()
