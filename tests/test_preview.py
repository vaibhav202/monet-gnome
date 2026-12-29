"""Preview CSS helpers and GTK CSS parse checks."""

from __future__ import annotations

import unittest

from tests.common import reset_environment  # noqa: F401
from monet_gnome import gtk_css, preview
from monet_gnome.palette import build_builtin_palette


def _parse_errors(css: str) -> list[str]:
    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    errors: list[str] = []
    provider = Gtk.CssProvider()
    provider.connect("parsing-error", lambda _provider, _section, error: errors.append(str(error)))
    provider.load_from_data(css.encode("utf-8"))
    return errors


class PreviewTests(unittest.TestCase):
    def setUp(self) -> None:
        palette = build_builtin_palette("#a2c630", "expressive")
        palette.source_colors = ["#a2c630", "#36341b", "#211c0f"]
        self.palette = palette

    def test_app_css_parses_cleanly_and_covers_classes(self) -> None:
        self.assertEqual(_parse_errors(preview.APP_CSS), [])
        for name in (
            "monet-preview-card",
            "monet-tile",
            "monet-tile-active",
            "monet-badge",
            "monet-swatch-dot",
            "monet-swatch-cell",
            "monet-preview-error",
            "monet-preview-hint",
        ):
            self.assertIn(f".{name}", preview.APP_CSS)
        # The preview error label follows the palette's legible warning color
        # instead of hardcoded Adwaita yellow.
        self.assertIn("color: @warning_color;", preview.APP_CSS)
        self.assertNotIn("#e5a50a", preview.APP_CSS)

    def test_swatch_entries_follow_display_order(self) -> None:
        entries = preview.swatch_entries(self.palette.dark)
        self.assertEqual(
            [label for label, _role, _hex in entries],
            ["Primary", "On primary", "Container", "Secondary", "Tertiary", "Surface", "Error", "Success"],
        )
        for label, role, value in entries:
            self.assertEqual(value, self.palette.dark[role])
        self.assertEqual(len(entries), 8)

    def test_preview_css_parses_and_contains_palette_colors(self) -> None:
        css = preview.render_preview_css(self.palette)
        self.assertEqual(_parse_errors(css), [])
        for mode in ("light", "dark"):
            roles = self.palette.roles(mode)
            self.assertIn(f".mp-{mode}-canvas" + " { background-color: " + roles["surface"], css)
            self.assertIn(".monet-badge-" + mode + " { background-color: " + roles["primary"], css)
            self.assertIn(roles["on_primary"], css.split(f".monet-badge-{mode}")[1])

    def test_swatch_and_source_css_parse(self) -> None:
        entries = preview.swatch_entries(self.palette.light)
        swatch_css = preview.render_swatch_css(entries)
        self.assertEqual(_parse_errors(swatch_css), [])
        for index, (_label, _role, value) in enumerate(entries):
            self.assertIn(f".monet-swatch-{index} {{ background-color: {value}; }}", swatch_css)

        source_css = preview.render_source_css(self.palette.source_colors, 1)
        self.assertEqual(_parse_errors(source_css), [])
        for index, value in enumerate(self.palette.source_colors):
            self.assertIn(f"button.monet-src-{index} {{ background-color: {value};", source_css)
        self.assertIn("button.monet-src-1.selected", source_css)
        self.assertNotIn("button.monet-src-0.selected", source_css)
        # Large lists (more than the six shown in the picker) still parse.
        many = [f"#{index:02x}{index:02x}{index:02x}" for index in range(12)]
        self.assertEqual(_parse_errors(preview.render_source_css(many, 11)), [])

    def test_describe_active(self) -> None:
        self.assertEqual(preview.describe_active({}), "Not applied yet")
        self.assertIn("Reset", preview.describe_active({"reset": True, "timestamp": "now"}))
        text = preview.describe_active(
            {"scheme_label": "Expressive", "mode": "dark", "seed": "#ff5500", "engine": "builtin", "ok": True}
        )
        self.assertEqual(text, "Expressive · dark · seed #ff5500 · builtin")


class GtkCssParseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.palette = build_builtin_palette("#a2c630", "tonal-spot")

    def test_gtk4_css_parses_without_errors(self) -> None:
        for mode in ("light", "dark"):
            css = gtk_css.render_gtk4_css(self.palette, mode)
            self.assertEqual(_parse_errors(css), [], mode)

    def test_gtk3_css_is_plain_and_balanced(self) -> None:
        import re

        for mode in ("light", "dark"):
            for modern in (True, False):
                css = gtk_css.render_gtk3_css(self.palette, mode, modern=modern)
                self.assertEqual(css.count("{"), css.count("}"), f"{mode} modern={modern}")
                defined = set(re.findall(r"@define-color\s+([a-zA-Z0-9_]+)", css))
                self.assertIn("accent_bg_color", defined)
                self.assertIn("theme_bg_color", defined)
                references = re.sub(r"@define-color\s+[a-zA-Z0-9_]+", "", css)
                used = set(re.findall(r"@([a-zA-Z0-9_]+)", references))
                self.assertTrue(used <= defined, f"undefined colors: {sorted(used - defined)}")


if __name__ == "__main__":
    unittest.main()
