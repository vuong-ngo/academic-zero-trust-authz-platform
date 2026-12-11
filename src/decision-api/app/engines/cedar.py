"""HTTP adapter for the standalone Cedar Rust microservice (IF-04)."""

from __future__ import annotations

import time

import httpx

from app.engines.base import EngineResult, EngineUnavailableError, PolicyEngine


class CedarEngineAdapter(PolicyEngine):
    """Evaluates authorization decisions via the Rust/Axum Cedar HTTP service."""

    name = "cedar"

    def __init__(self, client: httpx.AsyncClient, base_url: str) -> None:
        self._client = client
        self._base_url = base_url.rstrip("/")
        self._authorize_url = f"{self._base_url}/v1/authorize"
        self._health_url = f"{self._base_url}/health"

    async def evaluate(
        self,
        *,
        subject: str,
        action: str,
        resource_type: str,
        resource_id: str,
        bearer_token: str | None = None,
    ) -> EngineResult:
        payload = {
            "subject": subject,
            "action": action,
            "resource": {
                "type": resource_type,
                "id": resource_id,
            },
        }
        started = time.perf_counter()
        try:
            response = await self._client.post(self._authorize_url, json=payload)
        except httpx.HTTPError as exc:
            raise EngineUnavailableError(self.name, f"transport error: {exc.__class__.__name__}") from exc
        roundtrip_ms = round((time.perf_counter() - started) * 1000.0, 3)

        if response.status_code != 200:
            raise EngineUnavailableError(self.name, f"unexpected HTTP {response.status_code}")

        try:
            body = response.json()
        except ValueError as exc:
            raise EngineUnavailableError(self.name, "invalid JSON response") from exc

        if body.get("decision") not in {"allow", "deny"}:
            raise EngineUnavailableError(self.name, "malformed Cedar decision payload")

        allow = bool(body.get("allow", body["decision"] == "allow"))
        decision = "allow" if allow else "deny"
        reason_code = str(
            body.get("reason_code")
            or ("ALLOW_POLICY_GRANTED" if allow else "DENY_POLICY_REJECTED")
        )
        raw_engine_ms = body.get("engine_latency_ms")
        engine_latency_ms = (
            round(float(raw_engine_ms), 3)
            if isinstance(raw_engine_ms, (int, float))
            else roundtrip_ms
        )
        determining = [str(p) for p in body.get("determining_policies", [])]

        return EngineResult(
            allow=allow,
            decision=decision,
            reason_code=reason_code,
            engine_latency_ms=engine_latency_ms,
            determining_policies=determining,
        )

    async def health_check(self) -> tuple[bool, float, str | None]:
        started = time.perf_counter()
        try:
            response = await self._client.get(self._health_url)
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
            if response.status_code == 200:
                return True, elapsed_ms, None
            return False, elapsed_ms, f"HTTP {response.status_code}"
        except httpx.HTTPError as exc:
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
            return False, elapsed_ms, exc.__class__.__name__
