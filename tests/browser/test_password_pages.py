"""The signed-out password pages, as a new person meets them (section 7).

The rules themselves are the server's and are proved in
tests/integration/test_people.py. This is what the page adds on top.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from tests.browser.test_responsive import WIDTHS, check

pytestmark = pytest.mark.browser

GOOD_PASSWORD = "three-green-lamps"


@pytest.fixture()
def link(app, browser_people):
    """A fresh link of either kind for this test's member."""

    def _make(kind):
        from sqlalchemy import select

        from app.extensions import db
        from app.models import User
        from app.services import tokens

        with app.app_context():
            user = db.session.scalar(
                select(User).where(User.email == browser_people["member"]["email"])
            )
            issued = tokens.issue(user, kind, datetime.now(UTC))
            db.session.commit()
            return f"/{kind}/{issued.plain}"

    return _make


@pytest.fixture()
def visit(live_server, browser):
    contexts = []

    def _open(path, **options):
        context = browser.new_context(base_url=live_server, **options)
        contexts.append(context)
        page = context.new_page()
        page.goto(path, wait_until="networkidle")
        return page

    yield _open
    for context in contexts:
        context.close()


def test_a_new_person_chooses_a_password_and_signs_in(visit, link, browser_people):
    member = browser_people["member"]
    page = visit(link("invite"))
    assert page.get_by_text(f"Welcome, {member['name']}").is_visible()

    page.get_by_label("New password", exact=True).fill(GOOD_PASSWORD)
    page.get_by_label("Repeat the password").fill(GOOD_PASSWORD)
    page.get_by_role("button", name="Save password").click()

    page.wait_for_url("**/login")
    page.get_by_label("Email").fill(member["email"])
    page.get_by_label("Password", exact=True).fill(GOOD_PASSWORD)
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url(lambda url: "/login" not in url)


def test_the_rules_tick_as_they_are_met_and_untick(visit, link):
    page = visit(link("invite"))
    password, confirm = page.locator("#password"), page.locator("#confirm")

    def met():
        return page.locator("[data-rule].is-met").evaluate_all(
            "items => items.map(item => item.dataset.rule)"
        )

    assert met() == [], "Two empty boxes are not a match"
    password.fill("eleven-char")
    assert met() == []
    password.fill(GOOD_PASSWORD)
    assert met() == ["length"]
    confirm.fill(GOOD_PASSWORD)
    assert met() == ["length", "match"]
    assert "same in both boxes" in page.locator("[data-rules-status]").text_content()
    confirm.fill("something else")
    assert met() == ["length"]


def test_each_eye_shows_and_hides_its_own_box(visit, link):
    page = visit(link("reset"))
    types = "() => ['password', 'confirm'].map(id => document.getElementById(id).type)"
    assert page.evaluate(types) == ["password", "password"]
    page.get_by_role("button", name="Show new password").click()
    assert page.evaluate(types) == ["text", "password"]
    page.get_by_role("button", name="Show repeated password").click()
    assert page.evaluate(types) == ["text", "text"]
    page.get_by_role("button", name="Hide new password").click()
    assert page.evaluate(types) == ["password", "text"]


def test_a_refusal_marks_the_box_and_goes_back_to_it(visit, link):
    page = visit(link("invite"))
    page.locator("#password").fill(GOOD_PASSWORD)
    page.locator("#confirm").fill("something else")
    page.get_by_role("button", name="Save password").click()
    page.get_by_text("The two passwords do not match.").wait_for()
    assert page.locator("#confirm").get_attribute("aria-invalid") == "true"
    assert page.locator("#password").get_attribute("aria-invalid") == "false"
    assert page.evaluate("document.activeElement.id") == "confirm"


def test_it_works_without_javascript(visit, link):
    page = visit(link("invite"), java_script_enabled=False)
    assert page.locator("[data-show-password]:visible").count() == 0
    page.locator("#password").fill(GOOD_PASSWORD)
    page.locator("#confirm").fill(GOOD_PASSWORD)
    page.get_by_role("button", name="Save password").click()
    page.wait_for_url("**/login")


@pytest.mark.parametrize("kind", ["invite", "reset"])
@pytest.mark.parametrize(("width", "viewport"), WIDTHS)
def test_it_fits_the_window(visit, link, kind, width, viewport):
    check(visit(link(kind), viewport=viewport), f"The {kind} page", width)


@pytest.mark.parametrize("kind", ["invite", "reset", "login"])
def test_its_structure_and_touch_sizes(visit, link, kind):
    path = "/login" if kind == "login" else link(kind)
    page = visit(path, viewport={"width": 375, "height": 812}, has_touch=True)
    assert page.locator("h1").count() == 1
    assert page.locator("main").count() == 1
    assert page.locator("svg:not([aria-hidden=true]):not([role=img])").count() == 0
    heights = page.locator(
        "button:visible, input:visible:not([type=checkbox]), label.field--checkbox"
    ).evaluate_all("els => els.map(el => el.getBoundingClientRect().height)")
    assert heights and all(height >= 44 for height in heights), heights
