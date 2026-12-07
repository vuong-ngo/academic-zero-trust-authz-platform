#!/bin/sh
set -eu

# Remove stale readiness when Docker restarts the worker.
rm -f /tmp/k6-cron-last-success
while :; do
    php /var/www/html/admin/cli/cron.php --keep-alive=0
    touch /tmp/k6-cron-last-success
    sleep 60
done
