#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

bash scripts/check-compose.sh
python3 infrastructure/keycloak/scripts/render_realm.py configure
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s infrastructure/tests -v
python3 -m unittest discover -s infrastructure/moodle/tests -v
