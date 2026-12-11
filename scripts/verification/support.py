"""Shared helpers for authorization platform conformance, edge-case, and benchmark tests.

Uses only the Python standard library so tests run cleanly on any host with Python 3.10+.
"""

from __future__ import annotations

import http.client
import json
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[2]
CASES_PATH = REPO_ROOT / "data" / "sample" / "cases.yaml"
DATA_JSON_PATH = REPO_ROOT / "data" / "sample" / "data.json"
EVIDENCE_ROOT = REPO_ROOT / "reports" / "evidence"

ENGINES: tuple[str, ...] = ("keycloak", "opa", "cedar")
DEFAULT_API_URL = os.environ.get("AUTHZ_API_URL", "http://127.0.0.1:8000")


def _strip_yaml_scalar(raw: str) -> str:
    val = raw.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        return val[1:-1]
    return val


def _parse_cases_yaml_stdlib(text: str) -> dict[str, Any]:
    """Minimal stdlib YAML parser tailored for data/sample/cases.yaml."""
    result: dict[str, Any] = {"cases": []}
    current_case: dict[str, Any] | None = None
    in_resource = False

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        indent = len(raw_line) - len(raw_line.lstrip(" "))

        if indent == 0 and stripped.startswith("ghi_chu:"):
            result["ghi_chu"] = _strip_yaml_scalar(stripped.split(":", 1)[1])
            continue
        if indent == 0 and stripped == "cases:":
            continue

        if stripped.startswith("- "):
            if current_case is not None:
                result["cases"].append(current_case)
            current_case = {}
            in_resource = False
            rest = stripped[2:].strip()
            if ":" in rest:
                k, v = rest.split(":", 1)
                current_case[k.strip()] = _strip_yaml_scalar(v)
            continue

        if current_case is not None and ":" in stripped:
            k, v = stripped.split(":", 1)
            key = k.strip()
            val = v.strip()
            if key == "resource" and val == "":
                current_case["resource"] = {}
                in_resource = True
            elif in_resource and indent >= 4:
                current_case["resource"][key] = _strip_yaml_scalar(val)
            else:
                in_resource = False
                current_case[key] = _strip_yaml_scalar(val)

    if current_case is not None:
        result["cases"].append(current_case)

    return result


def load_cases(path: Path = CASES_PATH) -> list[dict[str, Any]]:
    """Load the single shared test case table from data/sample/cases.yaml."""
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore[import-not-found]

        doc = yaml.safe_load(text)
    except ModuleNotFoundError:
        doc = _parse_cases_yaml_stdlib(text)

    if not isinstance(doc, dict) or not isinstance(doc.get("cases"), list):
        raise ValueError(f"Invalid cases.yaml structure at {path}")

    cases: list[dict[str, Any]] = doc["cases"]
    for idx, case in enumerate(cases):
        for field in ("id", "subject", "action", "resource", "expected"):
            if field not in case:
                raise ValueError(f"Case #{idx} missing required field {field!r}")
        res = case["resource"]
        if not isinstance(res, dict) or "type" not in res or "id" not in res:
            raise ValueError(f"Case {case['id']} has invalid resource: {res!r}")
    return cases


def load_sample_data(path: Path = DATA_JSON_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def extract_requirement_id(case: dict[str, Any]) -> str:
    """Extract primary FR code (e.g. 'FR-01') from yeu_cau, or 'FR-06' for edge cases."""
    yc = str(case.get("yeu_cau", ""))
    for code in ("FR-01", "FR-02", "FR-03", "FR-04", "FR-05"):
        if code in yc:
            return code
    return "FR-06"


def check_nfr04_leakage(
    subject: str,
    resource_id: str,
    response_body: dict[str, Any],
    sample_data: dict[str, Any],
) -> list[str]:
    """Check NFR-04: deny reason must not leak other users' IDs, lists, or attributes."""
    violations: list[str] = []
    reason = str(response_body.get("reason") or "")
    reason_code = str(response_body.get("reason_code") or "")

    if not reason.strip():
        violations.append("Missing or empty 'reason' on deny response")
    if not reason_code.strip():
        violations.append("Missing or empty 'reason_code' on deny response")

    combined = f"{reason_code} {reason}"
    combined_lower = combined.lower()

    for user_id in sample_data.get("users", {}):
        if user_id != subject and user_id.lower() in combined_lower:
            violations.append(f"Leaked other user ID '{user_id}' in deny reason")

    other_resources = list(sample_data.get("syllabi", {}).keys()) + list(
        sample_data.get("courses", {}).keys()
    )
    for res_id in other_resources:
        if res_id != resource_id and res_id.lower() in combined_lower:
            violations.append(f"Leaked other resource ID '{res_id}' in deny reason")

    return violations


class KeepAliveClient:
    """Lightweight stdlib HTTP keep-alive JSON client."""

    def __init__(self, base_url: str = DEFAULT_API_URL, timeout: float = 10.0) -> None:
        parsed = urlparse(base_url)
        self.scheme = parsed.scheme or "http"
        self.host = parsed.hostname or "127.0.0.1"
        self.port = parsed.port or (443 if self.scheme == "https" else 80)
        self.base_path = parsed.path.rstrip("/")
        self.timeout = timeout
        self._conn: http.client.HTTPConnection | None = None

    def _connect(self) -> http.client.HTTPConnection:
        if self._conn is None:
            if self.scheme == "https":
                self._conn = http.client.HTTPSConnection(
                    self.host, self.port, timeout=self.timeout
                )
            else:
                self._conn = http.client.HTTPConnection(
                    self.host, self.port, timeout=self.timeout
                )
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def request_json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, Any, float]:
        full_path = f"{self.base_path}{path}"
        req_headers = {"Accept": "application/json", "Connection": "keep-alive"}
        body_bytes: bytes | None = None
        if payload is not None:
            body_bytes = json.dumps(payload).encode("utf-8")
            req_headers["Content-Type"] = "application/json"
            req_headers["Content-Length"] = str(len(body_bytes))
        if headers:
            req_headers.update(headers)

        last_exc: Exception | None = None
        for attempt in range(2):
            conn = self._connect()
            t0 = time.perf_counter()
            try:
                conn.request(method, full_path, body=body_bytes, headers=req_headers)
                resp = conn.getresponse()
                raw = resp.read()
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                status = resp.status
                try:
                    parsed: Any = json.loads(raw.decode("utf-8")) if raw else {}
                except (UnicodeDecodeError, json.JSONDecodeError):
                    parsed = raw.decode("utf-8", errors="replace")
                return status, parsed, elapsed_ms
            except (
                http.client.RemoteDisconnected,
                http.client.CannotSendRequest,
                http.client.ResponseNotReady,
                BrokenPipeError,
                ConnectionResetError,
            ) as exc:
                last_exc = exc
                self.close()
                if attempt == 1:
                    raise
        assert last_exc is not None
        raise last_exc
