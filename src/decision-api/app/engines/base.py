"""Base interface and domain types for policy engine adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(frozen=True)
class EngineResult:
    """Normalized decision returned by an individual policy engine."""

    allow: bool
    decision: str
    reason_code: str
    engine_latency_ms: float
    determining_policies: list[str] = field(default_factory=list)


class EngineUnavailableError(RuntimeError):
    """Raised when a downstream policy engine times out, fails transport, or returns 5xx.

    Operational errors MUST NEVER be silently coerced into a valid policy `deny`.
    """

    def __init__(self, engine: str, detail: str) -> None:
        super().__init__(f"{engine}: {detail}")
        self.engine = engine
        self.detail = detail


class PolicyEngine(ABC):
    """Common async contract implemented by Keycloak, OPA, and Cedar adapters."""

    name: str

    @abstractmethod
    async def evaluate(
        self,
        *,
        subject: str,
        action: str,
        resource_type: str,
        resource_id: str,
        bearer_token: str | None = None,
    ) -> EngineResult:
        """Evaluate a single authorization request against the downstream engine."""

    @abstractmethod
    async def health_check(self) -> tuple[bool, float, str | None]:
        """Return (is_healthy, latency_ms, optional_error_detail)."""
