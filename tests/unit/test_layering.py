"""The two structural rules the whole design rests on.

Section 4 and CLAUDE.md: only ``app/services/handover.py`` may change a
task's status or close a work session, and the rules live in services, never
in a view. Both are easy to break by accident and invisible in a normal test,
so they are checked by reading the source.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2] / "app"
HANDOVER = APP / "services" / "handover.py"

#: Writing any of these is how a task moves or a shift ends.
GUARDED = {"status", "ended_at", "end_reason"}


def python_files(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*.py") if path.name != "__pycache__")


def assignment_targets(tree: ast.AST):
    """Every ``something.attr = ...`` in a module, with its line."""
    for node in ast.walk(tree):
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AugAssign | ast.AnnAssign):
            targets = [node.target]
        for target in targets:
            if isinstance(target, ast.Attribute):
                yield target.attr, node.lineno


@pytest.mark.parametrize(
    "path",
    [path for path in python_files(APP) if path != HANDOVER and path.name != "models.py"],
    ids=lambda path: str(path.relative_to(APP)),
)
def test_only_the_handover_service_moves_a_task(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    offences = [
        f"line {line}: wrote .{attr}" for attr, line in assignment_targets(tree) if attr in GUARDED
    ]
    assert not offences, (
        f"{path.relative_to(APP)} changes a guarded field. Only "
        "app/services/handover.py may move a task or close a work session.\n" + "\n".join(offences)
    )


@pytest.mark.parametrize(
    "path",
    [
        path
        for path in python_files(APP)
        if "services" not in path.parts and path.name not in {"models.py", "cli.py"}
    ],
    ids=lambda path: str(path.relative_to(APP)),
)
def test_a_view_never_commits_without_a_service(path: Path):
    """A view may commit, but the decision has to be made in a service."""
    source = path.read_text(encoding="utf-8")
    if "db.session.add(" not in source:
        return
    assert "app.services" in source, (
        f"{path.relative_to(APP)} writes rows but imports no service. "
        "Rules live in app/services/, never in a view."
    )


def test_every_blueprint_lists_tasks_through_the_one_helper():
    """CLAUDE.md: list tasks through visible_tasks(user), nowhere else."""
    for path in python_files(APP):
        if "services" in path.parts or path.name == "models.py":
            continue
        source = path.read_text(encoding="utf-8")
        if "select(Task)" not in source:
            continue
        assert "visible_tasks" in source, (
            f"{path.relative_to(APP)} selects tasks directly. Go through "
            "visible_tasks(user) so the 404 rule cannot be forgotten."
        )
