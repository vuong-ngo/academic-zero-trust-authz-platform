#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
usage() { echo 'Usage: bash manage.sh {configure|network HTTP_URL|config [--example]|demo|up|seed|test|status|logs|backup|down|purge --volumes}'; }
case "${1:-help}" in
help | -h | --help)
    usage; exit 0
    ;;
configure)
    python3 "$HERE/scripts/configure.py"; exit
    ;;
network)
    [[ "$#" == 2 ]] || {
        usage >&2; exit 1
    }
    exec python3 "$HERE/scripts/configure.py" --lan-url "$2"
    ;;
config)
    case "${2:-}" in
    '')
        envfile="$HERE/.env"
        [[ -f "$envfile" ]] || envfile="$HERE/.env.example"
        ;;
    --example) envfile="$HERE/.env.example" ;;
    *)
        usage >&2; exit 1
        ;;
    esac
    exec docker compose --env-file "$envfile" -f "$HERE/docker-compose.yml" config --quiet
    ;;
purge) [[ "$#" == 2 && "$2" == --volumes ]] || {
    usage >&2; exit 1
} ;;
demo | up | seed | test | status | logs | backup | down) ;;
*)
    usage >&2; exit 1
    ;;
esac
[[ -f "$HERE/.env" ]] || {
    echo "Create the local configuration with: bash $HERE/manage.sh configure" >&2; exit 1
}
dc=(docker compose --env-file "$HERE/.env" -f "$HERE/docker-compose.yml")
start_stack() {
    # Build Moodle once. The installer and cron use the exact same local image.
    "${dc[@]}" build moodle gateway
    "${dc[@]}" up -d --no-build --wait --wait-timeout 600
}

seed_lab() {
    "${dc[@]}" exec -T --user www-data moodle php /opt/lab.php
}

test_lab() {
    "${dc[@]}" exec -T --user www-data moodle php /opt/installed.php
    "${dc[@]}" exec -T --user www-data moodle php /opt/lab.php --check
    "${dc[@]}" exec -T --user www-data cron php /opt/cron-health.php
    "${dc[@]}" exec -T moodle php /opt/health.php
    # Verify the same address that users open, including the published gateway port.
    local url
    url="$("${dc[@]}" exec -T moodle printenv MOODLE_URL)"
    python3 "$HERE/scripts/check-http.py" "$url"
}

case "$1" in
up) start_stack ;;
demo)
    start_stack
    seed_lab
    test_lab
    ;;
seed) seed_lab ;;
test) test_lab ;;
status) "${dc[@]}" ps -a ;;
logs) "${dc[@]}" logs --tail=100 ;;
backup) bash "$HERE/scripts/backup.sh" ;;
down) "${dc[@]}" down ;;
purge) "${dc[@]}" down --volumes ;;
esac
