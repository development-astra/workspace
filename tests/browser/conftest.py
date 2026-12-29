"""Browser test support (specification section 14, tests 24 to 27).

The application runs in a real thread against the real test database, so the
browser talks to the same stack a person would.
"""

from __future__ import annotations

import socket
import threading
import time
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

pytest.importorskip("playwright", reason="Playwright is needed for browser tests")


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args, **kwargs):
        pass


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="session")
def live_server(app):
    """Serve the application on a real port for the duration of the session."""
    port = _free_port()
    server = make_server("127.0.0.1", port, app, handler_class=QuietHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                break
        except OSError:
            time.sleep(0.05)
    else:
        server.shutdown()
        pytest.fail("The test server did not start")

    yield base_url

    server.shutdown()
    thread.join(timeout=5)


@pytest.fixture()
def page_at(live_server, browser):
    """Open a page with a chosen colour scheme and viewport."""
    contexts = []

    def _open(path="/", *, color_scheme="light", viewport=None, theme_cookie=None):
        context = browser.new_context(
            color_scheme=color_scheme,
            viewport=viewport or {"width": 1440, "height": 900},
            base_url=live_server,
        )
        if theme_cookie:
            context.add_cookies(
                [
                    {
                        "name": "astra_theme",
                        "value": theme_cookie,
                        "url": live_server,
                    }
                ]
            )
        contexts.append(context)
        page = context.new_page()
        page.goto(path, wait_until="networkidle")
        return page

    yield _open

    for context in contexts:
        context.close()
