"""The frame as served (specification sections 7.1, 8.5 and 12)."""

from __future__ import annotations

import re

import pytest

FRAME_PATHS = ["/", "/boards", "/handovers", "/notifications", "/settings", "/help"]


@pytest.mark.parametrize("path", FRAME_PATHS)
class TestEveryFramePage:
    def test_it_renders(self, client, path):
        assert client.get(path).status_code == 200

    def test_it_declares_its_language(self, client, path):
        assert b'<html lang="en"' in client.get(path).data

    def test_it_has_a_title(self, client, path):
        body = client.get(path).data.decode()
        title = re.search(r"<title>(.*?)</title>", body)
        assert title and "Astra Tasks" in title.group(1)

    def test_it_carries_the_security_headers(self, client, path):
        headers = client.get(path).headers
        assert "nonce-" in headers["Content-Security-Policy"]
        assert headers["X-Content-Type-Options"] == "nosniff"

    def test_it_offers_the_skip_link(self, client, path):
        assert b'class="skip-link"' in client.get(path).data

    def test_it_has_the_polite_live_region(self, client, path):
        assert b'aria-live="polite"' in client.get(path).data


class TestTheHeadScript:
    """Section 8.5 and 12: inline, nonced, and allowed by the policy."""

    def test_the_inline_script_carries_the_nonce_from_the_header(self, client):
        response = client.get("/")
        body = response.data.decode()
        nonce = re.search(r"'nonce-([^']+)'", response.headers["Content-Security-Policy"])
        assert nonce
        assert f'<script nonce="{nonce.group(1)}">' in body

    def test_the_theme_script_reads_the_cookie(self, client):
        assert b"astra_theme" in client.get("/").data

    def test_the_server_renders_the_cookie_theme(self, client):
        client.set_cookie("astra_theme", "dark")
        assert b'data-theme="dark"' in client.get("/").data

    def test_an_unknown_cookie_value_falls_back_to_auto(self, client):
        client.set_cookie("astra_theme", "sepia")
        assert b'data-theme-choice="auto"' in client.get("/").data


class TestTheLogo:
    """Section 8.1."""

    def test_both_variants_are_offered_to_the_client(self, client):
        body = client.get("/").data.decode()
        assert "astra-logo-day.png" in body
        assert "astra-logo-night.png" in body

    def test_the_day_logo_is_served_in_day_mode(self, client):
        client.set_cookie("astra_theme", "light")
        body = client.get("/").data.decode()
        assert 'src="/static/brand/astra-logo-day.png"' in body

    def test_the_night_logo_is_served_in_night_mode(self, client):
        client.set_cookie("astra_theme", "dark")
        body = client.get("/").data.decode()
        assert 'src="/static/brand/astra-logo-night.png"' in body

    @pytest.mark.parametrize(
        "asset",
        [
            "/static/brand/astra-logo-day.png",
            "/static/brand/astra-logo-night.png",
            "/static/brand/favicon.png",
            "/static/brand/favicon.ico",
        ],
    )
    def test_the_brand_assets_are_served(self, client, asset):
        assert client.get(asset).status_code == 200

    def test_the_supplied_artwork_is_213_by_87(self):
        """Section 8.1. Guards against a replacement of the wrong size."""
        import pathlib
        import struct

        brand = pathlib.Path(__file__).resolve().parents[2] / "app" / "static" / "brand"
        for name in ("astra-logo-day.png", "astra-logo-night.png"):
            data = (brand / name).read_bytes()
            assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{name} is not a PNG"
            width, height = struct.unpack(">II", data[16:24])
            assert (width, height) == (213, 87), f"{name} is {width}x{height}"


class TestTheFont:
    """Section 8.4: Manrope, self-hosted as WOFF2 with its license."""

    @pytest.mark.parametrize(
        "asset",
        ["/static/fonts/manrope-latin.woff2", "/static/fonts/manrope-latin-ext.woff2"],
    )
    def test_the_font_is_served_from_this_app(self, client, asset):
        assert client.get(asset).status_code == 200

    def test_the_licence_ships_beside_it(self):
        import pathlib

        licence = (
            pathlib.Path(__file__).resolve().parents[2] / "app" / "static" / "fonts" / "OFL.txt"
        )
        assert licence.is_file()
        assert "SIL Open Font License" in licence.read_text(encoding="utf-8")

    def test_the_stylesheet_falls_back_to_system_fonts(self, client):
        css = client.get("/static/css/tokens.css").data.decode()
        assert "system-ui, sans-serif" in css

    def test_nothing_is_loaded_from_a_cdn(self, client):
        """Section 2: SortableJS, icons and fonts live in the repository."""
        body = client.get("/").data.decode()
        for host in ("fonts.googleapis.com", "fonts.gstatic.com", "cdn.", "unpkg.com", "jsdelivr"):
            assert host not in body


class TestNavigation:
    def test_the_sections_from_7_1_are_listed_in_order(self, client):
        body = client.get("/").data.decode()
        order = [
            body.index(name)
            for name in ["Dashboard", "Boards", "Handovers", "Notifications", "Settings", "Help"]
        ]
        assert order == sorted(order)

    def test_the_current_page_is_marked(self, client):
        assert b'aria-current="page"' in client.get("/boards").data

    def test_members_never_see_the_new_task_button(self, client):
        """Section 7.1: admins only. Nobody is signed in here."""
        assert b"New task" not in client.get("/").data
