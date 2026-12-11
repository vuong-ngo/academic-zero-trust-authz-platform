# Open Policy Agent (OPA) Lab (`infrastructure/opa/`)

Runs **OPA 1.9.0-static** (`read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`) on `127.0.0.1:8181` to evaluate `IF-03` using Rego v1 policies and the shared domain dataset.

## 1. Configuration & Startup

Configurable parameters (`OPA_BIND_IP`, `OPA_PORT`, `OPA_IMAGE`, `OPA_LOG_LEVEL`) live in [.env.example](./.env.example).

```bash
# Validate Compose syntax and strict Rego compilation
docker compose --env-file infrastructure/opa/.env.example -f infrastructure/opa/docker-compose.yml config --quiet
docker compose --env-file infrastructure/opa/.env.example -f infrastructure/opa/docker-compose.yml run --rm --no-deps opa check --strict /policies

# Start OPA and run the 15-case HTTP conformance test
docker compose --env-file infrastructure/opa/.env.example -f infrastructure/opa/docker-compose.yml up -d
python3 scripts/verification/verify_engines.py opa --wait
```

## 2. Testing a Decision

```bash
curl -fsS http://127.0.0.1:8181/v1/data/k6/authz/decision \
  -H 'Content-Type: application/json' \
  -d '{"input":{"subject":"sv_01","action":"view","resource":{"type":"course","id":"LMS-ATTT01"}}}'
```

Expected response:

```json
{"result":{"allow":true,"decision":"allow","reason_code":"ALLOW_POLICY_GRANTED"}}
```

## 3. API Surface Lockdown (`server.rego`)

OPA runs with `--authorization=basic` and enforces [policies/opa/server.rego](../../policies/opa/server.rego):
- **Allowed**: `GET /health` and `POST /v1/data/k6/authz/decision`.
- **Denied**: raw data dumps (`GET /v1/data`), policy writes (`PUT /v1/policies/*`), and all other endpoints.

## 4. Unit Tests, Reload & Lifecycle

```bash
# Run Rego unit tests (all 15 shared cases + server.rego lockdown)
docker run --rm \
  -v "$PWD/policies/opa:/policies:ro" \
  -v "$PWD/data/sample/data.json:/data/data.json:ro" \
  openpolicyagent/opa:1.9.0-static test /policies /data/data.json -v

# Reload after policy edits
docker compose --env-file infrastructure/opa/.env.example -f infrastructure/opa/docker-compose.yml run --rm --no-deps opa check --strict /policies
docker compose --env-file infrastructure/opa/.env.example -f infrastructure/opa/docker-compose.yml up -d --force-recreate

# Inspect or stop
docker compose --env-file infrastructure/opa/.env.example -f infrastructure/opa/docker-compose.yml ps -a
docker compose --env-file infrastructure/opa/.env.example -f infrastructure/opa/docker-compose.yml logs --tail=100 opa
docker compose --env-file infrastructure/opa/.env.example -f infrastructure/opa/docker-compose.yml down
```
