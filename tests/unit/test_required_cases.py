"""Section 14's 27 cases, and section 13's commands, tied to the code.

`docs/TESTS.md` says where each required case is proved. A table is only
worth having if it cannot drift, so this reads the specification and the
table together: a case that loses its row, or a row that names a module
nobody kept, fails here rather than at review time.

It proves the map, not the cases. Each case is proved by the module its
row names.
"""

from __future__ import annotations

import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SPEC = ROOT / "docs" / "BUILD_SPEC.md"
MAP = ROOT / "docs" / "TESTS.md"

#: Every command section 13 says must work, as `flask --app wsgi <name>`.
#: `db upgrade` comes from Flask-Migrate and `run` from Flask itself, so
#: they are listed apart from the three this project registers.
OWN_COMMANDS = {"create-admin", "seed-demo", "worker"}


def section(text: str, heading: str) -> str:
    """The body of one `## ` section, up to the next one."""
    start = text.index(heading)
    rest = text.index("\n## ", start + len(heading))
    return text[start:rest]


@pytest.fixture(scope="module")
def spec() -> str:
    return SPEC.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def required(spec) -> dict[int, str]:
    """The numbered cases in section 14, by number."""
    body = section(spec, "## 14. Tests")
    found = dict(re.findall(r"^(\d{1,2})\. (.+)$", body, flags=re.M))
    return {int(number): text.strip() for number, text in found.items()}


@pytest.fixture(scope="module")
def mapped() -> dict[int, list[str]]:
    """The rows of docs/TESTS.md, by case number."""
    rows: dict[int, list[str]] = {}
    for line in MAP.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\|\s*(\d{1,2})\s*\|([^|]*)\|(.*)\|\s*$", line)
        if match:
            rows[int(match.group(1))] = re.findall(r"`([^`]+)`", match.group(3))
    return rows


class TestTheSpecificationStillAsksForTwentySeven:
    def test_section_14_numbers_its_cases_from_1_to_27(self, required):
        assert sorted(required) == list(range(1, 28)), (
            "Section 14 no longer numbers 27 cases. If the specification "
            "changed, docs/TESTS.md has to change with it."
        )

    def test_section_16_still_counts_them(self, spec):
        assert "all 27 tests pass" in spec


class TestEveryCaseIsMapped:
    def test_no_case_is_missing_from_the_map(self, required, mapped):
        assert sorted(mapped) == sorted(required), (
            f"docs/TESTS.md covers {sorted(mapped)}, section 14 asks for {sorted(required)}"
        )

    @pytest.mark.parametrize("number", range(1, 28))
    def test_the_module_a_case_names_exists(self, mapped, number):
        paths = mapped[number]
        assert paths, f"Case {number} names no test module"
        for path in paths:
            assert (ROOT / path).is_file(), f"Case {number} names {path}, which is not there"

    @pytest.mark.parametrize("number", range(1, 28))
    def test_the_module_a_case_names_says_so(self, mapped, number):
        """The module has to mention its own case, so a move is noticed."""
        wanted = re.compile(rf"\btest {number}\b", re.I)
        for path in mapped[number]:
            text = (ROOT / path).read_text(encoding="utf-8")
            assert wanted.search(text), (
                f"{path} is named for case {number} but never mentions it. "
                f"Say so in a docstring, or point the row at the module that does."
            )


class TestTheCommandsThatMustWork:
    def test_section_13_still_lists_them(self, spec):
        body = section(spec, "## 13. Project structure and commands")
        listed = set(re.findall(r"^flask --app wsgi ([a-z-]+)", body, flags=re.M))
        assert listed >= OWN_COMMANDS, f"Section 13 no longer lists {OWN_COMMANDS - listed}"

    @pytest.mark.parametrize("name", sorted(OWN_COMMANDS))
    def test_the_command_is_registered(self, app, name):
        assert name in app.cli.commands, f"`flask --app wsgi {name}` is not registered"

    def test_db_upgrade_is_there_too(self, app):
        """Flask-Migrate's group, which carries the migrations."""
        assert "db" in app.cli.commands
        assert "upgrade" in app.cli.commands["db"].commands


class TestWhatIsLeft:
    def test_the_map_says_the_deployment_is_outstanding(self):
        """The one part of section 16 that needs the owner, not the code."""
        text = MAP.read_text(encoding="utf-8")
        assert "deployed app" in text
        assert "Nothing has been deployed" in text
