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

# Application & PHP configuration
COPY config/moodle/config.php /var/www/html/config.php
COPY config/moodle/appearance/custom.scss config/moodle/appearance/initial.scss /opt/appearance/
COPY config/php/php.ini /usr/local/etc/php/conf.d/lab.ini

# Container runtime scripts (bootstrap, cron, health checks)
COPY container/bootstrap/assessment.php \
     container/bootstrap/init.sh \
     container/bootstrap/installed.php \
     container/bootstrap/lab.php \
     container/bootstrap/learning.php \
     container/bootstrap/refresh-languages.php \
     container/bootstrap/site-branding.php \
     container/cron/cron.sh \
     container/cron/cron-health.php \
     container/health/health.php \
     /opt/

# Seed fixtures
COPY fixtures/catalog.json fixtures/learning-plan.json fixtures/legacy-fingerprints.json /opt/
COPY fixtures/data.json /opt/sample/data.json

# Bundle Vietnamese language pack at build time because the backend network has no internet access.
RUN mkdir -p /opt/moodle-lang \
    && curl --fail --silent --show-error --location --retry 3 --max-time 90 \
       https://download.moodle.org/download.php/direct/langpack/4.5/vi.zip -o /tmp/moodle-vi.zip \
    && php -r '$zip = new ZipArchive(); if ($zip->open("/tmp/moodle-vi.zip") !== true || !$zip->extractTo("/opt/moodle-lang")) { exit(1); }' \
    && test -f /opt/moodle-lang/vi/langconfig.php \
    && rm /tmp/moodle-vi.zip

RUN php -r 'exit(extension_loaded("pgsql") ? 0 : 1);' \
    && php -l /var/www/html/config.php \
    && for source in /opt/*.php; do php -l "$source" || exit 1; done
