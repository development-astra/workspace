"""The People screens and the invite flow (sections 7.7, 12, assumptions A1, A9).

Step 3 of the build order is finished when an invited member can log in. The
whole journey is at the bottom of this file.
"""

from __future__ import annotations

import html
import re
from urllib.parse import parse_qs, urlsplit

import pytest

from app.extensions import db
from app.models import Role, Shift, User, UserToken
from tests.factories import make_admin, make_member

GOOD_PASSWORD = "ratchet-finch-dune"


def person_payload(**overrides) -> dict:
    data = {
        "name": "Maria Santos",
        "email": "maria@example.test",
        "whatsapp": "+15550100123",
        "role": Role.MEMBER.value,
        "timezone": "Europe/Lisbon",
        "shifts-0-weekday": "0",
        "shifts-0-start_time": "09:00",
        "shifts-0-end_time": "17:00",
    }
    data.update(overrides)
    return data


def link_from(body: bytes) -> str:
    match = re.search(rb'id="invite-link"[^>]*value="([^"]+)"', body)
    assert match, "No invite link on the page"
    return match.group(1).decode()


class TestAddingAPerson:
    def test_an_admin_can_add_a_member(self, signed_in, db_session, app):
        client = signed_in(make_admin())
        response = client.post("/settings/people/new", data=person_payload())
        assert response.status_code == 200

        with app.app_context():
            person = db.session.scalar(db.select(User).where(User.email == "maria@example.test"))
            assert person is not None
            assert person.role == Role.MEMBER.value
            assert person.timezone == "Europe/Lisbon"
            assert person.is_active

    def test_a_new_person_has_no_password_until_they_accept(self, signed_in, db_session, app):
        """Section 5: password_hash is nullable until the invite is accepted."""
        client = signed_in(make_admin())
        client.post("/settings/people/new", data=person_payload())

        with app.app_context():
            person = db.session.scalar(db.select(User).where(User.email == "maria@example.test"))
            assert person.password_hash is None

    def test_the_invite_link_is_shown_once(self, signed_in, db_session):
        """Assumption A9: the admin copies it and sends it, for example on WhatsApp."""
        client = signed_in(make_admin())
        response = client.post("/settings/people/new", data=person_payload())
        assert b"/invite/" in response.data
        assert b"works once" in response.data

    def test_whatsapp_opens_with_the_message_and_the_link_written(self, signed_in, db_session):
        client = signed_in(make_admin())
        page = client.post("/settings/people/new", data=person_payload(whatsapp="+1 555 010 0123"))
        href = re.search(r'href="(https://wa\.me/[^"]+)"', page.get_data(as_text=True)).group(1)
        address = urlsplit(html.unescape(href))
        assert address.path == "/15550100123"
        [message] = parse_qs(address.query)["text"]
        assert link_from(page.data) in message
        assert "for 7 days" in message

    def test_the_expiry_names_the_zone_it_is_in(self, signed_in, db_session):
        client = signed_in(make_admin(timezone="Asia/Manila"))
        page = client.post("/settings/people/new", data=person_payload())
        assert b"(Asia/Manila time)" in page.data

    @pytest.mark.parametrize(
        ("address", "warned"),
        [("http://localhost:5000", True), ("https://tasks.example.test", False)],
    )
    def test_a_link_nobody_else_can_open_says_so(
        self, app, signed_in, db_session, monkeypatch, address, warned
    ):
        monkeypatch.setitem(app.config, "APP_BASE_URL", address)
        page = signed_in(make_admin()).post("/settings/people/new", data=person_payload())
        assert (b"only opens on this computer" in page.data) is warned

    def test_only_the_hash_of_the_invite_is_stored(self, signed_in, db_session, app):
        client = signed_in(make_admin())
        response = client.post("/settings/people/new", data=person_payload())
        plain = link_from(response.data).rsplit("/", 1)[1]

        with app.app_context():
            stored = db.session.scalars(db.select(UserToken)).all()
            assert len(stored) == 1
            assert stored[0].token_hash != plain

    def test_the_shifts_are_saved(self, signed_in, db_session, app):
        client = signed_in(make_admin())
        client.post("/settings/people/new", data=person_payload())

        with app.app_context():
            shifts = db.session.scalars(db.select(Shift)).all()
            assert len(shifts) == 1
            assert shifts[0].weekday == 0
            assert shifts[0].start_time.hour == 9

    def test_two_shifts_in_one_day_are_allowed(self, signed_in, db_session, app):
        """Section 5: a day can have more than one."""
        client = signed_in(make_admin())
        client.post(
            "/settings/people/new",
            data=person_payload(
                **{
                    "shifts-1-weekday": "0",
                    "shifts-1-start_time": "18:00",
                    "shifts-1-end_time": "22:00",
                }
            ),
        )
        with app.app_context():
            assert db.session.scalar(db.select(db.func.count()).select_from(Shift)) == 2


class TestTheFormRules:
    """Section 7.7: name, email, WhatsApp with country code, role, time zone,
    and at least one weekly shift for members."""

    def test_a_member_needs_at_least_one_shift(self, signed_in, db_session, app):
        client = signed_in(make_admin())
        response = client.post(
            "/settings/people/new",
            data=person_payload(**{"shifts-0-start_time": "", "shifts-0-end_time": ""}),
        )
        assert response.status_code == 200
        assert b"at least one weekly shift" in response.data

        with app.app_context():
            assert (
                db.session.scalar(db.select(User).where(User.email == "maria@example.test")) is None
            )

    def test_a_shift_with_one_time_missing_is_refused(self, signed_in, db_session, app):
        """It used to be saved as if the missing time were midnight (D124)."""
        client = signed_in(make_admin())
        for missing in ("start_time", "end_time"):
            response = client.post(
                "/settings/people/new", data=person_payload(**{f"shifts-0-{missing}": ""})
            )
            assert b"needs a start and an end time" in response.data

        with app.app_context():
            assert db.session.scalar(db.select(db.func.count()).select_from(Shift)) == 0

    def test_a_new_person_starts_in_the_admins_time_zone(self, signed_in, db_session):
        client = signed_in(make_admin(timezone="Asia/Manila"))
        page = client.get("/settings/people/new").get_data(as_text=True)
        assert re.search(r'id="timezone"[^>]*value="Asia/Manila"', page)

    def test_an_admin_needs_no_shifts(self, signed_in, db_session, app):
        """Assumption A1: admins are not assigned tasks."""
        client = signed_in(make_admin())
        response = client.post(
            "/settings/people/new",
            data=person_payload(
                email="second-admin@example.test",
                role=Role.ADMIN.value,
                **{"shifts-0-start_time": "", "shifts-0-end_time": ""},
            ),
        )
        assert response.status_code == 200
        with app.app_context():
            assert (
                db.session.scalar(db.select(User).where(User.email == "second-admin@example.test"))
                is not None
            )

    def test_overlapping_shifts_are_refused(self, signed_in, db_session):
        """Section 5: reject overlaps, including overnight ones."""
        client = signed_in(make_admin())
        response = client.post(
            "/settings/people/new",
            data=person_payload(
                **{
                    "shifts-1-weekday": "0",
                    "shifts-1-start_time": "16:00",
                    "shifts-1-end_time": "20:00",
                }
            ),
        )
        assert b"overlap" in response.data

    def test_an_overnight_overlap_into_the_next_day_is_refused(self, signed_in, db_session):
        client = signed_in(make_admin())
        response = client.post(
            "/settings/people/new",
            data=person_payload(
                **{
                    "shifts-0-weekday": "0",
                    "shifts-0-start_time": "22:00",
                    "shifts-0-end_time": "06:00",
                    "shifts-1-weekday": "1",
                    "shifts-1-start_time": "05:00",
                    "shifts-1-end_time": "09:00",
                }
            ),
        )
        assert b"overlap" in response.data

    def test_a_number_without_a_country_code_is_refused(self, signed_in, db_session):
        client = signed_in(make_admin())
        response = client.post("/settings/people/new", data=person_payload(whatsapp="0771 234 567"))
        assert b"country code" in response.data

    def test_a_number_with_spaces_and_dashes_is_cleaned_up(self, signed_in, db_session, app):
        client = signed_in(make_admin())
        client.post("/settings/people/new", data=person_payload(whatsapp="+1 (555) 010-0123"))
        with app.app_context():
            person = db.session.scalar(db.select(User).where(User.email == "maria@example.test"))
            assert person.whatsapp == "+15550100123"

    def test_an_unknown_time_zone_is_refused(self, signed_in, db_session):
        client = signed_in(make_admin())
        response = client.post("/settings/people/new", data=person_payload(timezone="Mars/Olympus"))
        assert b"not a known time zone" in response.data

    def test_a_duplicate_email_is_refused(self, signed_in, db_session):
        make_member(email="taken@example.test")
        client = signed_in(make_admin())
        response = client.post(
            "/settings/people/new", data=person_payload(email="taken@example.test")
        )
        assert b"already uses" in response.data

    def test_the_email_is_stored_in_lower_case(self, signed_in, db_session, app):
        """Section 5: email is unique and lower case."""
        client = signed_in(make_admin())
        client.post("/settings/people/new", data=person_payload(email="Maria@Example.Test"))
        with app.app_context():
            assert (
                db.session.scalar(db.select(User).where(User.email == "maria@example.test"))
                is not None
            )


class TestEditing:
    def test_an_admin_can_change_a_person(self, signed_in, db_session, app):
        member = make_member(email="maria@example.test")
        client = signed_in(make_admin())

        response = client.post(
            f"/settings/people/{member.id}", data=person_payload(name="Maria S Santos")
        )
        assert response.status_code == 302

        with app.app_context():
            assert db.session.get(User, member.id).name == "Maria S Santos"

    def test_editing_replaces_the_shifts(self, signed_in, db_session, app):
        member = make_member(email="maria@example.test", shifts=[(0, "09:00", "17:00")])
        client = signed_in(make_admin())

        client.post(
            f"/settings/people/{member.id}",
            data=person_payload(
                **{
                    "shifts-0-weekday": "3",
                    "shifts-0-start_time": "22:00",
                    "shifts-0-end_time": "06:00",
                }
            ),
        )
        with app.app_context():
            shifts = db.session.scalars(db.select(Shift).where(Shift.user_id == member.id)).all()
            assert len(shifts) == 1
            assert shifts[0].weekday == 3


class TestTheLastAdmin:
    """Section 12: prevent removing or demoting the last active admin."""

    def test_the_last_admin_cannot_be_deactivated(self, signed_in, db_session, app):
        admin = make_admin()
        client = signed_in(admin)

        response = client.post(f"/settings/people/{admin.id}/deactivate", follow_redirects=True)
        assert b"only active admin" in response.data

        with app.app_context():
            assert db.session.get(User, admin.id).is_active is True

    def test_the_last_admin_cannot_be_demoted(self, signed_in, db_session, app):
        admin = make_admin()
        client = signed_in(admin)

        response = client.post(
            f"/settings/people/{admin.id}",
            data=person_payload(name=admin.name, email=admin.email, role=Role.MEMBER.value),
        )
        assert b"only active admin" in response.data

        with app.app_context():
            assert db.session.get(User, admin.id).role == Role.ADMIN.value

    def test_one_of_two_admins_can_be_deactivated(self, signed_in, db_session, app):
        first = make_admin(email="first@example.test")
        second = make_admin(email="second@example.test")
        client = signed_in(first)

        client.post(f"/settings/people/{second.id}/deactivate")

        with app.app_context():
            assert db.session.get(User, second.id).is_active is False


class TestDeactivating:
    def test_a_deactivated_person_is_signed_out_everywhere(self, app, db_session, signed_in):
        """Section 5: deactivation raises auth_version."""
        member = make_member(email="maria@example.test")
        make_admin()
        member_client = signed_in(member)
        admin_client = signed_in(make_admin(email="other-admin@example.test"))

        assert member_client.get("/settings/profile").status_code == 200

        admin_client.post(f"/settings/people/{member.id}/deactivate")

        response = member_client.get("/settings/profile")
        assert response.status_code == 302
        assert "/login" in response.headers["Location"]

    def test_deactivating_spends_any_unused_invite(self, signed_in, db_session, app):
        client = signed_in(make_admin())
        response = client.post("/settings/people/new", data=person_payload())
        invite_url = link_from(response.data)

        with app.app_context():
            person = db.session.scalar(db.select(User).where(User.email == "maria@example.test"))
            person_id = person.id

        client.post(f"/settings/people/{person_id}/deactivate")

        # The link the admin already sent must stop working.
        assert client.get("/" + invite_url.split("/", 3)[3]).status_code == 404

    def test_a_deactivated_person_can_be_reactivated(self, signed_in, db_session, app):
        member = make_member(email="maria@example.test", is_active=False)
        client = signed_in(make_admin())

        client.post(f"/settings/people/{member.id}/reactivate")

        with app.app_context():
            assert db.session.get(User, member.id).is_active is True


class TestResetLinks:
    def test_an_admin_can_issue_a_reset_link(self, signed_in, db_session):
        member = make_member(email="maria@example.test")
        client = signed_in(make_admin())

        response = client.post(f"/settings/people/{member.id}/reset-link")
        assert response.status_code == 200
        assert b"/reset/" in response.data
        assert b"It lasts 1 hour" in response.data
        assert b"Add another person" not in response.data

    def test_a_person_who_never_accepted_gets_a_new_invite_instead(self, signed_in, db_session):
        member = make_member(email="maria@example.test", password=None)
        client = signed_in(make_admin())

        response = client.post(f"/settings/people/{member.id}/reset-link")
        assert b"/invite/" in response.data

    def test_issuing_a_new_link_kills_the_old_one(self, signed_in, db_session):
        member = make_member(email="maria@example.test")
        client = signed_in(make_admin())

        first = link_from(client.post(f"/settings/people/{member.id}/reset-link").data)
        client.post(f"/settings/people/{member.id}/reset-link")

        assert client.get("/" + first.split("/", 3)[3]).status_code == 404


class TestTheInviteJourney:
    """Step 3 is finished when an invited member can log in."""

    def test_an_admin_invites_a_member_who_then_signs_in(self, app, db_session, signed_in):
        # The admin adds Maria and copies her link.
        admin_client = signed_in(make_admin())
        page = admin_client.post("/settings/people/new", data=person_payload())
        invite_path = "/" + link_from(page.data).split("/", 3)[3]

        # Maria opens it. She is not signed in.
        maria = app.test_client()
        opened = maria.get(invite_path)
        assert opened.status_code == 200
        assert b"Choose a password" in opened.data

        # A password that section 12 rejects does not get her in.
        refused = maria.post(
            invite_path, data={"password": "password1234", "confirm": "password1234"}
        )
        assert refused.status_code == 200
        assert b"most common passwords" in refused.data

        # A good one is accepted.
        accepted = maria.post(
            invite_path, data={"password": GOOD_PASSWORD, "confirm": GOOD_PASSWORD}
        )
        assert accepted.status_code == 302
        assert "/login" in accepted.headers["Location"]

        # The link works once (section 12).
        assert maria.get(invite_path).status_code == 404

        # And she can sign in.
        signed = maria.post(
            "/login", data={"email": "maria@example.test", "password": GOOD_PASSWORD}
        )
        assert signed.status_code == 302

        dashboard = maria.get("/")
        assert dashboard.status_code == 200
        # She is a member, so she never sees the admin's button (section 7.1).
        assert b"New task" not in dashboard.data

    def test_the_two_passwords_must_match(self, app, db_session, signed_in):
        admin_client = signed_in(make_admin())
        page = admin_client.post("/settings/people/new", data=person_payload())
        invite_path = "/" + link_from(page.data).split("/", 3)[3]

        maria = app.test_client()
        response = maria.post(
            invite_path, data={"password": GOOD_PASSWORD, "confirm": "something else"}
        )
        assert b"do not match" in response.data

    def test_a_password_containing_their_own_name_is_refused(self, app, db_session, signed_in):
        admin_client = signed_in(make_admin())
        page = admin_client.post("/settings/people/new", data=person_payload())
        invite_path = "/" + link_from(page.data).split("/", 3)[3]

        maria = app.test_client()
        response = maria.post(
            invite_path, data={"password": "MariaSantos-2026", "confirm": "MariaSantos-2026"}
        )
        assert b"your name or email" in response.data

    def test_an_unknown_invite_is_a_404(self, client):
        assert client.get("/invite/not-a-real-token").status_code == 404

    def test_an_unknown_reset_is_a_404(self, client):
        assert client.get("/reset/not-a-real-token").status_code == 404
