"""HTTP adapter for Open Policy Agent (IF-03)."""

from __future__ import annotations

import time

import httpx

from app.engines.base import EngineResult, EngineUnavailableError, PolicyEngine


class OpaEngineAdapter(PolicyEngine):
    """Evaluates authorization decisions via OPA REST Data API."""

    name = "opa"

    def __init__(self, client: httpx.AsyncClient, base_url: str) -> None:
        self._client = client
        self._base_url = base_url.rstrip("/")
        self._decision_url = f"{self._base_url}/v1/data/k6/authz/decision"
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
            "input": {
                "subject": subject,
                "action": action,
                "resource": {
                    "type": resource_type,
                    "id": resource_id,
                },
            }
        }
        started = time.perf_counter()
        try:
            response = await self._client.post(self._decision_url, json=payload)
        except httpx.HTTPError as exc:
            raise EngineUnavailableError(self.name, f"transport error: {exc.__class__.__name__}") from exc
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)

        if response.status_code != 200:
            raise EngineUnavailableError(self.name, f"unexpected HTTP {response.status_code}")

        try:
            body = response.json()
        except ValueError as exc:
            raise EngineUnavailableError(self.name, "invalid JSON response") from exc

        result = body.get("result")
        if not isinstance(result, dict) or result.get("decision") not in {"allow", "deny"}:
            raise EngineUnavailableError(self.name, "malformed OPA decision payload")

        allow = bool(result.get("allow", result["decision"] == "allow"))
        decision = "allow" if allow else "deny"
        reason_code = str(
            result.get("reason_code")
            or ("ALLOW_POLICY_GRANTED" if allow else "DENY_POLICY_REJECTED")
        )
        return EngineResult(
            allow=allow,
            decision=decision,
            reason_code=reason_code,
            engine_latency_ms=elapsed_ms,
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
