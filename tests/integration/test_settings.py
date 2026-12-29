"""Your own account (specification sections 6, 8.5 and 12)."""

from __future__ import annotations

from app.extensions import db
from app.models import User
from tests.factories import DEFAULT_PASSWORD, make_admin, make_member

NEW_PASSWORD = "ratchet-finch-dune-two"


class TestTheProfilePage:
    def test_a_member_can_open_it(self, signed_in, db_session):
        client = signed_in(make_member())
        response = client.get("/settings/profile")
        assert response.status_code == 200
        assert b"Your profile" in response.data

    def test_settings_redirects_to_the_profile(self, signed_in, db_session):
        client = signed_in(make_member())
        response = client.get("/settings/", follow_redirects=False)
        assert response.status_code == 302
        assert "/settings/profile" in response.headers["Location"]

    def test_it_shows_their_shifts(self, signed_in, db_session):
        member = make_member(shifts=[(0, "22:00", "06:00")])
        client = signed_in(member)
        body = client.get("/settings/profile").data
        assert b"Monday 22:00 to 06:00 the next day" in body

    def test_a_member_does_not_see_the_admin_links(self, signed_in, db_session):
        client = signed_in(make_member())
        assert b"Administration" not in client.get("/settings/profile").data

    def test_an_admin_sees_the_people_link(self, signed_in, db_session):
        client = signed_in(make_admin())
        assert b"Administration" in client.get("/settings/profile").data

    def test_the_email_cannot_be_changed_here(self, signed_in, db_session, app):
        """Section 7.7 puts the email on the admin's form, not this one."""
        member = make_member(email="maria@example.test")
        client = signed_in(member)

        client.post(
            "/settings/profile",
            data={
                "name": "Maria",
                "timezone": "UTC",
                "theme": "auto",
                "email": "someone-else@example.test",
            },
        )
        with app.app_context():
            assert db.session.get(User, member.id).email == "maria@example.test"


class TestChangingTheProfile:
    def test_the_name_can_be_changed(self, signed_in, db_session, app):
        member = make_member()
        client = signed_in(member)

        response = client.post(
            "/settings/profile",
            data={"name": "Maria Santos", "timezone": "UTC", "theme": "auto"},
        )
        assert response.status_code == 302

        with app.app_context():
            assert db.session.get(User, member.id).name == "Maria Santos"

    def test_the_time_zone_can_be_changed(self, signed_in, db_session, app):
        """Section 4.6 calculates handovers in the member's own time zone."""
        member = make_member()
        client = signed_in(member)

        client.post(
            "/settings/profile",
            data={"name": member.name, "timezone": "Europe/Lisbon", "theme": "auto"},
        )
        with app.app_context():
            assert db.session.get(User, member.id).timezone == "Europe/Lisbon"

    def test_an_unknown_time_zone_is_refused(self, signed_in, db_session):
        client = signed_in(make_member())
        response = client.post(
            "/settings/profile",
            data={"name": "Maria", "timezone": "Mars/Olympus", "theme": "auto"},
        )
        assert b"not a known time zone" in response.data

    def test_the_theme_is_saved_on_the_profile(self, signed_in, db_session, app):
        """Section 8.5."""
        member = make_member()
        client = signed_in(member)

        client.post(
            "/settings/profile",
            data={"name": member.name, "timezone": "UTC", "theme": "dark"},
        )
        with app.app_context():
            assert db.session.get(User, member.id).theme == "dark"

    def test_saving_the_theme_also_sets_the_cookie(self, signed_in, db_session):
        """So the login page matches next time (section 8.5)."""
        client = signed_in(make_member())
        response = client.post(
            "/settings/profile",
            data={"name": "Maria", "timezone": "UTC", "theme": "dark"},
        )
        cookies = response.headers.getlist("Set-Cookie")
        assert any("astra_theme=dark" in cookie for cookie in cookies)


class TestTheThemeEndpoint:
    def test_it_saves_the_choice(self, signed_in, db_session, app):
        member = make_member()
        client = signed_in(member)

        response = client.post("/settings/theme", data={"theme": "dark"})
        assert response.status_code == 204

        with app.app_context():
            assert db.session.get(User, member.id).theme == "dark"

    def test_an_unknown_theme_is_refused(self, signed_in, db_session):
        client = signed_in(make_member())
        assert client.post("/settings/theme", data={"theme": "sepia"}).status_code == 400

    def test_a_visitor_cannot_use_it(self, client):
        response = client.post("/settings/theme", data={"theme": "dark"})
        assert response.status_code in (302, 401)


class TestChangingThePassword:
    def test_the_current_password_is_required(self, signed_in, db_session):
        client = signed_in(make_member())
        response = client.post(
            "/settings/password",
            data={"current": "not-it", "password": NEW_PASSWORD, "confirm": NEW_PASSWORD},
        )
        assert b"not your current password" in response.data

    def test_a_good_change_is_accepted(self, signed_in, db_session, app):
        member = make_member(email="maria@example.test")
        client = signed_in(member)

        response = client.post(
            "/settings/password",
            data={"current": DEFAULT_PASSWORD, "password": NEW_PASSWORD, "confirm": NEW_PASSWORD},
        )
        assert response.status_code == 302

        fresh = app.test_client()
        assert (
            fresh.post(
                "/login", data={"email": "maria@example.test", "password": NEW_PASSWORD}
            ).status_code
            == 302
        )

    def test_the_old_password_stops_working(self, signed_in, db_session, app):
        member = make_member(email="maria@example.test")
        client = signed_in(member)
        client.post(
            "/settings/password",
            data={"current": DEFAULT_PASSWORD, "password": NEW_PASSWORD, "confirm": NEW_PASSWORD},
        )

        fresh = app.test_client()
        assert (
            fresh.post(
                "/login", data={"email": "maria@example.test", "password": DEFAULT_PASSWORD}
            ).status_code
            == 401
        )

    def test_a_common_password_is_refused(self, signed_in, db_session):
        """Section 12."""
        client = signed_in(make_member())
        response = client.post(
            "/settings/password",
            data={
                "current": DEFAULT_PASSWORD,
                "password": "password1234",
                "confirm": "password1234",
            },
        )
        assert b"most common passwords" in response.data

    def test_a_short_password_is_refused(self, signed_in, db_session):
        client = signed_in(make_member())
        response = client.post(
            "/settings/password",
            data={"current": DEFAULT_PASSWORD, "password": "shortish", "confirm": "shortish"},
        )
        assert response.status_code == 200
        assert b"12" in response.data

    def test_changing_it_signs_other_devices_out(self, app, db_session, signed_in):
        """Section 5: auth_version rises on a password change."""
        member = make_member(email="maria@example.test")
        tablet = signed_in(member)
        laptop = signed_in(member)

        laptop.post(
            "/settings/password",
            data={"current": DEFAULT_PASSWORD, "password": NEW_PASSWORD, "confirm": NEW_PASSWORD},
        )

        assert tablet.get("/settings/profile").status_code == 302

    def test_the_device_that_changed_it_stays_signed_in(self, db_session, signed_in):
        member = make_member(email="maria@example.test")
        laptop = signed_in(member)

        laptop.post(
            "/settings/password",
            data={"current": DEFAULT_PASSWORD, "password": NEW_PASSWORD, "confirm": NEW_PASSWORD},
        )
        assert laptop.get("/settings/profile").status_code == 200
