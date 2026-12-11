# Moodle LMS

This self-contained Docker lab demonstrates course access, enrolment, course planning, discussions, assignments, timed quizzes and grading. Vietnamese is the default. Users can switch to English for the interface and sample course material, or set `MOODLE_DEFAULT_LANGUAGE=en` for the whole lab.

## Start the lab

Install Docker Engine with Compose and Python 3. Run these commands from this directory:

```bash
bash manage.sh configure  # First run only
bash manage.sh demo
```

Open the address in `MOODLE_URL`. The default is [http://localhost:8080](http://localhost:8080). The local `.env` sets the admin username (`MOODLE_ADMIN_USER`, default `admin`), admin password (`MOODLE_ADMIN_PASSWORD`) and demo account password (`LAB_USER_PASSWORD`). The gateway serves HTTP on the host binding set by `MOODLE_BIND_IP` and `MOODLE_PORT`. Set `MOODLE_URL` to the matching browser address, including the port.

### Access from another LAN device

The gateway publishes port `8080` on all IPv4 interfaces by default. Set a single URL that browsers on the LAN can resolve and reach. Replace the example IP with the address of your Docker host.

```bash
bash manage.sh network http://192.168.1.50:8080
bash manage.sh up
bash manage.sh test
```

The `network` command updates the gateway binding, published port and Moodle URL in the existing private `.env`. Use that URL on the server and client devices. For a lab restricted to the Docker host, set `MOODLE_BIND_IP=127.0.0.1` and `MOODLE_URL=http://localhost:8080` in `.env`. The supplied gateway serves HTTP for LAN lab use. A public deployment needs an HTTPS endpoint and a fixed DNS name. [Moodle site URL configuration](https://docs.moodle.org/405/en/Configuration_file#Setting_.24CFG-.3Ewwwroot_correctly)

`demo` builds the images, starts the services, seeds the courses, and runs the smoke test. You can rerun it against an existing lab. It updates original starter content from earlier releases to include both languages and retains edits, submissions, and grades. The K6 usernames and course codes are stable identifiers used by the project test cases.

## Course template

Each of the two sample courses has a study plan with an outcome, learning sequence and assessment schedule, a lesson, a guided discussion, an assignment and a three-question quiz. The quiz defaults to one 10-minute attempt and a 14-day availability window. New assignments have a seven-day due date. Moodle tracks activity completion in these courses. These durations are demo values in [`fixtures/learning-plan.json`](fixtures/learning-plan.json). [HCMUE online-learning regulations, Articles 5–8](https://panew.hcmue.edu.vn/images/Binh/Quy-dinh-dao-tao-boi-duong-truc-tuyen.pdf)

An existing lab needs a rebuild before running the updated seed. Run `bash manage.sh demo` to add missing activities with stable IDs. Seed preserves existing activity dates, submitted work, quiz attempts and grades. Existing editable grading rules still control how items contribute to the course grade. Use the course editor to adjust deadlines for an actual cohort.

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
2. Open the course and read **Kế hoạch học tập / Study Plan** for the outcome and schedule. Read the lesson, then contribute to **Thảo luận học phần / Course Discussion**.
3. Open the assignment, select **Add submission**, enter your answer and save it. Reopen it to review feedback.
4. Complete **Trắc nghiệm củng cố / Knowledge Check** before it closes. Check activity completion in the course and published marks in **Grades**.

### Instructor

1. Open your assigned course from **My courses**. Use **Edit mode** to edit a page or add an activity.
2. Open the assignment and select **View all submissions** or **Grade**. Select a student, enter a mark and feedback, and save.
3. Use **Participants** to review enrolments and **Grades** to review the course gradebook.

### Administrator

Use **Site administration** for user accounts, categories, courses, and scheduled tasks. To enrol a user manually, open a course and select **Participants → Enrol users**. Assign the role at course level. Rerunning `seed` restores the declared enrolments of fixture members. The smoke test reports unexpected enrolments on the sample courses.

## Architecture

```mermaid
flowchart LR
    Browser["Browser · MOODLE_URL"] --> Gateway["Nginx gateway"]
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
| `gateway` | Publishes the Moodle web entry point on the configured host interfaces                                     | Can reach the Moodle login page                               |

The CLI builds one application image shared by `moodle`, `init`, and `cron`, plus a separate Nginx image. Startup begins with PostgreSQL, runs the installer, then starts Moodle. The gateway and cron start after Moodle is ready. The source folder has no runtime mounts.

**Moodle LMS** is the display name. The Compose project remains `k6-moodle-lab` so existing containers and volumes are reused. Keycloak and the authorization API have their own implementation plan outside this folder. Moodle uses its native course roles in the current lab.

## Project layout

| Path              | Purpose                                                                                             |
| ----------------- | --------------------------------------------------------------------------------------------------- |
| `docker-compose.yml`    | Stack entry point, shared images, service order, networks, and volumes                              |
| `docker-compose.db.yml`  | PostgreSQL service, environment, readiness probe, and volume mount. Loaded by Moodle's `docker-compose.yml` |
| `.env.example`     | Environment template for validation and credential generation |
| `docker/`         | Dockerfiles for the shared Moodle app image (`app.Dockerfile`) and Nginx (`gateway.Dockerfile`)     |
| `config/`         | Runtime configurations: Moodle (`config.php`, Boost SCSS), PHP (`php.ini`), and Nginx (`nginx.conf`)|
| `container/`      | Scripts packaged into `/opt/` inside the container (`bootstrap/`, `cron/`, `health/`)               |
| `fixtures/`       | Bilingual course catalog, learning plan and question bank, domain data, and migration fingerprints                |
| `scripts/`        | Host-side operational scripts (`configure.py`, `backup.sh`, `check-http.py`)                        |
| `tests/`          | Host-side configuration and fixture checks                                                          |

Run Compose and `manage.sh` from the lab root. Both images build with the lab root as their context (`docker/app.Dockerfile` and `docker/gateway.Dockerfile`).

## Configuration and ignore files

| File | Scope |
|---|---|
| [Repository .gitignore](../../.gitignore) | Keeps local `.env` files out of Git and allows `.env.example` to be tracked. |
| [Lab .gitignore](.gitignore) | Excludes snapshots saved under this lab's `backups/`. |
| [Lab .dockerignore](.dockerignore) | Excludes lab files by default for Dockerfiles without a dedicated list. |
| [App Dockerfile ignore](docker/app.Dockerfile.dockerignore) | Includes the Moodle/PHP configuration, runtime scripts and fixtures named by the app image's `COPY` instructions. |
| [Gateway Dockerfile ignore](docker/gateway.Dockerfile.dockerignore) | Includes `config/nginx/nginx.conf` as the gateway's sole application input. |

Run `bash manage.sh configure` to generate private credentials in `.env`. The `replace-for-lab` values in `.env.example` are placeholders for template validation. Docker uses the Dockerfile-specific list for each image. When adding a `COPY` input, add the matching path to that image's list and run the host-side tests. [Docker build context](https://docs.docker.com/build/concepts/context/)

## Operate the lab

| Command                                         | Behavior                                                                                                    |
| ----------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `bash manage.sh network HTTP_URL`                | Set the LAN URL and published port without changing existing credentials                                      |
| `bash manage.sh config`                         | Validate Compose using the active environment. Use `config --example` to check the template                 |
| `bash manage.sh up`                             | Build and start services without seeding                                                                    |
| `bash manage.sh seed`                           | Apply the Boost styles and provision sample accounts, courses, and activities                               |
| `bash manage.sh test`                           | Check the database version, sample permissions, cron, and the login form through the configured gateway URL |
| `bash manage.sh status` / `bash manage.sh logs` | Inspect services and recent logs. An installer exit code of 0 is expected                                   |
| `bash manage.sh backup`                         | Stop the web and cron writers temporarily and save a snapshot under `backups/`                              |
| `bash manage.sh down`                           | Stop services and retain the volumes                                                                        |
| `bash manage.sh purge --volumes`                | Delete the lab database and file volumes. Backups and the environment file remain                           |

For a second instance, use a different `COMPOSE_PROJECT_NAME` and port. Update `config/moodle/appearance/` to customize the theme and run `demo` to apply it. Edit existing teaching content through Moodle.

Run host-side tests with `python3 -m unittest discover -s tests -v`.
