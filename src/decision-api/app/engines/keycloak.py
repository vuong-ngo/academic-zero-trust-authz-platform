"""HTTP adapter for Keycloak Authorization Services UMA Ticket Decision Mode (IF-02)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import time

import httpx

from app.engines.base import EngineResult, EngineUnavailableError, PolicyEngine

UMA_GRANT_TYPE = "urn:ietf:params:oauth:grant-type:uma-ticket"


@dataclass
class _CachedToken:
    access_token: str
    expires_at: float


class KeycloakEngineAdapter(PolicyEngine):
    """Evaluates authorization decisions via Keycloak UMA Ticket Decision Mode.

    - When a caller provides a verified `bearer_token` (`auth_mode="bearer_jwt"`),
      it is forwarded directly to Keycloak UMA.
    - In lab mode (`auth_mode="lab_subject"`), short-lived OIDC access tokens are
      cached in memory per subject (refreshed before expiry) so FR-08 latency
      measures UMA policy evaluation rather than repeated PBKDF2 password hashing.
    """

    name = "keycloak"

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        base_url: str,
        realm: str,
        audience_client_id: str,
        token_client_id: str,
        lab_user_password: str,
        refresh_margin_seconds: float = 30.0,
    ) -> None:
        self._client = client
        self._base_url = base_url.rstrip("/")
        self._realm = realm
        self._audience = audience_client_id
        self._token_client_id = token_client_id
        self._lab_user_password = lab_user_password
        self._refresh_margin = refresh_margin_seconds
        self._token_url = f"{self._base_url}/realms/{self._realm}/protocol/openid-connect/token"
        self._discovery_url = f"{self._base_url}/realms/{self._realm}/.well-known/openid-configuration"
        self._tokens: dict[str, _CachedToken] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock_for(self, subject: str) -> asyncio.Lock:
        lock = self._locks.get(subject)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[subject] = lock
        return lock

    async def _get_lab_user_token(self, subject: str, *, force_refresh: bool = False) -> str | None:
        """Issue or reuse a short-lived OIDC access token for a lab subject.

        Returns None when Keycloak rejects the subject with `invalid_grant`
        (unknown/non-existent lab user such as LM09 `khach_la`).
        """
        now = time.monotonic()
        cached = self._tokens.get(subject)
        if not force_refresh and cached is not None and cached.expires_at > now:
            return cached.access_token

        async with self._lock_for(subject):
            now = time.monotonic()
            cached = self._tokens.get(subject)
            if not force_refresh and cached is not None and cached.expires_at > now:
                return cached.access_token

            if not self._lab_user_password:
                raise EngineUnavailableError(self.name, "missing LAB_USER_PASSWORD configuration")

            try:
                response = await self._client.post(
                    self._token_url,
                    data={
                        "grant_type": "password",
                        "client_id": self._token_client_id,
                        "username": subject,
                        "password": self._lab_user_password,
                    },
                )
            except httpx.HTTPError as exc:
                raise EngineUnavailableError(
                    self.name, f"token endpoint transport error: {exc.__class__.__name__}"
                ) from exc

            try:
                body = response.json()
            except ValueError:
                body = {}

            if response.status_code in (400, 401) and body.get("error") == "invalid_grant":
                return None

            if response.status_code != 200 or not body.get("access_token"):
                err = body.get("error") or f"HTTP {response.status_code}"
                raise EngineUnavailableError(self.name, f"token issuance failed: {err}")

            expires_in = float(body.get("expires_in", 300))
            ttl = max(5.0, expires_in - self._refresh_margin)
            token = str(body["access_token"])
            self._tokens[subject] = _CachedToken(access_token=token, expires_at=time.monotonic() + ttl)
            return token

    async def _request_uma_decision(
        self,
        *,
        access_token: str,
        permission: str,
    ) -> tuple[int, dict, float]:
        started = time.perf_counter()
        try:
            response = await self._client.post(
                self._token_url,
                headers={"Authorization": f"Bearer {access_token}"},
                data={
                    "grant_type": UMA_GRANT_TYPE,
                    "audience": self._audience,
                    "permission": permission,
                    "response_mode": "decision",
                },
            )
        except httpx.HTTPError as exc:
            raise EngineUnavailableError(
                self.name, f"UMA endpoint transport error: {exc.__class__.__name__}"
            ) from exc
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)

        try:
            body = response.json()
        except ValueError:
            body = {}
        return response.status_code, body, elapsed_ms

    async def evaluate(
        self,
        *,
        subject: str,
        action: str,
        resource_type: str,
        resource_id: str,
        bearer_token: str | None = None,
    ) -> EngineResult:
        permission = f"{resource_type}:{resource_id}#{action}"

        if bearer_token:
            status, body, elapsed_ms = await self._request_uma_decision(
                access_token=bearer_token,
                permission=permission,
            )
        else:
            token_start = time.perf_counter()
            access_token = await self._get_lab_user_token(subject)
            if access_token is None:
                elapsed_ms = round((time.perf_counter() - token_start) * 1000.0, 3)
                return EngineResult(
                    allow=False,
                    decision="deny",
                    reason_code="DENY_UNKNOWN_SUBJECT",
                    engine_latency_ms=elapsed_ms,
                )
            status, body, elapsed_ms = await self._request_uma_decision(
                access_token=access_token,
                permission=permission,
            )
            # Retry once if cached token was invalidated/expired on Keycloak side
            if status == 401:
                self._tokens.pop(subject, None)
                refreshed = await self._get_lab_user_token(subject, force_refresh=True)
                if refreshed is None:
                    return EngineResult(
                        allow=False,
                        decision="deny",
                        reason_code="DENY_UNKNOWN_SUBJECT",
                        engine_latency_ms=elapsed_ms,
                    )
                status, body, elapsed_ms = await self._request_uma_decision(
                    access_token=refreshed,
                    permission=permission,
                )

        if status == 200 and body.get("result") is True:
            return EngineResult(
                allow=True,
                decision="allow",
                reason_code="ALLOW_POLICY_GRANTED",
                engine_latency_ms=elapsed_ms,
            )
        if status == 403 and body.get("error") == "access_denied":
            return EngineResult(
                allow=False,
                decision="deny",
                reason_code="DENY_POLICY_REJECTED",
                engine_latency_ms=elapsed_ms,
            )
        if status == 400 and body.get("error") in {"invalid_resource", "invalid_scope"}:
            return EngineResult(
                allow=False,
                decision="deny",
                reason_code="DENY_UNKNOWN_RESOURCE",
                engine_latency_ms=elapsed_ms,
            )

        err = body.get("error") or f"HTTP {status}"
        raise EngineUnavailableError(self.name, f"UMA decision failed: {err}")

    async def health_check(self) -> tuple[bool, float, str | None]:
        started = time.perf_counter()
        try:
            response = await self._client.get(self._discovery_url)
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
            if response.status_code == 200:
                return True, elapsed_ms, None
            return False, elapsed_ms, f"HTTP {response.status_code}"
        except httpx.HTTPError as exc:
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
            return False, elapsed_ms, exc.__class__.__name__
