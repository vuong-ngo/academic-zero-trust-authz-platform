# Keycloak Authorization Policies (`policies/keycloak/`)

All Keycloak authorization rules are stored as **declarative JSON** — no Python logic lives in `policies/keycloak/`.

## Files

| File | Purpose |
| :--- | :--- |
| [authorization-settings.json](./authorization-settings.json) | Pure Keycloak Authorization Services JSON (`policyEnforcementMode: ENFORCING`, `decisionStrategy: UNANIMOUS`, `resources`, `scopes`, role `policies`, and `scope`-based permissions) imported into client `k6-decision-api`. Can also be imported directly via Keycloak Admin Console (**Clients → k6-decision-api → Authorization → Settings → Import**). |
| [realm-template.json](./realm-template.json) | Declarative `k6-lab` realm JSON (deterministic realm roles, 6 lab users, clients `k6-lab-runner` and `k6-decision-api`) using `${KEYCLOAK_CLIENT_SECRET}` and `${KEYCLOAK_LAB_USER_PASSWORD}` placeholders so no secrets are stored in Git (`NFR-01`). |

## Rendering Runtime Import File

To inject local credentials from `infrastructure/keycloak/.env` and assemble `authorization-settings.json` into the runtime import file `infrastructure/keycloak/.runtime/import/k6-lab-realm.json`:

```bash
python3 infrastructure/keycloak/scripts/render_realm.py configure
python3 infrastructure/keycloak/scripts/render_realm.py render
```

Compose mounts the generated file read-only at `/opt/keycloak/data/import/k6-lab-realm.json`.
For a realm already in PostgreSQL, follow the [policy update procedure](../../infrastructure/keycloak/README.md#apply-changes-to-a-realm).
