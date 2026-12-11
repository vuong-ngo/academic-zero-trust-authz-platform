#!/bin/sh
set -eu
status=0
php /opt/installed.php || status=$?
case "$status" in
  0) echo 'Moodle already installed; preserving database.'
     php /opt/site-branding.php ;;
  2) php /var/www/html/admin/cli/install_database.php \
       --agree-license --fullname="$MOODLE_SITE_NAME" --shortname="$MOODLE_SITE_NAME" \
       --adminuser="${MOODLE_ADMIN_USER:-admin}" --adminpass="$MOODLE_ADMIN_PASSWORD" \
       --adminemail="${MOODLE_ADMIN_EMAIL:-admin@lab.invalid}" ;;
  *) echo 'Database probe failed; installation stopped.' >&2; exit "$status" ;;
esac

# The database and Moodle caches may predate the Vietnamese pack in this image.
php /opt/refresh-languages.php
