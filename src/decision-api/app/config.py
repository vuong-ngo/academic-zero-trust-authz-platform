"""Runtime configuration for the Unified Decision API (IF-01 / IF-05)."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Application settings loaded from environment variables."""

    opa_url: str
    cedar_url: str
    keycloak_url: str
    keycloak_realm: str
    keycloak_client_id: str
    keycloak_token_client_id: str
    keycloak_client_secret: str
    lab_user_password: str
    lab_subject_mode: bool
    engine_timeout_seconds: float
    keycloak_token_refresh_margin_seconds: float
    audit_log_path: str
    log_level: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            opa_url=os.getenv("OPA_URL", "http://opa:8181").rstrip("/"),
            cedar_url=os.getenv("CEDAR_URL", "http://cedar:8182").rstrip("/"),
            keycloak_url=os.getenv("KEYCLOAK_URL", "http://keycloak:8080").rstrip("/"),
            keycloak_realm=os.getenv("KEYCLOAK_REALM", "k6-lab"),
            keycloak_client_id=os.getenv("KEYCLOAK_CLIENT_ID", "k6-decision-api"),
            keycloak_token_client_id=os.getenv("KEYCLOAK_TOKEN_CLIENT_ID", "k6-lab-runner"),
            keycloak_client_secret=os.getenv("KEYCLOAK_CLIENT_SECRET", ""),
            lab_user_password=os.getenv(
                "LAB_USER_PASSWORD",
                os.getenv("KEYCLOAK_LAB_USER_PASSWORD", ""),
            ),
            lab_subject_mode=_parse_bool(os.getenv("LAB_SUBJECT_MODE"), True),
            engine_timeout_seconds=float(os.getenv("ENGINE_TIMEOUT_SECONDS", "5.0")),
            keycloak_token_refresh_margin_seconds=float(
                os.getenv("KEYCLOAK_TOKEN_REFRESH_MARGIN_SECONDS", "30.0")
            ),
            audit_log_path=os.getenv("AUDIT_LOG_PATH", "/app/logs/decisions.jsonl"),
            log_level=os.getenv("LOG_LEVEL", "INFO"),
        )
