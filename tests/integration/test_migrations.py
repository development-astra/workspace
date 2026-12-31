"""The schema the migrations build must match the models (section 14, CI)."""

from __future__ import annotations

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

from app.extensions import db

EXPECTED_TABLES = {
    "users",
    "user_tokens",
    "shifts",
    "boards",
    "labels",
    "tasks",
    "task_assignees",
    "task_labels",
    "checklist_items",
    "work_sessions",
    "handover_notes",
    "comments",
    "comment_likes",
    "attachments",
    "notifications",
    "task_events",
}


def test_every_table_in_section_5_exists(app):
    with app.app_context():
        found = set(inspect(db.engine).get_table_names())
    missing = EXPECTED_TABLES - found
    assert not missing, f"Missing tables: {sorted(missing)}"


def test_models_and_migrations_agree(app):
    """`flask db upgrade` from empty must leave nothing for autogenerate to do."""
    with app.app_context(), db.engine.connect() as connection:
        context = MigrationContext.configure(
            connection,
            opts={"compare_type": True, "compare_server_default": False},
        )
        differences = compare_metadata(context, db.metadata)

    # Alembic reports indexes it did not create, such as those backing unique
    # constraints; only real structural drift matters here.
    meaningful = [
        difference
        for difference in differences
        if not (
            isinstance(difference, tuple)
            and difference[0] in ("add_index", "remove_index")
            and getattr(difference[1], "name", "").startswith("uq_")
        )
    ]
    assert meaningful == [], f"Models and migrations differ: {meaningful}"


def test_the_migration_downgrades_to_an_empty_schema(app):
    """Section 15 relies on App Platform rollbacks; the path must at least run."""
    from flask_migrate import downgrade, upgrade

    with app.app_context():
        downgrade(revision="base")
        remaining = set(inspect(db.engine).get_table_names()) - {"alembic_version"}
        assert remaining == set(), f"Left behind after downgrade: {sorted(remaining)}"
        upgrade()
