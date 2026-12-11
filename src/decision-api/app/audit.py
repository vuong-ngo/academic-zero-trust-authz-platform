"""Append-only JSONL audit logger (FR-07 / DR-04) and latency metrics aggregator (IF-05 / FR-08).

Uses Python standard library only so it can be unit-tested on any clean host without extra packages.
"""

from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
import threading
from typing import Any

REQUIRED_AUDIT_FIELDS: tuple[str, ...] = (
    "request_id",
    "timestamp",
    "subject",
    "action",
    "resource",
    "decision",
    "allow",
    "reason_code",
    "reason",
    "engine",
    "auth_mode",
    "status",
    "latency_ms",
    "engine_latency_ms",
)


def percentile(values: list[float], pct: float) -> float:
    """Linear-interpolated percentile matching numpy.percentile(values, pct)."""
    if not values:
        return 0.0
    if not 0.0 <= pct <= 100.0:
        raise ValueError(f"Percentile must be between 0 and 100, got {pct}")
    ordered = sorted(values)
    n = len(ordered)
    if n == 1:
        return round(float(ordered[0]), 3)
    pos = (pct / 100.0) * (n - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return round(float(ordered[lo]), 3)
    frac = pos - lo
    val = ordered[lo] + frac * (ordered[hi] - ordered[lo])
    return round(float(val), 3)


def summarize_latencies(values: list[float]) -> dict[str, float]:
    """Compute min, mean, p50, p90, p95, p99, max in milliseconds."""
    if not values:
        return {
            "min_ms": 0.0,
            "mean_ms": 0.0,
            "p50_ms": 0.0,
            "p90_ms": 0.0,
            "p95_ms": 0.0,
            "p99_ms": 0.0,
            "max_ms": 0.0,
        }
    return {
        "min_ms": round(min(values), 3),
        "mean_ms": round(sum(values) / len(values), 3),
        "p50_ms": percentile(values, 50.0),
        "p90_ms": percentile(values, 90.0),
        "p95_ms": percentile(values, 95.0),
        "p99_ms": percentile(values, 99.0),
        "max_ms": round(max(values), 3),
    }


class AuditLogger:
    """Concurrency-safe JSONL decision audit log reader/writer."""

    def __init__(self, log_path: str | Path) -> None:
        self.log_path = Path(log_path)
        self._thread_lock = threading.Lock()
        self._async_lock: asyncio.Lock | None = None

    def _get_async_lock(self) -> asyncio.Lock:
        if self._async_lock is None:
            self._async_lock = asyncio.Lock()
        return self._async_lock

    def append_sync(self, entry: dict[str, Any]) -> None:
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        with self._thread_lock:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as stream:
                stream.write(line)
                stream.flush()

    async def append(self, entry: dict[str, Any]) -> None:
        async with self._get_async_lock():
            self.append_sync(entry)

    def read_all(self) -> list[dict[str, Any]]:
        if not self.log_path.is_file():
            return []
        records: list[dict[str, Any]] = []
        with self._thread_lock:
            with self.log_path.open("r", encoding="utf-8") as stream:
                for raw in stream:
                    stripped = raw.strip()
                    if not stripped:
                        continue
                    try:
                        parsed = json.loads(stripped)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(parsed, dict):
                        records.append(parsed)
        return records

    def query_logs(
        self,
        *,
        engine: str | None = None,
        decision: str | None = None,
        subject: str | None = None,
        request_id: str | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[int, list[dict[str, Any]]]:
        """Filter audit logs (most recent first) and return (total_matching, page_items)."""
        filtered: list[dict[str, Any]] = []
        for rec in reversed(self.read_all()):
            if engine and rec.get("engine") != engine:
                continue
            if decision and rec.get("decision") != decision:
                continue
            if subject and rec.get("subject") != subject:
                continue
            if request_id and rec.get("request_id") != request_id:
                continue
            if status and rec.get("status") != status:
                continue
            filtered.append(rec)

        total = len(filtered)
        safe_offset = max(0, offset)
        safe_limit = max(1, min(limit, 1000))
        return total, filtered[safe_offset : safe_offset + safe_limit]

    def compute_metrics(self) -> dict[str, Any]:
        """Aggregate per-engine counts and End-to-End / Engine-only latency percentiles."""
        by_engine: dict[str, dict[str, Any]] = {}
        for engine_name in ("keycloak", "opa", "cedar"):
            by_engine[engine_name] = {
                "total": 0,
                "allow": 0,
                "deny": 0,
                "errors": 0,
                "e2e_latencies": [],
                "engine_latencies": [],
            }

        for rec in self.read_all():
            engine_name = str(rec.get("engine") or "unknown")
            bucket = by_engine.setdefault(
                engine_name,
                {
                    "total": 0,
                    "allow": 0,
                    "deny": 0,
                    "errors": 0,
                    "e2e_latencies": [],
                    "engine_latencies": [],
                },
            )
            bucket["total"] += 1
            decision = rec.get("decision")
            rec_status = rec.get("status")
            if rec_status != "ok" or decision == "error":
                bucket["errors"] += 1
                continue
            if decision == "allow":
                bucket["allow"] += 1
            elif decision == "deny":
                bucket["deny"] += 1

            e2e = rec.get("latency_ms")
            if isinstance(e2e, (int, float)):
                bucket["e2e_latencies"].append(float(e2e))
            eng = rec.get("engine_latency_ms")
            if isinstance(eng, (int, float)):
                bucket["engine_latencies"].append(float(eng))

        summary: dict[str, Any] = {}
        total_requests = 0
        total_errors = 0
        for engine_name, bucket in by_engine.items():
            e2e_stats = summarize_latencies(bucket["e2e_latencies"])
            eng_stats = summarize_latencies(bucket["engine_latencies"])
            total_requests += bucket["total"]
            total_errors += bucket["errors"]
            summary[engine_name] = {
                "total": bucket["total"],
                "allow": bucket["allow"],
                "deny": bucket["deny"],
                "errors": bucket["errors"],
                "min_ms": e2e_stats["min_ms"],
                "mean_ms": e2e_stats["mean_ms"],
                "p50_ms": e2e_stats["p50_ms"],
                "p90_ms": e2e_stats["p90_ms"],
                "p95_ms": e2e_stats["p95_ms"],
                "p99_ms": e2e_stats["p99_ms"],
                "max_ms": e2e_stats["max_ms"],
                "engine_min_ms": eng_stats["min_ms"],
                "engine_mean_ms": eng_stats["mean_ms"],
                "engine_p50_ms": eng_stats["p50_ms"],
                "engine_p95_ms": eng_stats["p95_ms"],
                "engine_p99_ms": eng_stats["p99_ms"],
                "engine_max_ms": eng_stats["max_ms"],
            }

        return {
            "total_requests": total_requests,
            "total_errors": total_errors,
            "engines": summary,
        }
