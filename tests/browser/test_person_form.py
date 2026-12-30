"""Adding a person (specification section 7.7, docs/BOARD_DESIGN.md).

The rules are tested where they live, in tests/integration/test_people.py.
These are about filling the form in: the same hours on several days at once,
and nothing chosen being lost without a word.
"""

from __future__ import annotations

import uuid

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.browser

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]


@pytest.fixture()
def form(page_at):
    return page_at("/settings/people/new", sign_in_as="admin")


def days_listed(page) -> list[str]:
    return page.locator(".shift-row select").evaluate_all(
        "all => all.map(one => one.selectedOptions[0].textContent.trim())"
    )


def test_a_working_week_is_added_in_one_press_and_saved(form):
    email = f"ana-{uuid.uuid4().hex[:8]}@example.test"
    expect(form.get_by_text("No shifts yet.")).to_be_visible()

    form.get_by_role("button", name="Add shifts").click()
    assert days_listed(form) == WEEKDAYS
    expect(form.locator("[data-shift-total]")).to_have_text("40 h a week")

    form.fill("#name", "Ana Lopez")
    form.fill("#email", email)
    form.fill("#whatsapp", "+15550100199")
    form.get_by_role("button", name="Add person").click()
    expect(form.locator("#invite-link")).to_be_visible()

    # Every shift arrived, and the edit form opens with them.
    form.goto("/settings/people/")
    form.locator("tr", has_text=email).get_by_role("link").first.click()
    expect(form.locator(".shift-row")).to_have_count(5)
    assert days_listed(form) == WEEKDAYS


def test_an_overnight_shift_says_where_it_ends_and_what_it_meets(form):
    for day in WEEKDAYS:
        form.get_by_label(day, exact=True).uncheck()
    form.get_by_label("Sunday", exact=True).check()
    form.fill("#plan-start", "22:00")
    form.fill("#plan-end", "06:00")
    form.get_by_role("button", name="Add shifts").click()
    expect(form.locator("[data-shift-length]")).to_have_text("8 h, ends Monday")

    # Monday at five is still Sunday's shift, so only Tuesday is added.
    form.get_by_label("Monday", exact=True).check()
    form.get_by_label("Tuesday", exact=True).check()
    form.fill("#plan-start", "05:00")
    form.fill("#plan-end", "09:00")
    form.get_by_role("button", name="Add shifts").click()
    expect(form.locator("[data-plan-message]")).to_contain_text("Not added for Monday")
    assert days_listed(form) == ["Tuesday", "Sunday"]


def test_hours_that_were_never_added_are_pointed_out(form):
    form.fill("#name", "Ana Lopez")
    form.get_by_role("button", name="Add person").click()
    expect(form.locator("[data-plan-message]")).to_contain_text("Add at least one shift")
    expect(form.locator("#name")).to_have_value("Ana Lopez")


def test_a_shift_can_be_taken_away_again(form):
    form.get_by_role("button", name="Add shifts").click()
    form.get_by_role("button", name="Remove this shift").first.click()
    assert days_listed(form) == WEEKDAYS[1:]
    names = form.locator(".shift-row select").evaluate_all("all => all.map(one => one.name)")
    assert names == [f"shifts-{index}-weekday" for index in range(4)]


def test_the_time_zone_shows_the_time_there(form):
    clock = form.locator("[data-zone-clock]")
    form.fill("#timezone", "Asia/Manila")
    expect(clock).to_contain_text("there now")
    form.fill("#timezone", "Asia/Man")
    expect(clock).to_have_text("")
