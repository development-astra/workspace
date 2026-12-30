"""The section 12 review, bullet by bullet (step 10).

Most of these rules already have a suite of their own — `test_login.py`,
`test_login_attempts.py`, `test_csrf.py`, `test_tokens.py`,
`test_passwords.py`, `tests/unit/test_config.py`. This file is the review
itself: one place where somebody can read section 12 and see each line
answered, with a pointer to where the detail is proved. A rule that had
nothing behind it before step 10 is proved here in full.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import pytest

from app.services.clock import utc_now
from tests.factories import (
    DEFAULT_PASSWORD,
    make_admin,
    make_board,
    make_member,
    make_task,
)

ROOT = Path(__file__).resolve().parents[2]


# --------------------------------------------------------------------------
# "Hash passwords with Argon2id."
# --------------------------------------------------------------------------


class TestPasswordsAreHashed:
    """The detail of the rules is in `tests/unit/test_passwords.py`."""

    def test_the_stored_password_is_an_argon2id_hash(self, db_session):
        person = make_member(email="hashed@example.test")
        db_session.commit()
        assert person.password_hash.startswith("$argon2id$")

    def test_the_password_itself_is_nowhere_in_the_row(self, db_session):
        person = make_member(email="nowhere@example.test")
        db_session.commit()
        values = " ".join(str(value) for value in person.__dict__.values())
        assert DEFAULT_PASSWORD not in values


# --------------------------------------------------------------------------
# "Session cookies: Secure, HttpOnly, SameSite=Lax. Logins last 14 days."
# --------------------------------------------------------------------------


class TestTheSessionCookie:
    def test_it_is_http_only_and_lax(self, app):
        assert app.config["SESSION_COOKIE_HTTPONLY"] is True
        assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"

    def test_it_is_secure_outside_testing(self):
        """Secure in production; a test server speaks plain HTTP."""
        from app import create_app

        production = create_app(
            {
                "APP_ENV": "production",
                "DATABASE_URL": "postgresql+psycopg://x:y@localhost/z",
                "SECRET_KEY": "x" * 32,
                "APP_BASE_URL": "https://example.test",
                "STORAGE_BACKEND": "spaces",
                "SPACES_REGION": "fra1",
                "SPACES_ENDPOINT": "https://fra1.digitaloceanspaces.com",
                "SPACES_BUCKET": "astra-tasks",
                "SPACES_KEY": "key",
                "SPACES_SECRET": "secret",
            }
        )
        assert production.config["SESSION_COOKIE_SECURE"] is True
        assert production.config["REMEMBER_COOKIE_SECURE"] is True

    def test_a_login_lasts_fourteen_days_at_most(self, app):
        assert app.permanent_session_lifetime.days == 14
        assert app.config["REMEMBER_COOKIE_DURATION"] == 14 * 24 * 60 * 60

    def test_the_cookie_the_browser_gets_is_http_only(self, app, client, db_session):
        person = make_member(email="cookie@example.test")
        db_session.commit()
        response = client.post("/login", data={"email": person.email, "password": DEFAULT_PASSWORD})
        assert response.status_code == 302
        cookies = response.headers.getlist("Set-Cookie")
        name = app.config["SESSION_COOKIE_NAME"]
        session_cookie = next(value for value in cookies if value.startswith(f"{name}="))
        assert "HttpOnly" in session_cookie
        assert "SameSite=Lax" in session_cookie


# --------------------------------------------------------------------------
# "CSRF protection on every change, including login and logout."
# --------------------------------------------------------------------------


class TestEveryChangeIsProtected:
    """`test_csrf.py` proves the tokens; this proves the coverage."""

    def test_csrf_is_on_by_default(self):
        from app import create_app

        plain = create_app(
            {
                "APP_ENV": "testing",
                "DATABASE_URL": "postgresql+psycopg://x:y@localhost/z",
                "SECRET_KEY": "x" * 32,
            }
        )
        assert plain.config["WTF_CSRF_ENABLED"] is True

    def test_no_route_opts_out_quietly(self):
        """`csrf.exempt` is how a route leaves the scheme. Count them."""
        source = "\n".join(
            path.read_text(encoding="utf-8") for path in (ROOT / "app").rglob("*.py")
        )
        exemptions = re.findall(r"csrf\.exempt", source)
        # The health probes answer GET only and carry no session; anything
        # else appearing here needs a line in docs/DECISIONS.md.
        assert len(exemptions) <= 1, f"{len(exemptions)} routes are exempt from CSRF"

    def test_signing_out_is_a_post(self, app):
        rules = [rule for rule in app.url_map.iter_rules() if rule.rule == "/logout"]
        assert rules, "There is no /logout"
        methods = set().union(*(rule.methods for rule in rules))
        assert "POST" in methods

    def test_the_api_refuses_a_change_without_a_token(self, app, db_session):
        """The API is the other way in, so it is held to the same rule."""
        from app import create_app

        guarded = create_app(
            {
                "APP_ENV": "testing",
                "TESTING": True,
                "DATABASE_URL": app.config["SQLALCHEMY_DATABASE_URI"],
                "SECRET_KEY": "testing-only",
                "WTF_CSRF_ENABLED": True,
                "RATELIMIT_ENABLED": False,
            }
        )
        with guarded.test_client() as client:
            response = client.post("/api/tasks", json={"title": "No token"})
        assert response.status_code in (400, 401, 403)


# --------------------------------------------------------------------------
# "Limit login attempts by IP and by account. Store counts in PostgreSQL."
# --------------------------------------------------------------------------


class TestLoginIsRateLimited:
    """`test_login_attempts.py` walks the windows; this is the shape."""

    def test_the_counts_are_a_table_not_a_process(self):
        from app.models import LoginAttempt

        names = {column.name for column in LoginAttempt.__table__.columns}
        assert {"scope", "scope_key", "created_at"} <= names
        # Both halves of the rule live in the same table.
        constraint = next(
            c for c in LoginAttempt.__table__.constraints if c.name == "ck_login_attempts_scope"
        )
        assert "account" in str(constraint.sqltext)
        assert "address" in str(constraint.sqltext)

    def test_both_the_account_and_the_address_are_counted(self, db_session):
        from app.services import login_attempts

        now = utc_now()
        for _ in range(20):
            login_attempts.record_failure("held@example.test", "198.51.100.7", now)
        db_session.commit()

        by_account = login_attempts.check("held@example.test", "203.0.113.1", now)
        by_address = login_attempts.check("someone-else@example.test", "198.51.100.7", now)
        assert not by_account.allowed, "An account is not held after twenty failures"
        assert not by_address.allowed, "An address is not held after twenty failures"

    def test_a_fresh_pair_is_still_allowed(self, db_session):
        from app.services import login_attempts

        assert login_attempts.check("new@example.test", "203.0.113.9", utc_now()).allowed


# --------------------------------------------------------------------------
# "Use the same login error whether or not the email exists."
# --------------------------------------------------------------------------


class TestLoginSaysNothingExtra:
    def test_the_message_is_the_same_either_way(self, client, db_session):
        person = make_member(email="known@example.test")
        db_session.commit()

        wrong = client.post(
            "/login", data={"email": person.email, "password": "the-wrong-one-entirely"}
        )
        unknown = client.post(
            "/login", data={"email": "nobody@example.test", "password": "the-wrong-one-entirely"}
        )

        assert wrong.status_code == unknown.status_code
        assert _message(wrong.text) == _message(unknown.text)

    def test_a_deactivated_account_says_the_same_thing(self, client, db_session):
        person = make_member(email="gone@example.test", is_active=False)
        db_session.commit()
        refused = client.post("/login", data={"email": person.email, "password": DEFAULT_PASSWORD})
        unknown = client.post(
            "/login", data={"email": "nobody2@example.test", "password": DEFAULT_PASSWORD}
        )
        assert _message(refused.text) == _message(unknown.text)


def _message(html: str) -> str:
    found = re.findall(r'class="field-error"[^>]*>(.*?)<', html, re.S)
    found += re.findall(r'class="flash[^"]*"[^>]*>(.*?)<', html, re.S)
    return " ".join(part.strip() for part in found)


# --------------------------------------------------------------------------
# "Store only hashes of invite and reset tokens. Tokens work once."
# --------------------------------------------------------------------------


class TestTokens:
    """`test_tokens.py` has the detail; this is the shape of the table."""

    def test_the_table_has_no_column_for_a_plain_token(self):
        from app.models import UserToken

        names = {column.name for column in UserToken.__table__.columns}
        assert "token" not in names
        assert "token_hash" in names


# --------------------------------------------------------------------------
# "Escape all user text."
# --------------------------------------------------------------------------


class TestUserTextIsEscaped:
    def test_a_script_in_a_title_is_shown_not_run(self, app, db_session, signed_in):
        admin = make_admin(email="escape-admin@example.test")
        member = make_member(email="escape-member@example.test")
        db_session.commit()
        board = make_board(name="Escaping", actor=admin)
        db_session.commit()
        task = make_task(
            board=board,
            title="<script>alert('x')</script>",
            description="A <b>bold</b> claim & an ampersand",
            assignees=[member],
            actor=admin,
        )
        db_session.commit()

        client = signed_in(member)
        page = client.get(f"/tasks/{task.id}").text

        assert "<script>alert('x')</script>" not in page
        assert "&lt;script&gt;" in page
        assert "<b>bold</b>" not in page
        assert "&amp;" in page

    def test_a_comment_keeps_its_line_breaks_without_html(self, app, db_session, signed_in):
        from app.services import comments as comment_service

        admin = make_admin(email="breaks-admin@example.test")
        member = make_member(email="breaks-member@example.test")
        db_session.commit()
        board = make_board(name="Line breaks", actor=admin)
        db_session.commit()
        task = make_task(board=board, title="Breaks", assignees=[member], actor=admin)
        db_session.commit()
        comment_service.add_comment(task, body="One line\n<i>two</i>", actor=member, now=utc_now())
        db_session.commit()

        page = signed_in(member).get(f"/tasks/{task.id}").text
        assert "<i>two</i>" not in page
        assert "&lt;i&gt;two&lt;/i&gt;" in page


# --------------------------------------------------------------------------
# "Send a Content Security Policy that uses nonces, plus HSTS, nosniff,
#  a strict referrer policy and frame-ancestors 'none'."
# --------------------------------------------------------------------------


class TestTheHeaders:
    def test_the_policy_uses_a_nonce_and_forbids_unsafe_inline(self, client):
        policy = client.get("/login").headers["Content-Security-Policy"]
        assert "'nonce-" in policy
        assert "'unsafe-inline'" not in policy
        assert "'unsafe-eval'" not in policy

    def test_the_nonce_changes_on_every_response(self, client):
        first = client.get("/login").headers["Content-Security-Policy"]
        second = client.get("/login").headers["Content-Security-Policy"]
        assert first != second

    @pytest.mark.parametrize(
        "directive",
        [
            "default-src 'self'",
            "frame-ancestors 'none'",
            "object-src 'none'",
            "base-uri 'none'",
        ],
    )
    def test_the_policy_says(self, client, directive):
        assert directive in client.get("/login").headers["Content-Security-Policy"]

    def test_nosniff_and_a_strict_referrer_policy(self, client):
        headers = client.get("/login").headers
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["Referrer-Policy"] == "strict-origin-when-cross-origin"

    def test_hsts_is_sent_in_production_only(self, client):
        """A development server speaks plain HTTP, and a browser pinned to
        HTTPS by a stray header there would be unreachable."""
        from app import create_app

        assert "Strict-Transport-Security" not in client.get("/login").headers

        live = create_app(
            {
                "APP_ENV": "production",
                "DATABASE_URL": "postgresql+psycopg://x:y@localhost/z",
                "SECRET_KEY": "x" * 32,
                "APP_BASE_URL": "https://example.test",
                "STORAGE_BACKEND": "spaces",
                "SPACES_REGION": "fra1",
                "SPACES_ENDPOINT": "https://fra1.digitaloceanspaces.com",
                "SPACES_BUCKET": "astra-tasks",
                "SPACES_KEY": "key",
                "SPACES_SECRET": "secret",
            }
        )
        header = live.test_client().get("/login").headers["Strict-Transport-Security"]
        assert "max-age=31536000" in header
        assert "includeSubDomains" in header

    def test_every_page_carries_the_headers_not_only_the_login(self, signed_in, db_session):
        person = make_member(email="headers@example.test")
        db_session.commit()
        response = signed_in(person).get("/")
        assert "Content-Security-Policy" in response.headers
        assert response.headers["X-Content-Type-Options"] == "nosniff"


# --------------------------------------------------------------------------
# "Trust proxy headers only for the number of proxies in front of the app."
# --------------------------------------------------------------------------


class TestProxyHeaders:
    def test_nothing_is_trusted_by_default(self, app):
        assert app.config["TRUSTED_PROXY_COUNT"] == 0

    def test_no_proxies_means_no_middleware(self, app):
        from werkzeug.middleware.proxy_fix import ProxyFix

        assert not isinstance(app.wsgi_app, ProxyFix)

    def test_a_forwarded_header_is_ignored_when_nothing_is_in_front(self):
        """Otherwise anybody could choose which address the rate limit counts."""
        from app import create_app

        bare = create_app(
            {
                "APP_ENV": "testing",
                "TESTING": True,
                "DATABASE_URL": "postgresql+psycopg://x:y@localhost/z",
                "SECRET_KEY": "x" * 32,
            }
        )
        seen = {}

        @bare.route("/who-is-asking")
        def who_is_asking():
            from flask import request

            seen["addr"] = request.remote_addr
            return "ok"

        bare.test_client().get("/who-is-asking", headers={"X-Forwarded-For": "9.9.9.9"})
        assert seen["addr"] != "9.9.9.9"

    def test_one_proxy_trusts_exactly_one_hop(self):
        from werkzeug.middleware.proxy_fix import ProxyFix

        from app import create_app

        behind = create_app(
            {
                "APP_ENV": "production",
                "DATABASE_URL": "postgresql+psycopg://x:y@localhost/z",
                "SECRET_KEY": "x" * 32,
                "APP_BASE_URL": "https://example.test",
                "TRUSTED_PROXY_COUNT": 1,
                "STORAGE_BACKEND": "spaces",
                "SPACES_REGION": "fra1",
                "SPACES_ENDPOINT": "https://fra1.digitaloceanspaces.com",
                "SPACES_BUCKET": "astra-tasks",
                "SPACES_KEY": "key",
                "SPACES_SECRET": "secret",
            }
        )
        assert isinstance(behind.wsgi_app, ProxyFix)
        assert behind.wsgi_app.x_for == 1
        assert behind.wsgi_app.x_proto == 1


# --------------------------------------------------------------------------
# "Never log passwords, tokens, WhatsApp numbers or handover text."
# --------------------------------------------------------------------------


SECRET_PASSWORD = "correct-horse-battery-staple"
SECRET_WHATSAPP = "+15550123456"
SECRET_DONE = "Rang Harbour Lane and left a message with reception"
SECRET_NOT_DONE = "No purchase order number yet, ask for Dana"


class TestNothingSensitiveIsLogged:
    """Section 12's last operational rule, and the one a log breaks quietly."""

    @pytest.fixture()
    def logs(self, caplog):
        caplog.set_level(logging.DEBUG)
        return caplog

    def test_signing_in_does_not_log_the_password(self, client, db_session, logs):
        person = make_member(email="quiet@example.test", password=SECRET_PASSWORD)
        db_session.commit()
        client.post("/login", data={"email": person.email, "password": SECRET_PASSWORD})
        assert SECRET_PASSWORD not in logs.text

    def test_a_refused_sign_in_does_not_log_the_attempt(self, client, db_session, logs):
        make_member(email="quiet2@example.test")
        db_session.commit()
        client.post("/login", data={"email": "quiet2@example.test", "password": SECRET_PASSWORD})
        assert SECRET_PASSWORD not in logs.text

    def test_an_invite_does_not_log_its_token(self, db_session, logs):
        from app.services import tokens as token_service

        person = make_member(email="invited@example.test")
        db_session.commit()
        issued = token_service.issue(person, "invite", utc_now())
        db_session.commit()
        assert issued.plain, "No token was issued, so this proves nothing"
        assert issued.plain not in logs.text

    def test_a_handover_does_not_log_the_note_or_the_number(self, app, db_session, logs):
        from app.services import handover
        from app.services.clock import utc_now

        admin = make_admin(email="log-admin@example.test")
        one = make_member(email="log-one@example.test", whatsapp=SECRET_WHATSAPP)
        two = make_member(email="log-two@example.test")
        db_session.commit()
        board = make_board(name="Quiet board", actor=admin)
        db_session.commit()
        task = make_task(board=board, title="Quiet task", assignees=[one, two], actor=admin)
        db_session.commit()

        now = utc_now()
        handover.start_task(task.id, one.id, now=now)
        handover.hand_over(
            task.id,
            one.id,
            to_member_id=two.id,
            done=SECRET_DONE,
            not_done=SECRET_NOT_DONE,
            now=now,
        )
        db_session.commit()

        assert SECRET_DONE not in logs.text
        assert SECRET_NOT_DONE not in logs.text
        assert SECRET_WHATSAPP not in logs.text

    def test_the_rule_is_not_vacuous(self, db_session, logs):
        """If nothing ever logged, every test above would pass for free."""
        logging.getLogger("tests").info("the logs are being captured")
        assert "the logs are being captured" in logs.text


# --------------------------------------------------------------------------
# "Prevent removing or demoting the last active admin."
# --------------------------------------------------------------------------


class TestTheLastAdmin:
    """`test_people.py` walks the screens; this is the rule itself."""

    def test_the_last_admin_cannot_be_deactivated(self, db_session):
        from app.services import people as people_service

        admin = make_admin(email="only-admin@example.test")
        db_session.commit()
        with pytest.raises(people_service.LastAdmin) as refused:
            people_service.deactivate(admin, now=utc_now())
        assert "admin" in str(refused.value).lower()

    def test_the_last_admin_cannot_be_demoted(self, db_session):
        from app.services import people as people_service

        admin = make_admin(email="only-admin-2@example.test")
        db_session.commit()
        with pytest.raises(people_service.LastAdmin):
            people_service.update_person(
                admin,
                name=admin.name,
                email=admin.email,
                whatsapp="",
                role="member",
                timezone="UTC",
                shifts=[],
                now=utc_now(),
            )

    def test_one_of_two_admins_can_be_deactivated(self, db_session):
        from app.services import people as people_service

        make_admin(email="admin-a@example.test")
        second = make_admin(email="admin-b@example.test")
        db_session.commit()
        people_service.deactivate(second, now=utc_now())
        db_session.commit()
        assert second.is_active is False


# --------------------------------------------------------------------------
# "Keep secrets out of Git. Commit .env.example with empty values."
# --------------------------------------------------------------------------


class TestSecretsStayOut:
    def test_the_env_file_is_ignored(self):
        ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        assert ".env" in [line.strip() for line in ignored]

    def test_the_example_is_committed(self):
        assert (ROOT / ".env.example").exists()

    def test_every_secret_in_the_example_is_empty(self):
        """D-record: the file keeps the local defaults that are not secret,
        such as the development database address, so a new checkout runs.
        Anything that could be a credential is blank."""
        secretish = re.compile(r"(SECRET|KEY|PASSWORD|TOKEN|CREDENTIAL)")
        for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, _, value = line.partition("=")
            if secretish.search(name):
                assert value.strip() == "", f"{name} has a value in .env.example"

    def test_the_example_holds_no_real_looking_credential(self):
        text = (ROOT / ".env.example").read_text(encoding="utf-8")
        assert "astra:astra@localhost" in text, "The local default should still be there"
        for line in text.splitlines():
            if "@" in line and "localhost" not in line and not line.startswith("#"):
                pytest.fail(f"A remote address is in .env.example: {line}")

    def test_the_example_names_every_setting_the_app_needs(self):
        """A setting missing here is a deployment that fails at the far end."""
        example = (ROOT / ".env.example").read_text(encoding="utf-8")
        for name in ("SECRET_KEY", "DATABASE_URL", "APP_BASE_URL"):
            assert f"{name}=" in example

    def test_no_secret_is_hard_coded_in_the_application(self):
        """A real key or password in the source is the commonest leak."""
        suspicious = re.compile(
            r"(SECRET_KEY|PASSWORD|TOKEN|ACCESS_KEY)\s*=\s*['\"]([^'\"]{8,})['\"]"
        )
        # A placeholder has to say so in its own value, so that reading the
        # line is enough to know it is not a real key.
        announces_itself = re.compile(r"(development|testing|example|not-secret|placeholder)")
        offenders = []
        for path in (ROOT / "app").rglob("*.py"):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                found = suspicious.search(line)
                if not found or "environ" in line or "getenv" in line:
                    continue
                if announces_itself.search(found.group(2)):
                    continue
                offenders.append(f"{path.relative_to(ROOT)}:{number}")
        assert offenders == [], f"Something that looks like a secret is in the source: {offenders}"
