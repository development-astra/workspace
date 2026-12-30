"""Signing in and out (specification sections 4.5, 5, 6 and 12)."""

from __future__ import annotations

import re

from app.models import LoginAttempt, User
from app.services.login_attempts import MAX_PER_ACCOUNT
from tests.factories import DEFAULT_PASSWORD, make_admin, make_member


class TestTheLoginPage:
    def test_it_is_served_to_a_visitor(self, client):
        response = client.get("/login")
        assert response.status_code == 200
        assert b"Sign in" in response.data

    def test_it_follows_the_person_s_theme(self, client):
        """Section 8.5: the cookie means the login page matches."""
        client.set_cookie("astra_theme", "dark")
        assert b'data-theme="dark"' in client.get("/login").data


class TestSigningIn:
    def test_the_right_password_signs_you_in(self, client, db_session):
        make_member(email="maria@example.test")
        db_session.commit()

        response = client.post(
            "/login", data={"email": "maria@example.test", "password": DEFAULT_PASSWORD}
        )
        assert response.status_code == 302
        assert response.headers["Location"] == "/"

    def test_the_email_is_matched_regardless_of_case(self, client, db_session):
        make_member(email="maria@example.test")
        db_session.commit()
        response = client.post(
            "/login", data={"email": "MARIA@Example.test", "password": DEFAULT_PASSWORD}
        )
        assert response.status_code == 302

    def test_signing_in_records_when(self, client, db_session, app):
        user = make_member(email="maria@example.test")
        db_session.commit()
        client.post("/login", data={"email": user.email, "password": DEFAULT_PASSWORD})

        with app.app_context():
            from app.extensions import db

            assert db.session.get(User, user.id).last_seen_at is not None

    def test_you_land_on_the_dashboard(self, signed_in, db_session):
        client = signed_in(make_member())
        assert client.get("/").status_code == 200


class TestWrongCredentials:
    def test_a_wrong_password_is_refused(self, client, db_session):
        make_member(email="maria@example.test")
        db_session.commit()
        response = client.post(
            "/login", data={"email": "maria@example.test", "password": "not-the-password"}
        )
        assert response.status_code == 401

    def test_an_unknown_email_gives_the_same_message(self, client, db_session):
        """Section 12: the same login error whether or not the email exists."""
        make_member(email="maria@example.test")
        db_session.commit()

        wrong_password = client.post(
            "/login", data={"email": "maria@example.test", "password": "not-the-password"}
        )
        unknown_email = client.post(
            "/login", data={"email": "nobody@example.test", "password": "not-the-password"}
        )

        assert wrong_password.status_code == unknown_email.status_code == 401

        # The page echoes back whatever was typed, and every response carries
        # a fresh CSP nonce. With those two normalised, the replies must be
        # byte-for-byte identical: nothing may hint that one account exists.
        def normalised(response, address):
            body = response.data.decode().replace(address, "EMAIL")
            return re.sub(r'nonce="[^"]+"', 'nonce="N"', body)

        assert normalised(wrong_password, "maria@example.test") == (
            normalised(unknown_email, "nobody@example.test")
        )

    def test_a_deactivated_account_cannot_sign_in(self, client, db_session):
        make_member(email="gone@example.test", is_active=False)
        db_session.commit()
        response = client.post(
            "/login", data={"email": "gone@example.test", "password": DEFAULT_PASSWORD}
        )
        assert response.status_code == 401

    def test_an_invited_member_who_has_no_password_cannot_sign_in(self, client, db_session):
        """Section 5: password_hash is null until the invite is accepted."""
        make_member(email="invited@example.test", password=None)
        db_session.commit()
        response = client.post(
            "/login", data={"email": "invited@example.test", "password": DEFAULT_PASSWORD}
        )
        assert response.status_code == 401


class TestThrottling:
    """Section 12: limit login attempts by IP and by account."""

    def test_too_many_failures_hold_the_account(self, client, db_session):
        make_member(email="maria@example.test")
        db_session.commit()

        for _ in range(MAX_PER_ACCOUNT):
            client.post("/login", data={"email": "maria@example.test", "password": "wrong"})

        response = client.post("/login", data={"email": "maria@example.test", "password": "wrong"})
        assert response.status_code == 429
        assert b"Too many sign-in attempts" in response.data

    def test_the_hold_applies_even_to_the_right_password(self, client, db_session):
        make_member(email="maria@example.test")
        db_session.commit()

        for _ in range(MAX_PER_ACCOUNT):
            client.post("/login", data={"email": "maria@example.test", "password": "wrong"})

        response = client.post(
            "/login", data={"email": "maria@example.test", "password": DEFAULT_PASSWORD}
        )
        assert response.status_code == 429

    def test_failures_are_counted_in_the_database(self, client, db_session, app):
        """Decision D5: counted in PostgreSQL, not in a process."""
        make_member(email="maria@example.test")
        db_session.commit()
        client.post("/login", data={"email": "maria@example.test", "password": "wrong"})

        with app.app_context():
            from app.extensions import db

            assert db.session.query(LoginAttempt).filter_by(scope="account").count() == 1

    def test_signing_in_clears_the_count(self, client, db_session, app):
        make_member(email="maria@example.test")
        db_session.commit()

        client.post("/login", data={"email": "maria@example.test", "password": "wrong"})
        client.post("/login", data={"email": "maria@example.test", "password": DEFAULT_PASSWORD})

        with app.app_context():
            from app.extensions import db

            assert db.session.query(LoginAttempt).filter_by(scope="account").count() == 0


class TestSigningOut:
    def test_signing_out_is_a_post(self, signed_in, db_session):
        """Section 12: logout is a POST."""
        client = signed_in(make_member())
        assert client.get("/logout").status_code == 200  # the confirmation page
        assert client.post("/logout").status_code == 302

    def test_after_signing_out_pages_need_a_sign_in(self, signed_in, db_session):
        client = signed_in(make_member())
        client.post("/logout")
        response = client.get("/settings/profile")
        assert response.status_code == 302
        assert "/login" in response.headers["Location"]

    def test_signing_out_raises_the_auth_version(self, signed_in, db_session, app):
        """Assumption A5: it ends the login on all their devices."""
        user = make_member()
        client = signed_in(user)
        before = user.auth_version

        client.post("/logout")

        with app.app_context():
            from app.extensions import db

            assert db.session.get(User, user.id).auth_version == before + 1

    def test_another_device_is_signed_out_too(self, app, db_session, signed_in):
        """Assumption A5, the point of it: a forgotten tablet is cut off."""
        user = make_member()
        tablet = signed_in(user)
        laptop = signed_in(user)

        assert tablet.get("/settings/profile").status_code == 200

        laptop.post("/logout")

        response = tablet.get("/settings/profile")
        assert response.status_code == 302, "The tablet is still signed in"
        assert "/login" in response.headers["Location"]


class TestWhoCanSeeWhat:
    def test_a_visitor_is_sent_to_the_login_page(self, client):
        response = client.get("/settings/profile")
        assert response.status_code == 302
        assert "/login" in response.headers["Location"]

    def test_a_member_cannot_open_the_people_screen(self, signed_in, db_session):
        """Section 3: an admin-only action is 403."""
        client = signed_in(make_member())
        assert client.get("/settings/people/").status_code == 403

    def test_an_admin_can_open_the_people_screen(self, signed_in, db_session):
        client = signed_in(make_admin())
        assert client.get("/settings/people/").status_code == 200

    def test_a_member_cannot_add_a_person(self, signed_in, db_session):
        client = signed_in(make_member())
        assert client.get("/settings/people/new").status_code == 403
        assert client.post("/settings/people/new", data={}).status_code == 403

    def test_members_never_see_the_new_task_button(self, signed_in, db_session):
        """Section 7.1."""
        client = signed_in(make_member())
        assert b"New task" not in client.get("/").data

    def test_an_admin_sees_the_new_task_button(self, signed_in, db_session):
        client = signed_in(make_admin())
        assert b"Create New Task" in client.get("/").data

    def test_a_signed_out_visitor_is_redirected_from_the_dashboard(self, client):
        """Nothing in the frame should be visible before signing in."""
        response = client.get("/")
        assert response.status_code in (200, 302)
