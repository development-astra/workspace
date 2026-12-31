# Astra Tasks: build specification for Claude Code

Version 1.0, 29 December 2026. Owner: Astra Results Marketing.

This file is the source of truth for building Astra Tasks, a task board for a team that works in shifts. Read it all before writing code.

- **MUST** marks a requirement. **SHOULD** marks a strong default.
- **[A1]**, **[A2]** and so on mark assumptions the owner has not confirmed. They are listed in section 17. Build them as written and keep them easy to change.
- If two parts conflict, section 4 (task rules) wins. If something is missing, choose the simplest option that keeps section 4 true and record it in `docs/DECISIONS.md`.

## Contents

1. Product summary
2. Technology
3. Roles and permissions
4. Task rules and shift handover
5. Data model
6. Routes
7. Screens
8. Brand and visual design
9. Notifications and live updates
10. Background worker
11. File attachments
12. Security
13. Project structure and commands
14. Tests
15. Deployment on DigitalOcean App Platform
16. Build order
17. Assumptions
18. Outside version 1
19. How to start

---

## 1. Product summary

Admins create tasks and assign each one to one or more members. Members see only their own tasks. When a member starts a shared task it locks for everyone else assigned to it. If that member cannot finish, the task passes to another assigned member with a note on what is done and what is not.

The handover is the most important feature. It MUST work when the member hands over deliberately, when they log out, and when their shift ends with the browser closed.

**Words used in this file**

| Word | Meaning |
|---|---|
| Admin | Creates, assigns and manages tasks and people |
| Member | An employee who works on assigned tasks |
| Assignee | A member the admin assigned to a task |
| Worker | The one assignee currently working on a task |
| Work session | The period from a member starting a task to stopping it |
| Handover | Ending a work session so another assignee can continue |
| Background worker | The server process that runs shift-end handovers (section 10) |

**Originality.** This is an original product. Use the Astra name, logo and palette, original layout details, a consistent open-licensed icon set, and copy written for this app. Do not use Trello's name, logo, artwork, text or code, and do not trace reference screenshots pixel by pixel. The screenshots only informed general patterns: a left sidebar, a view switch, columns of cards, and a details panel.

## 2. Technology

| Area | Choice |
|---|---|
| Language | Python 3.13, pinned in `.python-version` as `3.13` |
| Web | Flask 3.1, application factory, blueprints |
| Data | PostgreSQL, SQLAlchemy 2, Flask-SQLAlchemy, Flask-Migrate, psycopg 3 |
| Login and forms | Flask-Login, Flask-WTF (CSRF), argon2-cffi |
| Rate limits | Flask-Limiter |
| Pages | Jinja templates, plain CSS with custom properties, vanilla JavaScript modules |
| Dragging | SortableJS, stored in the repository rather than loaded from a CDN |
| Icons | Lucide SVGs, only the ones used, stored in the repository |
| Files | S3-compatible storage through boto3: DigitalOcean Spaces in production, a local folder in development |
| Server | Gunicorn |
| Tests | pytest, Playwright for browser tests, Ruff for linting |

Do not add a JavaScript framework, a Node build step, Redis or Celery. PostgreSQL handles the locking and scheduling this app needs.

Pin exact dependency versions in `requirements.txt` and `requirements-dev.txt`. Check the current compatible releases when you begin.

PostgreSQL is required in tests as well. The locking rules depend on it, so do not test on SQLite.

## 3. Roles and permissions

There are two roles, `admin` and `member`. There is one company per installation, and no public sign-up. **[A1]** Admins manage tasks and are not assigned to them.

| Action | Admin | Assigned member, working | Assigned member, not working | Member not assigned |
|---|---|---|---|---|
| See the task | Yes | Yes | Yes | No, returns 404 |
| Create, edit, archive a task | Yes | No | No | No |
| Change assignees | Yes | No | No | No |
| Start | No | Already started | Only when section 4 allows it | No |
| Tick checklist items | Yes | Yes | No | No |
| Comment | Yes | Yes | Only when nobody is working on it **[A2]** | No |
| Upload a file | Yes | Yes | No | No |
| Hand over or complete | See admin actions, 4.7 | Yes | No | No |
| Manage people, shifts, boards, labels | Yes | No | No | No |

Permission rules:

- Enforce every rule on the server. Hiding a button is not enough.
- Unassigned members get **404**, not 403, so a task's existence is not revealed. This covers tasks, comments, files, search results, counts and notifications.
- A member sees a board only if it has at least one task assigned to them.
- An assignee who is locked out gets **409** with the name of the current worker.
- Keep the checks in one module, `app/services/permissions.py`, and use one query helper, `visible_tasks(user)`, everywhere tasks are listed.

## 4. Task rules and shift handover

### 4.1 Statuses

| Status | Column | Meaning |
|---|---|---|
| `todo` | To do | Nobody has started |
| `in_progress` | In progress | One worker holds the task and it is locked for others |
| `waiting` | Handover | Stopped, and ready for another assignee |
| `paused` | Handover, with a Paused badge | Stopped, and there is no other assignee |
| `done` | Done | Completed |

**[A3]** Columns are fixed because they represent the lock. Every board has the same four.

### 4.2 Allowed changes

| From | Action | Who | To |
|---|---|---|---|
| `todo` | Start | Any assignee | `in_progress` |
| `in_progress` | Hand over to a named assignee, note required | Worker | `waiting`, reserved for that person |
| `in_progress` | Stop, note required, sole assignee | Worker | `paused` |
| `in_progress` | Logout or shift end, other assignees exist | System | `waiting`, open to all of them |
| `in_progress` | Logout or shift end, sole assignee | System | `paused` |
| `in_progress` | Complete | Worker or admin | `done` |
| `in_progress` | Release | Admin | `waiting`, or `paused` if sole assignee |
| `in_progress` | Reassign to a named assignee | Admin | `waiting`, reserved for that person |
| `waiting` | Start | Reserved person, or any assignee if open (previous worker: see 4.10) | `in_progress` |
| `waiting` | Open to everyone | Admin | `waiting`, not reserved |
| `paused` | Resume | The sole assignee | `in_progress` |
| `paused` | Add another assignee | Admin | `waiting`, open |
| `done` | Reopen | Admin | `todo` |

Reject every other change with 409. There is no direct status field in the edit form or API.

### 4.3 Starting

1. In one transaction, lock the task row with `SELECT ... FOR UPDATE`.
2. Check that the member is an active assignee, the status allows a start, and any reservation is for them.
3. Create the work session and calculate `auto_handover_at` (section 4.6).
4. Set the status to `in_progress` and clear the reservation.
5. Add a history event and notify the other assignees.

If two members press Start together, exactly one succeeds. The other gets 409 and sees "Maria started this task a moment ago." A partial unique index also guarantees one open work session per task.

**[A4]** A member can work on several tasks at once.

### 4.4 Handing over deliberately

The dialog asks for:

- **What is done** (required)
- **What is not done** (required)
- **Hand over to** (required when other assignees exist): active assignees other than the worker, each marked "On shift" or "Off shift"

Whitespace does not count as an answer. Both notes accept 1 to 4,000 characters.

The chosen person is notified and is the only member who can start the task. Other assignees see "Reserved for Daniel". An admin can open it to everyone if that person is unavailable.

The dialog autosaves a draft on the work session one second after typing stops. The worker can also open "Prepare handover note" at any time and write it early.

### 4.5 Logging out

1. Pressing Log out with no open work sessions logs the member out immediately.
2. With open sessions, show a "Before you go" page listing each task with the two note fields, filled from any draft.
3. **Save notes and log out** requires both fields for every listed task.
4. **Log out without notes** is always available. It never traps the member in the app.
5. Both choices end every open session for that member and log them out in one transaction. If the transaction fails, they stay logged in and see an error.

An automatic handover is open to all remaining assignees. The first to start takes it.

**[A5]** Logging out ends the member's login on all their devices, so a task cannot stay active on a forgotten tablet.

### 4.6 Shift end

Closing the browser is not a logout. The task stays with the worker until the shift ends, then hands over automatically.

Calculate `auto_handover_at` when work starts, in the member's own time zone, and store it in UTC:

- Inside a shift: the end of that shift. Treat back-to-back shifts as one.
- **[A6]** Outside a shift: work is allowed for up to 4 hours (`OFF_SHIFT_LIMIT_HOURS`). If a shift begins within that time, use the end of that shift.

Requirements:

- A shift whose end time is earlier than or equal to its start time finishes the next day.
- Use `zoneinfo`, so daylight-saving changes are handled correctly.
- Recalculate open sessions when an admin edits that member's shifts or time zone.
- **[A7]** Notify the worker 15 minutes before the end with a link to write the note.
- A session expiring while the background worker is down MUST be processed when it returns. Also check for expiry before any read, start or edit of that task, so the lock is never stale.

### 4.7 Admin actions

- **Release:** end the current session and open the task to the remaining assignees.
- **Reassign:** choose an assignee and reserve the task for them. Adding a new person as an assignee can happen in the same dialog.
- **Remove the current worker as an assignee**, or **deactivate their account:** release their open tasks first, then remove them. Both happen in one transaction.
- Removing a person who holds a reservation opens the task to everyone left.
- A task always has at least one active assignee. Block removing the last one from a task that is not done. When deactivating a sole assignee, ask the admin to choose a replacement first.
- Completing a task as an admin ends the open session without a handover note.

### 4.8 The handover note

Every end of a session except completion creates exactly one `handover_notes` row.

| Situation | Note |
|---|---|
| Worker completed the form | Their text |
| Automatic or admin action, and the draft has both fields | The draft, marked "Saved before leaving" |
| Automatic or admin action, and either field is empty | System note, plus any partial text |

System note text:

> {Name} {logged out / ended their shift / was released from this task} without leaving a handover note. Please contact them before continuing.
> Email: {email}
> WhatsApp: {number}

- Store the reason, name, email and WhatsApp number as separate columns copied at that moment, so the note stays accurate if the profile changes.
- Show the email as a `mailto:` link and WhatsApp as `https://wa.me/{digits only}`.
- Only admins and that task's assignees can see these contact details.
- Show the newest note at the top of the task until the next person starts, and keep all notes in the task history.

### 4.9 Sole assignee

The task becomes `paused`, stays with that member, and all active admins are notified. The member can resume it on their next shift. If the member left no note, the system note is still recorded for the admin.

### 4.10 Previous worker

**[A8]** After an automatic handover, "remaining assignees" means everyone except the person who just left. Only they are notified. If nobody has taken the task by the time the previous worker is next on shift, that person may start it again. Until then the server rejects their start with 409, unless an admin reserves the task for them or they are now the only assignee.

### 4.11 One implementation

Put every transition in `app/services/handover.py`. Web routes, the logout page, admin actions and the background worker all call it. No other code changes `tasks.status` or closes a work session.

Suggested functions:

```python
start_task(task_id, member_id, now)
hand_over(task_id, member_id, to_member_id, done, not_done, now)
stop_as_sole_assignee(task_id, member_id, done, not_done, now)
complete_task(task_id, actor_id, now)
release_task(task_id, admin_id, to_member_id, now)
end_sessions_for_logout(member_id, notes_by_task, now)
expire_due_sessions(now, limit=50)
```

Pass `now` in so tests control time. When locking several tasks, lock them in ascending id order to avoid deadlocks.

## 5. Data model

Use `BIGINT` identity keys, `TIMESTAMPTZ` in UTC, and foreign keys on every relationship. Every table has `created_at`. Editable tables have `updated_at`.

**users**: `name`, `email` (unique, lower case), `whatsapp` (E.164, such as `+15550100123`), `password_hash` (nullable until the invite is accepted), `role`, `timezone` (IANA name), `theme` (`light`, `dark`, `auto`, default `auto`), `avatar_key`, `is_active`, `auth_version` (integer), `last_seen_at`

- Name, email, WhatsApp and time zone are required for every person.
- Increase `auth_version` on logout, password change and deactivation. Store it in the login session and reject any mismatch.

**user_tokens**: `user_id`, `kind` (`invite`, `reset`), `token_hash` (unique), `expires_at`, `used_at`

**shifts**: `user_id`, `weekday` (0 is Monday), `start_time`, `end_time`

- Each member needs at least one shift. A day can have more than one. Reject overlaps, including overnight ones.

**boards**: `name`, `description`, `archived_at`, `created_by`

**labels**: `name` (unique), `color` (one of the palette names in 8.3)

**tasks**: `board_id`, `title` (1 to 200), `description` (up to 10,000), `priority` (`low`, `normal`, `high`, `urgent`), `due_date` (nullable date), `status`, `position` (numeric), `reserved_for_id` (nullable), `completed_at`, `completed_by_id`, `archived_at`, `created_by`, `version` (integer)

- Check: `reserved_for_id` is null unless status is `waiting`.
- Indexes: `(board_id, status, position)`, `due_date`.

**task_assignees**: `task_id`, `user_id`, `assigned_by`. Primary key `(task_id, user_id)`, plus an index on `user_id`.

**task_labels**: `task_id`, `label_id`

**checklist_items**: `task_id`, `text` (1 to 300), `is_done`, `done_by_id`, `done_at`, `position`

**work_sessions**: `task_id`, `user_id`, `started_at`, `auto_handover_at`, `reminded_at`, `ended_at`, `end_reason` (`handed_over`, `stopped`, `logout`, `shift_end`, `admin_release`, `completed`), `draft_done`, `draft_not_done`

- Partial unique index: `UNIQUE (task_id) WHERE ended_at IS NULL`.
- Partial index: `(auto_handover_at) WHERE ended_at IS NULL`.

**handover_notes**: `task_id`, `work_session_id` (unique), `from_user_id`, `to_user_id` (nullable), `kind` (`written`, `draft`, `system`), `reason`, `done_text`, `not_done_text`, `contact_name`, `contact_email`, `contact_whatsapp`

**comments**: `task_id`, `user_id`, `parent_id` (nullable, the comment it answers), `body` (1 to 4,000), `edited_at`, `deleted_at`

**comment_likes**: `comment_id`, `user_id`, together the primary key

**attachments**: `task_id`, `uploaded_by`, `storage_key` (unique), `filename`, `content_type`, `size_bytes`, `deleted_at`

**notifications**: `user_id`, `task_id`, `kind`, `data` (JSONB), `read_at`, `dedupe_key` (unique, nullable)

**task_events**: `task_id`, `actor_id` (null means system), `kind`, `data` (JSONB). Append only, and never edited.

## 6. Routes

Pages return HTML. Routes under `/api` return JSON and need a CSRF token in the `X-CSRFToken` header for every change.

**Pages**

| Method and path | Purpose |
|---|---|
| `GET, POST /login` | Log in |
| `GET, POST /logout` | "Before you go" page, then log out |
| `GET, POST /invite/<token>`, `/reset/<token>` | Set a password |
| `GET /` | Dashboard |
| `GET /boards`, `/boards/<id>` | Boards. `?view=board`, `list` or `grid` |
| `GET /tasks/<id>` | Full-page task, for links and phones |
| `GET /handovers` | Handover notes |
| `GET /notifications` | Notifications |
| `GET, POST /settings/profile` | Own profile, password, theme |
| `GET /settings/people`, `/settings/labels` | Admin only |
| `GET /help` | Short guide to the rules |
| `GET /healthz`, `/readyz` | Process is alive, database is reachable |

**JSON**

| Method and path | Purpose |
|---|---|
| `GET /api/boards/<id>/tasks` | Visible tasks. Filters: `q`, `label`, `assignee`, `priority`, `due`, `sort` |
| `POST /api/tasks`, `PATCH /api/tasks/<id>` | Admin creates or edits |
| `POST /api/tasks/<id>/archive`, `/restore`, `/reopen` | Admin |
| `PUT /api/tasks/<id>/assignees` | Admin replaces the assignee list |
| `POST /api/tasks/<id>/start` | Start or resume |
| `PUT /api/tasks/<id>/handover-draft` | Autosave the draft |
| `POST /api/tasks/<id>/handover` | `done`, `not_done`, `to_member_id` |
| `POST /api/tasks/<id>/complete` | Complete |
| `POST /api/tasks/<id>/release` | Admin. Optional `to_member_id` |
| `POST /api/tasks/<id>/open-to-all` | Admin clears a reservation |
| `POST /api/tasks/<id>/move` | Admin reorders within a column |
| `POST, PATCH, DELETE` for checklist items, comments | As section 3 allows |
| `PUT, DELETE /api/comments/<id>/like` | Like a comment or take it back. Whoever may comment |
| `POST /api/tasks/<id>/attachments`, `GET /attachments/<id>`, `DELETE /api/attachments/<id>` | Files |
| `GET /api/updates?since=<cursor>` | Live updates and unread count |
| `POST /api/notifications/read` | Mark read |

Error format:

```json
{"error": {"code": "task_locked", "message": "Maria is working on this task.", "fields": {}}}
```

Use 400 for bad input, 401 when logged out, 403 for an admin-only action, 404 when not visible, 409 for a rule conflict and 429 for a rate limit. Task edits send `version`. A stale version returns 409 with the current task and never overwrites silently.

## 7. Screens

### 7.1 Frame

`docs/BOARD_DESIGN.md` holds the measurements and is the authority on how the
frame looks. See D115 to D121 in `docs/DECISIONS.md`.

- **Top bar, 56 px:** a menu button, the Astra logo, the workspace name with the board picker, search with a Ctrl F (⌘ F on a Mac) hint that focuses it, Day/Night/Auto, a **Create** button named Create New Task, notifications with an unread count, and the profile menu. Admins only for Create; members never see it.
- **Menu:** opens over the page with Dashboard, Notifications with an unread count, Handovers and Tasks. A divider, then Settings as a collapsible group (User settings, and People for admins) remembered per person, then Help. The active item is a filled `--primary` pill.
- **Board tabs, 36 px:** one tab for each board the person can open, and for admins a button for a new board.
- **Content:** on `--bg`, except the board, which sits on the backdrop.
- **Under 640 px:** a bottom bar with four items and More, which opens the menu, and search behind an icon.

### 7.2 Dashboard

- **Member:** tasks they are working on, tasks ready for them to pick up, tasks due soon, and their shift today with its end time.
- **Admin:** who is working on what right now, handovers nobody has picked up, paused tasks, overdue tasks, and members on shift.

Every item opens its task. Do not add charts in version 1.

### 7.3 Board

`docs/BOARD_DESIGN.md` holds the measurements. The screen starts with a
toolbar: the board's name and description, round buttons that switch between
**Kanban**, **List** and **Grid**, sort, a link to the handovers, and the
people on the board. The last view is remembered per person; the stored value
for Kanban is still `board`. Admins also get the board's options and a button
to add a person.

- **Kanban:** four columns (To do, In progress, Handover, Done) that share the width and are never narrower than 280 px. A heading carries the name and the count, with the count in words for a screen reader: "3 open tasks", "1 open task", "2 completed tasks", and nothing when the column is empty. Admins get an **Add a task** button in the heading of **To do** only, because every task starts there. A column is as tall as its cards, up to the height the window leaves; beyond that its card list scrolls on its own while the heading stays put. On a phone, one column at a time at about 88 % of the width, swiped sideways; the page itself never scrolls sideways.
- **List:** a table with title, status, assignees, priority, due date and current worker, inside one rounded panel.
- **Grid:** the same cards in a responsive grid of at least 320 px columns.

**Card:** up to three label chips at the left and then "+N", with a three-dot menu at the far right offering only what this person may do; the title in two lines at most; one row with the due date, files, checklist and comments, each left out when it does not exist; then up to three overlapping avatars and "+N" at the left, with one status at the right where relevant:

- "Maria is working on this" with a lock icon
- "Ready for you"
- "Reserved for Daniel"
- "Paused, no other assignee"

A locked card stays readable, uses a muted surface, and cannot be dragged. Overdue dates use the danger color and the word "Overdue".

**Dragging is a shortcut for an action:**

| Member drags | Result |
|---|---|
| To do or Handover to In progress | Starts the task |
| In progress to Handover | Opens the handover dialog. Cancel returns the card |
| In progress to Done | Completes the task after confirmation |
| Anything else | Not allowed, card returns with a short reason |

Admins can drag to reorder within a column, from In progress to Handover (opens Release) and to Done (completes). Every drag action MUST also be available as a button in the task panel, for keyboard and phone use.

### 7.4 Task panel

Opens as a window in the middle of the board, 1160 px wide, and full screen on phones. The page behind dims. Escape, a close button and pressing the dimmed page dismiss it, focus returns to the card, and the URL changes so it can be shared. Pressing outside never throws away a comment being written.

In order:

1. Title, with the status under it and the main action at the right: Start, Hand over, Complete, Resume, or an explanation of the lock. The status opens a menu with an admin's other moves (Release, Complete, Open to everyone, Reopen), or says how the task moves on. Beside the actions: copy the link, and open as a page
2. Latest handover note, if relevant, with contact buttons for a system note
3. Assignees, showing the current worker, then labels, due date and priority, a card for each. An admin changes them in place
4. Three tabs: Details, which shows the description, the files and the checklist; Attachments; and Checklist with its progress and a way to hide what is done
5. A tip on what to do next, when there is one, that can be hidden for good
6. At the right on a wide screen, two tabs. Comments: a box to write in, then the comments, newest first. Each can be liked and answered, and answers sit once under the comment they belong to. Activity: the history

Locked-out assignees see the same content with inputs removed, and this message: "Maria is working on this task. You can start it once it is handed over."

### 7.5 New or edit task (admin)

Title, board, description, assignees (required, searchable, more than one allowed), labels, priority, due date, checklist and files. The assignee picker shows each person's shift status.

### 7.6 Handovers

A feed of handover notes the person is allowed to see, newest first, with filters for "Waiting for pickup" and "System notes". Each shows the task, who left it, who it is for, what is done and what is not.

### 7.7 People (admin)

List, add, edit, deactivate. The form requires name, email, WhatsApp number with country code, role, time zone, and at least one weekly shift for members.

**[A9]** Version 1 does not send email. Adding a person creates a one-time invite link that the admin copies and sends, for example on WhatsApp. Password resets work the same way. Invites expire after 7 days and resets after 1 hour.

### 7.8 States to design

Every screen needs loading, empty, error and offline states. Examples:

- Member with no tasks: "No tasks assigned to you yet. New ones appear here."
- Empty Handover column: "Nothing waiting for pickup."
- Offline: "You're offline. Changes can't be saved right now." Disable actions, and keep any typed text.

## 8. Brand and visual design

### 8.1 Logo

The app name in the interface is **Astra Tasks [A10]**. The company name is Astra Results Marketing.

| File | Use |
|---|---|
| `astra-logo-night.png` | Original with white lettering, for dark surfaces |
| `astra-logo-day.png` | Same logo with navy lettering, for light surfaces |

Put both in `app/static/brand/`. They are 213 by 87 px, so show them no wider than 107 px on high-density screens until a larger PNG or SVG replaces them. Do not redraw, stretch or recolor the star. Crop the star from the supplied file for the favicon.

### 8.2 Color

The navy and gold come from the logo. Navy leads in day mode and gold leads at night. Gold is never used for text on white because it is unreadable there.

```css
:root {
  --bg: #F6F6F3;        --surface: #FFFFFF;   --surface-2: #EEEEE9;
  --text: #000326;      --muted: #565B73;     --border: #DCDCD4;
  --primary: #000326;   --on-primary: #FFFFFF;
  --accent: #FFC627;    --on-accent: #000326;
  --focus: #2F4BD8;     --danger: #B42318;    --success: #176B45;
}
[data-theme="dark"] {
  --bg: #070A1F;        --surface: #10142E;   --surface-2: #1A1F3D;
  --text: #F4F4F0;      --muted: #A9AEC6;     --border: #2B3154;
  --primary: #FFC627;   --on-primary: #000326;
  --accent: #FFC627;    --on-accent: #000326;
  --focus: #9DB0FF;     --danger: #FF9A8F;    --success: #7BD6A6;
}
```

Reserve gold in day mode for things needing attention: "Ready for you", unread counts and the current worker's card.

### 8.3 Labels

Offer eight named colors: slate, blue, teal, green, olive, orange, red, plum. Define a background and text pair for each theme with at least 4.5:1 contrast. Labels always show their text.

### 8.4 Type, spacing and shape

- Archivo semibold for headings and card titles, Poppins for everything else, both self-hosted as WOFF2 with their licenses, falling back to `system-ui, sans-serif`.
- Page title 24 px, section title 18 px, card title 16 px semibold, body 15 px, small text 13 px minimum.
- Spacing in multiples of 4 px. Corners: 8 px for controls, 12 px for cards, 16 px for panels.
- One soft shadow, for the panel, menus and a card being dragged. Other surfaces use a border.
- Motion of 150 to 200 ms, turned off under `prefers-reduced-motion`.

### 8.5 Day, night and auto

- Three choices: **Day**, **Night**, **Auto**. Auto follows the device setting and changes with it, without a reload.
- Save the choice on the profile and in a cookie so the login page matches.
- Set the theme before the first paint with a small script in `<head>`, so there is no flash of the wrong theme.
- Swap the logo and set `color-scheme` with the theme.

### 8.6 Accessibility

Meet WCAG 2.2 AA. Everything works by keyboard, focus is always visible, controls are at least 44 px on touch screens, dialogs trap and restore focus, status is never shown by color alone, and updates are announced through a polite live region.

## 9. Notifications and live updates

| Event | Who is notified |
|---|---|
| Task assigned | The new assignee |
| Task started | Other assignees |
| Handed over to a person | That person |
| Automatic handover | All remaining assignees and all admins |
| Task paused, sole assignee | All admins |
| Released or reassigned | Previous worker and the people who can now start |
| Shift ends in 15 minutes | Worker |
| Comment added | Current worker, admins and the person being answered, except the author |
| Task completed | Admins and other assignees |

- Create notifications in the same transaction as the event.
- Give repeatable events a `dedupe_key` so a retry cannot create a duplicate.
- The browser calls `/api/updates` every 10 seconds while the tab is visible and immediately when it becomes visible again. No WebSockets in version 1.
- A live update must never replace text the person is typing.

## 10. Background worker

Run `flask --app wsgi worker` as a separate process. Every 30 seconds it:

1. Selects open sessions where `auto_handover_at <= now()`, up to 50 at a time.
2. For each one, opens a transaction, locks the task and then the session, checks it is still due, and calls the shared handover function.
3. Sends the 15-minute reminders and sets `reminded_at`.
4. Logs how many sessions were processed.

Requirements:

- Two copies may overlap during a deployment. Use `FOR UPDATE SKIP LOCKED` on the task row, and make every step safe to repeat.
- One failed task is logged and skipped, and does not stop the rest.
- Record the scheduled shift end as `ended_at`, not the later processing time.
- On `SIGTERM`, finish the current transaction and exit.
- Do not start this loop inside the Gunicorn process.

## 11. File attachments

App Platform's disk is erased on every deployment, so files MUST go to Spaces in production.

- Limit: 25 MB per file and 20 files per task. **[A11]**
- Allow common images, PDF, Office files, text, CSV and ZIP. Check the actual content type as well as the extension. Reject SVG and HTML.
- Keep the bucket private. Use random storage keys that do not contain the filename.
- `GET /attachments/<id>` checks permission, then redirects to a signed link lasting 5 minutes with a download disposition.
- Deleting a file marks it deleted, then the background worker removes the stored object.
- Put storage behind one interface with `SpacesStorage` and `LocalStorage` versions.

## 12. Security

- Hash passwords with Argon2id. Minimum 12 characters, and reject common passwords.
- Session cookies: `Secure`, `HttpOnly`, `SameSite=Lax`. Logins last up to 14 days.
- CSRF protection on every change, including login and logout. Logout is a POST.
- Limit login attempts by IP and by account. Store counts in PostgreSQL, or accept per-process limits and record that choice in `docs/DECISIONS.md`.
- Use the same login error whether or not the email exists.
- Store only hashes of invite and reset tokens. Tokens work once.
- Escape all user text. Descriptions and comments are plain text with line breaks and safe links.
- Send a Content Security Policy that uses nonces, plus HSTS, `nosniff`, a strict referrer policy and `frame-ancestors 'none'`.
- Trust proxy headers only for the number of proxies actually in front of the app. Check this on the deployed app.
- Never log passwords, tokens, WhatsApp numbers or handover text.
- Prevent removing or demoting the last active admin.
- Keep secrets out of Git. Commit `.env.example` with empty values.

## 13. Project structure and commands

```text
astra-tasks/
  CLAUDE.md
  README.md
  .python-version
  requirements.txt
  requirements-dev.txt
  wsgi.py
  gunicorn.conf.py
  docker-compose.yml          # local PostgreSQL only
  .env.example
  .do/app.yaml
  .github/workflows/ci.yml
  app/
    __init__.py               # create_app()
    config.py  extensions.py  models.py  cli.py
    auth/  boards/  tasks/  people/  notifications/  api/
    services/
      handover.py  permissions.py  shifts.py  notifications.py  storage.py
    templates/
    static/brand/  static/css/  static/js/  static/icons/  static/fonts/
  migrations/
  tests/unit/  tests/integration/  tests/browser/
  docs/BUILD_SPEC.md  docs/DECISIONS.md  docs/DEPLOY.md
```

Commands that MUST work:

```bash
docker compose up -d db
python -m pip install -r requirements-dev.txt
flask --app wsgi db upgrade
flask --app wsgi create-admin       # prompts, never takes a password argument
flask --app wsgi seed-demo          # refuses to run in production
flask --app wsgi run --debug
flask --app wsgi worker
pytest
ruff check .
```

Environment variables: `APP_ENV`, `SECRET_KEY`, `DATABASE_URL`, `APP_BASE_URL`, `STORAGE_BACKEND`, `SPACES_REGION`, `SPACES_ENDPOINT`, `SPACES_BUCKET`, `SPACES_KEY`, `SPACES_SECRET`, `OFF_SHIFT_LIMIT_HOURS`. In production, refuse to start if a required one is missing.

Create `CLAUDE.md` with this content, and extend it as the project grows:

```markdown
# Astra Tasks
- Read docs/BUILD_SPEC.md before changing behavior. Section 4 is the authority on task rules.
- Only app/services/handover.py may change a task's status or close a work session.
- List tasks through visible_tasks(user). Unassigned members get 404.
- Pass `now` into time-based functions. Store UTC and display in the user's time zone.
- Tests need PostgreSQL. Run pytest and ruff check . before each commit.
- Never edit a migration that has been merged. Add a new one.
- Record choices the spec does not cover in docs/DECISIONS.md.
```

## 14. Tests

Write the tests for section 4 before its implementation. These cases are required:

**Visibility and permissions**
1. An unassigned member gets 404 for a task, its files and its comments, and never sees it in search, counts or updates.
2. A member cannot create, edit, assign or archive a task through the API.
3. A locked-out assignee can read the task, and every attempt to change it returns 409.

**Starting**

4. Two simultaneous starts on separate database connections give one success and one 409.
5. Only the reserved person can start a reserved task.

**Handover**

6. A handover missing either note, or containing only spaces, is rejected and the task stays in progress.
7. A task cannot be handed to someone the admin did not assign.
8. Logging out with notes stores them, and hands over every open task.
9. Logging out without notes creates the system note with the correct email and WhatsApp link.
10. A complete draft is used when the member forgets. A partial draft is included in the system note.
11. With three assignees, an automatic handover is open to the other two, and the first to start takes it.
12. With one assignee, the task pauses, stays with them and notifies the admins.
13. Changing a profile later does not change contact details in an old note.
14. If one task fails during logout, nothing changes and the member stays logged in.

**Shifts**

15. A shift from 22:00 to 06:00 ends the next morning.
16. Shifts are correct across both daylight-saving changes.
17. Closing the browser does nothing until the shift ends. The background worker then hands over.
18. Two background workers running together create one note and one set of notifications.
19. After an outage, overdue sessions are processed, and `ended_at` equals the shift end.
20. An expired lock is cleared when someone opens the task, even with the background worker stopped.
21. Editing a shift updates the member's open sessions.

**Admin**

22. Release, reassign, removing the worker and deactivating a member each leave a valid status and one note.
23. The last active admin cannot be removed. The previous worker cannot retake an automatically handed-over task until their next shift.

**Browser tests**

24. The full story: an admin assigns two members, the first starts, the second sees it locked, the first hands over with a note, and the second finishes.
25. The same actions using only the keyboard.
26. Day, Night and Auto, including no flash on load and the correct logo.
27. Layout at 375, 768 and 1440 px with no sideways page scroll.

CI runs Ruff, all tests against a PostgreSQL service, a migration from an empty database, and a check that models and migrations match.

## 15. Deployment on DigitalOcean App Platform

Checked against DigitalOcean's documentation on 29 December 2026. Check again before the first deployment, since plans and options change.

**What runs**

| Component | Type | Job |
|---|---|---|
| `web` | Service | Flask through Gunicorn |
| `handover` | Worker | Section 10 |
| `migrate` | Job, `PRE_DEPLOY` | Database migrations before each release |
| `db` | Managed PostgreSQL | All data |
| Spaces bucket | Separate product | Files |

Starting point for `.do/app.yaml`. Replace the values in capitals:

```yaml
name: astra-tasks
region: REGION
envs:
  - {key: APP_ENV, value: production, scope: RUN_TIME}
  - {key: DATABASE_URL, value: "${db.DATABASE_URL}", scope: RUN_TIME}
  - {key: APP_BASE_URL, value: "${APP_URL}", scope: RUN_TIME}
  - {key: STORAGE_BACKEND, value: spaces, scope: RUN_TIME}
  - {key: SPACES_REGION, value: SPACES_REGION, scope: RUN_TIME}
  - {key: SPACES_ENDPOINT, value: SPACES_ENDPOINT, scope: RUN_TIME}
  - {key: SPACES_BUCKET, value: SPACES_BUCKET, scope: RUN_TIME}
  - {key: OFF_SHIFT_LIMIT_HOURS, value: "4", scope: RUN_TIME}
  # Add SECRET_KEY, SPACES_KEY and SPACES_SECRET in the control panel as encrypted values.
services:
  - name: web
    github: {repo: OWNER/REPO, branch: main, deploy_on_push: true}
    environment_slug: python
    run_command: gunicorn --worker-tmp-dir /dev/shm --config gunicorn.conf.py wsgi:app
    http_port: 8080
    instance_size_slug: apps-s-1vcpu-1gb
    instance_count: 1
    health_check: {http_path: /readyz, initial_delay_seconds: 10}
workers:
  - name: handover
    github: {repo: OWNER/REPO, branch: main, deploy_on_push: true}
    environment_slug: python
    run_command: flask --app wsgi worker
    instance_size_slug: apps-s-1vcpu-1gb
    instance_count: 1
    termination: {grace_period_seconds: 60}
jobs:
  - name: migrate
    kind: PRE_DEPLOY
    github: {repo: OWNER/REPO, branch: main, deploy_on_push: true}
    environment_slug: python
    run_command: flask --app wsgi db upgrade
    instance_size_slug: apps-s-1vcpu-1gb
    instance_count: 1
databases:
  - name: db
    engine: PG
    production: true
    cluster_name: CLUSTER_NAME
    db_name: DB_NAME
    db_user: DB_USER
alerts:
  - rule: DEPLOYMENT_FAILED
  - rule: DOMAIN_FAILED
```

**Platform facts this design relies on**

- The local disk is temporary and limited to 4 GiB, and volumes are not supported. Store nothing permanent there.
- Gunicorn needs `--worker-tmp-dir /dev/shm`.
- A production database entry needs the name of an existing cluster. Use a managed database for live data, not a development database.
- The database may not be reachable during the build, so never migrate in the build command.
- `deploy_on_push` deploys every push to `main` and does not wait for GitHub's tests. Protect `main` so changes merge only after CI passes.

**Details to handle**

- Convert a `postgres://` or `postgresql://` address to `postgresql+psycopg://` and keep its SSL settings.
- Keep the SQLAlchemy pool small (5, with 5 overflow, `pool_pre_ping` on) so all processes fit the database's connection limit.
- Make sure the database user can create tables in its schema.
- Old and new code overlap during a release. Add columns first, and remove old ones in a later release.
- If email is added later, use a provider's HTTPS API instead of SMTP.

**First deployment, for `docs/DEPLOY.md`**

1. Create a private GitHub repository, push the code and protect `main`.
2. Create the PostgreSQL cluster, database and user, in the region closest to the team.
3. Create a private Spaces bucket and an access key limited to it.
4. Connect GitHub to DigitalOcean, then create the app from `.do/app.yaml`.
5. Add the three secret values and deploy.
6. Allow the app as a trusted source on the database.
7. Open the `web` console and run `flask --app wsgi create-admin`.
8. Add the custom domain and update `APP_BASE_URL`.
9. Test logout handover, a short test shift, a file upload after a redeploy, and both themes.
10. Confirm database backups are on, and practice restoring one.

To undo a bad release, use App Platform's rollback. It does not undo database migrations.

## 16. Build order

Finish each step, including its tests, before the next. Commit at the end of each one.

| Step | Build | Finished when |
|---|---|---|
| 1 | Project, configuration, database, CI, health checks | A clean checkout runs and CI passes |
| 2 | Design tokens, frame, logo, three theme modes | Test 26 passes |
| 3 | Login, invites, people, shifts, first admin | An invited member can log in |
| 4 | Boards, tasks, assignees, labels, permissions | Tests 1 and 2 pass |
| 5 | Handover service: start, lock, hand over, complete, admin actions | Tests 3 to 7, 10 to 13, 22 and 23 pass |
| 6 | Logout page and background worker | Tests 8, 9 and 14 to 21 pass |
| 7 | Board, List and Grid views, task panel, dragging | Tests 24 and 25 pass |
| 8 | Checklists, comments, files, notifications, live updates | Sections 9 and 11 work end to end |
| 9 | Dashboard, handover feed, search, sort, help | Every screen in section 7 exists with all its states |
| 10 | Accessibility, phone layout, security review | Test 27 and section 12 are verified |
| 11 | Deployment files and guide | A deployment to App Platform succeeds |

**Version 1 is complete when** all 27 tests pass, every MUST is met, and an admin and two members have carried out a real handover on the deployed app.

## 17. Assumptions

These fill gaps in the agreed requirements. The owner can change any of them.

| ID | Assumption |
|---|---|
| A1 | Admins manage tasks and are not assigned to them |
| A2 | Assignees can comment while nobody is working on the task. While someone is, they can only read |
| A3 | All boards share four fixed columns: To do, In progress, Handover, Done |
| A4 | A member can work on several tasks at once |
| A5 | Logging out logs the member out on all devices |
| A6 | Work outside a shift is allowed and hands over after 4 hours |
| A7 | Workers get a reminder 15 minutes before their shift ends |
| A8 | The previous worker can take the task back on their next shift if nobody else has |
| A9 | Invites and password resets use links the admin sends. The app sends no email |
| A10 | The app is called "Astra Tasks" |
| A11 | Files are limited to 25 MB each and 20 per task |

PostgreSQL, the background worker, and the navy and gold palette were proposed to the owner, who has not objected.

## 18. Outside version 1

Custom columns, automatic email or WhatsApp messages, calendar view, integrations, holiday and leave schedules, time reports, several companies in one installation, native phone apps, and importing from other tools. Do not build these or leave half-finished controls for them.

## 19. How to start

1. Create an empty private repository and save this file as `docs/BUILD_SPEC.md`.
2. Put the two logo files in `app/static/brand/`.
3. Open Claude Code in the repository and paste:

```text
Read docs/BUILD_SPEC.md in full. Create CLAUDE.md from section 13, then build
the project in the order given in section 16. Write the required tests for each
step first, and do not move on until they pass. Record anything the spec does
not cover in docs/DECISIONS.md. After each step, commit and tell me what works,
what you tested and what is next. Ask me only when a choice would change the
rules in section 4. Do not deploy or create paid services without my approval.
```

## Sources

- [App specification reference](https://docs.digitalocean.com/products/app-platform/reference/app-spec/)
- [App Platform limits](https://docs.digitalocean.com/products/app-platform/details/limits/)
- [Python on App Platform](https://docs.digitalocean.com/products/app-platform/reference/buildpacks/python/)
- [Databases in App Platform](https://docs.digitalocean.com/products/app-platform/how-to/manage-databases/)
- [Storing data in App Platform](https://docs.digitalocean.com/products/app-platform/how-to/store-data/)
