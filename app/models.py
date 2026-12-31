"""Database models.

The whole of specification section 5 lives here, so there is one initial
migration and the schema never has to be reshaped by a later step
(see docs/DECISIONS.md, D3).

Conventions from section 5:
  * BIGINT identity primary keys
  * TIMESTAMPTZ, always stored in UTC
  * a foreign key on every relationship
  * created_at on every table, updated_at where rows are edited
"""

from __future__ import annotations

import enum
from datetime import date, datetime, time
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
)
from sqlalchemy import text as sa_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db

# --------------------------------------------------------------------------
# Enumerations
#
# Stored as short strings rather than PostgreSQL ENUM types: adding a value to
# a native enum needs a migration that cannot run inside a transaction, and
# section 15 warns that old and new code overlap during a release.
# --------------------------------------------------------------------------


class Role(enum.StrEnum):
    ADMIN = "admin"
    MEMBER = "member"


class Theme(enum.StrEnum):
    LIGHT = "light"
    DARK = "dark"
    AUTO = "auto"


class TokenKind(enum.StrEnum):
    INVITE = "invite"
    RESET = "reset"


class BoardView(enum.StrEnum):
    """Section 7.3: Board, List or Grid, remembered per person."""

    BOARD = "board"
    LIST = "list"
    GRID = "grid"


class TaskStatus(enum.StrEnum):
    """Specification section 4.1. The column a task appears in."""

    TODO = "todo"
    IN_PROGRESS = "in_progress"
    WAITING = "waiting"
    PAUSED = "paused"
    DONE = "done"


class Priority(enum.StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class EndReason(enum.StrEnum):
    """Why a work session ended (section 5, work_sessions)."""

    HANDED_OVER = "handed_over"
    STOPPED = "stopped"
    LOGOUT = "logout"
    SHIFT_END = "shift_end"
    ADMIN_RELEASE = "admin_release"
    COMPLETED = "completed"


class NoteKind(enum.StrEnum):
    """Section 4.8."""

    WRITTEN = "written"
    DRAFT = "draft"
    SYSTEM = "system"


class LabelColor(enum.StrEnum):
    """Section 8.3."""

    SLATE = "slate"
    BLUE = "blue"
    TEAL = "teal"
    GREEN = "green"
    OLIVE = "olive"
    ORANGE = "orange"
    RED = "red"
    PLUM = "plum"


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [member.value for member in enum_cls]


def _in_check(column: str, enum_cls: type[enum.Enum]) -> str:
    values = ", ".join(f"'{value}'" for value in _enum_values(enum_cls))
    return f"{column} IN ({values})"


# --------------------------------------------------------------------------
# Mixins
# --------------------------------------------------------------------------


class PrimaryKey:
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class EditedTimestamps(Timestamps):
    #: `clock_timestamp()` rather than `now()`, which in PostgreSQL is the
    #: time the *transaction* started. Section 9's live updates ask "what
    #: changed since this moment", so the stamp has to be the moment the row
    #: was written, not the moment its transaction opened.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.clock_timestamp(),
    )


# --------------------------------------------------------------------------
# People
# --------------------------------------------------------------------------


class User(PrimaryKey, EditedTimestamps, db.Model):
    __tablename__ = "users"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False, unique=True)
    whatsapp: Mapped[str] = mapped_column(String(20), nullable=False)
    password_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default=Role.MEMBER.value)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    theme: Mapped[str] = mapped_column(String(8), nullable=False, default=Theme.AUTO.value)
    # Section 7.3: "Remember the last choice per person."
    board_view: Mapped[str] = mapped_column(
        String(8), nullable=False, default=BoardView.BOARD.value, server_default="board"
    )
    avatar_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Section 5: bumped on logout, password change and deactivation. Stored in
    # the login session; a mismatch rejects the session (assumption A5).
    auth_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    shifts: Mapped[list[Shift]] = relationship(
        back_populates="user", cascade="all, delete-orphan", order_by="Shift.weekday"
    )
    tokens: Mapped[list[UserToken]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(_in_check("role", Role), name="ck_users_role"),
        CheckConstraint(_in_check("theme", Theme), name="ck_users_theme"),
        CheckConstraint(_in_check("board_view", BoardView), name="ck_users_board_view"),
        CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),
        # E.164: a plus sign, a non-zero first digit, then up to 14 more.
        CheckConstraint(r"whatsapp ~ '^\+[1-9][0-9]{1,14}$'", name="ck_users_whatsapp_e164"),
        Index("ix_users_is_active", "is_active"),
    )

    @property
    def is_admin(self) -> bool:
        return self.role == Role.ADMIN.value

    # Flask-Login interface. is_active above doubles as Flask-Login's flag,
    # which is what we want: a deactivated account cannot log in.
    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def is_anonymous(self) -> bool:
        return False

    def get_id(self) -> str:
        return str(self.id)

    def __repr__(self) -> str:
        return f"<User {self.id} {self.email}>"


class UserToken(PrimaryKey, Timestamps, db.Model):
    """One-time invite and reset tokens. Only the hash is stored (section 12)."""

    __tablename__ = "user_tokens"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship(back_populates="tokens")

    __table_args__ = (
        CheckConstraint(_in_check("kind", TokenKind), name="ck_user_tokens_kind"),
        Index("ix_user_tokens_user_id", "user_id"),
    )


class Shift(PrimaryKey, EditedTimestamps, db.Model):
    """A weekly recurring shift in the member's own time zone (section 4.6)."""

    __tablename__ = "shifts"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 0 = Monday
    start_time: Mapped[time] = mapped_column(Time(timezone=False), nullable=False)
    end_time: Mapped[time] = mapped_column(Time(timezone=False), nullable=False)

    user: Mapped[User] = relationship(back_populates="shifts")

    __table_args__ = (
        CheckConstraint("weekday >= 0 AND weekday <= 6", name="ck_shifts_weekday"),
        Index("ix_shifts_user_id_weekday", "user_id", "weekday"),
    )

    @property
    def crosses_midnight(self) -> bool:
        """Section 4.6: an end at or before the start finishes the next day."""
        return self.end_time <= self.start_time


# --------------------------------------------------------------------------
# Boards, labels, tasks
# --------------------------------------------------------------------------


class Board(PrimaryKey, EditedTimestamps, db.Model):
    __tablename__ = "boards"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )

    tasks: Mapped[list[Task]] = relationship(back_populates="board")

    __table_args__ = (Index("ix_boards_archived_at", "archived_at"),)


class Label(PrimaryKey, EditedTimestamps, db.Model):
    __tablename__ = "labels"

    name: Mapped[str] = mapped_column(String(60), nullable=False, unique=True)
    color: Mapped[str] = mapped_column(String(16), nullable=False)

    __table_args__ = (CheckConstraint(_in_check("color", LabelColor), name="ck_labels_color"),)


class Task(PrimaryKey, EditedTimestamps, db.Model):
    __tablename__ = "tasks"

    board_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("boards.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default=Priority.NORMAL.value)
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=TaskStatus.TODO.value)
    position: Mapped[float] = mapped_column(
        Numeric(20, 6), nullable=False, server_default=sa_text("0")
    )
    reserved_for_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_by_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    # Optimistic concurrency for admin edits (section 6).
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    board: Mapped[Board] = relationship(back_populates="tasks")
    reserved_for: Mapped[Optional[User]] = relationship(foreign_keys=[reserved_for_id])
    assignees: Mapped[list[TaskAssignee]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )
    labels: Mapped[list[TaskLabel]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )
    checklist_items: Mapped[list[ChecklistItem]] = relationship(
        back_populates="task",
        cascade="all, delete-orphan",
        order_by="ChecklistItem.position",
    )

    __table_args__ = (
        CheckConstraint(_in_check("status", TaskStatus), name="ck_tasks_status"),
        CheckConstraint(_in_check("priority", Priority), name="ck_tasks_priority"),
        CheckConstraint("char_length(title) BETWEEN 1 AND 200", name="ck_tasks_title_length"),
        CheckConstraint(
            "description IS NULL OR char_length(description) <= 10000",
            name="ck_tasks_description_length",
        ),
        # Section 5: a reservation only makes sense while waiting.
        CheckConstraint(
            "reserved_for_id IS NULL OR status = 'waiting'",
            name="ck_tasks_reserved_only_when_waiting",
        ),
        Index("ix_tasks_board_status_position", "board_id", "status", "position"),
        Index("ix_tasks_due_date", "due_date"),
        Index("ix_tasks_reserved_for_id", "reserved_for_id"),
    )

    def __repr__(self) -> str:
        return f"<Task {self.id} {self.status}>"


class TaskAssignee(Timestamps, db.Model):
    __tablename__ = "task_assignees"

    task_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )
    assigned_by: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )

    task: Mapped[Task] = relationship(back_populates="assignees")
    user: Mapped[User] = relationship(foreign_keys=[user_id])

    __table_args__ = (Index("ix_task_assignees_user_id", "user_id"),)


class TaskLabel(Timestamps, db.Model):
    __tablename__ = "task_labels"

    task_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    label_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("labels.id", ondelete="CASCADE"), primary_key=True
    )

    task: Mapped[Task] = relationship(back_populates="labels")
    label: Mapped[Label] = relationship()

    __table_args__ = (Index("ix_task_labels_label_id", "label_id"),)


class ChecklistItem(PrimaryKey, EditedTimestamps, db.Model):
    __tablename__ = "checklist_items"

    task_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    text: Mapped[str] = mapped_column(String(300), nullable=False)
    is_done: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    done_by_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    done_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    position: Mapped[float] = mapped_column(
        Numeric(20, 6), nullable=False, server_default=sa_text("0")
    )

    task: Mapped[Task] = relationship(back_populates="checklist_items")

    __table_args__ = (
        CheckConstraint(
            "char_length(text) BETWEEN 1 AND 300", name="ck_checklist_items_text_length"
        ),
        Index("ix_checklist_items_task_id_position", "task_id", "position"),
    )


# --------------------------------------------------------------------------
# Work sessions and handover notes
# --------------------------------------------------------------------------


class WorkSession(PrimaryKey, EditedTimestamps, db.Model):
    """One period of a member holding a task (section 5).

    The partial unique index is what makes the lock real: at most one open
    session per task, enforced by PostgreSQL rather than by application code.
    """

    __tablename__ = "work_sessions"

    task_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    auto_handover_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reminded_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    end_reason: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    draft_done: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    draft_not_done: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    task: Mapped[Task] = relationship()
    user: Mapped[User] = relationship(foreign_keys=[user_id])

    __table_args__ = (
        CheckConstraint(
            "end_reason IS NULL OR " + _in_check("end_reason", EndReason),
            name="ck_work_sessions_end_reason",
        ),
        CheckConstraint(
            "(ended_at IS NULL) = (end_reason IS NULL)",
            name="ck_work_sessions_ended_with_reason",
        ),
        # Section 5: one open session per task.
        Index(
            "uq_work_sessions_one_open_per_task",
            "task_id",
            unique=True,
            postgresql_where=sa_text("ended_at IS NULL"),
        ),
        # Section 5: the background worker's query (section 10).
        Index(
            "ix_work_sessions_due",
            "auto_handover_at",
            postgresql_where=sa_text("ended_at IS NULL"),
        ),
        Index("ix_work_sessions_user_id", "user_id"),
    )

    @property
    def is_open(self) -> bool:
        return self.ended_at is None

    def has_complete_draft(self) -> bool:
        """Section 4.8: a draft counts only when both fields have real text."""
        return bool((self.draft_done or "").strip()) and bool((self.draft_not_done or "").strip())


class HandoverNote(PrimaryKey, Timestamps, db.Model):
    """Section 4.8. Exactly one per ended session, except completion.

    Contact details are copied at the moment the note is written so the note
    stays accurate if the profile later changes (test 13).
    """

    __tablename__ = "handover_notes"

    task_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    work_session_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("work_sessions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    from_user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    to_user_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(16), nullable=False)
    done_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    not_done_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    contact_name: Mapped[str] = mapped_column(String(120), nullable=False)
    contact_email: Mapped[str] = mapped_column(String(254), nullable=False)
    contact_whatsapp: Mapped[str] = mapped_column(String(20), nullable=False)

    task: Mapped[Task] = relationship()
    work_session: Mapped[WorkSession] = relationship()
    from_user: Mapped[User] = relationship(foreign_keys=[from_user_id])
    to_user: Mapped[Optional[User]] = relationship(foreign_keys=[to_user_id])

    __table_args__ = (
        CheckConstraint(_in_check("kind", NoteKind), name="ck_handover_notes_kind"),
        CheckConstraint(_in_check("reason", EndReason), name="ck_handover_notes_reason"),
        Index("ix_handover_notes_task_id_created_at", "task_id", "created_at"),
    )


# --------------------------------------------------------------------------
# Conversation, files, notifications, history
# --------------------------------------------------------------------------


class Comment(PrimaryKey, EditedTimestamps, db.Model):
    __tablename__ = "comments"

    task_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    # The comment this one answers, which may itself be an answer.
    parent_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("comments.id", ondelete="CASCADE"), nullable=True
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    edited_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    task: Mapped[Task] = relationship()
    user: Mapped[User] = relationship()

    __table_args__ = (
        CheckConstraint("char_length(body) BETWEEN 1 AND 4000", name="ck_comments_body_length"),
        Index("ix_comments_task_id_created_at", "task_id", "created_at"),
        Index("ix_comments_parent_id", "parent_id"),
    )


class CommentLike(db.Model):
    """One person likes one comment, once: the key is the pair."""

    __tablename__ = "comment_likes"

    comment_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("comments.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )


class Attachment(PrimaryKey, Timestamps, db.Model):
    __tablename__ = "attachments"

    task_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    uploaded_by: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    # Section 11: random, and never contains the filename.
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    task: Mapped[Task] = relationship()

    __table_args__ = (
        CheckConstraint("size_bytes >= 0", name="ck_attachments_size_bytes"),
        Index("ix_attachments_task_id", "task_id"),
        # The background worker sweeps these (section 11).
        Index(
            "ix_attachments_pending_delete",
            "deleted_at",
            postgresql_where=sa_text("deleted_at IS NOT NULL"),
        ),
    )


class Notification(PrimaryKey, Timestamps, db.Model):
    __tablename__ = "notifications"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    task_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(48), nullable=False)
    data: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=sa_text("'{}'::jsonb"))
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Section 9: makes a retry unable to create a duplicate.
    dedupe_key: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)

    user: Mapped[User] = relationship()
    task: Mapped[Optional[Task]] = relationship()

    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_notifications_dedupe_key"),
        Index("ix_notifications_user_id_created_at", "user_id", "created_at"),
        Index(
            "ix_notifications_unread",
            "user_id",
            postgresql_where=sa_text("read_at IS NULL"),
        ),
    )


class LoginAttempt(PrimaryKey, db.Model):
    """A failed sign-in, counted by account and by address (section 12).

    Not part of section 5: section 12 asks for login counts in PostgreSQL and
    Flask-Limiter has no PostgreSQL backend, so they are counted here
    (docs/DECISIONS.md, D5). `created_at` is set by the caller rather than the
    database, so tests can control time the way section 4.11 requires.
    """

    __tablename__ = "login_attempts"

    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    #: An email address, or a client address. Never shown to anyone.
    scope_key: Mapped[str] = mapped_column(String(254), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("scope IN ('account', 'address')", name="ck_login_attempts_scope"),
        Index("ix_login_attempts_scope_key_created_at", "scope", "scope_key", "created_at"),
        Index("ix_login_attempts_created_at", "created_at"),
    )


class TaskEvent(PrimaryKey, Timestamps, db.Model):
    """Append-only history. Never edited (section 5)."""

    __tablename__ = "task_events"

    task_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    # Null means the system acted, for example the background worker.
    actor_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(48), nullable=False)
    data: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=sa_text("'{}'::jsonb"))

    task: Mapped[Task] = relationship()
    actor: Mapped[Optional[User]] = relationship()

    __table_args__ = (Index("ix_task_events_task_id_created_at", "task_id", "created_at"),)
