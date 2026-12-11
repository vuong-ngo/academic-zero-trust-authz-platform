# Cedar Authorization Service Lab (`infrastructure/cedar-service/`)

Runs the **Cedar Rust HTTP service** (`src/cedar-service/`, built with `axum` 0.8 + `cedar-policy` v4, `read_only: true`, `cap_drop: [ALL]`, non-root user) on `127.0.0.1:8182` to evaluate `IF-04`.

## 1. Configuration & Startup

Configurable parameters (`CEDAR_BIND_IP`, `CEDAR_PORT`, `CEDAR_IMAGE`) live in [.env.example](.env.example).
The [Dockerfile](docker/app.Dockerfile) uses [src/cedar-service/](../../src/cedar-service/) as its build context.

```bash
# Validate Compose syntax, build image, start container, and wait for healthy
docker compose --env-file infrastructure/cedar-service/.env.example -f infrastructure/cedar-service/docker-compose.yml config --quiet
docker compose --env-file infrastructure/cedar-service/.env.example -f infrastructure/cedar-service/docker-compose.yml up -d --build --wait
curl -fsS http://127.0.0.1:8182/health
```

If port `8182` is busy, copy `.env.example` to `infrastructure/cedar-service/.env`, change `CEDAR_PORT`, and pass `CEDAR_URL` to `scripts/verification/verify_engines.py`.

## 2. Testing a Decision

```bash
curl -fsS http://127.0.0.1:8182/v1/authorize \
  -H 'Content-Type: application/json' \
  -d '{"subject":"sv_01","action":"view","resource":{"type":"course","id":"LMS-ATTT01"}}'
```

| HTTP Status                 | Meaning                                                                                                                 |
| :-------------------------- | :---------------------------------------------------------------------------------------------------------------------- |
| `200 OK`                    | Policy evaluated cleanly (`allow` or `deny`), returning `reason_code`, `determining_policies`, and `engine_latency_ms`. |
| `422 Unprocessable Entity`  | Invalid input (`action` must be `view`/`edit`, `resource.type` must be `syllabus`/`course`, non-empty IDs).             |
| `500 Internal Server Error` | Engine evaluation failure (`ENGINE_ERROR`); never treated as a valid policy `deny`.                                     |

## 3. Source Files, Validation & Lifecycle

- **Schema**: [policies/cedar/schema.cedarschema](../../policies/cedar/schema.cedarschema)
- **Policies**: [policies/cedar/policies.cedar](../../policies/cedar/policies.cedar)
- **Domain Data**: [data/sample/data.json](../../data/sample/data.json) (compiled into Cedar entities on startup by `src/cedar-service/src/domain.rs`)

```bash
# Run Rust unit + HTTP tests against all 15 shared cases
cargo test --locked --manifest-path src/cedar-service/Cargo.toml

# Validate policy/schema/data snapshot inside the container
docker compose --env-file infrastructure/cedar-service/.env.example -f infrastructure/cedar-service/docker-compose.yml run --rm --no-deps --build cedar --check

# Recreate running container after policy edits and run live conformance check
docker compose --env-file infrastructure/cedar-service/.env.example -f infrastructure/cedar-service/docker-compose.yml up -d --no-build --force-recreate --wait
python3 scripts/verification/verify_engines.py cedar

# Inspect or stop
docker compose --env-file infrastructure/cedar-service/.env.example -f infrastructure/cedar-service/docker-compose.yml ps -a
docker compose --env-file infrastructure/cedar-service/.env.example -f infrastructure/cedar-service/docker-compose.yml logs --tail=100 cedar
docker compose --env-file infrastructure/cedar-service/.env.example -f infrastructure/cedar-service/docker-compose.yml down
```
