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
- `docs/TESTS.md` maps section 14's 27 required cases to the module that
  proves each one, and audits the five substantive MUSTs.
  `tests/unit/test_required_cases.py` reads the spec and that table
  together, so moving or renaming a test means updating the row.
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
- A handover note's two halves are `partials/handover_halves.html`. The task
  detail and the handover feed both include it, so they cannot drift.
- The panel is a window in the middle of the board: a `<dialog>` opened with
  `showModal()`. Opening it pushes
  `/tasks/<id>`. Closing goes back, so the address and the focus both return
  to the card.
- A drag puts the card back before it asks the API, and the board is redrawn
  from the server afterwards. Every drag must also be a button in the panel.
- Browser tests make their own board: board names are unique and nothing
  truncates between them, so name a board after the test's own people.
- `docs/BOARD_DESIGN.md` is the authority on the frame and the board's
  shape. Behaviour, permissions and the handover rules are still the spec's.
- The frame is a 56px top bar and a 36px strip of board tabs. There is no
  sidebar: the menu (`partials/sidebar.html`) is a popover opened from the
  top bar, or from More on a phone. Appearance and the profile menu are in
  the top bar.
- The task, board and person forms share `.create` in `base.css`, on the same backdrop.
- The signed-out pages (`auth/base.html`, `auth.css`) share the backdrop rule in
  `base.css`. `password.js` only helps; the server decides on a password.
- `partials/avatar.html` is the only way to draw a person. The tone comes
  from their id, and `initials` has a twin in `text.js`.
- Above 640px the frame fills the window and `.frame__content` is what
  scrolls, never the window: use `#main`, not `window.scrollY`. `frame.js`
  gives it back the scrolling keys and its place after Back. On the board a
  column is "as tall as its cards, up to the available height" and scrolls
  its own list, scoped with `:has(.columns)`. A phone scrolls the page.
- Columns share the width and stop at 280px; below that the board scrolls
  sideways. Colours behind words on the backdrop are tokens, and
  `test_design_tokens.py` checks their contrast.
- While a card is dragged the page holds two of it, the one in hand and the
  slot. A browser test measures the handle before it presses the button.

## Checklists, files, comments and live updates
- `tasks.touch(task)` whenever something beside the task changes: a comment,
  a ticked item, a file. `/api/updates` compares `tasks.updated_at` and
  nothing else, so a card goes stale the moment one of them forgets.
- `updated_at` is stamped by `clock_timestamp()`, never `now()`, which is
  the time the transaction began. The `/api/updates` cursor is read from
  the same clock and is opaque: hand it back unchanged.
- `live.js` holds one poller per page. The frame starts it; a board or a
  task adds owners. An owner that is holding unsent text returns `false`
  and is asked again on the next tick — never redraw over someone's typing.
- The checklist, files and comments are drawn by the browser from the API's
  JSON, through `textContent` only. The server still renders them on first
  paint, so a task reads with no JavaScript.
- `app/services/filetypes.py` decides what a file is by sniffing the first
  512 bytes as well as reading the extension. SVG and HTML are refused.
- A storage key is never sent to a browser. A file is `/attachments/<id>`,
  which checks who is asking and then signs a link lasting five minutes.
- `app/services/permissions.py` holds `can_tick_checklist`, `can_upload`,
  `can_comment` and `can_manage_checklist`. Templates ask those, never the
  role directly.
- `boards/_comment.html` and `drawComment` in `task-extras.js` draw the same
  comment: change both. Answers are one level deep, by `root_id`.

## The dashboard, feed, search and the frame
- `app/shell.py` owns every screen in section 7 that is not a board: home,
  the handover feed, search and help. It reads through the services and
  renders; no rule lives there.
- `app/services/dashboard.py` returns ready-made groups, `feed.py` returns
  the handover notes with both people already loaded, and `search.py` owns
  the query, the sorts and `ordered()`. The board uses `ordered()` too, so
  a sorted board and sorted search agree.
- Every one of them lists through `visible_tasks(user)`; none of them
  widens what a person can see.
- The admin home calls `handover.expire_due_sessions` before it reads,
  capped, and commits only if something closed.
- `?sort=` is read from the address, shown in the top bar and carried by
  the board's view form. Nothing is stored per person. A sorted board
  refuses a drag inside a column.
- Error pages live in `app/templates/errors/error.html` and are registered
  in `app/__init__.py`. Handlers re-raise under `/api/`, so JSON keeps
  answering JSON.
- `offline.js` disables senders and leaves text alone; `live.js` tells it
  when the server is unreachable and when it is back.

## Accessibility, the phone and section 12
- `body` has `overflow-wrap: anywhere`. Test 27 (`tests/browser/test_responsive.py`)
  walks every screen at 375, 768 and 1440 px and fails with the name of
  whatever is sticking out.
- The 44 px rule is `@media (pointer: coarse)`, not a width. What is measured
  for a checkbox is the label around it.
- `tests/browser/test_accessibility.py` holds the rest of section 8.6: one
  `h1` and one `main` per screen, heading levels that do not skip, a name on
  every control, icons hidden or named, the panel's focus trap, and motion
  off under `prefers-reduced-motion`.
- User text goes through `app/services/text.py` (`| linked`) and its twin
  `app/static/js/text.js`. Everything is escaped; only `http` and `https`
  become anchors. Never render a description, a comment or a handover note
  any other way.
- `tests/integration/test_security_review.py` is section 12 read bullet by
  bullet. Add to it when a rule changes; it is where a reviewer looks.
- Print an instant with `| local_time`, never `strftime` on it: that shows UTC.

## Deployment
- `.do/app.yaml` is the only description of production: `web` (Gunicorn),
  `handover` (the worker), `migrate` (a `PRE_DEPLOY` job) and a managed
  PostgreSQL cluster. Files live in a Spaces bucket, never on the disk.
- `docs/DEPLOY.md` is the guide. Change it in the same commit as the
  manifest; `tests/unit/test_deployment.py` ties them together, and ties
  both to the code — the health check must be a real route, the Gunicorn
  configuration must exist, nothing may migrate in a build command.
- Secrets (`SECRET_KEY`, `SPACES_KEY`, `SPACES_SECRET`) are added in the
  control panel. A test refuses them in the repository.
- Never create a paid service or deploy without the owner's approval.
