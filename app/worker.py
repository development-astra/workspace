"""The background handover worker (specification section 10).

    Run `flask --app wsgi worker` as a separate process. Every 30 seconds
    it selects open sessions where `auto_handover_at <= now()`, up to 50 at
    a time ... sends the 15-minute reminders ... logs how many sessions
    were processed.

The rules it applies are not here: a session that has run out is handed over
by `app.services.handover`, the same function the logout page and the admin
actions call, because section 4.11 allows only one implementation. What
belongs here is the loop, and four pieces of care that a loop running
unattended at three in the morning needs:

* **One transaction per session.** Section 10 asks for a failed task to be
  logged and skipped without stopping the rest. A single transaction around
  the whole pass would lose fifty handovers to one bad row.
* **Two copies may overlap.** A deployment starts the new worker before the
  old one has gone. `expire_session` takes the task with `FOR UPDATE SKIP
  LOCKED` and the notifications carry deduplication keys, so the second copy
  quietly finds nothing to do rather than writing a second note.
* **The clock is passed in.** `now` is read once per pass and handed down,
  so a pass is a single consistent moment, and a test can choose it.
* **SIGTERM finishes the transaction.** The flag is checked between passes
  and between sessions, never in the middle of one.

Nothing here is started by Gunicorn. Section 10 is explicit that this is a
separate process, and `app/__init__.py` has no reference to it.
"""

from __future__ import annotations

import contextlib
import logging
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from app.extensions import db
from app.services import attachments, handover

log = logging.getLogger(__name__)

#: Section 10: every 30 seconds.
INTERVAL_SECONDS = 30

#: Section 10, step 1: up to 50 at a time.
BATCH = 50

#: The longest the loop ever sleeps before looking at the stop flag again.
SLICE_SECONDS = 1.0


@dataclass(frozen=True)
class Pass:
    """What one sweep did, for the log line and for the tests."""

    handed_over: int = 0
    reminded: int = 0
    swept: int = 0
    failed: int = 0

    @property
    def quiet(self) -> bool:
        return not (self.handed_over or self.reminded or self.swept or self.failed)


class Stopping:
    """A flag the signal handlers set and the loop reads.

    Deliberately not an `Event` with a wait: the loop must finish the
    transaction it is in before looking, and a flag makes that ordering
    obvious at every point it is checked.
    """

    def __init__(self) -> None:
        self._asked = False

    def __bool__(self) -> bool:
        return self._asked

    def stop(self, *_args) -> None:
        self._asked = True

    def listen(self) -> None:
        """Ask for the stop signals the platform has.

        SIGTERM is the one App Platform sends. SIGINT is Ctrl-C, and
        SIGBREAK is what Ctrl-Break sends on Windows, where its default
        action is to kill the process outright rather than run a handler.
        """
        for name in ("SIGTERM", "SIGINT", "SIGBREAK"):
            found = getattr(signal, name, None)
            if found is not None:
                # ValueError means this is not the main thread, where only
                # it may install handlers; the caller stops us another way.
                with contextlib.suppress(ValueError):
                    signal.signal(found, self.stop)


def utc_now() -> datetime:
    return datetime.now(UTC)


def run_once(*, now: datetime, limit: int = BATCH, stopping=None) -> Pass:
    """One sweep: the handovers that are due, then the reminders.

    Each session is committed on its own. A session that raises is rolled
    back, logged and left for the next pass, which is what section 10 means
    by logged and skipped.
    """
    handed_over = 0
    failed = 0

    for session_id in handover.due_session_ids(now=now, limit=limit):
        if stopping:
            break
        try:
            if handover.expire_session(session_id, now=now):
                db.session.commit()
                handed_over += 1
            else:
                # Somebody else had it, or it is no longer due.
                db.session.rollback()
        except Exception:
            db.session.rollback()
            failed += 1
            # The session id is enough to find it; section 12 forbids
            # putting handover text or contact details in a log.
            log.exception("handover failed for work session %s", session_id)

    reminded = 0
    try:
        reminded = handover.send_due_reminders(now=now, limit=limit)
        db.session.commit()
    except Exception:
        db.session.rollback()
        failed += 1
        log.exception("sending shift reminders failed")

    swept, sweep_failures = sweep_deleted_files(limit=limit, stopping=stopping)
    failed += sweep_failures

    return Pass(handed_over=handed_over, reminded=reminded, swept=swept, failed=failed)


def sweep_deleted_files(*, limit: int = BATCH, stopping=None) -> tuple[int, int]:
    """Section 11: "the background worker removes the stored object".

    One file per transaction, for the same reason as one session per
    transaction: a bucket that refuses one object must not strand the rest,
    and the row survives so the next pass tries again.
    """
    removed = 0
    failed = 0

    for attachment_id in attachments.deleted_ids(limit=limit):
        if stopping:
            break
        try:
            if attachments.purge(attachment_id):
                db.session.commit()
                removed += 1
            else:
                db.session.rollback()
        except Exception:
            db.session.rollback()
            failed += 1
            # The id alone: section 12 keeps filenames out of the log.
            log.exception("could not remove stored file for attachment %s", attachment_id)

    return removed, failed


def run_forever(
    *,
    interval: float = INTERVAL_SECONDS,
    limit: int = BATCH,
    stopping: Stopping | None = None,
    run: Callable[..., Pass] | None = None,
    clock: Callable[[], datetime] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> None:
    """Sweep until asked to stop.

    `run`, `clock` and `sleep` are arguments so the loop itself can be
    tested without a real thirty-second wait or a real signal.
    """
    stopping = stopping if stopping is not None else Stopping()
    run = run or run_once
    clock = clock or utc_now
    sleep = sleep or time.sleep

    log.info("handover worker started, sweeping every %ss", interval)

    while not stopping:
        try:
            result = run(now=clock(), limit=limit)
        except Exception:
            # A pass that dies must not take the worker with it: a stopped
            # worker means no task ever hands over again.
            db.session.rollback()
            log.exception("a worker pass failed; carrying on")
        else:
            if not result.quiet:
                log.info(
                    "handed over %s, reminded %s, swept %s, failed %s",
                    result.handed_over,
                    result.reminded,
                    result.swept,
                    result.failed,
                )

        if stopping:
            break
        _wait(interval, stopping, sleep)

    log.info("handover worker stopped")


def _wait(interval: float, stopping, sleep: Callable[[float], None]) -> None:
    """Sleep until the next sweep, in slices, watching for a stop.

    A single thirty-second sleep would be woken by SIGTERM and then, under
    PEP 475, go straight back to sleep for the rest of it. A deployment
    gives a process rather less than thirty seconds to go quietly, so the
    wait is cut into pieces and the flag is read between them.
    """
    remaining = interval
    while remaining > 0 and not stopping:
        slice_ = min(SLICE_SECONDS, remaining)
        sleep(slice_)
        remaining -= slice_
