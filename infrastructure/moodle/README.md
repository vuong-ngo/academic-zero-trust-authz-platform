# Moodle LMS

This self-contained Docker lab demonstrates course access, enrolment, online submissions, and grading in Moodle. English is the default. Users can switch to Vietnamese for the interface and the sample course material.

## Start the lab

Install Docker Engine with Compose and Python 3. Run these commands from this directory:

```bash
bash manage.sh configure  # First run only
bash manage.sh demo
```

Open the address in `MOODLE_URL`. The default is [http://localhost:8080](http://localhost:8080). The admin username is `admin`. Its password is stored in `MOODLE_ADMIN_PASSWORD` in the local `.env` file. All demo accounts use `LAB_USER_PASSWORD`. To change the port or bind the gateway to a specific host address, update `MOODLE_BIND_IP`, `MOODLE_PORT`, and `MOODLE_URL` together.

`demo` builds the images, starts the services, seeds the courses, and runs the smoke test. You can rerun it against an existing lab. It updates original starter content from earlier releases to include both languages and retains edits, submissions, and grades. The K6 usernames and course codes are stable identifiers used by the project test cases.

## User guide

| Account         | Course                | Access                                |
| --------------- | --------------------- | ------------------------------------- |
| `sv_01`         | Information Security  | Read and submit work                  |
| `gv_cntt_01`    | Information Security  | Edit activities and grade submissions |
| `sv_02`         | Calculus              | Read and submit work                  |
| `gv_toan_01`    | Calculus              | Edit activities and grade submissions |
| `sv_huy`        | Information Security  | Suspended enrolment                   |
| `gv_kiem_2khoa` | Neither sample course | No teaching assignment                |

### Switch between English and Vietnamese

Open the language menu on the login page or in the signed-in user menu and select **English** or **Vietnamese**. To save your preference, use **User menu → Preferences → Preferred language**. The demo category names, course titles, lesson pages, and assignment prompts follow the selected language.

Moodle uses its community Vietnamese language pack. Some interface labels still fall back to English. The switch applies to course content with both language versions. [Moodle 4.5 language packs](https://download.moodle.org/langpack/4.5/)

### Student

1. Log in and open **My courses**.
2. Open **Information Security** and read **The Principle of Least Privilege**, or open **Calculus** and read **Limits of Sequences**.
3. Open the course assignment, select **Add submission**, enter your answer, and select **Save changes**. Reopen the assignment to review your submission or feedback.
4. Open **Grades** in the course to view published marks.

### Instructor

1. Open your assigned course from **My courses**. Use **Edit mode** to edit a page or add an activity.
2. Open the assignment and select **View all submissions** or **Grade**. Select a student, enter a mark and feedback, and save.
3. Use **Participants** to review enrolments and **Grades** to review the course gradebook.

### Administrator

Use **Site administration** for user accounts, categories, courses, and scheduled tasks. To enrol a user manually, open a course and select **Participants → Enrol users**. Assign the role at course level. Rerunning `seed` restores the declared enrolments of fixture members. The smoke test reports unexpected enrolments on the sample courses.

## Architecture

```mermaid
flowchart LR
    Browser["Browser · localhost:8080"] --> Gateway["Nginx gateway"]
    subgraph Backend["Internal Docker network"]
        Moodle["Moodle · Apache and PHP"]
        Installer["One-time installer"]
        Cron["Moodle cron worker"]
        Database["PostgreSQL"]
        Database --- PgData[("pgdata")]
        Moodle --- Files[("moodledata")]
        Installer --- Files
        Cron --- Files
        Moodle --> Database
        Installer --> Database
        Cron --> Database
    end
    Gateway --> Moodle
```

| Service   | Responsibility                                                                                             | Readiness                                                     |
| --------- | ---------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- |
| `db`      | Stores users, courses, enrolments, and grades. Only internal services can connect                          | PostgreSQL responds over TCP                                  |
| `init`    | Installs an empty database or checks the existing Moodle version. Applies the site name to legacy defaults | Exits successfully                                            |
| `moodle`  | Serves the bilingual Boost interface and native Moodle permissions                                         | Returns the login form                                        |
| `cron`    | Executes scheduled tasks once per minute                                                                   | Records a successful invocation within the last three minutes |
| `gateway` | Routes browser traffic to Moodle from loopback                                                             | Can reach the Moodle login page                               |

The CLI builds one application image shared by `moodle`, `init`, and `cron`, plus a separate Nginx image. Startup begins with PostgreSQL, runs the installer, then starts Moodle. The gateway and cron start after Moodle is ready. The source folder has no runtime mounts.

**Moodle LMS** is the display name. The Compose project remains `k6-moodle-lab` so existing containers and volumes are reused. Keycloak and the authorization API have their own implementation plan outside this folder. Moodle uses its native course roles in the current lab.

## Project layout

| Path                    | Purpose                                                                                             |
| ----------------------- | --------------------------------------------------------------------------------------------------- |
| `compose.yaml`          | Stack entry point, shared images, service order, networks, and volumes                              |
| `database/compose.yaml` | PostgreSQL service, environment, readiness probe, and volume mount. Loaded by the root Compose file |
| `www/`                  | Moodle Dockerfile, PHP settings, Boost styles, and web health check                                 |
| `gateway/`              | Nginx image and reverse proxy configuration                                                         |
| `bootstrap/`            | Install, version check, branding, seed, and fixtures                                                |
| `cron/`                 | Scheduled task worker and its health check                                                          |
| `operations/`           | Environment generation and backup scripts                                                           |
| `tests/`                | Host-side configuration and fixture checks                                                          |

Run Compose and `manage.sh` from the lab root. The web build uses `www/Dockerfile` with the lab root as its build context because the installer and cron share that image.

## Operate the lab

| Command                                         | Behavior                                                                                                    |
| ----------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `bash manage.sh config`                         | Validate Compose using the active environment. Use `config --example` to check the template                 |
| `bash manage.sh up`                             | Build and start services without seeding                                                                    |
| `bash manage.sh seed`                           | Apply the Boost styles and provision sample accounts, courses, and activities                               |
| `bash manage.sh test`                           | Check the database version, sample permissions, cron, and the login form through the configured gateway URL |
| `bash manage.sh status` / `bash manage.sh logs` | Inspect services and recent logs. An installer exit code of 0 is expected                                   |
| `bash manage.sh backup`                         | Stop the web and cron writers temporarily and save a snapshot under `backups/`                              |
| `bash manage.sh down`                           | Stop services and retain the volumes                                                                        |
| `bash manage.sh purge --volumes`                | Delete the lab database and file volumes. Backups and the environment file remain                           |

For a second instance, use a different `COMPOSE_PROJECT_NAME` and port. Update `www/config/appearance/` to customize the theme and run `demo` to apply it. Edit existing teaching content through Moodle.

Run host-side tests with `python3 -m unittest discover -s tests -v`.
