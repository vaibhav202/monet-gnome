"""Tests for the Zed theme family and JSONC settings adapter."""

from __future__ import annotations

import json
import re
import unittest

from tests.common import reset_environment
from monet_gnome import zed
from monet_gnome.palette import build_builtin_palette
from monet_gnome.state import State
from monet_gnome.theme_document import ThemeDocument

HEX_RE = re.compile(r"^#[0-9a-f]{6}([0-9a-f]{2})?$")


def _contrast(first: str, second: str) -> float:
    """WCAG relative-luminance contrast ratio between two RGB hex colors."""

    def channel(value: int) -> float:
        value /= 255.0
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    def luminance(hex_color: str) -> float:
        red, green, blue = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
        return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue)

    first_lum, second_lum = luminance(first), luminance(second)
    higher, lower = max(first_lum, second_lum), min(first_lum, second_lum)
    return (higher + 0.05) / (lower + 0.05)
SETTINGS_FIXTURE = """// Zed settings
//
// Keep these comments.
{
  // Panel layout stays unchanged.
  "project_panel": {
    "dock": "left",
  },
  "theme": {
    "mode": "dark",
    "light": "One Light",
    "dark": "One Dark",
  },
}
"""


class ZedTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        palette = build_builtin_palette(
            "#3584e4", "expressive", ["#3584e4", "#7a3e9d"], 1
        )
        self.document = ThemeDocument.from_palette(palette)
        self.state = State()

    def test_render_theme_family_structure(self) -> None:
        data = json.loads(zed.render_theme(self.document))
        self.assertEqual(data["$schema"], "https://zed.dev/schema/themes/v0.2.0.json")
        self.assertEqual(data["name"], zed.THEME_FAMILY)
        self.assertEqual(data["author"], "Monet GNOME")
        self.assertEqual(
            [theme["name"] for theme in data["themes"]],
            [zed.LIGHT_THEME, zed.DARK_THEME],
        )
        self.assertEqual(
            [theme["appearance"] for theme in data["themes"]], ["light", "dark"]
        )
        for theme, mode_theme in zip(
            data["themes"], (self.document.light, self.document.dark)
        ):
            style = theme["style"]
            self.assertGreaterEqual(len(style), 140)
            self.assertIn("syntax", style)
            self.assertIn("terminal.ansi.bright_magenta", style)
            self.assertIn("search.active_match_background", style)
            self.assertEqual(style["background.appearance"], "opaque")
            # Transparent tokens keep the palette's RGB instead of a
            # stock literal black.
            self.assertEqual(
                style["border.transparent"], f"{mode_theme.ui['outline_variant']}00"
            )
            self.assertEqual(
                style["ghost_element.background"], f"{mode_theme.ui['surface']}00"
            )
            self.assertEqual(
                style["scrollbar.track.background"], f"{mode_theme.ui['surface']}00"
            )
            self.assertNotIn("#00000000", style.values())
            self.assertEqual(len(style["accents"]), 6)
            self.assertEqual(len(style["players"]), 8)
            for name, value in style.items():
                if name in ("accents", "players", "syntax", "background.appearance"):
                    continue
                if value is None:
                    continue
                self.assertRegex(value, HEX_RE, f"{theme['name']} {name}")

    def test_render_theme_uses_canonical_tokens(self) -> None:
        data = json.loads(zed.render_theme(self.document))
        light = data["themes"][0]["style"]
        dark = data["themes"][1]["style"]
        light_theme = self.document.light
        dark_theme = self.document.dark
        self.assertEqual(light["background"], f"{light_theme.ui['background']}ff")
        self.assertEqual(dark["background"], f"{dark_theme.ui['background']}ff")
        self.assertEqual(
            light["editor.background"], f"{light_theme.ui['surface_lowest']}ff"
        )
        self.assertEqual(
            dark["terminal.ansi.red"], f"{dark_theme.terminal['red']}ff"
        )
        self.assertEqual(
            light["terminal.ansi.bright_blue"],
            f"{light_theme.terminal['bright_blue']}ff",
        )
        self.assertEqual(
            dark["syntax"]["keyword"]["color"],
            f"{dark_theme.syntax['keyword']}ff",
        )
        self.assertNotEqual(light["background"], dark["background"])

    def test_borders_are_subtle_state_layers(self) -> None:
        data = json.loads(zed.render_theme(self.document))
        for theme, mode in zip(
            data["themes"], (self.document.light, self.document.dark)
        ):
            style = theme["style"]
            background = mode.ui["background"]
            # Blended toward the surface instead of the raw outline roles.
            self.assertNotEqual(style["border"], f"{mode.ui['outline']}ff")
            self.assertNotEqual(
                style["border.variant"], f"{mode.ui['outline_variant']}ff"
            )
            # Well below the raw outline contrast (~5-7x) but still visible.
            self.assertLess(_contrast(style["border"][:7], background), 2.5)
            self.assertGreater(_contrast(style["border"][:7], background), 1.05)
            self.assertLess(_contrast(style["border.variant"][:7], background), 2.0)
            self.assertLess(
                _contrast(style["pane_group.border"][:7], background), 2.0
            )
            for name in ("hidden.border", "ignored.border", "unreachable.border"):
                self.assertLess(_contrast(style[name][:7], background), 2.0)
                self.assertNotEqual(style[name], style["border.focused"])
            # Focus and selection keep the accent role for clear distinction.
            self.assertEqual(style["border.focused"], f"{mode.ui['border_focus']}ff")
            self.assertEqual(style["border.selected"], f"{mode.ui['accent']}ff")
            self.assertEqual(
                style["pane.focused_border"], f"{mode.ui['border_focus']}ff"
            )
            self.assertGreater(
                _contrast(style["border.focused"][:7], background), 2.5
            )

    def test_parse_jsonc_handles_comments_and_trailing_commas(self) -> None:
        fixture = """{
  // line comment
  "url": "https://example.com/a//b",
  "glob": "/* not a comment */",
  /* block
     comment */
  "list": [1, 2, 3,],
  "flag": true,
}
"""
        parsed = zed.parse_jsonc(fixture)
        self.assertEqual(parsed["url"], "https://example.com/a//b")
        self.assertEqual(parsed["glob"], "/* not a comment */")
        self.assertEqual(parsed["list"], [1, 2, 3])
        self.assertIs(parsed["flag"], True)

    def test_set_property_preserves_comments_and_unknown_keys(self) -> None:
        value = {"mode": "system", "light": "Monet Light", "dark": "Monet Dark"}
        updated = zed._set_property(SETTINGS_FIXTURE, "theme", value)
        self.assertIn("// Keep these comments.", updated)
        self.assertIn("// Panel layout stays unchanged.", updated)
        parsed = zed.parse_jsonc(updated)
        self.assertEqual(parsed["theme"], value)
        self.assertEqual(parsed["project_panel"], {"dock": "left"})
        self.assertIn(
            '"theme": {"mode": "system", "light": "Monet Light", "dark": "Monet Dark"}',
            updated,
        )

    def test_set_property_inserts_missing_theme(self) -> None:
        text = '// header\n{\n  "ui_font_size": 16\n}\n'
        updated = zed._set_property(text, "theme", {"mode": "system"})
        self.assertIn("// header", updated)
        parsed = zed.parse_jsonc(updated)
        self.assertEqual(parsed["ui_font_size"], 16)
        self.assertEqual(parsed["theme"], {"mode": "system"})

    def test_set_property_creates_object_from_empty_text(self) -> None:
        updated = zed._set_property("", "theme", {"mode": "system"})
        self.assertEqual(json.loads(updated), {"theme": {"mode": "system"}})

    def test_remove_property_keeps_other_settings(self) -> None:
        updated, found = zed._remove_property(SETTINGS_FIXTURE, "theme")
        self.assertTrue(found)
        parsed = zed.parse_jsonc(updated)
        self.assertNotIn("theme", parsed)
        self.assertEqual(parsed["project_panel"], {"dock": "left"})
        self.assertIn("// Keep these comments.", updated)

    def test_apply_and_reset_roundtrip(self) -> None:
        settings = zed.settings_path()
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(SETTINGS_FIXTURE, encoding="utf-8")

        detail, warnings = zed.apply(self.document, self.state)

        self.assertEqual(warnings, [])
        self.assertIn("settings updated", detail)
        self.assertEqual(
            zed.theme_path().read_text(encoding="utf-8"),
            zed.render_theme(self.document),
        )
        self.assertTrue(zed.has_state(self.state))
        parsed = zed.parse_jsonc(settings.read_text(encoding="utf-8"))
        self.assertEqual(
            parsed["theme"],
            {"mode": "system", "light": zed.LIGHT_THEME, "dark": zed.DARK_THEME},
        )
        self.assertEqual(parsed["project_panel"], {"dock": "left"})
        self.assertIn("// Keep these comments.", settings.read_text(encoding="utf-8"))
        original = State().data["original"][zed.STATE_KEY]
        self.assertEqual(
            original,
            {
                "present": True,
                "value": {"mode": "dark", "light": "One Light", "dark": "One Dark"},
                "settings_existed": True,
            },
        )

        detail, warnings = zed.reset(self.state)

        self.assertEqual(warnings, [])
        self.assertIn("Restored Zed settings", detail)
        self.assertFalse(zed.theme_path().exists())
        restored = zed.parse_jsonc(settings.read_text(encoding="utf-8"))
        self.assertEqual(
            restored["theme"],
            {"mode": "dark", "light": "One Light", "dark": "One Dark"},
        )
        self.assertEqual(restored["project_panel"], {"dock": "left"})
        self.assertIn("// Keep these comments.", settings.read_text(encoding="utf-8"))
        self.assertFalse(zed.has_state(self.state))
        self.assertNotIn(zed.STATE_KEY, State().data["original"])

    def test_apply_creates_files_and_reset_removes_them(self) -> None:
        self.assertFalse(zed.settings_path().exists())
        detail, warnings = zed.apply(self.document, self.state)
        self.assertEqual(warnings, [])
        self.assertIn("settings updated", detail)
        self.assertTrue(zed.theme_path().is_file())
        self.assertTrue(zed.settings_path().is_file())
        parsed = zed.parse_jsonc(zed.settings_path().read_text(encoding="utf-8"))
        self.assertEqual(parsed["theme"]["light"], zed.LIGHT_THEME)

        zed.reset(self.state)

        self.assertFalse(zed.theme_path().exists())
        self.assertFalse(zed.settings_path().exists())
        self.assertEqual(State().data["original"], {})

    def test_reset_preserves_settings_changed_after_apply(self) -> None:
        settings = zed.settings_path()
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(SETTINGS_FIXTURE, encoding="utf-8")
        zed.apply(self.document, self.state)
        updated = settings.read_text(encoding="utf-8").replace(
            '"project_panel": {', '"font_size": 18,\n  "project_panel": {'
        )
        settings.write_text(updated, encoding="utf-8")

        zed.reset(self.state)

        parsed = zed.parse_jsonc(settings.read_text(encoding="utf-8"))
        self.assertEqual(parsed["font_size"], 18)
        self.assertEqual(parsed["project_panel"], {"dock": "left"})
        self.assertEqual(parsed["theme"]["light"], "One Light")

    def test_apply_backs_up_and_reset_restores_existing_theme_file(self) -> None:
        path = zed.theme_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        original = '{"name": "User theme"}\n'
        path.write_text(original, encoding="utf-8")

        zed.apply(self.document, self.state)
        self.assertNotEqual(path.read_text(encoding="utf-8"), original)

        zed.reset(self.state)

        self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_dry_run_writes_nothing(self) -> None:
        detail, warnings = zed.apply(self.document, self.state, dry_run=True)
        self.assertEqual(warnings, [])
        self.assertIn("(dry run)", detail)
        self.assertFalse(zed.theme_path().exists())
        self.assertFalse(zed.settings_path().exists())
        self.assertEqual(self.state.data["files"], {})
        self.assertEqual(self.state.data["original"], {})

        reset_detail, reset_warnings = zed.reset(self.state, dry_run=True)
        self.assertEqual(reset_warnings, [])
        self.assertIn("Would restore", reset_detail)

    def test_invalid_settings_warns_and_is_left_untouched(self) -> None:
        settings = zed.settings_path()
        settings.parent.mkdir(parents=True, exist_ok=True)
        broken = '{ "theme": { "mode": "system"'
        settings.write_text(broken, encoding="utf-8")

        detail, warnings = zed.apply(self.document, self.state)

        self.assertFalse(warnings == [])
        self.assertIn("Could not parse Zed settings.json", warnings[0])
        self.assertIn("left untouched", warnings[-1])
        self.assertEqual(settings.read_text(encoding="utf-8"), broken)
        self.assertTrue(zed.theme_path().is_file())
        self.assertNotIn(zed.STATE_KEY, self.state.data["original"])
        self.assertIn("Monet theme family", detail)
        self.assertNotIn("settings updated", detail)

    def test_non_object_settings_warns(self) -> None:
        settings = zed.settings_path()
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text("[1, 2, 3]\n", encoding="utf-8")

        _, warnings = zed.apply(self.document, self.state)

        self.assertTrue(any("JSON object" in warning for warning in warnings))
        self.assertEqual(settings.read_text(encoding="utf-8"), "[1, 2, 3]\n")


if __name__ == "__main__":
    unittest.main()
