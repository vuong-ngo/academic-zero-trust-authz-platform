# syntax=docker/dockerfile:1
FROM moodlehq/moodle-php-apache:8.3
ARG MOODLE_REF=v4.5.8
USER root
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates curl \
    && rm -rf /var/lib/apt/lists/* \
    && git clone --depth 1 --branch "$MOODLE_REF" https://github.com/moodle/moodle.git /tmp/moodle \
    && git -C /tmp/moodle rev-parse HEAD > /opt/moodle-source-revision \
    && cp -a /tmp/moodle/. /var/www/html/ && rm -rf /tmp/moodle /var/www/html/.git \
    && mkdir -p /var/www/moodledata && chown www-data:www-data /var/www/moodledata
COPY www/config/config.php /var/www/html/config.php
# Installer and worker share the web image while their sources have separate owners.
COPY www/health.php bootstrap/*.php bootstrap/init.sh cron/cron.sh cron/cron-health.php /opt/
COPY bootstrap/fixtures/catalog.json bootstrap/fixtures/legacy-fingerprints.json /opt/
COPY bootstrap/fixtures/data.json /opt/sample/data.json
COPY www/config/appearance/ /opt/appearance/
COPY www/config/php.ini /usr/local/etc/php/conf.d/lab.ini
# Bundle Vietnamese at build time because the Moodle network has no internet access.
RUN mkdir -p /opt/moodle-lang \
    && curl --fail --silent --show-error --location --retry 3 --max-time 90 \
       https://download.moodle.org/download.php/direct/langpack/4.5/vi.zip -o /tmp/moodle-vi.zip \
    && php -r '$zip = new ZipArchive(); if ($zip->open("/tmp/moodle-vi.zip") !== true || !$zip->extractTo("/opt/moodle-lang")) { exit(1); }' \
    && test -f /opt/moodle-lang/vi/langconfig.php \
    && rm /tmp/moodle-vi.zip
RUN php -r 'exit(extension_loaded("pgsql") ? 0 : 1);' \
    && php -l /var/www/html/config.php \
    && for source in /opt/*.php; do php -l "$source" || exit 1; done
