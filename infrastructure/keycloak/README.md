# Keycloak Authorization Services Lab (`infrastructure/keycloak/`)

Runs **Keycloak 26.4.7** backed by **PostgreSQL 16** on an isolated local stack (`127.0.0.1:8081`) to evaluate `IF-02` (UMA Ticket Decision Mode) from declarative JSON policies in [policies/keycloak/](../../policies/keycloak/README.md).

## 1. Directory Layout

```text
infrastructure/keycloak/
├── docker-compose.yml                # Keycloak 26.4.7 (127.0.0.1:8081), extends docker-compose.db.yml
├── docker-compose.db.yml             # Customizable PostgreSQL service (`keycloak-db` on internal network)
├── .env.example                # Complete configuration template (ports, DB image/host/port/name/user, admin user, secrets)
├── .runtime/import/k6-lab-realm.json  # Generated locally and gitignored
├── scripts/
│   └── render_realm.py         # Injects local .env secrets into policies/keycloak/*.json -> .runtime/import/
└── README.md
```

## 2. Configuration & Startup

```bash
# 1. Prepare the private .env and assemble the runtime import file
python3 infrastructure/keycloak/scripts/render_realm.py prepare

# 2. Validate Compose configuration and start PostgreSQL + Keycloak
docker compose --env-file infrastructure/keycloak/.env -f infrastructure/keycloak/docker-compose.yml config --quiet
docker compose --env-file infrastructure/keycloak/.env -f infrastructure/keycloak/docker-compose.yml up -d --wait

# 3. Run 15-case live conformance test
python3 scripts/verification/verify_engines.py keycloak --wait
```

## 3. Declarative JSON Policies

- [policies/keycloak/authorization-settings.json](../../policies/keycloak/authorization-settings.json) — pure Keycloak Authorization Services JSON (`ENFORCING`, resources `syllabus:*` & `course:*`, scopes `view` & `edit`, role policies, scope-based permissions).
- [policies/keycloak/realm-template.json](../../policies/keycloak/realm-template.json) — `k6-lab` realm structure with secret placeholders (`${KEYCLOAK_CLIENT_SECRET}`, `${KEYCLOAK_LAB_USER_PASSWORD}`).

The renderer combines the two source files with the local `.env` and writes
`infrastructure/keycloak/.runtime/import/k6-lab-realm.json`. Both the root and
standalone Compose projects mount that single file read-only at
`/opt/keycloak/data/import/k6-lab-realm.json`.
It uses Compose to interpret the environment. If you set `KEYCLOAK_ENV_FILE` for the unified stack, pass the same variable to the renderer.

### Apply changes to a realm

- For changes limited to authorization settings on an existing realm, open **Clients → k6-decision-api → Authorization → Settings → Import** in the Admin Console for the active project. Select [authorization-settings.json](../../policies/keycloak/authorization-settings.json), then rerun `python3 scripts/verification/verify_engines.py keycloak --wait`.
- For a clean import of the full realm, rerun `render` and start with a fresh database in a new Compose project. From the repository root, use `docker compose -p authz-realm-check up -d --build --wait` for the unified stack, or add `-p keycloak-realm-check` to the standalone startup command above. Stop the currently running project first if it occupies the same ports.

Keycloak skips startup import when the realm already exists. The unified stack
stores its realm in `academic-zero-trust-authz_keycloak_pgdata` by default.
The standalone stack uses `keycloak-lab_keycloak_pgdata`. Recreating a container
refreshes the bind mount after the renderer replaces the JSON file atomically.
The existing realm in the database is updated through the Admin Console.

## 4. Admin Console & Lifecycle Commands

- **Admin Console**: open `http://localhost:8081/admin/` and sign in with `KEYCLOAK_ADMIN_USER` and `KEYCLOAK_ADMIN_PASSWORD` from `infrastructure/keycloak/.env`.
- Navigate to realm **`k6-lab` → Clients → `k6-decision-api` → Authorization** to inspect Resources, Scopes, Policies, and Permissions.

```bash
docker compose --env-file infrastructure/keycloak/.env -f infrastructure/keycloak/docker-compose.yml ps -a
docker compose --env-file infrastructure/keycloak/.env -f infrastructure/keycloak/docker-compose.yml logs --tail=150 keycloak
docker compose --env-file infrastructure/keycloak/.env -f infrastructure/keycloak/docker-compose.yml down
```
