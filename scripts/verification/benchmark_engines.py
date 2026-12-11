"""Fair latency benchmark (FR-08) across Keycloak, OPA, and Cedar via the Unified Decision API.

Design:
- Reads exclusively from data/sample/cases.yaml (15 cases, NFR-02).
- Default protocol: 100 warm-up rounds (1,500 req/engine) + 1,000 measurement rounds (15,000 req/engine, 45,000 total).
- Calls all three engines sequentially over the exact same keep-alive HTTP path (POST /v1/authorize)
  with identical case ordering and audit logging enabled.
- Reports BOTH End-to-End API latency (`latency_ms`) and Engine-only latency (`engine_latency_ms`),
  plus explicit `error_count` (never silently dropping failed requests).
- Exports Markdown report, summary.json, and raw_latencies.csv.gz under reports/evidence/FR-08/.

Uses Python standard library only.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "src" / "decision-api"
for path in (str(REPO_ROOT), str(API_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from app.audit import summarize_latencies
from scripts.verification.support import DEFAULT_API_URL, ENGINES, EVIDENCE_ROOT, KeepAliveClient, load_cases
from scripts.verification.verify_conformance import wait_for_api

EVIDENCE_DIR = EVIDENCE_ROOT / "FR-08"


def collect_machine_specs() -> dict[str, str]:
    cpu = platform.processor() or "unknown"
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.lower().startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass

    ram = "unknown"
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                ram = f"{kb / (1024 * 1024):.1f} GiB"
                break
    except (OSError, ValueError):
        pass

    docker_version = "unavailable"
    try:
        docker_version = subprocess.check_output(
            ["docker", "--version"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except Exception:  # noqa: BLE001
        pass

    return {
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "cpu": cpu,
        "cpu_cores": str(os.cpu_count() or "unknown"),
        "ram": ram,
        "python": platform.python_version(),
        "docker": docker_version,
    }


def export_benchmark_evidence(
    *,
    run_timestamp: str,
    api_url: str,
    warmup_rounds: int,
    rounds: int,
    cases_count: int,
    specs: dict[str, str],
    summary: dict[str, dict[str, Any]],
    raw_rows: list[tuple[str, int, str, str, float, float, float, int]],
) -> None:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Compressed raw CSV (compact in Git, 100% reproducible recalculation)
    raw_path = EVIDENCE_DIR / "raw_latencies.csv.gz"
    with gzip.open(raw_path, "wt", encoding="utf-8", newline="") as gz:
        writer = csv.writer(gz)
        writer.writerow(
            [
                "engine",
                "round",
                "case_id",
                "decision",
                "client_ms",
                "api_latency_ms",
                "engine_latency_ms",
                "http_status",
            ]
        )
        writer.writerows(raw_rows)

    # 2. Machine-readable summary JSON
    summary_payload = {
        "timestamp": run_timestamp,
        "api_url": api_url,
        "warmup_rounds": warmup_rounds,
        "warmup_requests_per_engine": warmup_rounds * cases_count,
        "measurement_rounds": rounds,
        "measurement_requests_per_engine": rounds * cases_count,
        "cases_per_round": cases_count,
        "audit_logging_enabled": True,
        "keycloak_token_cache": "short-lived in-memory OIDC token cache (30s refresh margin)",
        "machine_specs": specs,
        "engines": summary,
    }
    (EVIDENCE_DIR / "summary.json").write_text(
        json.dumps(summary_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # 3. Markdown report
    lines = [
        "# Báo Cáo Đo Độ Trễ Phân Quyền P50 / P95 / P99 (FR-08)",
        "",
        f"- **Thời điểm đo (UTC):** `{run_timestamp}`",
        f"- **Endpoint đo chung (`IF-01`):** `POST {api_url}/v1/authorize` (HTTP keep-alive, audit log JSONL bật)",
        f"- **Nguồn ca đo (`NFR-02`):** `data/sample/cases.yaml` (`{cases_count}` ca)",
        f"- **Warm-up:** `{warmup_rounds}` vòng × `{cases_count}` ca = `{warmup_rounds * cases_count}` request/engine *(không tính vào kết quả)*",
        f"- **Đo chính thức:** `{rounds}` vòng × `{cases_count}` ca = `{rounds * cases_count}` request/engine *(tổng `{rounds * cases_count * len(ENGINES)}` request)*",
        "- **Cơ chế Keycloak token:** Tái sử dụng access token OIDC ngắn hạn trong bộ nhớ (làm mới trước hạn 30s) để đo đúng chi phí đánh giá chính sách UMA thay vì lặp lại băm mật khẩu PBKDF2.",
        "- **Dữ liệu đo thô:** [raw_latencies.csv.gz](./raw_latencies.csv.gz) · [summary.json](./summary.json)",
        "",
        "## Cấu hình môi trường đo",
        "",
        f"- **Hệ điều hành:** `{specs['os']}`",
        f"- **CPU:** `{specs['cpu']}` (`{specs['cpu_cores']}` luồng)",
        f"- **RAM:** `{specs['ram']}`",
        f"- **Python / Docker:** `Python {specs['python']}` · `{specs['docker']}`",
        "",
        "## 1. Độ trễ đầu-cuối qua Decision API (`latency_ms` — số liệu chính)",
        "",
        "| Engine | Mẫu hợp lệ | Lỗi | Min (ms) | Mean (ms) | P50 (ms) | P90 (ms) | P95 (ms) | P99 (ms) | Max (ms) | Throughput (req/s) |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for engine in ENGINES:
        s = summary[engine]
        e2e = s["api_latency"]
        lines.append(
            f"| `{engine}` | {s['samples']} | {s['errors']} | {e2e['min_ms']:.3f} | {e2e['mean_ms']:.3f} "
            f"| {e2e['p50_ms']:.3f} | {e2e['p90_ms']:.3f} | **{e2e['p95_ms']:.3f}** | {e2e['p99_ms']:.3f} "
            f"| {e2e['max_ms']:.3f} | {s['throughput_rps']:.1f} |"
        )

    lines.extend(
        [
            "",
            "## 2. Độ trễ riêng của Engine (`engine_latency_ms` — báo cáo tách biệt)",
            "",
            "| Engine | Mẫu hợp lệ | Min (ms) | Mean (ms) | P50 (ms) | P90 (ms) | P95 (ms) | P99 (ms) | Max (ms) |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for engine in ENGINES:
        s = summary[engine]
        eng = s["engine_latency"]
        lines.append(
            f"| `{engine}` | {s['samples']} | {eng['min_ms']:.3f} | {eng['mean_ms']:.3f} "
            f"| {eng['p50_ms']:.3f} | {eng['p90_ms']:.3f} | **{eng['p95_ms']:.3f}** | {eng['p99_ms']:.3f} "
            f"| {eng['max_ms']:.3f} |"
        )

    (EVIDENCE_DIR / "benchmark_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help="Base URL of Decision API (default: http://127.0.0.1:8000)")
    parser.add_argument("--warmup-rounds", type=int, default=100, help="Warm-up rounds of all 15 cases per engine (default: 100)")
    parser.add_argument("--rounds", type=int, default=1000, help="Measurement rounds of all 15 cases per engine (default: 1000)")
    parser.add_argument("--wait", action="store_true", help="Wait for Decision API and all 3 engines to report healthy")
    parser.add_argument("--export-evidence", action="store_true", help="Export report, summary.json, and raw_latencies.csv.gz to reports/evidence/FR-08/")
    args = parser.parse_args()

    if args.warmup_rounds < 0 or args.rounds <= 0:
        parser.error("--warmup-rounds must be >= 0 and --rounds must be > 0")

    cases = load_cases()
    specs = collect_machine_specs()
    client = KeepAliveClient(args.api_url, timeout=15.0)
    run_timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    try:
        if args.wait:
            wait_for_api(client)

        summary: dict[str, dict[str, Any]] = {}
        raw_rows: list[tuple[str, int, str, str, float, float, float, int]] = []
        total_errors = 0

        for engine in ENGINES:
            print(
                f"[{engine}] warm-up: {args.warmup_rounds} rounds "
                f"({args.warmup_rounds * len(cases)} req)..."
            )
            for _ in range(args.warmup_rounds):
                for case in cases:
                    payload = {
                        "subject": case["subject"],
                        "action": case["action"],
                        "resource": case["resource"],
                        "engine": engine,
                    }
                    client.request_json("POST", "/v1/authorize", payload=payload)

            print(
                f"[{engine}] measuring: {args.rounds} rounds "
                f"({args.rounds * len(cases)} req)..."
            )
            api_latencies: list[float] = []
            engine_latencies: list[float] = []
            client_latencies: list[float] = []
            errors = 0
            wall_start = time.perf_counter()

            for r_idx in range(1, args.rounds + 1):
                for case in cases:
                    payload = {
                        "subject": case["subject"],
                        "action": case["action"],
                        "resource": case["resource"],
                        "engine": engine,
                    }
                    try:
                        status, body, client_ms = client.request_json("POST", "/v1/authorize", payload=payload)
                    except Exception:  # noqa: BLE001
                        errors += 1
                        raw_rows.append((engine, r_idx, case["id"], "error", 0.0, 0.0, 0.0, 0))
                        continue

                    if status != 200 or not isinstance(body, dict) or body.get("decision") != case["expected"]:
                        errors += 1
                        dec = body.get("decision", "error") if isinstance(body, dict) else "error"
                        raw_rows.append((engine, r_idx, case["id"], str(dec), round(client_ms, 3), 0.0, 0.0, status))
                        continue

                    api_ms = float(body["latency_ms"])
                    eng_ms = float(body["engine_latency_ms"])
                    api_latencies.append(api_ms)
                    engine_latencies.append(eng_ms)
                    client_latencies.append(round(client_ms, 3))
                    raw_rows.append(
                        (engine, r_idx, case["id"], body["decision"], round(client_ms, 3), api_ms, eng_ms, status)
                    )

            wall_elapsed = max(time.perf_counter() - wall_start, 1e-6)
            total_errors += errors
            summary[engine] = {
                "samples": len(api_latencies),
                "errors": errors,
                "wall_seconds": round(wall_elapsed, 3),
                "throughput_rps": round(len(api_latencies) / wall_elapsed, 2),
                "api_latency": summarize_latencies(api_latencies),
                "engine_latency": summarize_latencies(engine_latencies),
                "client_latency": summarize_latencies(client_latencies),
            }
            p50 = summary[engine]["api_latency"]["p50_ms"]
            p95 = summary[engine]["api_latency"]["p95_ms"]
            p99 = summary[engine]["api_latency"]["p99_ms"]
            eng_p95 = summary[engine]["engine_latency"]["p95_ms"]
            print(
                f"[{engine}] done: samples={len(api_latencies)}, errors={errors}, "
                f"API p50={p50:.3f}ms p95={p95:.3f}ms p99={p99:.3f}ms | Engine p95={eng_p95:.3f}ms"
            )

        if args.export_evidence:
            export_benchmark_evidence(
                run_timestamp=run_timestamp,
                api_url=args.api_url,
                warmup_rounds=args.warmup_rounds,
                rounds=args.rounds,
                cases_count=len(cases),
                specs=specs,
                summary=summary,
                raw_rows=raw_rows,
            )
            print(f"Exported FR-08 benchmark evidence under {EVIDENCE_DIR}")

        return 1 if total_errors > 0 else 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
