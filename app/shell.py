"""The application frame (specification section 7.1).

Step 2 of the build order delivers the frame, the tokens and the three theme
modes. The pages inside it arrive in later steps, so the navigation points at
placeholder screens that show the empty state section 7.8 asks for. Each one
is replaced by its real blueprint at its own step; nothing here outlives that.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from flask import Blueprint, render_template, request
from flask_login import current_user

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
        endpoint="boards",
        title="Boards",
        step=7,
        message="To do, In progress, Handover and Done, as a board, a list or a grid.",
        icon="kanban",
    ),
    Placeholder(
        endpoint="handovers",
        title="Handovers",
        step=9,
        message="Every handover note you can see, newest first.",
        icon="arrow-left-right",
    ),
    Placeholder(
        endpoint="notifications",
        title="Notifications",
        step=8,
        message="Who started what, what was handed to you, and when a shift is ending.",
        icon="bell",
    ),
    Placeholder(
        endpoint="settings",
        title="Settings",
        step=3,
        message="Your profile, password and appearance.",
        icon="settings",
        nav=False,
        footer=True,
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


def _nav(active_endpoint: str, *, footer: bool) -> list[NavItem]:
    from flask import url_for

    return [
        NavItem(
            label=placeholder.title,
            href=url_for(f"shell.{placeholder.endpoint}"),
            icon=placeholder.icon,
            active=placeholder.endpoint == active_endpoint,
        )
        for placeholder in PLACEHOLDERS
        if (placeholder.footer if footer else placeholder.nav)
    ]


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

    active = (request.endpoint or "").removeprefix("shell.")

    return {
        "app_name": APP_NAME,
        "theme_choice": choice,
        "resolved_theme": resolved,
        "nav_items": _nav(active, footer=False),
        "nav_footer_items": _nav(active, footer=True),
        "current_user_is_admin": bool(
            getattr(current_user, "is_authenticated", False)
            and getattr(current_user, "is_admin", False)
        ),
    }


def _render(placeholder: Placeholder):
    return render_template("shell/placeholder.html", placeholder=placeholder)


@bp.get("/")
def home():
    return _render(BY_ENDPOINT["home"])


@bp.get("/boards")
def boards():
    return _render(BY_ENDPOINT["boards"])


@bp.get("/handovers")
def handovers():
    return _render(BY_ENDPOINT["handovers"])


@bp.get("/notifications")
def notifications():
    return _render(BY_ENDPOINT["notifications"])


@bp.get("/settings")
def settings():
    return _render(BY_ENDPOINT["settings"])


@bp.get("/help")
def help_page():
    return _render(BY_ENDPOINT["help"])


# The endpoint name must match the placeholder key used for navigation.
bp.add_url_rule("/help", endpoint="help", view_func=help_page)
