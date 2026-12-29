"""Liveness and readiness endpoints (specification section 6).

Kept outside the feature blueprints because App Platform's health check must
work before, and independently of, any of them.
"""

from __future__ import annotations

import logging

from flask import Blueprint, jsonify
from sqlalchemy import text

from app.extensions import db

bp = Blueprint("health", __name__)
log = logging.getLogger(__name__)


@bp.get("/healthz")
def healthz():
    """The process is alive. Never touches the database."""
    return jsonify(status="ok"), 200


@bp.get("/readyz")
def readyz():
    """The process is alive and the database answers."""
    try:
        db.session.execute(text("SELECT 1"))
    except Exception:
        log.exception("Readiness check failed")
        db.session.rollback()
        return jsonify(status="unavailable", database="unreachable"), 503
    return jsonify(status="ok", database="ok"), 200
