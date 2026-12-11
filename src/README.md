# Source Code (`src/`)

Runtime application services and policy engine runtimes live in `src/`. Infrastructure and container orchestration files live in [infrastructure/](../infrastructure/README.md), and executable policies live in [policies/](../policies/README.md).

## Modules

| Directory     | Language / Stack                                         | Role                                                                                                                                                                                                                                             | Status                                                                  |
| :------------ | :------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------- |
| `src/decision-api/`    | Python 3.12 (`FastAPI` + `httpx` + stdlib audit/metrics) | Unified Decision API (`IF-01`), engine HTTP adapters (`keycloak`, `opa`, `cedar`), dual `bearer_jwt`/`lab_subject` auth, JSONL audit logger (`FR-07`, `DR-04`), and `p50/p95/p99` metrics (`IF-05`, `FR-08`).                                    | **Complete** (`tests/test_decision_api.py` verified)                        |
| `src/cedar-service/`  | Rust (`axum` 0.8 + `cedar-policy` v4)                    | Standalone Cedar HTTP authorization service (`IF-04`). Loads `policies/cedar/schema.cedarschema`, `policies/cedar/policies.cedar`, and compiles `data/sample/data.json` into Cedar entities (`src/domain.rs`) with strict validation on startup. | **Complete** (`cargo test` passes 15/15 cases + HTTP 200/422/500 tests) |
| `src/moodle/` | PHP (Moodle plugin)                                      | Reserved for future Moodle plugin calling the Decision API at runtime (`KC-6`).                                                                                                                                                                  | **Deferred** (post-SRS phase)                                           |

## Decision API (`src/decision-api/`) Endpoints

- `GET /health` — readiness status (`ok`/`degraded`) of the API and all 3 downstream engines.
- `POST /v1/authorize` (`IF-01`) — evaluates `{subject?, action, resource: {type, id}, engine}` (supports `Authorization: Bearer <JWT>` and `LAB_SUBJECT_MODE=true`), appends a JSONL audit entry, and returns `200 OK` (`allow`/`deny`), `401` (invalid JWT), `422` (invalid input), or `503` (`ENGINE_UNAVAILABLE`).
- `POST /v1/authorize/compare` — evaluates all 3 engines sequentially for a single request, appends 3 audit entries, and returns `consistent: bool`.
- `GET /v1/audit/logs` (`IF-05`) — queries JSONL audit logs with filtering (`engine`, `decision`, `subject`, `request_id`, `status`, `limit`, `offset`).
- `GET /v1/metrics` (`IF-05`) — aggregates per-engine `allow`/`deny`/`errors` counts and `p50`/`p90`/`p95`/`p99` latencies (both End-to-End and Engine-only).

## Cedar Service (`src/cedar-service/`) Endpoints

- `GET /health` — returns service status, Cedar language version, loaded policy count, and entity count.
- `POST /v1/authorize` — evaluates `{subject, action, resource: {type, id}}` returning `200 OK`, `422 Unprocessable Entity`, or `500 Internal Server Error`.
