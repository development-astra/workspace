"""The JSON error shape every API route uses (specification section 6).

    {"error": {"code": "task_locked",
               "message": "Maria is working on this task.",
               "fields": {}}}

    Use 400 for bad input, 401 when logged out, 403 for an admin-only action,
    404 when not visible, 409 for a rule conflict and 429 for a rate limit.
"""

from __future__ import annotations

from typing import Any

from flask import jsonify


class ApiError(Exception):
    """Raised anywhere under /api; turned into the shape above."""

    status = 400
    code = "bad_request"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status: int | None = None,
        fields: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status is not None:
            self.status = status
        self.fields = fields or {}
        self.extra = extra or {}

    def to_response(self):
        body = {"error": {"code": self.code, "message": self.message, "fields": self.fields}}
        body["error"].update(self.extra)
        return jsonify(body), self.status


class BadRequest(ApiError):
    status = 400
    code = "bad_request"


class NotSignedIn(ApiError):
    status = 401
    code = "not_signed_in"


class Forbidden(ApiError):
    """Section 3: an admin-only action is 403."""

    status = 403
    code = "forbidden"


class NotVisible(ApiError):
    """Section 3: unassigned members get 404, so a task's existence is hidden."""

    status = 404
    code = "not_found"

    def __init__(self, message: str = "That task does not exist.", **kwargs) -> None:
        super().__init__(message, **kwargs)


class Conflict(ApiError):
    """Section 4.2: reject every other change with 409."""

    status = 409
    code = "conflict"


class StaleVersion(Conflict):
    """Section 6: a stale version returns 409 and never overwrites silently."""

    code = "stale_version"


class TaskLocked(Conflict):
    code = "task_locked"


def register_api_errors(blueprint) -> None:
    """Attach the handlers that give every failure the shape above."""
    from werkzeug.exceptions import HTTPException

    @blueprint.errorhandler(ApiError)
    def _api_error(error: ApiError):
        return error.to_response()

    @blueprint.errorhandler(HTTPException)
    def _http_error(error: HTTPException):
        codes = {
            400: "bad_request",
            401: "not_signed_in",
            403: "forbidden",
            404: "not_found",
            405: "method_not_allowed",
            409: "conflict",
            413: "too_large",
            415: "unsupported_media_type",
            429: "rate_limited",
        }
        status = error.code or 500
        return (
            jsonify(
                {
                    "error": {
                        "code": codes.get(status, "error"),
                        "message": error.description or "Something went wrong.",
                        "fields": {},
                    }
                }
            ),
            status,
        )
