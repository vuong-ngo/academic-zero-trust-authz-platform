# Unified Decision API Stack (`infrastructure/decision-api/`)

Runs the **FastAPI Decision API** (`src/decision-api/`, `read_only: true`, `cap_drop: [ALL]`, non-root `apiuser`) on `127.0.0.1:8000` to serve `IF-01` (`POST /v1/authorize`, `POST /v1/authorize/compare`) and `IF-05` (`GET /v1/audit/logs`, `GET /v1/metrics`) across **Keycloak**, **OPA**, and **Cedar**.

## 1. Directory Layout

```text
infrastructure/decision-api/
├── docker-compose.yml    # Hardened decision-api container on authz_net (127.0.0.1:8000)
├── .env.example    # All non-secret runtime defaults (URLs, timeout, audit log path)
├── docker/app.Dockerfile
└── README.md
```

The [Dockerfile](docker/app.Dockerfile) uses [src/decision-api/](../../src/decision-api/) as its build context.

Keycloak runtime secrets (`KEYCLOAK_CLIENT_SECRET`, `KEYCLOAK_LAB_USER_PASSWORD`) are loaded directly from `infrastructure/keycloak/.env` via the root [docker-compose.yml](../../docker-compose.yml) to prevent credential duplication (`NFR-01`).

## 2. Startup & Verification

```bash
# Prerequisites (first run)
bash scripts/check-compose.sh
python3 infrastructure/keycloak/scripts/render_realm.py prepare

# Start all 4 authorization services from repo root
docker compose up -d --build --wait

# Inspect health across API + 3 policy engines
curl -fsS http://127.0.0.1:8000/health

# Open Swagger UI
# http://127.0.0.1:8000/docs
```

## 3. Sample Requests

```bash
# Single decision (IF-01)
curl -fsS http://127.0.0.1:8000/v1/authorize \
  -H 'Content-Type: application/json' \
  -d '{"subject":"gv_cntt_01","action":"edit","resource":{"type":"syllabus","id":"DC-CNTT-001"},"engine":"opa"}'

# Compare all three engines for one request
curl -fsS http://127.0.0.1:8000/v1/authorize/compare \
  -H 'Content-Type: application/json' \
  -d '{"subject":"sv_01","action":"view","resource":{"type":"course","id":"LMS-ATTT01"}}'

# Query audit logs & p50/p95/p99 metrics (IF-05)
curl -fsS 'http://127.0.0.1:8000/v1/audit/logs?limit=10'
curl -fsS http://127.0.0.1:8000/v1/metrics
```
