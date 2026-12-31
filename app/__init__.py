"""Application factory (specification section 2 and 13)."""

from __future__ import annotations

import logging
import secrets

from flask import Flask, g
from werkzeug.middleware.proxy_fix import ProxyFix

from app.config import Config, ConfigError
from app.extensions import csrf, db, limiter, login_manager, migrate

__all__ = ["ConfigError", "create_app"]


def create_app(overrides: dict | None = None) -> Flask:
    """Build and configure the Flask application."""
    app = Flask(__name__, instance_relative_config=False)

    config = Config(overrides)
    app.config.from_object(config)
    app.config["CONFIG_OBJECT"] = config

    _configure_logging(app)
    _configure_proxy(app, config)
    _init_extensions(app, config)
    _init_storage(app, config)
    _register_blueprints(app)
    _register_icons(app)
    _register_template_helpers(app)
    _register_security_headers(app)
    _register_error_pages(app)
    _register_cli(app)

    return app


def _configure_logging(app: Flask) -> None:
    level = logging.DEBUG if app.config.get("DEBUG") else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    app.logger.setLevel(level)


def _configure_proxy(app: Flask, config: Config) -> None:
    """Trust exactly as many proxies as actually sit in front of the app.

    Section 15 warns against trusting forwarded headers blindly: with a count
    of zero the headers are ignored entirely.
    """
    count = config.TRUSTED_PROXY_COUNT
    if count > 0:
        app.wsgi_app = ProxyFix(
            app.wsgi_app, x_for=count, x_proto=count, x_host=count, x_port=count
        )


def _init_extensions(app: Flask, config: Config) -> None:
    db.init_app(app)
    migrate.init_app(app, db, directory="migrations")
    csrf.init_app(app)

    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.session_protection = "strong"

    from app.auth import register_auth

    register_auth(app)

    # Decision D5: Flask-Limiter counts per process (memory storage), which
    # section 12 allows. Login attempts are counted in PostgreSQL instead, in
    # app/services/login_attempts.py, so they are shared and survive a restart.
    app.config.setdefault("RATELIMIT_STORAGE_URI", "memory://")
    app.config.setdefault("RATELIMIT_HEADERS_ENABLED", True)
    limiter.init_app(app)

    # Import models so Alembic's autogenerate and `db.metadata` see every
    # table. Imported for the side effect only.
    from app import models  # noqa: F401


def _init_storage(app: Flask, config: Config) -> None:
    """Section 11: one interface, two versions, chosen once at start-up."""
    from app.services import storage

    app.extensions["astra_storage"] = storage.build(config)


def _register_blueprints(app: Flask) -> None:
    from app.api import bp as api_bp
    from app.auth.routes import bp as auth_bp
    from app.boards import bp as boards_bp
    from app.files import bp as files_bp
    from app.health import bp as health_bp
    from app.people import bp as people_bp
    from app.settings import bp as settings_bp
    from app.shell import bp as shell_bp

    app.register_blueprint(health_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(boards_bp)
    app.register_blueprint(files_bp)
    app.register_blueprint(people_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(shell_bp)

    # Health endpoints are infrastructure, not user actions: CSRF and rate
    # limiting would only make the platform's probes fail.
    csrf.exempt(health_bp)
    limiter.exempt(health_bp)


#: Section 7.8: every screen needs an error state. These are the ones a
#: person can actually reach, each said in words rather than in a number.
ERROR_PAGES = {
    403: (
        "lock",
        "Not for you",
        "That is an admin's to do. If you think it should be yours, ask one of them.",
    ),
    404: (
        "search",
        "Not here",
        "That page does not exist, or it is not one of yours. "
        "Check the address, or go back and try again.",
    ),
    413: (
        "paperclip",
        "That file is too big",
        "Files can be up to 25 MB each. Try a smaller one, or a link to it instead.",
    ),
    429: (
        "clock",
        "Too many tries",
        "Wait a minute and try again. This is here to keep your account safe.",
    ),
    500: (
        "circle-question-mark",
        "Something went wrong",
        "Nothing you did caused this, and nothing was saved. Try again in a moment.",
    ),
}


def _register_error_pages(app: Flask) -> None:
    """Section 7.8's error state, for every code a person can reach.

    An API route answers in JSON and says why (section 6); these are for
    somebody looking at a page. Neither says anything about what exists
    that the person is not allowed to know (section 3).
    """
    from flask import render_template, request

    def show(code: int):
        glyph, heading, message = ERROR_PAGES[code]
        g.showing_error = True
        return render_template(
            "errors/error.html", glyph=glyph, heading=heading, message=message
        ), code

    def page_error(code: int):
        def handler(_error):
            # Under /api the JSON handlers answer; this is only for pages.
            if request.path.startswith("/api/"):
                raise _error
            return show(code)

        return handler

    for code in ERROR_PAGES:
        app.register_error_handler(code, page_error(code))


def _register_icons(app: Flask) -> None:
    from app.icons import register_icons

    register_icons(app)


def _register_template_helpers(app: Flask) -> None:
    from flask_wtf.csrf import generate_csrf
    from markupsafe import Markup

    def csrf_field() -> Markup:
        """The hidden CSRF input, for forms that are not WTForms.

        Section 12: CSRF protection on every change, including login and
        logout.
        """
        return Markup(f'<input type="hidden" name="csrf_token" value="{generate_csrf()}">')

    from app.services.attachments import human_size
    from app.services.boards import column_count_text, column_of, event_sentence, status_label
    from app.services.clock import ago, local_time
    from app.services.text import register_text_filters

    app.jinja_env.globals["csrf_field"] = csrf_field
    app.jinja_env.globals["status_label"] = status_label
    app.jinja_env.globals["column_of"] = column_of
    app.jinja_env.globals["column_count_text"] = column_count_text
    app.jinja_env.globals["event_sentence"] = event_sentence
    app.jinja_env.globals["file_size"] = human_size
    app.jinja_env.filters["local_time"] = local_time
    app.jinja_env.filters["ago"] = ago
    register_text_filters(app)


def _register_security_headers(app: Flask) -> None:
    """Section 12: CSP with nonces, HSTS, nosniff, referrer policy, framing."""

    @app.before_request
    def _make_csp_nonce() -> None:
        g.csp_nonce = secrets.token_urlsafe(16)

    @app.context_processor
    def _expose_nonce() -> dict:
        return {"csp_nonce": getattr(g, "csp_nonce", "")}

    @app.after_request
    def _set_headers(response):
        nonce = getattr(g, "csp_nonce", "")
        response.headers.setdefault(
            "Content-Security-Policy",
            "; ".join(
                [
                    "default-src 'self'",
                    f"script-src 'self' 'nonce-{nonce}'",
                    f"style-src 'self' 'nonce-{nonce}'",
                    "img-src 'self' data:",
                    "font-src 'self'",
                    "connect-src 'self'",
                    "form-action 'self'",
                    "frame-ancestors 'none'",
                    "base-uri 'none'",
                    "object-src 'none'",
                ]
            ),
        )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        if app.config.get("CONFIG_OBJECT") and app.config["CONFIG_OBJECT"].is_production:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains; preload",
            )
        return response


def _register_cli(app: Flask) -> None:
    from app.cli import register_cli

    register_cli(app)
