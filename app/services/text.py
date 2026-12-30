"""User text, rendered safely (specification section 12).

"Escape all user text. Descriptions and comments are plain text with line
breaks and safe links."

So there is no markup language here and no sanitiser to get wrong. Every
character a person typed is escaped, the line breaks are kept by the
stylesheet rather than by `<br>`, and the only element this adds is an
anchor around something that is already a web address.

Safe means three things:

* only `http` and `https` become links, so `javascript:` and `data:` stay
  as the text somebody typed;
* the anchor opens in a new tab with `rel="noopener noreferrer"`, so the
  page it opens cannot reach back through `window.opener`;
* `rel` also carries `nofollow`, because anybody with an account can
  write a comment and nobody here is vouching for where it points.

`app/static/js/text.js` does the same thing in the browser, so a comment
drawn from the API reads exactly like the one the server rendered.
"""

from __future__ import annotations

import re

from markupsafe import Markup, escape

#: A web address up to the first space. The trailing group lets ordinary
#: punctuation at the end of a sentence stay out of the link.
_URL = re.compile(r"(https?://[^\s<>\"']+)", re.IGNORECASE)

#: Punctuation that ends a sentence rather than an address.
_TRAILING = ".,;:!?)]}'\""


def _split_trailing(url: str) -> tuple[str, str]:
    """Give back the address and whatever punctuation followed it."""
    tail = ""
    while url and url[-1] in _TRAILING:
        # A closing bracket is part of the address when the address opened
        # one, as several wikis do. The counts include this bracket, so
        # they are equal when it is the one that closes it.
        if url[-1] == ")" and url.count("(") >= url.count(")"):
            break
        tail = url[-1] + tail
        url = url[:-1]
    return url, tail


def linked(value: str | None) -> Markup:
    """Escape *value* and turn any web address in it into a link."""
    if not value:
        return Markup("")

    out: list[str] = []
    for index, piece in enumerate(_URL.split(str(value))):
        if index % 2 == 0:
            out.append(str(escape(piece)))
            continue
        url, tail = _split_trailing(piece)
        if not url:
            out.append(str(escape(piece)))
            continue
        safe = escape(url)
        out.append(
            f'<a href="{safe}" rel="noopener noreferrer nofollow" target="_blank">{safe}</a>'
        )
        out.append(str(escape(tail)))
    return Markup("".join(out))


def initials(name: str | None) -> str:
    """Up to two letters for an avatar: the first and the last word's.

    ``initials`` in ``app/static/js/text.js`` is its twin.
    """
    words = (name or "").split()
    if not words:
        return "?"
    letters = words[0][:1] + (words[-1][:1] if len(words) > 1 else "")
    return letters.upper()


def register_text_filters(app) -> None:
    app.jinja_env.filters["initials"] = initials
    app.jinja_env.filters["linked"] = linked
