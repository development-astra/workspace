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

## Step 2 — design tokens, frame, logo, three theme modes

### D8. The logo files are placeholders

*Replaced by D121.*

Section 8.1 expects `astra-logo-night.png` and `astra-logo-day.png`, supplied
by the owner (section 19 step 2). They had not arrived, and the owner asked for
a placeholder so the build could continue.

`tools/make_placeholder_logo.py` generates both variants at the specified
213 by 87, plus a favicon cropped to the star. They are deliberately plain and
carry the words "placeholder logo" so no one mistakes one for the finished
mark. Nothing refers to anything but the two filenames, so replacing them is a
file copy.

`tests/integration/test_frame.py` checks both files are exactly 213 by 87, so a
replacement of the wrong size fails the suite rather than the layout.

The real artwork is still needed before version 1 is complete: test 26 asks for
"the correct logo", and section 8.1 says not to redraw, stretch or recolor the
star.

### D9. Manrope ships as Latin and Latin Extended only

*Replaced by D117.*

Section 8.4 asks for Manrope self-hosted as WOFF2 with its license. The
variable font (weights 400 to 800) is included for the Latin and Latin
Extended ranges, about 40 KB in total. Greek, Cyrillic and Vietnamese exist
upstream and are not shipped.

Each `@font-face` carries its `unicode-range`, so a browser downloads a file
only when the page needs those characters. Adding a subset later means dropping
the file in and adding one rule. `OFL.txt` ships beside the fonts.

### D10. Icons are inlined, not linked

Section 2 requires Lucide SVGs for the icons actually used, stored in the
repository. They are inlined into the HTML by `app/icons.py` rather than
referenced with `<img>` or a sprite, for two reasons: they inherit
`currentColor`, so one file serves both themes, and the Content-Security-Policy
needs no additional source. Icons are `aria-hidden` by default, since the text
beside them carries the meaning (section 8.6).

### D11. Placeholder screens until each step builds its own

Step 2 delivers the frame, but the screens inside it belong to later steps. The
navigation would otherwise point at dead links. `app/shell.py` serves one
placeholder per section, each naming the step that replaces it.

These are not the half-finished controls section 18 warns against: every one is
a screen the specification requires, and each is replaced by its real blueprint
at its own step.

### D12. The theme cookie is readable by JavaScript

The before-paint script in `<head>` must know the theme before any stylesheet
applies, and the only thing it can read that early is a cookie. So the
`astra_theme` cookie is not `HttpOnly`. It holds one of three display values
and nothing identifying, and it is not a credential: the session cookie remains
`HttpOnly`, `Secure` and `SameSite=Lax` as section 12 requires.

### D13. `auto` is rendered as day on the server, then corrected before paint

The server cannot know a device's colour scheme, and section 8.5 forbids a
flash of the wrong theme. The markup is rendered with the day palette, and the
`<head>` script resolves `auto` through `prefers-color-scheme` and sets
`data-theme` while the document is still parsing — before the first paint and
before any stylesheet applies.

`tests/browser/test_theme.py` proves it: the theme attribute is already correct
at `readyState === 'interactive'`, and the inline script sits before the
stylesheet links in `<head>`.

### D14. The theme control is a radio group, not a toggle

There are three choices, so a two-state switch cannot represent them. Each
option is a `role="radio"` with its own text label and `aria-checked`, and the
selected one is filled and bordered rather than merely tinted, so the state is
never carried by colour alone (section 8.6).

## Step 3 — login, invites, people, shifts, first admin

### D15. A `login_attempts` table, outside section 5

Section 12 asks for login attempts to be counted in PostgreSQL by IP and by
account (see D5). Section 5 defines no table for it, so one was added in its
own migration: `scope` (`account` or `address`), `scope_key`, `created_at`.

Two limits, both over a 15-minute window: five failures per account, twenty per
address. The account limit is the tighter one, because it is what stops someone
working through a password list against one person; an address is shared by a
whole office, so its limit is looser. A correct sign-in clears the account's
failures but not the address's, so one person signing in cannot erase the
evidence of a sweep.

The check runs before the password is verified, so a held account costs an
attacker a request rather than an Argon2 verification. `created_at` is passed in
rather than defaulted by the database, so tests control time.

### D16. Special-use email domains are accepted

`email_validator` rejects addresses in reserved domains such as `.local` and
`.test`. Version 1 sends no email (assumption A9): an address identifies a
person and becomes a `mailto:` link on a handover note. An installation on a
company intranet could legitimately use `name@company.local`, and refusing it
would lock someone out for no benefit. `app/services/emails.py` therefore
validates the form of the address and normalises it to lower case (section 5),
without judging the domain.

### D17. Invite and reset tokens are hashed with SHA-256, not Argon2

Section 12 says to store only hashes of invite and reset tokens. These are 32
bytes from `secrets.token_urlsafe`, not guessable secrets, so stretching them
buys nothing and would make every click of a link expensive. What matters — the
database never holding a usable value — is met by a plain SHA-256. Passwords
still use Argon2id, as section 12 requires.

Issuing a token spends any unused token of the same kind, so an older link
someone still holds stops working. Deactivating a person spends their unused
tokens too, so an invite already sent cannot be used to walk back in.

### D18. Common passwords are matched after being undecorated

Section 12 requires common passwords to be rejected. The 10,000 most common are
bundled in `app/data/common-passwords.txt` from SecLists (MIT).

A plain membership test would be nearly useless: `password` fails the
twelve-character rule anyway, while `P@ssw0rd!2026` passes both tests and is no
better. A candidate is therefore reduced before comparison — lower-cased,
decoration stripped from both ends, then common character substitutions undone,
in that order. Undoing substitutions first turns the `0` of a year into an `o`
and defeats the trimming.

A long passphrase that merely contains a common word, such as "my password is a
herd of elephants", is accepted: only the whole candidate reduced to its base is
compared. Passwords that are all digits, one repeated character or a run up the
alphabet are rejected as well, and so are those containing the person's own name
or email.

### D19. Step 3 signs out only the simple case

Section 4.5's "Before you go" page collects a handover note for every open work
session. Work sessions arrive with the handover service in step 5, and the
logout page is built in step 6, as section 16 orders. Step 3's logout does what
it can already do correctly: raise `auth_version`, clear the session and sign
the person out everywhere (assumption A5). The page is a plain confirmation,
and the POST rule from section 12 is already enforced.

### D20. Settings points at the profile; there is no bare settings page

Section 6 lists `/settings/profile`, `/settings/people` and `/settings/labels`,
but no `/settings`. The sidebar's Settings item therefore opens the profile,
which links on to People for admins. `/settings` redirects there rather than
404ing, since people will type it.

### D21. Every screen inside the frame needs a sign-in

Section 3 gives no permissions to anyone who is not signed in, and section 12
protects the session. The frame's screens are therefore all behind
`login_required`. Only the login page, the invite and reset pages, and the two
health endpoints answer a visitor.

### D22. Tests clear Flask-Login's cached user before each request

Not a product decision, but a trap worth recording.

Flask-Login caches the signed-in user on `g`, which belongs to the application
context. A real server pushes a fresh application context per request, so the
cache never outlives one request. The test fixtures hold one application context
open for a whole test so `db_session` stays usable in the test body, and Flask
reuses an existing application context rather than pushing another — so the
cached user survived from one request to the next.

The effect was silent and serious: a test that signed in as a member and then as
an admin was still the member for every later request, and permission tests
passed for the wrong reason. `tests/conftest.py` now clears the cache at the
start of each request, which restores what a real server does. The application
is unaffected.

The browser fixtures had the matching problem from the other end: one shared
signed-in user carried profile changes, such as choosing Night, from one test
into the next. Each browser test now gets its own people.

### D23. "Today" is the reader's own date, from one clock service

Overdue is a judgement about a calendar day, and section 11 says to store UTC
and show the reader's time zone. Two readers in different zones can therefore
disagree about whether the same task is overdue, and both are right.

`app/services/clock.py` holds `utc_now`, `zone_for`, `to_local` and
`today_for`. The frame's context processor puts `today` in every template, so
a card and a task page cannot disagree. A bad or missing time zone falls back
to UTC rather than raising, because a profile should never be able to break a
page.

### D24. An admin-only route refuses by role before it looks for the task

Section 3 asks for 404 when a member cannot see a task, and 403 when a member
asks for something only an admin may do. On a route that is admin-only
whatever the task is — edit, assign, archive, restore — the two rules could
both apply, and the order decides which.

Astra checks the role first, so a member gets the same 403 for a task that is
theirs, a task that is not, and a task that does not exist. That is both the
honest answer (the refusal really is about the role) and the quiet one: the
reply cannot be used to probe which tasks exist. The 404 rule still governs
every route a member may legitimately use — reading a task, its board, the
listings, search and the counts — which is what specification test 1 checks.

### D25. One "New task" button, in the top bar

The top bar already carried a "New task" button from section 7.1, and the
board page had grown its own. Two buttons with the same words on one screen
is a question, not an affordance. The top bar's button is now the only one; on
a board page it carries that board, so it lands where you were looking.

### D26. Labels are managed under Settings, not per board

Section 8.3 fixes eight label colours for the whole application, and section 6
treats labels as a shared vocabulary rather than board furniture. They are
therefore managed once, at `/settings/labels`, alongside People. Deleting a
label takes it off its tasks and leaves the tasks alone.

### D27. The API error carries `http_status`, not `status`

A plain `status` attribute on the error class reads like a task status, and
the guard test in `tests/unit/test_layering.py` — which fails the build if
anything outside `app/services/handover.py` assigns to `status` — could not
tell the two apart. Renaming it to `http_status` keeps the guard sharp. That
guard matters more than the shorter name: it is the only automatic check that
the single rule section 4 rests on has not been quietly worked around.

### D28. Shifts become instants in `app/services/schedule.py`

`app/services/shifts.py` treats the week as a circle of minutes, which is
enough to reject overlaps but says nothing about any particular Tuesday.
Section 4.6 needs the other half: a real UTC instant for a shift's end, with
daylight saving handled.

The method is to build the *local* wall-clock start, add the shift's length
in wall-clock minutes, and only then attach the member's zone and convert to
UTC. That order is what keeps 09:00 to 17:00 meaning 09:00 to 17:00 for the
person working it: a night shift across the spring change is genuinely seven
hours and across the autumn change nine, which is what they will actually
work. Doing it the other way - converting first, then adding hours - would
have kept the duration and moved the finishing time, so a member would be
handed over an hour early or late twice a year.

Back-to-back shifts are merged as instants rather than as local times, so a
pair that meets exactly at a clock change still counts as one stretch.

### D29. A rule conflict is 409, a missing note is 400

Section 6 gives 400 for bad input and 409 for a rule conflict, and section
4.2 says to "reject every other change with 409". A handover with an empty
"what is done" sits between the two.

Astra treats it as 400: the request was understood and permitted, the person
simply has not filled the form in, and 400 with `fields` is what a form can
show next to the box. Everything about *state or who you are* - the task is
locked, you are not an assignee, the person you chose was never assigned,
you cannot take back a task you just handed over - is 409, because the
request was well formed and the rules said no. The API error code for all of
those is `task_locked`, which is the code section 6's own example uses.

### D30. `settle_if_due` runs on reads, not only in the worker

Section 4.6 asks for a check "before any read, start or edit of that task,
so the lock is never stale". Astra puts that call in three places: the task
page, `start_task` and `complete_task`. The effect is that a member whose
colleague closed their laptop at the end of a shift can pick the task up
immediately, even with the background worker stopped, and sees the right
thing on the page rather than a lock that expired hours ago.

The session is recorded as having ended at its scheduled `auto_handover_at`,
never at the moment somebody noticed. A worker that was down for an hour
must not make it look as though the member stayed an hour longer.

### D31. The previous worker is blocked until a shift that starts after they left

Assumption A8 says the previous worker "may start it again" on "their next
shift", which needs a precise meaning for the case where somebody logs out
in the middle of one.

Astra blocks them until the start of the first shift that begins *after* the
handover moment. Reading it as "the next time they are on shift" would let
someone log out at 11:00 and retake the task at 11:01, which defeats the
handover entirely. The block lifts early in the two cases section 4.10
names: an admin reserving the task for them, or their becoming the only
assignee left. It never applies to a deliberate handover, which was their
own choice and came with a note.

### D32. Deactivating a sole assignee is refused, with the task named

Section 4.7 says to "ask the admin to choose a replacement first" when
deactivating a sole assignee. There is no dialog for that yet, so
`people.deactivate` refuses and the message names up to three of the tasks
that would be stranded. The admin assigns somebody else and tries again.

Refusing is the safe half of the rule and the half that cannot be got wrong.
The dialog that offers to do the reassignment in the same step belongs with
the rest of the admin screens at step 9.

### D33. The handover service owns the consequences of an assignee change

`app.services.tasks` owns the `task_assignees` rows, but three of the
consequences are section 4 rules: removing the current worker releases the
task, removing the person a reservation is for opens it to everyone left,
and adding somebody to a paused task turns it into an open handover.

`set_assignees` therefore calls `handover.after_assignees_changed` at the
end. The import is inside the function because the handover service already
imports `tasks` for `record_event`, and only one of the two can be the one
that waits. The guard test in `tests/unit/test_layering.py` is what makes
this worth doing properly: without it, the easy fix would have been to set
`task.status` in `tasks.py` and lose the single implementation section 4.11
asks for.

### D34. The CSRF token is a meta tag

Section 6 wants `X-CSRFToken` on every JSON change. The pages that make
those calls have no form to read a hidden field from, so `base.html` carries
`<meta name="csrf-token">` for signed-in people, and the scripts read it
from there. It is the same token Flask-WTF issues for forms.

### D35. The worker commits once per session, not once per pass

Section 10 asks for a failed task to be "logged and skipped" without
stopping the rest, and for every step to be safe to repeat. One transaction
around a whole pass would lose up to fifty good handovers to one bad row, so
`app/worker.py` commits after each session and rolls back only the one that
failed. That session keeps its `ended_at` empty and is picked up by the next
sweep thirty seconds later.

`handover.expire_due_sessions` is kept as the all-or-nothing form, for a
caller that wants the batch to succeed or fail together. The worker does not
use it.

### D36. The loop waits in one-second slices

PEP 475 made `time.sleep` resume after a signal handler runs rather than
returning early, so a worker sleeping thirty seconds would take up to thirty
seconds to notice SIGTERM. App Platform gives a process rather less than
that before it is killed, and a worker killed mid-transaction is the one
case where a task could be left locked.

`run_forever` therefore sleeps in slices of at most a second and reads the
stop flag between them. The flag is never read inside a transaction, so a
stop always lands between sessions. Measured on Windows with Ctrl-Break: a
clean exit, code 0, 1.2 seconds after the signal.

`Stopping.listen` asks for SIGBREAK as well as SIGTERM and SIGINT. SIGTERM
is the one that matters in production; SIGBREAK is there because its default
action on Windows kills the process outright, which made a local run look as
though shutdown was broken when it was not.

### D37. Logging out settles an overdue session as a shift end

Somebody who closes their laptop at five and signs out at nine did not work
those four hours. Before the "Before you go" page lists anything, every open
session of theirs goes through `settle_if_due`, so one that had already run
out is recorded against its scheduled shift end with reason `shift_end`.
What is left on the page is only the work they really still hold.

### D38. A failed logout shows the page again, not an error screen

Section 4.5 says that if the transaction fails "they stay logged in and see
an error". Astra re-renders the same page with the notice at the top and the
tasks still listed, rather than a 500. The member is at the end of a shift
and wants to go home; the useful thing is a button they can press again, not
a stack trace. The exception is logged with the user id alone - section 12
forbids putting handover text or contact details in a log.

### D39. Shifts are appended to the relationship, not added to the session

`_apply_shifts` used to clear `user.shifts` and then `db.session.add` new
`Shift` rows with a `user_id`. The rows were correct, but `user.shifts`
stayed empty in Python for the rest of the transaction.

That went unnoticed until recalculating open sessions after a shift edit:
the member looked as though they had no shifts at all, so every open session
was given the four-hour off-shift limit instead of the new shift end. The
rows are now appended to the relationship, which keeps the collection and
the table saying the same thing.

## Step 7: Board, List and Grid, the task panel, dragging

### D40. The chosen view is a column on `users`

Section 7.3 says "Remember the last choice per person", and section 5 has
nowhere to put it. A cookie would forget on a new laptop and would not
survive a password reset, so `users.board_view` holds `board`, `list` or
`grid`, with a check constraint and a new migration. Existing people get
`board`, which is what they have been looking at.

This follows the precedent set by `login_attempts` in D15: the schema in
section 5 is the shape of the product, not a ban on the one extra field a
later section asks for.

### D41. `?view=` shows a view without remembering it

Switching view is a POST from the segmented control, so the choice is a
change the person makes on purpose. A `?view=` in the address still works,
for a shared link or a screenshot, but it does not change what that person
usually sees. A link somebody follows should never quietly rewrite their
settings, and a GET that writes is also the easier thing to abuse.

### D42. Paused tasks live in the Handover column, and the counts follow

Section 4.1 gives `paused` the Handover column with a badge, so the board
groups by column rather than by status: `boards.column_of(status)` is the
one place that mapping lives, and `task_counts` is keyed by column too, so
the number on the Boards page matches what is under it.

Without this, a paused task had no column at all and the board page would
have failed on it.

### D43. The panel is a native `<dialog>`, and the URL is pushed

Section 7.4 asks for a panel that dims the page, traps focus, closes on
Escape, hands focus back to the card, and changes the address so it can be
shared. `showModal()` on a `<dialog>` gives the first four for nothing, and
the browser's own `::backdrop` does the dimming.

Opening pushes `/tasks/<id>`; closing goes back, which restores the board's
address. A deep link to `/tasks/<id>` lands on the full page, which is the
same content, so a shared link works for somebody who never opened the
board.

### D44. The panel and the full page are one partial

`boards/_task_detail.html` is rendered by `GET /tasks/<id>` and by
`GET /tasks/<id>/panel`, both from the same `_task_context`. A task's
details are written down once, so the panel cannot quietly fall behind the
page it is meant to mirror, and the no-JavaScript path is the same code.

### D45. A drag puts the card back first, then asks

`onEnd` returns the card to where it came from before anything is sent.
Only the server knows where a task really is, so the board shows a move
only after the API has accepted it and the columns have been fetched again.
A refusal then needs no unwinding: the card is already home, and the reason
appears in the board's notice and in the polite live region.

### D46. The drag handle is not a control

Every drag is also a button in the task panel, which section 7.3 requires.
The handle is therefore a `<span>` with `aria-hidden`, not a focusable
button: a keyboard or screen reader user has the buttons, and a second,
pointer-only route to the same action would only be noise in the tab order.

### D47. Completing by drag is confirmed; the button is not

Section 7.3 says a card dragged into Done "completes the task after
confirmation". A press of the Complete button is already deliberate and
section 7.4 lists it as a main action with no such step, so only the drag
asks. A drag is easy to make by accident; a button is not.

### D48. The history is in, the checklist, files and comments wait for step 8

Section 7.4 numbers nine things in the panel. Items 6 to 8 are the
checklist, files and comments, which section 16 puts in step 8; item 9, the
history, is built from `task_events`, which already exist, so it is here
now. The card already shows the three counts, read from the tables that
step 8 will fill, so a card does not change shape when it does.

### D49. SortableJS 1.15.6, vendored as an ES module

Section 2 says dragging uses SortableJS "stored in the repository rather
than loaded from a CDN". `app/static/js/vendor/sortable.esm.js` is the
module build, with its MIT licence beside it. The Content-Security-Policy
in section 12 only allows scripts from this origin anyway, so a CDN was
never an option.

## Step 8 — checklists, comments, files, notifications, live updates

### D50. The live-update cursor is an opaque number from the database clock

Section 9 says the browser asks what has changed every ten seconds, but not
how it says "since when". An ISO timestamp cannot be put in a query string
without care — its `+00:00` arrives as a space — and it invites a browser to
make one up from its own clock, which may be minutes out.

`/api/updates` therefore hands back a `cursor` it read from PostgreSQL's
`clock_timestamp()`, as whole microseconds, and takes that same value back
unchanged. The browser never reads it. A request with no cursor returns no
tasks at all, only a cursor to use next time, so the first call after a page
loads cannot replay the whole board.

### D51. `updated_at` is stamped by `clock_timestamp()`, not `now()`

PostgreSQL's `now()` is the time the *transaction* began. A long
transaction — a background pass, or a test — would stamp rows with a time
from before the cursor that was handed out, and the change would never be
seen. Every `updated_at` is therefore written with `clock_timestamp()`,
which is the moment of the statement. The cursor and the stamps come from
one clock, so the comparison means what it says.

The cost is that two changes in one transaction get slightly different
stamps. Nothing depends on them being equal.

### D52. One timestamp on the task stands for everything a card shows

A comment, a ticked checklist item and a new file do not change the task
row, but all three change what a card shows. `tasks.touch(task)` writes
`tasks.updated_at` whenever one of them happens, so `/api/updates` has a
single thing to compare and a card is never stale.

### D53. The poller is one per page, and the frame starts it

Section 9 describes one polling browser, not one per widget. `live.js`
hands out a single watcher: the frame asks for it on every signed-in page
so the unread badge stays right, and a board or a task page adds what it
owns. The first request waits until the end of the tick so every module on
the page has had its turn to register.

### D54. A redraw that would take away unsent text waits instead

Section 9: "A live update must never replace text the person is typing."
Rather than guessing, each owner of a part of the page is asked to redraw
and may answer "not yet". `hasUnsentText()` says yes when any box inside
holds something other than what the server put there, or when the cursor is
in one. The task ids stay on a list and are offered again ten seconds
later, so nothing is lost and nothing is dropped — it simply arrives when
the person has finished writing. A board's cards never hold text, so they
are always redrawn on time, even while the panel is being written in.

### D55. The checklist, files and comments are drawn by the browser

Everything else in the panel comes from the server as HTML, and says so.
These three do not, because they change while somebody is typing beside
them: redrawing the whole panel for a ticked box would be the one thing
section 9 forbids. Each list is drawn from the JSON its API already
returns, through `textContent` only, so a filename or a comment can never
become markup. The server still renders all three on first paint, so a task
reads correctly with no JavaScript at all.

### D56. Adding and removing checklist items is the admin's; ticking is the worker's

Section 3's table gives "tick checklist item" to the admin and to the
assignee who is working on the task. It does not say who may add or remove
one. Section 7.5 puts the checklist on the admin's task form, so that is
where the answer is taken from: an admin manages the items, and whoever is
working ticks them. Everybody else reads the list with the controls gone.

### D57. Looking at the notifications screen does not mark it read

Section 9 says nothing about when a notification stops being unread. A
glance at the list on the way past should not lose the one thing you meant
to come back to, so the screen marks nothing; a button marks everything.
`POST /api/notifications/read` takes a list of ids for a browser that wants
to be more exact.

### D58. A notification keeps its words when the task goes out of view

Each notification stores the task's title as it was when the event
happened. Somebody taken off a task can no longer open it (section 3), but
the line they were sent still reads, with the title as plain text and no
link. Dropping the line instead would make the count wrong and the history
dishonest.

### D59. "Task assigned" fires on creation and on being added later

Section 9's first row names the new assignee. `tasks.create_task` and
`tasks.set_assignees` both send it, to the people who were not on the task
before and never to the admin who made the change: a notification about
your own action is noise. The key is `assigned:<task id>` per person, so
saving the same list twice sends nothing twice.

### D60. A local download link is relative

With Spaces the signed link is the bucket's own absolute URL. Locally it is
`/files/<token>`, with no host: the browser that asked for it resolves it
against the host it is already on, which is right behind a proxy, on a
colleague's machine and in a test server on a random port alike.
`APP_BASE_URL` is for links that leave the application, such as an
invitation, and this is not one of those.

### D61. File size is written out, never only drawn

Every file shows its size in words beside its name, and the checklist shows
"3 of 7 done" beside its bar. Section 10 asks that colour and shape are
never the only signal; a bar with no number is exactly that.

## Step 9 — dashboard, feed, search, sort, help

### D62. The dashboard answers "what now?", not "how much?"

Section 7.1 asks for a home screen but does not say what goes on it. It is
a list of things to pick up, never a wall of counts. A member sees what
they are working on, what is ready for them, what is due within seven days
and the shift they are on today. An admin sees what is in flight, what is
waiting for pickup, what is paused, what is overdue and who is on shift
now. Each group is capped at twenty rows and links to the board or the
task, because a dashboard that scrolls is a board with worse sorting.

### D63. The admin dashboard settles expired sessions on the way past

`handover.settle_if_due` is called before any read (section 4.7). The
admin home is the screen most likely to be open when the worker is down,
so `home()` calls `expire_due_sessions(now=..., limit=50)` first and
commits only when something actually closed. It is capped so a long
outage cannot make the home page time out; the next load takes the next
fifty, and the worker catches up the rest.

### D64. Search reads titles and descriptions, nothing else

Section 7.4 asks for search without saying what it covers. Comments,
checklists, file names and handover notes are left out: a note is written
to the next worker and surfacing it in a general search would put private
hand-off wording in front of anybody who can see the task. `%` and `_` are
escaped so a query of "100%" means those four characters. A query is cut
at 100 characters. Results go through `visible_tasks(user)` like every
other listing, so search can never widen what somebody can see.

### D65. Five sorts, board order first, remembered for nobody

`search.SORTS` is board order, due date, priority, recently changed and
title. Board order is the default because it is the order the board
itself shows. `?sort=` travels in the address and in the view form, so a
link to a sorted board stays sorted when shared, but nothing is stored
per person: a sort is a question you ask once, not a setting.

### D66. A sorted board refuses a drag within a column

Dragging a card up or down a column means "this comes before that", which
only means anything in board order. On a board sorted by due date the
card would jump back the moment the server answered. So the board refuses
a same-column drag while sorted, and says why; a drag to another column
still works, because that is a status change, not an ordering.

### D67. The board picker falls back instead of raising

The top bar's board picker is a form that redirects. A board id that the
person cannot see, or that no longer exists, sends them to their first
visible board rather than a 404: they chose from a menu, and a menu that
can 404 is a broken menu. Direct navigation to `/boards/<id>` is
unchanged and still 404s (section 3).

### D68. The handover feed is one pass over the notes

Section 7.3's feed reads `HandoverNote` joined to the tasks
`visible_tasks(user)` allows, fifty at a time, with both people loaded in
the same pass. "Waiting for pickup" and "System notes" are check boxes
that narrow it, not separate screens. Contact details beside a name are
shown only where `permissions` already allows it, so the feed cannot leak
a phone number a profile would hide.

### D69. Errors have a page, except under /api/

403, 404, 413, 429 and 500 render a page with a glyph, a heading and a
sentence that says what to do next, inside the frame when somebody is
signed in and on the signed-out shell when they are not. Anything under
`/api/` re-raises so the JSON handlers from section 6 still answer: a
fetch that gets HTML back is harder to debug than one that gets a code.

### D70. Offline disables sending, never typing

When a request cannot reach the server, a bar appears and every button
that would send something is disabled. Text boxes stay open and keep what
is in them. Coming back enables exactly the controls that were disabled,
so a button already disabled for a rule reason stays disabled. The live
poller reports both states, so one failed poll is enough to warn and one
success is enough to clear it.

### D71. A panel that is loading says so, and a panel that fails goes away

Opening the task panel shows grey lines immediately and then replaces
them. If the fetch fails, the dialog closes again and the board is left
as it was, rather than leaving an empty dialog over the board with
nothing in it.

### D72. A new task carries its checklist; files wait until it is saved

The task form collects checklist items as drafts and sends them with the
task, because a checklist is part of describing the work. A file needs a
task to belong to — the storage key is built from the task id — so the
files box on a new task explains that and the upload happens on the saved
task. On a task that already exists both act immediately through the API.

### D73. A separator never ends a line on its own

The meta line under a task on the dashboard and the feed wraps on a narrow
screen. A &middot; written between two spans gets left behind at the end of
a line when the next one wraps, so the dot now travels inside the piece it
introduces, and the status pill has none at all: it is already a shape of
its own.

### D74. The sort control does not appear on an error page

An error page keeps the frame so somebody can get back, but it answers at
the address of the page that failed. A sort control there would submit to
the same address and fetch the same error, so `g.showing_error` turns it
off. The board picker stays: it is a way out.

## Step 10 — accessibility, the phone, and the security review

### D75. Anything typed may break anywhere

Test 27 forbids sideways scroll, and a task named after a reference
number or a pasted link has no space in it to break at. `body` therefore
carries `overflow-wrap: anywhere`. The alternative, letting one long word
widen the page, hides the right-hand end of every other line on it.

### D76. 44 px is asked of touch screens, not of narrow ones

Section 8.6 says controls are at least 44 px on touch screens, so the
rule is written as `@media (pointer: coarse)` rather than against a
width. A narrow window on a laptop is still driven with a mouse and keeps
the compact sizes; a tablet at 1024 px gets the larger targets. What is
measured for a checkbox or a radio is the label around it, which is what
a finger lands on.

### D77. A table cell's link is a target, a link in a sentence is not

Under a coarse pointer a link in a menu, a list row or a table cell is
given 44 px, because it is the one thing in its row worth pressing. A
link inside a paragraph of prose keeps its line height: stretching it
would open gaps in the middle of a sentence, and WCAG 2.2 exempts a
link in a block of text for exactly that reason.

### D78. Focus passing through the document is not focus escaping

Chromium moves focus through the document itself once per lap round a
modal dialog. The panel is opened with `showModal()`, so nothing behind
it can be reached; the test says that, rather than demanding focus never
leave the dialog's own subtree, which no browser does.

### D79. A web address in a comment becomes a link, and only an address

Section 12 asks for "plain text with line breaks and safe links".
`app/services/text.py` escapes every character, leaves the line breaks to
`white-space: pre-wrap`, and wraps `http` and `https` addresses in an
anchor with `rel="noopener noreferrer nofollow"` and `target="_blank"`.
`javascript:`, `data:`, `file:` and the rest stay as the words somebody
typed. There is no markup language and no sanitiser, so there is nothing
to get wrong.

### D80. The browser draws the same link the server does

`app/static/js/text.js` repeats `text.py` in the browser, building the
anchor as a DOM node rather than as a string, so nothing goes near
`innerHTML`. Without it a comment would gain or lose its links the moment
the live poller redrew the list.

### D81. `.env.example` keeps the local defaults that are not secrets

Section 12 says to commit `.env.example` with empty values. Every value
that could be a credential — `SECRET_KEY`, `SPACES_KEY`, `SPACES_SECRET`
— is empty, and the test enforces that by name. The local database
address and `APP_ENV=development` stay, because a new checkout should run
after one copy, and neither is a secret. `test_security_review.py` also
refuses any address in that file that is not `localhost`.

### D82. A placeholder in the source has to say so in its own value

The review refuses a hard-coded secret anywhere in `app/`. The one
exception is a value that announces itself — `development-only-not-secret`
— so that reading the line is enough to know it is not a real key.

### D83. HSTS is sent in production and nowhere else

A development server speaks plain HTTP. A browser that had been pinned to
HTTPS by a stray header from `localhost` would then be unable to reach any
other local project on that port. The header is attached when
`APP_ENV=production`, which is also the only place it does anything.

### D84. The security review is a file, not a claim

`tests/integration/test_security_review.py` walks section 12 bullet by
bullet, with the bullet quoted above each class. Where a rule already had
a suite — logins, CSRF, tokens, passwords — the review asserts the
headline fact and points at the detail. The two rules that had nothing
behind them before step 10, "never log passwords, tokens, WhatsApp
numbers or handover text" and the `.env.example` rule, are proved here in
full, and the logging one ends with a test that the logs are being
captured at all, so the other four cannot pass by silence.

## Step 11 — deployment files and guide

### D85. The manifest is committed; the deployment is not made

Section 15 asks for `.do/app.yaml` and `docs/DEPLOY.md`. Both are here. The
App Platform app, the managed PostgreSQL cluster and the Spaces bucket are
not created, and nothing is deployed: all three are paid services, and the
owner's instruction is that none is created without their approval. The
guide is written so that somebody else can carry out the deployment from
it without asking anything further.

### D86. `TRUSTED_PROXY_COUNT` is set in the manifest, not left to the default

The configuration already defaults to one proxy in production, so the
variable is strictly redundant. It is spelled out in `.do/app.yaml` anyway,
because section 12 requires the count to match the proxies actually in
front of the app, and a number that is implied by `APP_ENV` is a number
nobody revisits when a second proxy, or a CDN, is put in front later.

### D87. The proxy check is a procedure in the guide, with both directions

Section 12's "Check this on the deployed app" is the one rule in the
specification that no test here can answer. `docs/DEPLOY.md` step 9 turns
it into something anyone can run: fail a login and read the address the app
recorded, which catches a count that is too low, then fail another with a
forged `X-Forwarded-For` and confirm the recorded address did not change,
which catches a count that is too high. It uses `login_attempts` because
that table is where a wrong count does real damage — the per-address limit
on sign-ins.

### D88. Tests pin the manifest to the code it describes

`tests/unit/test_deployment.py` is not a schema check. It asserts the
things that would otherwise drift apart silently: the health check path is
a route the app really serves, the Gunicorn configuration file the run
command names exists, no component migrates in a build command, every
variable the production configuration insists on is present, no secret is,
and every capitalised placeholder in the manifest is explained in the
guide. A deployment cannot be rehearsed in CI, so this is what stands in
for rehearsing it.

### D89. PyYAML is a development dependency

Reading `.do/app.yaml` in a test needs a YAML parser. PyYAML is pinned in
`requirements-dev.txt` only; the running application has no use for it, and
production installs `requirements.txt`.

### D90. The guide carries the platform facts, not just the steps

Section 15's warnings — the temporary local disk, `--worker-tmp-dir
/dev/shm`, never migrating in the build, the connection budget, HTTPS email
rather than SMTP — are repeated in `docs/DEPLOY.md` under "Things that will
bite". They are the failures that look like application bugs when they
happen, and the guide is where somebody will be looking.

### D91. `seed-demo` seeds something that can be handed over

The command stopped at people, with a note saying boards and tasks would
arrive in step 4. They did, and the note stayed. It now also makes a board
and three tasks, the first shared by two members, so a fresh checkout can
demonstrate the handover without a quarter of an hour of clicking first.
Everything goes through `boards.create_board` and `tasks.create_task`, so
the demo data obeys the same rules as data made in the browser, and the
command is still idempotent and still refuses to run in production.

## After step 11 — the board's finish

### D92. The reference layout, in Astra's palette

The owner supplied a Trello mockup and asked for "exactly like that". Its
bones were already what section 7.1 and 7.3 describe — a 232 px sidebar, a
top bar with search and sort, a segmented view switcher, columns with
counts, cards with chips and avatars — so the work was finish rather than
structure: label chips and a due date on the card, the counts and the
assignees on one footer row, a coloured dot and a worded count in the
column heading, an "Add task" button, roomier cards and a filled active
pill.

The one real conflict was colour. The mockup leads with purple; section 8.2
fixes the palette as navy with gold for attention, and the logo is navy and
gold. Asked, the owner chose navy and gold, so nothing in section 8.2
moved. Neither did the Trello name or mark: the app is Astra Tasks.

### D93. Four columns, not the mockup's three

The mockup shows Planned, Upcoming and Completed. Astra Tasks has four
(assumption A3), and the extra one is Handover. Dropping it would hide the
one thing the product exists for, so the count stayed at four. Nothing in
section 4 changed.

### D94. The column says how much is in it in words

`boards.column_count_text` returns "3 open tasks", "1 open task" or
"2 completed", and nothing at all when a column is empty: the empty state
below already explains itself, and "0 open tasks" is noise on every new
board. A bare number beside a heading could be anything.

### D95. "Add task" belongs to one column only

Section 3 says only an admin creates a task, and section 4 starts every
task in To do. The mockup puts the button on every column; here it is on
To do and nowhere else, because a task cannot be created straight into
In progress, Handover or Done without going round the handover service.

### D96. Four more Lucide icons

`calendar`, `list`, `layout-grid` and `arrow-up-down`, fetched from
lucide-static 1.96.0 and normalised to the house style like the rest. The
project still ships only the icons it uses, and a test enforces that.

### D97. The layout brief replaces sections 7.1 and 7.3

`docs/LAYOUT_PROMPT.md` restates the frame and the board with measurements
scaled from a reference screenshot, and says plainly that it wins over
sections 7.1 and 7.3 where they differ. Those two sections have been
rewritten to the new numbers rather than left to contradict the code:
248 px sidebar, 84 px top bar, 72 px icon rail from 640 to 1099 px,
360 px columns, Kanban in place of "Board", and Tasks in place of "Boards"
in the menu. Nothing in section 4, in the routes or in the permission
checks moved, and no test of either was weakened.

The reference image the brief names is `docs/reference/board-layout.png`.
It was missing while the work was done, so the layout was built from the
brief's own measurements and from the mockup the owner pasted into the
conversation; the owner has since added the image, and it is the same
mockup. The screenshots the brief asks for sit beside it in the same
folder, which `docs/reference/README.md` lists.

### D98. The profile menu and the theme control moved into the sidebar

The reference top bar holds a board picker, search, sort and one primary
action, and nothing else. The person's avatar and the Day/Night/Auto
control had to go somewhere, so they are pinned at the foot of the
sidebar, which the reference leaves empty. On the 72 px rail the three
theme options stack as icons and keep their names for a screen reader.

### D99. The board starts with the view switch

The reference has no board title: the board's name lives in the top bar's
picker, and the content begins with List / Kanban / Grid at the left,
aligned with the first column. Astra Tasks matches that. Section 8.6
still wants one `h1` on every screen, so the name and the board's blurb
stay in the document and are hidden from sight only. "Edit board" sits at
the right of that row, which the reference leaves empty: an admin needs a
way into the board's own settings and the top bar is full.

### D100. The board screen fills the window

"A column is as tall as its cards, up to the available height" only means
something if the window bounds the page. On the board screen alone — the
rule is scoped with `:has(.columns)` — the frame is exactly one window
tall and the column's own card list scrolls. Every other screen still
scrolls the page. Below 640 px this is undone: a phone reads one column
by scrolling.

### D101. A drag to the far column needs the board scrolled

Four 360 px columns do not fit beside a 248 px sidebar at 1440 px, which
the brief intends: the fourth is reached by the board's horizontal
scrollbar. SortableJS scrolls the board while a card is held near its
edge, so a person can still drag To do to Done. A scripted drag of five
moves cannot give the auto-scroller enough frames, so
`tests/browser/test_board_drag.py` makes that one drag in a window wide
enough to show all four columns. The rule under test is unchanged, and
every drag is also a button in the panel.

### D102. Tooltips are plain `title` attributes

The brief asks for tooltips on the icon rail. Each sidebar row carries
`title`, which the browser shows at every width rather than only on the
rail. A scripted tooltip would be a second thing to keep accessible for
no gain, and the attribute costs nothing when the label is already there.

### D103. The light unread pill was darkened

`--unread-bg` was `#F9DDDB`, which is 1.28:1 against white: the pill did
not read as a pill. It is now `#F6CECA`, 1.44:1 against `--surface` and
5.97:1 under `--unread-text`. `tests/unit/test_design_tokens.py` now
holds both dots and the unread pill to a day and a night pair.

### D104. The dashboard stops spreading on a wide monitor

At 1920 px the five groups stretched into bands across the whole width,
with a fifth card orphaned on a row of its own and ragged bottom edges
where a short group sat beside a long one. The grid is now capped at
1120 px, so the groups stay the size they were drawn at, three to a row;
cards in a row share a height; and the sentence an empty group shows sits
in the middle of its card rather than leaving a drop of empty surface.
The board is the one screen that still uses every pixel of width, because
its columns go on as far as there are columns.

### D105. Search sits in the middle of the top bar

There is a spacer on each side of it. With one spacer it drifted to the
right edge on a wide screen and ended up against Create New Task, which
is not where the reference puts it.

### D106. A group's count is a chip

A bare muted number at the right of a heading read as something that had
come adrift. It is now a small `--surface-2` pill with tabular figures,
which is the same idea as the unread count in the sidebar.

### D107. Production refuses local file storage

Section 11 says files MUST go to Spaces in production, because App
Platform erases the disk on every deployment. The configuration accepted
`STORAGE_BACKEND=local` in production anyway, and `local` is the default,
so a missing or mistyped variable would have put every upload on a disk
that the next release wipes — with nothing saying so until the files were
already gone. `Config.validate` now refuses to start. `.do/app.yaml`
already sets `spaces`, so a correct deployment is unaffected.

### D108. The 27 cases and the commands are held to the specification

`docs/TESTS.md` maps each of section 14's 27 required cases to the module
that proves it, and audits the five substantive MUSTs.
`tests/unit/test_required_cases.py` reads section 14 and that table
together, so a case cannot quietly lose its row, a row cannot name a
module nobody kept, and a module named for a case has to mention it. The
same file checks that every command section 13 lists is really registered
on the application's CLI, which nothing checked before.

A map that is only prose rots. This one fails the build instead.

### D109. Every screen reads in a column

The board is the only screen that is meant to use the whole window: its
columns go on as far as there are columns. Everywhere else a panel was
stretching the full width of the monitor, so a card holding two lines of
text became a white band across the screen, a settings form sat at 560 px
beside siblings at 1128 px, and a filter with two checkboxes in it was as
wide as the page.

`--page-measure` (1120 px) caps every screen but the board, and
`--panel-measure` (720 px) caps a single column of panels: settings, the
password form, the handover feed, notifications, help, the people and
board and task forms, and a task's own page. Those templates wrap their
content in `.page-column`. A filter row is only as wide as its controls,
an empty state is centred at the panel measure, and a card now carries
the same 20 px padding as the board's cards, so a panel is the same
object on every screen.

### D110. Links in the interface are not underlined

A task title inside a card or a row reads as the thing it names, not as
prose with a link in it, and the reference has no underlines anywhere.
`a` carries no decoration, and the per-component rules that existed only
to cancel it, or to add one back on hover, are gone.

Links inside text somebody wrote keep their underline: a description, a
comment and a handover note are running prose, and there colour alone
would be the only sign that a link is there, which WCAG 1.4.1 does not
allow. Those are exactly the three places `| linked` renders. A
link-shaped button is semibold instead, so it still reads as something
to press.

### D111. The handover feed shows a note, not a paragraph about one

Section 7.6 asks for the feed and its two filters but not for its shape.
Every note was a task title, a grey sentence and two identical grey
headings, so a page of handovers read as one block of text and nothing
told the two halves of a note apart.

A note is now a card with three parts. The head carries the task title
as the heading it is, with the task's status and the time of the note
on the right. Under it the people line names who handed over and who it
is waiting on, each with their initial, so the eye has something to land
on down a long feed; a system note puts its mark and its sentence there
instead. Then the two halves, each its own panel: "what is done" carries
a tick and the success colour, "what is not done" a clock and the
waiting colour, which are the same colours the board's dots use.

That pair is `partials/handover_halves.html` now, included by both the
feed and `boards/_task_detail.html`. It was written out twice, word for
word, which is two places to forget.

The two filters are chips rather than bare checkboxes, in the language
of the top bar's pills. The checkbox itself stays in the page, so the
keyboard and the screen reader are unchanged and the form still works
with no JavaScript; only its drawing is ours. The tick keeps its place
when unticked, so pressing a chip does not move the one beside it, and
the chip is a 44 px target under a coarse pointer like every other
control.

### D112. A notification is read by its mark before it is read as a sentence

Section 9 says which events make a notification and section 7.1 says the
screen shows them in words. Neither says what a row looks like. Every row
carried the same bell, the sentence in body text and the task title bold
underneath it, with the time on a third line. A hundred of those are a
wall: nothing tells a completed task from a shift ending, and the one
thing worth pressing is the one that looks least like a link.

A row is now a mark, the task, and the time. The mark is one icon per
kind of event in a round badge, coloured with the board's own tones:
green for finished, blue for under way, gold for anything waiting on a
person, grey for the rest. The task's title leads, because it is both the
subject and the way in; the sentence sits under it in muted text; the
time moves to the right of the row. On a phone the time has no column to
keep, so it drops under the row's text.

The icon and the tone are `ICONS` in `app/services/notifications.py`,
beside `SENTENCES`, and a test holds both to the same list of kinds, so a
new event cannot slip in wearing the fallback bell. Another checks every
name against the icons the project ships, and another that the stylesheet
has a colour for every tone.

An unread row keeps the word "New" and now also carries a tint and a
lighter badge. Colour is never alone in saying it (section 8.6); the word
is still there, and the list is still marked read only by the button or
by opening one, never by looking.

### D113. A dashboard group is as tall as what is in it

D104 gave the groups in a row a shared height so the bottom edge would
not be ragged, and had an empty group's sentence sit in the middle of
whatever height that worked out to. On real data that is worse than the
thing it cured. A member with eight tasks ready and none started got a
card 520 px tall holding one grey sentence, and the admin's "Working
right now" and "On shift now" were held open the same way. The screen
that answers "what am I meant to be doing?" was mostly empty surface.

Groups are now their own height, aligned to the top of their row, and
the empty sentence sits under its heading where it belongs. A ragged
bottom edge is what a list of five groups of different sizes looks like,
and it reads as that rather than as five identical boxes with holes in
them. The 1120 px cap from D104 stays.

Each heading also carries a mark: a round badge with one icon per group,
coloured with the board's own tones — blue for work under way, gold for
anything waiting on a person, the danger colour for overdue, grey for
the rest. The same idea as the notification rows in [D112], and it is
what lets five cards of plain headings be told apart at a glance.

The "Ready for you" pill is left off inside the group whose own heading
is "Ready for you": the same two words on every line there said nothing,
and it was the loudest thing on the screen. It still appears in "Due
soon", which is where it tells you something. The empty sentence for
"You are working on" said to pick one up "below"; the groups are side by
side, so it names the group instead.

### D114. A table of results is read down its columns, not across them

Section 7.3 says search shows its results in the List layout, and
section 7.1 says search is a screen. Neither says how a row reads. Six
columns of plain text with four identical grey status pills gave the eye
nothing: "Handover" and "To do" looked the same, "Normal" repeated down
the priority column, and the count of results sat at the far side of a
1120 px screen from the heading it counted.

- The status is `partials/status_pill.html` now: the column the task is
  in, with that column's own dot from section 7.3 — orange, blue, gold,
  green. Grouping by column rather than by status is the rule everywhere
  else, so a `paused` task reads "Handover" and carries its own Paused
  badge. The board's List view used it too and was saying "Paused"
  twice; now it says it once. `column_of` is a template global beside
  `status_label`.
- A normal or low priority is muted and an urgent one is in the danger
  colour, because what a reader scanning that column wants is what is
  not normal.
- The heading row is a `--surface-2` band in small capitals, so it reads
  as the key to the table rather than as its first row, and the row
  under the pointer is tinted. `.table-wrap` clips, so the band's
  corners are the panel's; it keeps `overflow-x: auto` for a wide table.
- The count of results is a chip against the heading, as a group's count
  is on the dashboard. It is still a live region, and it still says
  "3 tasks found" in words for a screen reader; the chip shows the
  figure.
- On a phone a table becomes a card per row and the heading row goes, so
  every cell carries `data-label` and shows it. Without that a card read
  "Shift Desk / Normal / 03 Jan 2027 / —" and named none of it. The
  first cell stays the row's title, full width, with a rule under it.

## The board design of 30 December 2026

The owner chose a new design for the frame and the board. It is written down in
`docs/BOARD_DESIGN.md`, which replaces `docs/LAYOUT_PROMPT.md`, and it
overrides D97 to D102 wherever they describe the sidebar, the 84 px top bar,
the segmented control, 360 px columns or two rows of card details.

### D115. The menu opens over the page

The design has no sidebar. Every section it held is behind the round button in
the top bar, and behind More on a phone. It is a native popover: opening,
Escape, a click elsewhere and giving the focus back are the browser's, so there
is no script to get wrong and it works without JavaScript.

Day, Night and Auto, and the profile, moved to the top bar with it.

### D116. Tabs come from what a person can already open

The strip lists `picker_boards`, the same list the board picker uses, so a
member sees tabs for the boards they have a task on and no others. The people
on the toolbar are worked out from the tasks the reader was given
(`boards.people_on`), so a member learns of nobody they do not share a task
with.

### D117. Archivo and Poppins replace Manrope

Chosen by the owner. This replaces D9. Latin and Latin Extended only, as
before, and both licences ship beside the files.

### D118. One row of facts on a card, and shorter dates

The due date, files, checklist and comments fit one row, so the calendar's "Due
Date" and the year are drawn only when they are needed. A screen reader still
hears "Due Date 24 Jan 2027" in full.

### D119. What the design shows and the app does not

No cover pictures: files are private and served through a signed link, and the
content policy allows images from this app only, so covers need thumbnails of
their own. No star: there are no favourite boards. The board's plus-person
button opens Add a person, because people join a board by being given a task.

### D120. The page draws the card in hand

SortableJS now uses its own copy of the card rather than the browser's drag
image, so the card keeps its shape and shadow over the dashed slot. It checks
what is under the pointer every 50 ms, which the browser tests allow for.

### D121. The logo is the owner's artwork

The placeholders from D8 are gone, with the script that drew them. The logos
are the supplied files, unchanged, and the favicon is the star cropped from the
day version, as section 8.1 asks.

### D122. The forms that make a task or a board look like the board

Section 7.5 lists what the task form holds, not how it reads. It was one long
column with the button under a screen and a half of fields. It is now two
columns of cards on the board's backdrop, and the buttons stay in reach. A
refusal from the server appears beside the button that was pressed.

Priority is a row of radio buttons rather than a list, because there are four
and seeing them all is quicker than opening them. Assignees are tiles, so the
shift status lines up. What is sent to the API has not changed.

The board form shows a picture of the board beside it, since the four columns
are fixed and nobody is asked about them.

### D123. A board's tile says what its reader will find inside

The list of boards showed a member the board's whole count, while the board
itself showed only their own tasks, so "8" opened onto two cards. The numbers,
the people and what is overdue are now worked out from `visible_tasks`
(`boards.summarise`), so the tile and the board agree. An admin sees what they
saw before.

The bar is an SVG because its widths are attributes, and section 12's policy
refuses inline styles.

### D124. Shifts are added by the week, and a missing time is refused

Section 7.7 asks for at least one weekly shift. Five equal days meant pressing
Add a shift five times and typing ten times of day. The planner on the form
adds the same hours to every day picked. It is JavaScript over the same posted
rows; without it there is still one row to fill in.

A shift with a start and no end, or the other way round, used to be saved with
midnight in the gap, which would have handed tasks over at the wrong hour. The
form now refuses it.

A new person's time zone starts as the admin's own, with the time there shown
beside it, so a wrong one is noticed before the first handover.

### D125. A notification is read when it is opened, and times are the reader's

D57 still holds: looking at the list marks nothing. Opening a task from it now
marks the line that led there, and each unread line has its own button, so the
count on the bell means something without pressing Mark all as read. The API
could always do this; nothing on the screen asked it to. Without JavaScript the
buttons still work and opening a task marks nothing.

Notifications, handovers, comments, the history of a task and the expiry of an
invite link were shown in UTC. Section 11 says the reader's own time zone, so
they now go through one filter, `local_time`, and no longer name a zone.

### D126. The task panel is one sheet with one scrollbar

The panel had two scrollbars. The labels written only for screen readers are
positioned absolutely, and with no positioned parent they were laid out below
the dialog, so the dialog scrolled as well as its body. The body is now their
parent and the only thing that scrolls.

The board's name is no longer a row among the task's facts: it is already the
first thing on the panel and on the full page.

Pressing Edit on a comment did nothing until some comment had been added or the
task had been updated, because the browser had only the server's HTML. It now
fetches the comments the first time they are needed.

### D127. A task opens in a window in the middle, not a panel at the side

The owner asked for this with a picture, so section 7.4 now says so and the 480
px panel is gone. It is still the native dialog of D43, with the address pushed
and the focus returned.

Three things follow from the shape. Pressing the dimmed board closes the window,
unless a comment is half written. Files go up as soon as they are chosen,
because a plus that then needs a second button is a step nobody expects; one
sent by mistake is removed from its row. Comments read newest first on the
screen, because the box to write in is now above them; the API still answers
oldest first.

### D128. An invite says hello, and the signed-out pages share the backdrop

The owner asked for the invite page to be redesigned. It is the first screen a
new person sees, so it greets them, shows whose account it is and says what
happens next, with the password form beside that. A reset is the same form on a
plain card. Signing in and "This link cannot be used" stand on the same
backdrop, and that last page still says the same for every bad link.

Two rules tick themselves as somebody types: the length, and that both boxes
agree. The third, common passwords and one's own name, is only written down,
because the list stays on the server and a tick the browser cannot stand behind
would be a promise. The server checks all of them again.

The eye in each box turns that box to plain text, switches off spell checking
first because some browsers send that text away, and hides it again on submit.
Lucide's `eye` and `eye-off` came with it, from lucide-static 1.97.0. The
icon test used to count to 40; it now checks that every icon shipped is used.

### D129. The page with the invite link is one card in two halves

The owner asked for clean and nothing more, and chose this from three drawings. It
has the link, one button to copy it and one to leave; no steps and no second
way to send it. Copy says "Copied" only when the browser copied: it used to say
so either way, which would lose a link that is shown once. Lucide's
`copy` came with it, from lucide-static 1.97.0.

### D130. The People list is rows with a menu, and a week is one line

The table had a line for every shift and two buttons on every row, so a team of
six filled the screen. The hours are now grouped by `shifts.summarise`; the
person's own page still lists each shift. "Active" is not written, because it is
the normal case. Deactivate is in the menu, one step further from a stray click;
it can be undone from the same place.

### D131. The content scrolls, not the window

The owner asked for the scrollbar inside the body, so the top bar runs from edge
to edge. `.frame__content` is now what scrolls on every screen above 640 px. A
browser only does two things for the window itself, so `frame.js` does them for
the content: the scrolling keys work before anything has been clicked, and Back
or a reload returns to the same place. A phone still scrolls the page, which
lets its browser fold the address bar away.

### D132. Editing a person starts with the week they have

The edit page showed the empty planner before the shifts already there. The
shifts now come first and the planner is folded under them. Adding somebody is
unchanged, because there the planner is the work.

### D133. A new task is one sheet

The form was six cards with a bar floating over the last one, and a card about
files that could not be used yet. It is now the same sheet as editing a person.
The assignees moved to the right, in one column, so everything that has to be
chosen is in view beside the title. Files still need a task to belong to, so a
new task says so in one line instead of a card.

### D134. The task window is in two parts

The title was in the middle of the window, under scattered facts, and the
comments were at the bottom of a long scroll. The title and the actions now come
first, the task reads down the left and the comments are always beside it. Files
are no longer folded, and a count of nothing is not shown. Section 7.4 follows.

### D135. Comments can be liked and answered

The owner asked for comments like Facebook's. Like and Reply work rather than
only being drawn; there is no dislike, sticker or picture. Whoever may comment
may like, so somebody locked out only reads. A like notifies nobody. A reply
also tells the person it answers, while the task is still theirs to see.

An answer to an answer stays in the same thread and starts with the name it is
to, so nothing is indented twice. A deleted comment that somebody answered keeps
its place without its words. Enter sends and Shift+Enter starts a new line.
On a touch screen Enter starts a new line and the arrow sends.

### D136. The task window follows the owner's picture

The owner sent a picture and asked for that kind of window. It is followed with
four differences, because everything drawn has to work:

- The status is a menu, but only of the moves section 4 allows. Where there are
  none it says how the task moves on.
- The bell is left out. There is no way to follow or mute one task, and muting a
  handover would work against section 9.
- The tip says something true about this task, and shows only when it can.
- The fonts stay Archivo and Poppins, as the owner asked earlier.

The four cards are changed in place through the same API as the edit form, with
the task's version, so a change somebody else made first is refused. A menu left
open holds back a live redraw, like unsent text.

The ring that stood before the title has since gone, at the owner's asking. It
was a mark rather than a button, for the same reason as the status menu, but it
was empty on every task but a finished one, and the status under the title
already says where the task has got to.

### D137. The board tabs are drawn like a browser's

The owner sent a picture of a browser's tab strip and asked for the board tabs
to look like that. Three things changed, and one deliberately did not:

- A tab is as wide as its name, up to 240 px, and the tabs are packed at the
  left. They used to share the whole width, which left three boards stretched
  across a wide window with a long empty strip after them.
- A tab is rounded and floats clear of both edges of the strip, so it reads
  as a shape rather than a cell in a bar. The corner is the 8 px every other
  control uses. The ones you are not on carry a faint wash, as a browser's
  do, instead of being told apart only by the lines between them.
- The strip takes the frame's own 24 px inset (16 px under 1100 px) rather
  than sitting nearer the window's edge, so the first tab, the logo above it
  and the board's name below it share one left edge.
- A tab shows its name and nothing else. A mark before the name, where a
  browser shows the site's own, was tried and taken out again: every board
  would have worn the same one, so it told the reader nothing.
- The plus for a new board sits beside the last tab, where a browser puts it,
  not out at the window's edge.
- A tab still never shrinks below its name: when there are more than fit the
  strip scrolls sideways, which is what `docs/BOARD_DESIGN.md` already asked
  for and what a phone needs. A browser shrinks its tabs instead, and that
  turned the names into single letters at 375 px.

The current tab is still filled like the top bar above it rather than merging
into the board below, because the board is the backdrop, not a surface. At
night it is ringed in gold instead of underlined: the corners would have cut
an underline short. On a touch screen the strip grows to 52 px so a tab is the
44 px of section 8.6 and still floats clear of both edges.

A browser also puts a close cross on the tab you are on. There is none here:
nothing in section 4 closes a board, and the only nearby meaning — deleting
it — is too much to hang on a cross you pass on the way to the next tab.

### D138. The handover filters apply themselves

Section 7.6 asks for two filters and says nothing about how they are worked.
They were two chips and an Apply button, which meant three presses to see
one thing. A chip now submits the form as it is ticked, and `filters.js`
takes Apply out of the page once it can do that. Apply stays in the HTML, so
a browser running no JavaScript still has a way to filter, as the rest of
the screen does. Nothing is remembered per person: the choice lives in the
address, like `?sort=`.

The chips lost the tray around them. It was a `card` with a 999 px radius,
which drew white pills on white, and on a phone, where the row wraps, drew
itself as a lozenge around three stacked rows.

The heading carries the number of notes, in the `count-chip` the search
results already use (D114).
