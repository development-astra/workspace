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


def _make_people(app, unique: int) -> dict:
    from app.extensions import db
    from tests.factories import DEFAULT_PASSWORD, make_admin, make_member

    # The names are unique too, not only the addresses: a browser test picks
    # people out of a form by the name beside the checkbox, and an earlier
    # test's people are still in the database.
    with app.app_context():
        member = make_member(email=f"browser-member-{unique}@example.test", name=f"Member {unique}")
        # Test 24 needs two members on one task, so there is always a second.
        other = make_member(email=f"browser-second-{unique}@example.test", name=f"Second {unique}")
        admin = make_admin(email=f"browser-admin-{unique}@example.test", name=f"Admin {unique}")
        db.session.commit()
        people = {
            "member": {
                "email": member.email,
                "password": DEFAULT_PASSWORD,
                "name": member.name,
            },
            "member_two": {
                "email": other.email,
                "password": DEFAULT_PASSWORD,
                "name": other.name,
            },
            "admin": {"email": admin.email, "password": DEFAULT_PASSWORD, "name": admin.name},
        }

    return people


@pytest.fixture()
def browser_people(app, request):
    """A member and an admin for this test, with addresses nobody else uses.

    One shared pair would leak state between tests: choosing Night saves the
    choice on the profile (section 8.5), and the next test would inherit it.
    """
    return _make_people(app, abs(hash(request.node.nodeid)) % 10**9)


@pytest.fixture(scope="module")
def module_browser_people(app, request):
    """One set of people for a whole module, for tests that only look.

    Test 27 measures the width of fifty-odd screens. Rebuilding a board and
    its tasks for each one would take minutes and prove nothing, so a module
    that never changes a profile may share its people. A module that does
    must use `browser_people` instead.
    """
    return _make_people(app, abs(hash(request.node.nodeid)) % 10**9)


@pytest.fixture()
def page_at(live_server, browser, browser_people):
    """Open a page with a chosen colour scheme, viewport and signed-in user.

    Everything inside the frame needs a sign-in, so this signs in first unless
    a test asks for a visitor. The sign-in goes through the real login form,
    posted from the browser context, so the session cookie is the real one.
    """
    contexts = []

    def _open(
        path="/",
        *,
        color_scheme="light",
        viewport=None,
        theme_cookie=None,
        sign_in_as="member",
    ):
        context = browser.new_context(
            color_scheme=color_scheme,
            viewport=viewport or {"width": 1440, "height": 900},
            base_url=live_server,
        )
        contexts.append(context)

        if sign_in_as:
            person = browser_people[sign_in_as]
            response = context.request.post(
                f"{live_server}/login",
                form={"email": person["email"], "password": person["password"]},
                max_redirects=0,
            )
            assert response.status in (302, 303), (
                f"Signing in as {sign_in_as} failed with {response.status}"
            )

        if theme_cookie:
            context.add_cookies(
                [{"name": "astra_theme", "value": theme_cookie, "url": live_server}]
            )

        page = context.new_page()
        page.goto(path, wait_until="networkidle")
        return page

    yield _open

    for context in contexts:
        context.close()
