# Authorization Policies (`policies/`)

This directory holds the executable authorization logic for all three engines. Every engine enforces the exact same rule set documented in [docs/specifications/authorization-rules.md](../docs/specifications/authorization-rules.md) against the shared domain dataset [data/sample/data.json](../data/sample/data.json).

## Directory Layout

| Engine | Files | Purpose |
| :--- | :--- | :--- |
| **Keycloak** | `keycloak/authorization-settings.json`<br>`keycloak/realm-template.json`<br>`keycloak/README.md` | Pure declarative JSON policies for Keycloak Authorization Services (`ENFORCING`, `resources`, `scopes`, role `policies`, and `scope`-based permissions) and secret-free realm template (`${KEYCLOAK_CLIENT_SECRET}`, `${KEYCLOAK_LAB_USER_PASSWORD}`). |
| **OPA** | `opa/authz.rego`<br>`opa/server.rego`<br>`opa/authz_test.rego` | `authz.rego` implements Rego v1 default-deny ABAC rules under `package k6.authz`.<br>`server.rego` restricts the OPA HTTP API to `GET /health` and `POST /v1/data/k6/authz/decision`.<br>`authz_test.rego` provides Rego unit tests covering all 15 shared cases and `system.authz` lockdown. |
| **Cedar** | `cedar/schema.cedarschema`<br>`cedar/policies.cedar` | `schema.cedarschema` defines strict entity types (`User`, `Syllabus`, `Course`) and actions (`view`, `edit`).<br>`policies.cedar` defines 5 `@id`-annotated `permit` policies validated in strict mode by `src/cedar-service/` on startup. |

## Policy Parity Checklist

When updating any rule, keep all three engines synchronized:

1. **Syllabus (`view`, `edit`)**: requires `role == "giang_vien"` and primary faculty match (`user.khoa == syllabus.khoa`). Secondary faculties (`khoa_phu`) are not granted (`CT06 = deny`).
2. **Course (`view`)**: requires `role == "sinh_vien"` in `course.enrolled` (and not in `course.unenrolled`) **OR** `role == "giang_vien"` in `course.instructors`.
3. **Course (`edit`)**: requires `role == "giang_vien"` in `course.instructors`.
4. **Default-Deny & Safe Reasons (`NFR-04`)**: unknown subjects, unknown resources, or unmatched requests return `deny` with generic reason codes that never expose other users' data.

## Verification Commands

```bash
# Keycloak realm model + shared data consistency (host-side)
python3 -m unittest discover -s tests -v

# Cedar strict schema validation + 15/15 shared cases
cargo test --locked --manifest-path src/cedar-service/Cargo.toml

# OPA Rego unit tests (via Docker)
docker run --rm \
  -v "$PWD/policies/opa:/policies:ro" \
  -v "$PWD/data/sample/data.json:/data/data.json:ro" \
  openpolicyagent/opa:1.9.0-static test /policies /data/data.json -v
```
