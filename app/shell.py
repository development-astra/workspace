"""The frame and the screens that belong to the whole application.

Section 7.1 is the frame: the menu, the top bar with its board picker,
search and sort, and what happens to both below 900 and 640 pixels. The
screens here are the ones that are not about one board - the dashboard
(7.2), the handover feed (7.6), search and the help page.

Each one is a few lines, because the thinking is in `app/services/`:
`dashboard.py`, `feed.py` and `search.py`. A route here chooses a person's
time zone and a template, and nothing else.
"""

from __future__ import annotations

from dataclasses import dataclass

from flask import Blueprint, g, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.orm import joinedload

from app.extensions import db
from app.models import Task
from app.services import dashboard as dashboard_service
from app.services import feed as feed_service
from app.services import handover
from app.services import search as search_service
from app.services.clock import to_local, today_for, utc_now
from app.services.permissions import is_admin, visible_tasks
from app.services.theme import THEME_COOKIE, theme_for_request

bp = Blueprint("shell", __name__)

APP_NAME = "Astra Tasks"  # Assumption A10.

#: As far back as the notifications screen goes.
NOTICES_SHOWN = 100


@dataclass(frozen=True)
class NavItem:
    label: str
    href: str
    icon: str
    active: bool = False
    count: int = 0


#: The main menu, in the order section 7.1 gives.
MAIN_NAV = (
    ("shell.home", "Dashboard", "layout-dashboard"),
    ("shell.notifications", "Notifications", "bell"),
    ("shell.handovers", "Handovers", "arrow-left-right"),
    ("boards.index", "Tasks", "kanban"),
)

#: Settings is a group, open by default, whose children are remembered in a
#: cookie so the menu is painted in the right state (no flash).
SETTINGS_NAV = (
    ("settings.profile", "User settings", "user", False),
    ("people.index", "People", "users", True),
)

FOOTER_NAV = (("shell.help", "Help", "circle-question-mark"),)

#: Whether the Settings group is open. "0" closes it; anything else opens it.
SETTINGS_COOKIE = "astra_settings_open"


def _settings_nav(active_endpoint: str, is_admin_now: bool) -> list[NavItem]:
    """Settings' children. People is for admins; the server refuses it either
    way, and a link a member cannot use does not belong in their menu."""
    return [
        NavItem(
            label=label,
            href=url_for(endpoint),
            icon=glyph,
            active=active_endpoint.startswith(endpoint.split(".")[0] + ".")
            if endpoint == "people.index"
            else active_endpoint.startswith("settings."),
            count=0,
        )
        for endpoint, label, glyph, admin_only in SETTINGS_NAV
        if is_admin_now or not admin_only
    ]


def _nav(active_endpoint: str, items, counts: dict[str, int] | None = None) -> list[NavItem]:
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
    """Section 9: how many notifications are waiting, for the unread badges.

    One small count on every page. The browser keeps it current from
    `/api/updates` afterwards, so this is only the number at first paint.
    """
    if not getattr(current_user, "is_authenticated", False):
        return 0
    from app.services.notifications import unread_count

    return unread_count(current_user.id)


#: Which pages the sort control belongs to, and what each must carry back
#: with it so that sorting does not quietly undo something else.
_SORTABLE = {
    "boards.show": ("view",),
    "shell.search": ("q",),
}


def _topbar(active: str, board_id) -> dict:
    """The board picker, the search box and the sort control (section 7.1).

    The sort control is only shown where there is a list to sort. A board
    page keeps its Board/List/Grid choice, and the search page keeps what
    was typed, so changing the order changes nothing else.
    """
    if not getattr(current_user, "is_authenticated", False):
        return {"picker_boards": [], "sort_options": None, "search_text": ""}

    # An error page borrows the endpoint of the page that failed, and a
    # sort control there would only fetch the same error again.
    keeps = None if g.get("showing_error", False) else _SORTABLE.get(active)
    return {
        "picker_boards": search_service.boards_for_picker(current_user),
        "search_text": request.args.get("q", ""),
        "sort_options": search_service.SORTS if keeps is not None else None,
        "current_sort": search_service.clean_sort(request.args.get("sort")),
        "sort_action": request.path,
        "sort_keeps": {
            name: request.args[name] for name in (keeps or ()) if request.args.get(name)
        },
    }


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
    board_id = (request.view_args or {}).get("board_id")
    is_admin_now = bool(
        getattr(current_user, "is_authenticated", False)
        and getattr(current_user, "is_admin", False)
    )

    return {
        "app_name": APP_NAME,
        **_topbar(active, board_id),
        "theme_choice": choice,
        "resolved_theme": resolved,
        "nav_items": _nav(active, MAIN_NAV, {"shell.notifications": _unread()}),
        "nav_footer_items": _nav(active, FOOTER_NAV),
        "nav_settings_items": _settings_nav(active, is_admin_now),
        "nav_settings_active": active.startswith("settings.") or active.startswith("people."),
        "nav_settings_open": request.cookies.get(SETTINGS_COOKIE) != "0",
        "today": today_for(current_user),
        "current_board_id": board_id,
        "current_user_is_admin": is_admin_now,
    }


@bp.get("/")
@login_required
def home():
    """Section 7.2. Two different questions, so two different screens."""
    now = utc_now()
    today = today_for(current_user, now)

    if is_admin(current_user):
        # Section 4.6: anybody looking is entitled to the truth, so a lock
        # whose time ran out while nothing was running to notice is settled
        # before the admin is told who holds what.
        if handover.expire_due_sessions(now=now, limit=50):
            db.session.commit()
        return render_template(
            "shell/dashboard.html",
            is_admin=True,
            greeting="Today",
            shift=None,
            when=_when,
            **dashboard_service.for_admin(now=now, today=today),
        )

    parts = dashboard_service.for_member(current_user, now=now, today=today)
    return render_template(
        "shell/dashboard.html",
        is_admin=False,
        greeting=f"Hello, {current_user.name.split()[0]}",
        when=_when,
        has_any_task=dashboard_service.has_any_task(current_user),
        workers=dashboard_service.workers_of(parts["due_soon"]),
        **parts,
    )


@bp.get("/handovers")
@login_required
def handovers():
    """Section 7.6: every note this person may read, newest first."""
    chosen = feed_service.clean_filters(request.args.getlist("only"))
    return render_template(
        "shell/handovers.html",
        rows=feed_service.rows_for(current_user, filters=chosen),
        filters=feed_service.FILTERS,
        chosen=chosen,
        system_sentence=handover.system_sentence,
        whatsapp_link=handover.whatsapp_link,
    )


@bp.get("/search")
@login_required
def search():
    """Section 7.1's search box, as a page of its own.

    Results come from every board a person can see, so they are shown in
    the List layout of section 7.3 rather than in columns.
    """
    text = search_service.clean_query(request.args.get("q"))
    sort = search_service.clean_sort(request.args.get("sort"))

    tasks = []
    if text:
        tasks = list(db.session.scalars(search_service.search(current_user, text=text, sort=sort)))

    return render_template(
        "shell/search.html",
        text=text,
        sort=sort,
        tasks=tasks,
        workers=dashboard_service.workers_of(tasks),
    )


@bp.get("/notifications")
@login_required
def notifications():
    """Section 9's events in words, newest first and a day at a time (7.1).

    Nothing is marked read by looking: a glance at the list on the way past
    should not lose the one thing you meant to come back to. Opening one
    does it, and so do the buttons.
    """
    from app.services import notifications as service

    unread_only = request.args.get("show") == "unread"
    rows = service.recent(current_user.id, unread_only=unread_only, limit=NOTICES_SHOWN)

    # Only the tasks this person may still see: somebody taken off a task
    # keeps the notification but loses the link (section 3).
    tasks = {
        task.id: task
        for task in db.session.scalars(
            visible_tasks(current_user, include_archived=True)
            .where(Task.id.in_({row.task_id for row in rows if row.task_id}))
            .options(joinedload(Task.board))
        )
    }

    today = today_for(current_user)
    days: list[dict] = []
    for row in rows:
        day = to_local(row.created_at, current_user).date()
        if not days or days[-1]["day"] != day:
            days.append({"day": day, "label": service.day_label(day, today), "entries": []})
        days[-1]["entries"].append(
            {
                "row": row,
                "sentence": service.sentence(row),
                "title": service.title_of(row),
                "task": tasks.get(row.task_id),
                "icon": service.icon_of(row),
                "tone": service.tone_of(row),
            }
        )

    return render_template(
        "shell/notifications.html",
        days=days,
        unread=service.unread_count(current_user.id),
        unread_only=unread_only,
        limit=NOTICES_SHOWN if len(rows) == NOTICES_SHOWN else None,
    )


@bp.post("/notifications/read")
@login_required
def read_notifications():
    """Mark one read when the form names it, and everything when it does not."""
    from app.services.notifications import mark_read

    ids = None
    if "id" in request.form:
        chosen = request.form.get("id", type=int)
        ids = [] if chosen is None else [chosen]
    mark_read(current_user.id, now=utc_now(), ids=ids)
    db.session.commit()
    show = "unread" if request.form.get("show") == "unread" else None
    return redirect(url_for("shell.notifications", show=show))


@bp.get("/go-to-board")
@login_required
def go_to_board():
    """Section 7.1's board picker. A redirect, so the address stays honest."""
    board_id = request.args.get("board", type=int)
    if board_id is None:
        return redirect(url_for("boards.index"))

    # Only a board this person can see; anything else behaves as though it
    # does not exist (section 3).
    allowed = {board.id for board in search_service.boards_for_picker(current_user)}
    if board_id not in allowed:
        return redirect(url_for("boards.index"))
    return redirect(url_for("boards.show", board_id=board_id))


@bp.get("/help", endpoint="help")
@login_required
def help_page():
    return render_template("shell/help.html")


def _when(moment, *, day: bool = False) -> str:
    """A time, in the reader's own zone (section 1).

    Everything is stored in UTC; nothing is ever shown in it.
    """
    local = to_local(moment, current_user)
    return local.strftime("%a %H:%M") if day else local.strftime("%H:%M")
