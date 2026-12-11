# Moodle LMS operations

Moodle LMS is the display name. The Compose project remains `k6-moodle-lab` to reuse its volumes. The portable lab lives in `infrastructure/moodle/`. The local README covers startup, student submissions, instructor grading, administration, and common commands. [Moodle lab user guide](../../infrastructure/moodle/README.md)

For LAN access, configure the actual browser URL with `bash infrastructure/moodle/manage.sh network HTTP_URL`. The gateway is the sole published service. [Moodle LAN guide](../../infrastructure/moodle/README.md#access-from-another-lan-device) · [LMS review against HCMUE guidance](../../reports/moodle-lms-review.md)

## Service topology

The root Compose file imports PostgreSQL settings from `docker-compose.db.yml`. The application image builds from `docker/app.Dockerfile` (packaging `config/`, `container/`, and `fixtures/`), and Nginx builds from `docker/gateway.Dockerfile` (packaging `config/nginx/nginx.conf`). Run management commands at the lab root (`infrastructure/moodle/`).

| Service    | Purpose                                                                                                                                                                     |
| ---------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| PostgreSQL | Stores Moodle records in the `pgdata` volume. No host port is published                                                                                                     |
| Installer  | Waits for the database, installs an empty database, and exits. An existing database must match the Moodle code version                                                      |
| Moodle     | Runs the PHP Apache application on the internal network and uses the `moodledata` volume                                                                                    |
| Cron       | Runs Moodle scheduled tasks about once per minute. Docker can restart the worker after a failed invocation. The health check requires a successful run within three minutes |
| Gateway    | Publishes the browser entry point on the configured address and port, with all IPv4 interfaces as the default                                                                     |

The lab uses Moodle `v4.5.8`, the Moodle PHP Apache 8.3 image, and PostgreSQL 16. Record the image and source revision when reproducing results. A Moodle version change requires an explicit database upgrade procedure.

The Moodle image includes English and a Vietnamese pack downloaded during the build. Moodle can switch languages without network access at runtime. Seed enables Moodle's native Multi-language content filter for body content and headings. Exact fingerprints and prior English fixture values identify starter fields. Seed keeps edited fields, activity IDs, submissions, grades, and enrolment identities. [Moodle multilingual content filter](https://docs.moodle.org/405/en/Multi_lang)

## Feature coverage

| Area                      | Included in the lab                                                                   | Verification                                                               |
| ------------------------- | ------------------------------------------------------------------------------------- | -------------------------------------------------------------------------- |
| Platform                  | Docker startup, database, gateway, cron, and persistence                              | Service health, database version and browser endpoint                      |
| Identity and roles        | Local login, students, editing teachers, and administrators                           | Login sessions and course permission matrix                                |
| Learning                  | Two course categories, two sample courses, lesson pages, and online text assignments  | Lesson rendering and assignment access in each language                    |
| Grading                   | Moodle submissions overview, grading screens, and gradebook                           | Instructor access and student restrictions                                 |
| Operations                | Environment setup, logs, configuration checks, and backup/restore procedure           | Configuration tests and runtime health. Restore rehearsal remains separate |
| Study plan and assessment | Bilingual study plan, single-topic discussion, timed Quiz and activity completion | `manage.sh test` verifies seeded activities, course completion settings and gradable quiz questions |
| Project integration       | SSO and comparison of authorization engines have their own roadmap                    | Moodle currently uses native access checks                                 |

## Permission verification

| Cases             | Expected outcome                                                                                           |
| ----------------- | ---------------------------------------------------------------------------------------------------------- |
| LM01 / FR-03      | `sv_01` can open the Information Security lesson                                                           |
| LM02–LM04 / FR-04 | The other student and the suspended student are denied access. The enrolled student cannot edit the course |
| LM05–LM08 / FR-05 | An instructor can view and edit their assigned course and is denied access to the other course             |
| LM09              | An unauthenticated browser is directed to sign in                                                          |

The Moodle checks exercise Moodle's native permissions. Syllabus decisions, three-engine comparisons, decision logs, and latency measurements are tracked separately. [Project requirements](../specifications/SRS_N06_K6_Phan_quyen.docx)

## Backup and restore

Run `bash manage.sh backup` from the lab directory. The command creates a database dump, a `moodledata` archive, a source revision, checksums, and a completion marker under `backups/`. It restarts the web and cron services after the snapshot. Store the environment configuration separately. Restore only a backup marked `COMPLETE` and verify its checksums first.

Restore into a fresh Compose project. Create a separate environment file with a different web port and matching `MOODLE_URL`. Use the Moodle source revision recorded by the backup.

1. From the lab directory, define a Compose command using the recovery environment.

   ```bash
   dc=(docker compose -p k6-moodle-restore --env-file .env.restore -f docker-compose.yml)
   "${dc[@]}" up -d --wait db
   ```

2. Import the database into the empty target and build the recovery image.

   ```bash
   "${dc[@]}" exec -T db sh -c 'pg_restore --exit-on-error --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < "$BACKUP/database.dump"
   "${dc[@]}" build moodle gateway
   ```

3. Restore files to the empty volume, then start and check the new instance.

   ```bash
   "${dc[@]}" run --rm --no-deps -T --user www-data --entrypoint tar moodle -C /var/www/moodledata -xzf - < "$BACKUP/moodledata.tar.gz"
   "${dc[@]}" up -d --no-build --wait --wait-timeout 600
   "${dc[@]}" exec -T --user www-data moodle php admin/cli/purge_caches.php
   "${dc[@]}" exec -T --user www-data moodle php /opt/lab.php --check
   ```

Set `BACKUP` to the verified backup directory before running these commands. Confirm sign-in, courses, and uploaded files from the separate browser URL. A different URL may require updating absolute links in existing course content.

## Troubleshooting

- For a failed installation, read `docker compose --env-file .env logs init`. The current probe uses PHP's native `pgsql` driver. Rebuild the image if an old container reports a missing PDO driver.
- If a service appears unavailable, run `bash manage.sh status` and `bash manage.sh logs`. Compare the bind address, port, and URL in `.env`. Run `bash manage.sh config` to validate the active Compose configuration and `bash manage.sh test` to check the login form through the configured public URL.
- A Docker socket permission error requires Docker access for the user running the commands. Volume deletion is a separate operation and is unnecessary for ordinary restarts.
