# Decisions

Choices the build specification does not cover, or leaves open. Section numbers
refer to `docs/BUILD_SPEC.md`. Newest entries at the bottom of each step.

Nothing here may contradict section 4. If a decision would change a section 4
rule, it must be raised with the owner instead of recorded here.

## Step 1 — project, configuration, database, CI, health checks

### D1. The specification file is `docs/BUILD_SPEC.md`

The file arrived in the repository as `docs/ASTRA_BUILD_SPEC.md`. Section 13
(project structure), the `CLAUDE.md` content in section 13, and section 19 step 1
all name it `docs/BUILD_SPEC.md`. Renamed to match, so the paths referenced
throughout the specification resolve. Content is unchanged.

### D2. The repository root is the project root

Section 13 draws the tree under `astra-tasks/`. That is the repository name, not
a subdirectory: section 19 step 1 says to save the specification as
`docs/BUILD_SPEC.md` in the repository, and it already sits at the repository
root. Everything is therefore built at the repository root rather than inside an
`astra-tasks/` subdirectory.

### D3. The whole data model lands in step 1

Section 16 step 1 is "project, configuration, database, CI, health checks", and
CI must prove "a migration from an empty database" and "that models and
migrations match". Section 5 specifies every table completely. Later steps only
add behavior, not tables. Defining all of section 5 now means one initial
migration, and keeps the `CLAUDE.md` rule "never edit a migration that has been
merged" cheap to follow. Any schema change a later step genuinely needs is a new
migration.

### D4. Dependency versions are pinned from a fresh resolve

Section 2 requires exact pins and says to "check the current compatible releases
when you begin". Versions were resolved by installing the stated libraries into
a clean virtual environment on the build date and freezing the result, rather
than copied from memory. `requirements.txt` holds runtime dependencies,
`requirements-dev.txt` installs it and adds the test and lint tools.

### D5. Rate-limit storage is split in two

Section 12 asks for login attempts to be counted by IP and by account in
PostgreSQL, and allows per-process limits if that choice is recorded.

Flask-Limiter cannot do the PostgreSQL half: its `limits` backend supports
memory, Redis, Valkey, Memcached, MongoDB and etcd, and section 2 forbids
Redis. So the two needs are met separately:

- **Login attempts** are counted in PostgreSQL, in
  `app/services/login_attempts.py`, built in step 3 with the login screen.
  These are the counts section 12 names, and they are shared across processes
  and survive a restart.
- **Every other rate limit** uses Flask-Limiter with `memory://`, which counts
  per process. This is the per-process option section 12 permits, recorded
  here. With a small number of web processes it still blunts bulk requests,
  and nothing security-critical depends on it.

### D6. Local PostgreSQL version

`docker-compose.yml` pins the `postgres:18` image, matching what DigitalOcean
Managed Databases offers for new PostgreSQL clusters, so local and production
behave the same. The specification names no version.

### D7. The database URL is normalised in configuration

Section 15 requires `postgres://` and `postgresql://` addresses to be converted
to `postgresql+psycopg://` with SSL settings preserved. This happens once, in
`app/config.py`, so every process (web, worker, migrate job, tests) gets the
same treatment.
