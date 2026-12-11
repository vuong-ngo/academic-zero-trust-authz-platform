#!/usr/bin/env bash
# Offline consistent snapshot: stop both writers before dumping DB and files.
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
dc=(docker compose --env-file "$HERE/.env" -f "$HERE/docker-compose.yml")
"${dc[@]}" exec -T --user www-data moodle php /opt/installed.php
umask 077
mkdir -p "$HERE/backups"
DEST="$(mktemp -d "$HERE/backups/moodle-XXXXXXXX")"
cleanup() { "${dc[@]}" start moodle cron; }
trap cleanup EXIT
"${dc[@]}" stop moodle cron
"${dc[@]}" exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$DEST/database.dump"
"${dc[@]}" run --rm --no-deps -T --user www-data --entrypoint tar moodle -C /var/www/moodledata -czf - . > "$DEST/moodledata.tar.gz"
"${dc[@]}" run --rm --no-deps -T --entrypoint cat moodle /opt/moodle-source-revision > "$DEST/source-revision.txt"
(cd "$DEST" && sha256sum database.dump moodledata.tar.gz source-revision.txt > SHA256SUMS)
touch "$DEST/COMPLETE"
echo "Backup complete: $DEST"
