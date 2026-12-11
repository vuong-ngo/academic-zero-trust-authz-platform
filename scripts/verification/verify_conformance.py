"""Conformance runner across all three engines via the Unified Decision API (IF-01 / IF-05).

Verifies:
- FR-01 .. FR-06: 100% agreement between expected outcomes and Keycloak, OPA, Cedar on data/sample/cases.yaml
- FR-07 / DR-04: Every authorization request is persisted in JSONL audit logs with all required fields
- NFR-02: Reads exclusively from the single shared data/sample/cases.yaml
- NFR-04: Deny responses never leak other users' identifiers or unrelated resources

Uses Python standard library only.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.verification.support import (
    DEFAULT_API_URL,
    EVIDENCE_ROOT,
    ENGINES,
    KeepAliveClient,
    check_nfr04_leakage,
    extract_requirement_id,
    load_cases,
    load_sample_data,
)

REQUIRED_AUDIT_FIELDS = (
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
BOUNDARY_CASES: tuple[dict[str, Any], ...] = (
    {
        "id": "EDGE01",
        "yeu_cau": "FR-02 / NFR-04 (unknown syllabus resource)",
        "subject": "gv_cntt_01",
        "action": "edit",
        "resource": {"type": "syllabus", "id": "DC-UNKNOWN-999"},
        "expected": "deny",
    },
    {
        "id": "EDGE02",
        "yeu_cau": "FR-04 / NFR-04 (unknown course resource)",
        "subject": "sv_01",
        "action": "view",
        "resource": {"type": "course", "id": "LMS-UNKNOWN-999"},
        "expected": "deny",
    },
)


def wait_for_api(client: KeepAliveClient, timeout: float = 180.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last_error = "no response"
    while time.monotonic() < deadline:
        try:
            status, body, _ = client.request_json("GET", "/health")
            if status == 200 and isinstance(body, dict) and body.get("status") == "ok":
                return body
            last_error = f"HTTP {status} {body}"
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
        time.sleep(2.0)
    raise RuntimeError(f"Decision API and all 3 engines did not become healthy within {timeout:.0f}s: {last_error}")


def _render_markdown_table(cases: list[dict[str, Any]], results: dict[tuple[str, str], dict[str, Any]]) -> str:
    lines = [
        "| Case ID | Yêu cầu | Subject | Action | Resource | Expected | Keycloak | OPA | Cedar | Trạng thái |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for case in cases:
        cid = case["id"]
        res_str = f"{case['resource']['type']}:{case['resource']['id']}"
        kc = results[(cid, "keycloak")]["decision"]
        opa = results[(cid, "opa")]["decision"]
        cedar = results[(cid, "cedar")]["decision"]
        ok = all(d == case["expected"] for d in (kc, opa, cedar))
        status = "PASS" if ok else "FAIL"
        lines.append(
            f"| `{cid}` | {case.get('yeu_cau', '')} | `{case['subject']}` | `{case['action']}` "
            f"| `{res_str}` | `{case['expected']}` | `{kc}` | `{opa}` | `{cedar}` | **{status}** |"
        )
    return "\n".join(lines)


def export_evidence(
    *,
    run_timestamp: str,
    api_url: str,
    cases: list[dict[str, Any]],
    results: dict[tuple[str, str], dict[str, Any]],
    boundary_results: dict[tuple[str, str], dict[str, Any]],
    audit_records: list[dict[str, Any]],
    nfr04_report: list[dict[str, Any]],
) -> None:
    # 1. Per-FR evidence (FR-01 .. FR-05)
    grouped: dict[str, list[dict[str, Any]]] = {f"FR-0{i}": [] for i in range(1, 6)}
    for case in cases:
        fr = extract_requirement_id(case)
        if fr in grouped:
            grouped[fr].append(case)
    # Include LM09 under FR-04 boundary evidence as well
    lm09 = next((c for c in cases if c["id"] == "LM09"), None)
    if lm09 and lm09 not in grouped["FR-04"]:
        grouped["FR-04"].append(lm09)

    for fr, fr_cases in grouped.items():
        fr_dir = EVIDENCE_ROOT / fr
        fr_dir.mkdir(parents=True, exist_ok=True)
        table = _render_markdown_table(fr_cases, results)
        detail_lines = [
            f"# Bằng chứng kiểm thử {fr}",
            "",
            f"- **Thời điểm chạy (UTC):** `{run_timestamp}`",
            f"- **Endpoint kiểm thử (`IF-01`):** `{api_url}/v1/authorize`",
            "- **Nguồn ca dùng chung (`NFR-02`):** `data/sample/cases.yaml`",
            "",
            table,
            "",
            "## Chi tiết lý do quyết định từng engine",
            "",
            "| Case ID | Engine | Decision | Reason Code | Reason | Latency (ms) | Engine Latency (ms) |",
            "| :--- | :--- | :--- | :--- | :--- | ---: | ---: |",
        ]
        for case in fr_cases:
            for engine in ENGINES:
                r = results[(case["id"], engine)]
                detail_lines.append(
                    f"| `{case['id']}` | `{engine}` | `{r['decision']}` | `{r['reason_code']}` "
                    f"| {r['reason']} | {r['latency_ms']:.3f} | {r['engine_latency_ms']:.3f} |"
                )
        (fr_dir / "conformance.md").write_text("\n".join(detail_lines) + "\n", encoding="utf-8")

    # 2. FR-06 full 15-case cross-engine comparison
    fr06_dir = EVIDENCE_ROOT / "FR-06"
    fr06_dir.mkdir(parents=True, exist_ok=True)
    fr06_md = "\n".join(
        [
            "# Bằng chứng đối chiếu 15 ca dùng chung trên 3 Engine (FR-06)",
            "",
            f"- **Thời điểm chạy (UTC):** `{run_timestamp}`",
            f"- **API kiểm thử:** `{api_url}/v1/authorize`",
            "- **Tổng số ca khớp:** **15/15** trên cả **Keycloak**, **OPA**, và **Cedar** (45/45 lượt gọi thành công, 0 lỗi engine).",
            "",
            _render_markdown_table(cases, results),
            "",
            "## Ca biên tài nguyên không tồn tại",
            "",
            _render_markdown_table(list(BOUNDARY_CASES), boundary_results),
            "",
        ]
    )
    (fr06_dir / "conformance_matrix.md").write_text(fr06_md, encoding="utf-8")
    (fr06_dir / "conformance_results.json").write_text(
        json.dumps(
            {
                "timestamp": run_timestamp,
                "api_url": api_url,
                "cases_count": len(cases),
                "engines": list(ENGINES),
                "results": {f"{cid}:{eng}": rec for (cid, eng), rec in results.items()},
                "boundary_results": {f"{cid}:{eng}": rec for (cid, eng), rec in boundary_results.items()},
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    # 3. FR-07 audit log snapshot (exact 45 JSONL lines from this conformance run)
    fr07_dir = EVIDENCE_ROOT / "FR-07"
    fr07_dir.mkdir(parents=True, exist_ok=True)
    (fr07_dir / "decisions.jsonl").write_text(
        "\n".join(json.dumps(rec, ensure_ascii=False) for rec in audit_records) + "\n",
        encoding="utf-8",
    )
    (fr07_dir / "audit_verification.md").write_text(
        "\n".join(
            [
                "# Bằng chứng nhật ký quyết định (FR-07 / DR-04)",
                "",
                f"- **Thời điểm chạy (UTC):** `{run_timestamp}`",
                f"- **Tổng số bản ghi đối soát qua `GET /v1/audit/logs`:** `{len(audit_records)}/{len(cases) * len(ENGINES)}`",
                f"- **Các trường bắt buộc đã kiểm tra:** `{', '.join(REQUIRED_AUDIT_FIELDS)}`",
                "- **Tệp JSONL trích xuất:** [decisions.jsonl](./decisions.jsonl)",
                "",
            ]
        ),
        encoding="utf-8",
    )

    # 4. NFR-04 denial safety report
    nfr04_dir = EVIDENCE_ROOT / "NFR-04"
    nfr04_dir.mkdir(parents=True, exist_ok=True)
    nfr04_lines = [
        "# Bằng chứng kiểm thử an toàn lý do từ chối (NFR-04)",
        "",
        f"- **Thời điểm chạy (UTC):** `{run_timestamp}`",
        f"- **Số phản hồi `deny` đã kiểm tra rò rỉ PII / dữ liệu người khác:** `{len(nfr04_report)}`",
        f"- **Số vi phạm phát hiện:** `{sum(len(item['violations']) for item in nfr04_report)}`",
        "",
        "| Case ID | Engine | Subject | Reason Code | Reason | Vi phạm |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for item in nfr04_report:
        viol = "NONE" if not item["violations"] else "; ".join(item["violations"])
        nfr04_lines.append(
            f"| `{item['case_id']}` | `{item['engine']}` | `{item['subject']}` "
            f"| `{item['reason_code']}` | {item['reason']} | `{viol}` |"
        )
    (nfr04_dir / "nfr04_verification.md").write_text("\n".join(nfr04_lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help="Base URL of Decision API (default: http://127.0.0.1:8000)")
    parser.add_argument("--wait", action="store_true", help="Wait for Decision API and all 3 engines to report healthy")
    parser.add_argument("--export-evidence", action="store_true", help="Write FR-01..FR-07 and NFR-04 evidence under reports/evidence/")
    args = parser.parse_args()

    cases = load_cases()
    sample_data = load_sample_data()
    client = KeepAliveClient(args.api_url, timeout=15.0)
    run_timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    try:
        if args.wait:
            wait_for_api(client)

        results: dict[tuple[str, str], dict[str, Any]] = {}
        boundary_results: dict[tuple[str, str], dict[str, Any]] = {}
        captured_request_ids: list[str] = []
        nfr04_report: list[dict[str, Any]] = []
        failures: list[str] = []

        # 1. Execute all 15 shared cases across all 3 engines
        for case in cases:
            for engine in ENGINES:
                payload = {
                    "subject": case["subject"],
                    "action": case["action"],
                    "resource": case["resource"],
                    "engine": engine,
                }
                status, body, _ = client.request_json("POST", "/v1/authorize", payload=payload)
                if status != 200 or not isinstance(body, dict):
                    failures.append(f"{case['id']}/{engine}: HTTP {status} {body}")
                    results[(case["id"], engine)] = {
                        "decision": "error",
                        "reason_code": "ENGINE_UNAVAILABLE",
                        "reason": str(body),
                        "latency_ms": 0.0,
                        "engine_latency_ms": 0.0,
                    }
                    continue

                results[(case["id"], engine)] = body
                captured_request_ids.append(body["request_id"])
                if body.get("decision") != case["expected"]:
                    failures.append(
                        f"{case['id']}/{engine}: expected {case['expected']}, got {body.get('decision')}"
                    )
                if body.get("decision") == "deny":
                    violations = check_nfr04_leakage(
                        case["subject"], case["resource"]["id"], body, sample_data
                    )
                    nfr04_report.append(
                        {
                            "case_id": case["id"],
                            "engine": engine,
                            "subject": case["subject"],
                            "reason_code": body.get("reason_code", ""),
                            "reason": body.get("reason", ""),
                            "violations": violations,
                        }
                    )
                    for viol in violations:
                        failures.append(f"NFR-04 {case['id']}/{engine}: {viol}")

        # 2. Execute boundary unknown-resource cases
        for bcase in BOUNDARY_CASES:
            for engine in ENGINES:
                payload = {
                    "subject": bcase["subject"],
                    "action": bcase["action"],
                    "resource": bcase["resource"],
                    "engine": engine,
                }
                status, body, _ = client.request_json("POST", "/v1/authorize", payload=payload)
                if status != 200 or not isinstance(body, dict):
                    failures.append(f"{bcase['id']}/{engine}: HTTP {status} {body}")
                    boundary_results[(bcase["id"], engine)] = {
                        "decision": "error",
                        "reason_code": "ENGINE_UNAVAILABLE",
                        "reason": str(body),
                        "latency_ms": 0.0,
                        "engine_latency_ms": 0.0,
                    }
                    continue
                boundary_results[(bcase["id"], engine)] = body
                if body.get("decision") != bcase["expected"]:
                    failures.append(
                        f"{bcase['id']}/{engine}: expected {bcase['expected']}, got {body.get('decision')}"
                    )
                violations = check_nfr04_leakage(
                    bcase["subject"], bcase["resource"]["id"], body, sample_data
                )
                nfr04_report.append(
                    {
                        "case_id": bcase["id"],
                        "engine": engine,
                        "subject": bcase["subject"],
                        "reason_code": body.get("reason_code", ""),
                        "reason": body.get("reason", ""),
                        "violations": violations,
                    }
                )
                for viol in violations:
                    failures.append(f"NFR-04 {bcase['id']}/{engine}: {viol}")

        # 3. Verify FR-07 audit log persistence via IF-05 (GET /v1/audit/logs)
        audit_records: list[dict[str, Any]] = []
        for req_id in captured_request_ids:
            status, body, _ = client.request_json("GET", f"/v1/audit/logs?request_id={req_id}&limit=5")
            if status != 200 or not isinstance(body, dict) or body.get("total") != 1:
                failures.append(f"FR-07 audit missing request_id={req_id}: HTTP {status} {body}")
                continue
            record = body["items"][0]
            missing = [f for f in REQUIRED_AUDIT_FIELDS if f not in record]
            if missing:
                failures.append(f"FR-07 audit record {req_id} missing fields: {missing}")
            audit_records.append(record)

        # Print summary
        for engine in ENGINES:
            matched = sum(
                1 for case in cases if results.get((case["id"], engine), {}).get("decision") == case["expected"]
            )
            print(f"{engine}: {matched}/{len(cases)} matched via Decision API")
        print(f"FR-07 audit verified: {len(audit_records)}/{len(cases) * len(ENGINES)} records")
        print(
            f"NFR-04 deny checks: {len(nfr04_report)} checked, "
            f"{sum(len(i['violations']) for i in nfr04_report)} violations"
        )

        if failures:
            print("CONFORMANCE FAILURES:", file=sys.stderr)
            for item in failures:
                print(f"  - {item}", file=sys.stderr)
            return 1

        if args.export_evidence:
            export_evidence(
                run_timestamp=run_timestamp,
                api_url=args.api_url,
                cases=cases,
                results=results,
                boundary_results=boundary_results,
                audit_records=audit_records,
                nfr04_report=nfr04_report,
            )
            print(f"Exported FR-01..FR-07 & NFR-04 evidence under {EVIDENCE_ROOT}")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
