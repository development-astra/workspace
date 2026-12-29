"""The application frame (specification section 7.1).

Step 2 of the build order delivers the frame, the tokens and the three theme
modes. The pages inside it arrive in later steps, so the navigation points at
placeholder screens that show the empty state section 7.8 asks for. Each one
is replaced by its real blueprint at its own step; nothing here outlives that.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from flask import Blueprint, render_template, request
from flask_login import current_user, login_required

from app.services.clock import today_for
from app.services.theme import THEME_COOKIE, theme_for_request

bp = Blueprint("shell", __name__)

APP_NAME = "Astra Tasks"  # Assumption A10.


@dataclass(frozen=True)
class NavItem:
    label: str
    href: str
    icon: str
    active: bool = False
    count: int = 0


@dataclass(frozen=True)
class Placeholder:
    """A screen that arrives at a later step of section 16."""

    endpoint: str
    title: str
    step: int
    message: str
    icon: str
    nav: bool = True
    footer: bool = False
    rules: list[str] = field(default_factory=list)


PLACEHOLDERS: tuple[Placeholder, ...] = (
    Placeholder(
        endpoint="home",
        title="Dashboard",
        step=9,
        message="Your tasks, what is ready for you to pick up, and when your shift ends.",
        icon="layout-dashboard",
    ),
    Placeholder(
        endpoint="handovers",
        title="Handovers",
        step=9,
        message="Every handover note you can see, newest first.",
        icon="arrow-left-right",
    ),
    Placeholder(
        endpoint="help",
        title="Help",
        step=9,
        message="A short guide to how tasks lock, hand over and pause.",
        icon="circle-question-mark",
        nav=False,
        footer=True,
    ),
)

BY_ENDPOINT = {placeholder.endpoint: placeholder for placeholder in PLACEHOLDERS}


#: The sidebar, in the order section 7.1 gives.
MAIN_NAV = (
    ("shell.home", "Dashboard", "layout-dashboard"),
    ("boards.index", "Boards", "kanban"),
    ("shell.handovers", "Handovers", "arrow-left-right"),
    ("shell.notifications", "Notifications", "bell"),
)

FOOTER_NAV = (
    ("settings.profile", "Settings", "settings"),
    ("shell.help", "Help", "circle-question-mark"),
)


def _nav(active_endpoint: str, items, counts: dict[str, int] | None = None) -> list[NavItem]:
    from flask import url_for

    return [
        NavItem(
            label=label,
            href=url_for(endpoint),
            icon=glyph,
            active=endpoint == active_endpoint
            or (endpoint.startswith("settings.") and active_endpoint.startswith("settings."))
            or (endpoint == "boards.index" and active_endpoint.startswith("boards.")),
            count=(counts or {}).get(endpoint, 0),
        )
        for endpoint, label, glyph in items
    ]


def _unread() -> int:
    """Section 9: how many notifications are waiting, for the sidebar badge.

    One small count on every page. The browser keeps it current from
    `/api/updates` afterwards, so this is only the number at first paint.
    """
    if not getattr(current_user, "is_authenticated", False):
        return 0
    from app.services.notifications import unread_count

    return unread_count(current_user.id)


@bp.app_context_processor
def frame_context() -> dict:
    """Everything the frame needs, on every page that extends base.html."""
    choice = theme_for_request(
        request.cookies.get(THEME_COOKIE),
        current_user if current_user else None,
    )
    resolved = choice
    if choice == "auto":
        # The browser resolves auto before first paint. The server guesses
        # light so the markup is valid either way; the head script corrects it
        # before anything is painted (section 8.5).
        resolved = "light"

    active = request.endpoint or ""

    return {
        "app_name": APP_NAME,
        "theme_choice": choice,
        "resolved_theme": resolved,
        "nav_items": _nav(active, MAIN_NAV, {"shell.notifications": _unread()}),
        "nav_footer_items": _nav(active, FOOTER_NAV),
        "today": today_for(current_user),
        "current_board_id": (request.view_args or {}).get("board_id"),
        "current_user_is_admin": bool(
            getattr(current_user, "is_authenticated", False)
            and getattr(current_user, "is_admin", False)
        ),
    }


def _render(placeholder: Placeholder):
    return render_template("shell/placeholder.html", placeholder=placeholder)


@bp.get("/")
@login_required
def home():
    return _render(BY_ENDPOINT["home"])


@bp.get("/handovers")
@login_required
def handovers():
    return _render(BY_ENDPOINT["handovers"])


@bp.get("/notifications")
@login_required
def notifications():
    """Section 9's events, newest first, in words (section 7.1).

    Nothing is marked read by looking: a glance at the list on the way past
    should not lose the one thing you meant to come back to. The button
    does it, and the API does it for a single notification that is opened.
    """
    from sqlalchemy import select

    from app.extensions import db
    from app.models import Notification, Task
    from app.services import notifications as service

    rows = db.session.scalars(
        select(Notification)
        .where(Notification.user_id == current_user.id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(100)
    ).all()

    # Only the tasks this person may still see: somebody taken off a task
    # keeps the notification but loses the link (section 3).
    from app.services.permissions import visible_tasks

    visible = set(
        db.session.scalars(
            visible_tasks(current_user, include_archived=True).with_only_columns(Task.id)
        )
    )

    return render_template(
        "shell/notifications.html",
        rows=[
            {
                "row": row,
                "sentence": service.sentence(row),
                "title": service.title_of(row),
                "link": row.task_id in visible,
            }
            for row in rows
        ],
        unread=service.unread_count(current_user.id),
    )


@bp.post("/notifications/read")
@login_required
def read_notifications():
    """Mark everything read, from the page's own button."""
    from datetime import UTC, datetime

    from flask import redirect, url_for

    from app.extensions import db
    from app.services.notifications import mark_read

    mark_read(current_user.id, now=datetime.now(UTC))
    db.session.commit()
    return redirect(url_for("shell.notifications"))


@bp.get("/help", endpoint="help")
@login_required
def help_page():
    return _render(BY_ENDPOINT["help"])
