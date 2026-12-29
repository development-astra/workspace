# Astra Tasks
- Read docs/BUILD_SPEC.md before changing behavior. Section 4 is the authority on task rules.
- Only app/services/handover.py may change a task's status or close a work session.
- List tasks through visible_tasks(user). Unassigned members get 404.
- Pass `now` into time-based functions. Store UTC and display in the user's time zone.
- Tests need PostgreSQL. Run pytest and ruff check . before each commit.
- Never edit a migration that has been merged. Add a new one.
- Record choices the spec does not cover in docs/DECISIONS.md.

## How this project is laid out
- Rules live in `app/services/`, never in a view. Blueprints call them.
- Every permission check is in `app/services/permissions.py`.
- `app/models.py` holds all of section 5. Constraints that protect section 4 are
  enforced by PostgreSQL, not only by Python.
- Start the local database with `docker compose up -d db`, then
  `flask --app wsgi db upgrade`.

## Writing tests
- Build people with `tests/factories.py`. Sign in with the `signed_in` fixture,
  which goes through the real login form.
- `db_session` truncates every table, so tests do not leak into each other.
- Browser tests get their own people per test; never share a signed-in user
  between them, because profile changes persist.
- Prove rules against real behaviour: two database connections for the locking
  rules, a second application context for anything cached per request.
