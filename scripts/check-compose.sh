#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if ! version="$(docker compose version --short 2>/dev/null)"; then
    echo "Docker Compose plugin is required. Check 'docker compose version'." >&2
    exit 1
fi
if [[ ! "$version" =~ ^v?([0-9]+)\.([0-9]+)\.([0-9]+) ]]; then
    echo "Cannot interpret Docker Compose version: $version" >&2
    exit 1
fi
major="${BASH_REMATCH[1]}" minor="${BASH_REMATCH[2]}" patch="${BASH_REMATCH[3]}"
if (( 10#$major < 2 || (10#$major == 2 && (10#$minor < 32 || (10#$minor == 32 && 10#$patch < 4))) )); then
    echo "Docker Compose $version is below the verified baseline v2.32.4. Upgrade the Compose plugin." >&2
    exit 1
fi

KEYCLOAK_ENV_FILE=./infrastructure/keycloak/.env.example docker compose -f docker-compose.yml config --quiet
echo "Compose $version: root configuration OK"
for stack in decision-api cedar-service keycloak moodle opa; do
    stack_dir="infrastructure/$stack"
    docker compose --env-file "$stack_dir/.env.example" -f "$stack_dir/docker-compose.yml" config --quiet
    echo "Compose $version: $stack configuration OK"
done
