"""SortableJS lives in the repository (specification section 2).

A dragging library loaded from a CDN would be a third party that can change
the board between one day and the next, and the Content-Security-Policy in
section 12 only allows scripts from this origin anyway.
"""

from __future__ import annotations

import pathlib

JS = pathlib.Path(__file__).resolve().parents[2] / "app" / "static" / "js"
VENDOR = JS / "vendor"


def test_sortable_is_in_the_repository():
    sortable = VENDOR / "sortable.esm.js"
    assert sortable.is_file(), "Section 2: SortableJS is stored in the repository"
    assert sortable.stat().st_size > 10_000


def test_its_licence_travels_with_it():
    licence = VENDOR / "SORTABLE-LICENSE.txt"
    assert licence.is_file()
    assert "MIT License" in licence.read_text(encoding="utf-8")


def test_the_version_is_written_down():
    head = (VENDOR / "sortable.esm.js").read_text(encoding="utf-8")[:400]
    assert "Sortable 1.15" in head


def test_no_script_of_ours_reaches_out_to_a_cdn():
    for path in JS.glob("*.js"):
        source = path.read_text(encoding="utf-8")
        for host in ("cdn.", "unpkg.com", "jsdelivr", "https://"):
            assert host not in source, f"{path.name} loads something from {host}"


def test_the_board_imports_it_from_there():
    board = (JS / "board.js").read_text(encoding="utf-8")
    assert "from './vendor/sortable.esm.js'" in board
