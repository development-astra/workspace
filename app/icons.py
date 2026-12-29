"""Inline Lucide icons in templates (specification section 2).

The SVGs live in the repository, not on a CDN. They are inlined rather than
linked so they inherit `currentColor` and change with the theme, and so the
Content-Security-Policy needs no extra source.

Icons are decorative by default: they carry `aria-hidden="true"` and the
visible label beside them carries the meaning. Pass `title` only when an icon
is genuinely the only thing a control shows.
"""

from __future__ import annotations

import functools
import pathlib
import re

from flask import Flask
from markupsafe import Markup, escape

ICON_DIR = pathlib.Path(__file__).resolve().parent / "static" / "icons"

_SVG_OPEN = re.compile(r"<svg\b[^>]*>", re.I)
_NAME_OK = re.compile(r"^[a-z0-9-]+$")


class IconNotFound(LookupError):
    pass


@functools.lru_cache(maxsize=128)
def _read(name: str) -> str:
    if not _NAME_OK.match(name):
        raise IconNotFound(f"{name!r} is not a valid icon name")
    path = ICON_DIR / f"{name}.svg"
    if not path.is_file():
        raise IconNotFound(
            f"No icon {name!r} in app/static/icons. Add the Lucide SVG there; "
            "the project ships only the icons it uses."
        )
    return path.read_text(encoding="utf-8")


def render_icon(
    name: str,
    size: int = 20,
    css_class: str = "",
    title: str | None = None,
) -> Markup:
    """Return the icon as inline SVG, ready to drop into a template."""
    svg = _read(name)

    classes = f"icon icon-{name}"
    if css_class:
        classes += f" {css_class}"

    attributes = [
        f'width="{int(size)}"',
        f'height="{int(size)}"',
        f'class="{escape(classes)}"',
    ]
    if title:
        attributes.append(f'role="img" aria-label="{escape(title)}"')
    else:
        attributes.append('aria-hidden="true" focusable="false"')

    base = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
        'stroke-linejoin="round"'
    )
    opening = f"{base} {' '.join(attributes)}>"
    # re.sub would read backslashes in the replacement as group references.
    return Markup(_SVG_OPEN.sub(lambda _: opening, svg, count=1))


def available_icons() -> list[str]:
    return sorted(path.stem for path in ICON_DIR.glob("*.svg"))


def register_icons(app: Flask) -> None:
    app.jinja_env.globals["icon"] = render_icon
