"""What a task may carry (specification section 11).

    Allow common images, PDF, Office files, text, CSV and ZIP. Check the
    actual content type as well as the extension. Reject SVG and HTML.

The point of these is the second sentence. An extension is a claim anybody
can make, so each check below renames one kind of file as another and
expects the upload to be refused.
"""

from __future__ import annotations

import pytest

from app.services import filetypes
from app.services.filetypes import FileRefused, check

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
GIF = b"GIF89a" + b"\x00" * 32
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 16
PDF = b"%PDF-1.7\n" + b"x" * 32
ZIP = b"PK\x03\x04" + b"\x00" * 32
OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 32
TEXT = b"Harbour Lane, 120.00, unpaid\n"


class TestTheKindsAllowed:
    @pytest.mark.parametrize(
        ("filename", "head", "content_type"),
        [
            ("photo.png", PNG, "image/png"),
            ("photo.jpg", JPEG, "image/jpeg"),
            ("photo.jpeg", JPEG, "image/jpeg"),
            ("animation.gif", GIF, "image/gif"),
            ("photo.webp", WEBP, "image/webp"),
            ("invoice.pdf", PDF, "application/pdf"),
            ("archive.zip", ZIP, "application/zip"),
            ("notes.txt", TEXT, "text/plain"),
            ("rows.csv", TEXT, "text/csv"),
        ],
    )
    def test_a_file_that_is_what_it_says(self, filename, head, content_type):
        _, found = check(filename, head)
        assert found == content_type

    def test_office_documents_are_zip_underneath(self):
        for name in ("report.docx", "sums.xlsx", "deck.pptx"):
            family, content_type = check(name, ZIP)
            assert family == filetypes.ZIP
            assert "openxmlformats" in content_type

    def test_older_office_documents_are_ole_underneath(self):
        for name in ("report.doc", "sums.xls", "deck.ppt"):
            family, _ = check(name, OLE)
            assert family == filetypes.OLE

    def test_the_extension_decides_the_stored_type_not_the_browser(self):
        """The browser's Content-Type never reaches this function at all."""
        _, content_type = check("rows.csv", TEXT)
        assert content_type == "text/csv"


class TestTheKindsRefused:
    @pytest.mark.parametrize(
        "filename", ["drawing.svg", "page.html", "page.htm", "feed.xml", "script.js"]
    )
    def test_markup_and_script_are_refused_by_name(self, filename):
        with pytest.raises(FileRefused, match="scripts"):
            check(filename, b"<svg xmlns='http://www.w3.org/2000/svg'></svg>")

    def test_an_unknown_extension_is_refused(self):
        with pytest.raises(FileRefused):
            check("program.exe", b"MZ\x90\x00")

    def test_a_file_with_no_extension_is_refused(self):
        with pytest.raises(FileRefused):
            check("README", TEXT)

    def test_an_executable_called_a_png_is_refused(self):
        with pytest.raises(FileRefused, match="not the PNG file it claims to be"):
            check("photo.png", b"MZ\x90\x00" + b"\x00" * 32)

    def test_svg_renamed_to_txt_is_refused(self):
        """The dangerous part of an SVG is the markup, not the extension."""
        with pytest.raises(FileRefused, match="Markup"):
            check("notes.txt", b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>")

    def test_html_renamed_to_csv_is_refused(self):
        with pytest.raises(FileRefused, match="Markup"):
            check("rows.csv", b"<!DOCTYPE html><html><body>hello")

    def test_a_pdf_renamed_to_csv_is_refused(self):
        with pytest.raises(FileRefused, match="not the CSV file"):
            check("rows.csv", PDF)

    def test_binary_rubbish_called_text_is_refused(self):
        with pytest.raises(FileRefused, match="not the TXT file"):
            check("notes.txt", b"\x00\x01\x02\x03" * 8)

    def test_a_path_in_the_name_does_not_change_the_extension(self):
        with pytest.raises(FileRefused, match="scripts"):
            check("../../etc/evil.svg", b"<svg></svg>")


class TestTheSniffer:
    def test_it_reads_enough_bytes_for_every_signature(self):
        assert filetypes.SNIFF_BYTES >= 32

    def test_it_says_nothing_about_a_file_it_has_no_signature_for(self):
        assert filetypes.family_of(TEXT) is None

    def test_a_cut_off_character_at_the_end_is_not_a_failure(self):
        """The caller only reads the first few hundred bytes."""
        sample = ("é" * 200).encode("utf-8")[: filetypes.SNIFF_BYTES - 1]
        assert filetypes.looks_like_text(sample)

    def test_a_byte_order_mark_is_still_text(self):
        assert filetypes.looks_like_text(b"\xef\xbb\xbfHello")
