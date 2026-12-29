"""Every permission check, in one place (specification section 3).

    Enforce every rule on the server. Hiding a button is not enough.
    Keep the checks in one module, app/services/permissions.py, and use one
    query helper, visible_tasks(user), everywhere tasks are listed.

`visible_tasks` and the task-level rules arrive in step 4, with boards and
tasks. Step 3 needs only the two role checks.
"""

from __future__ import annotations

from functools import wraps

from flask import abort
from flask_login import current_user


def is_admin(user) -> bool:
    return bool(getattr(user, "is_authenticated", False) and getattr(user, "is_admin", False))


def admin_required(view):
    """403 for a signed-in member, the login page for a visitor.

    Section 3: an admin-only action is 403, not 404. The 404 rule is about not
    revealing that a *task* exists; the People screens are no secret.
    """

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not getattr(current_user, "is_authenticated", False):
            from flask import current_app, redirect, request, url_for

            del current_app
            return redirect(url_for("auth.login", next=request.full_path))
        if not is_admin(current_user):
            abort(403)
        return view(*args, **kwargs)

    return wrapped
