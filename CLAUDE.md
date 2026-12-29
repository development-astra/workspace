# Astra Tasks
- Read docs/BUILD_SPEC.md before changing behavior. Section 4 is the authority on task rules.
- Only app/services/handover.py may change a task's status or close a work session.
- List tasks through visible_tasks(user). Unassigned members get 404.
- Pass `now` into time-based functions. Store UTC and display in the user's time zone.
- Tests need PostgreSQL. Run pytest and ruff check . before each commit.
- Never edit a migration that has been merged. Add a new one.
- Record choices the spec does not cover in docs/DECISIONS.md.
