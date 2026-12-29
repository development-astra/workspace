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

## The handover service
- `app/services/handover.py` is the only place a status changes or a session
  closes. Everything else calls it: routes, the logout page, the worker, and
  `tasks.set_assignees` through `after_assignees_changed`.
- Every transition starts by locking the task row. Lock tasks in ascending id
  order when there is more than one.
- Call `settle_if_due(task_id, now=...)` before any read, start or edit. A
  session that expired while the worker was down is closed by whoever looks
  next, and is recorded as having ended at its scheduled time.
- `app/services/schedule.py` turns weekly shifts into instants. Build the
  local wall-clock time first and convert to UTC last, or daylight saving
  moves the wrong end of the shift.
- Section 6 codes: 400 for a missing note, 409 for any rule conflict, 404 for
  a task the person cannot see.
- `app/worker.py` is a separate process (`flask --app wsgi worker`), never
  started inside Gunicorn. It commits once per session so one failure cannot
  take a whole pass, and reads its stop flag only between sessions.

## Writing tests
- Build people with `tests/factories.py`. Sign in with the `signed_in` fixture,
  which goes through the real login form.
- `db_session` truncates every table, so tests do not leak into each other.
- Browser tests get their own people per test; never share a signed-in user
  between them, because profile changes persist.
- Prove rules against real behaviour: two database connections for the locking
  rules, a second application context for anything cached per request.
- Service tests choose `now`. Tests that go through HTTP cannot: the routes
  read the real clock, so start work through the API and move
  `auto_handover_at` into the past to mean "their shift ended".

## The board and the task panel
- `app/services/boards.py` owns the four columns, `column_of(status)` and the
  three view names. A `paused` task belongs in the Handover column, so group
  and count by column, never by status.
- `boards/_task_detail.html` is the only description of a task. The full page
  and the panel both render it, from the same `_task_context`.
- The panel is a `<dialog>` opened with `showModal()`, and opening pushes
  `/tasks/<id>`. Closing goes back, so the address and the focus both return
  to the card.
- A drag puts the card back before it asks the API, and the board is redrawn
  from the server afterwards. Every drag must also be a button in the panel.
- Browser tests make their own board: board names are unique and nothing
  truncates between them, so name a board after the test's own people.
