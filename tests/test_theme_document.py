"""Tests for the canonical app-neutral ThemeDocument."""

from __future__ import annotations

import json
import re
import unittest

from tests.common import reset_environment
from monet_gnome.palette import (
    MATERIAL_ROLES,
    SEMANTIC_ROLES,
    build_builtin_palette,
)
from monet_gnome.theme_document import (
    SCHEMA_VERSION,
    SYNTAX_TOKENS,
    TERMINAL_ANSI_TOKENS,
    TERMINAL_TOKENS,
    UI_TOKENS,
    ThemeDocument,
)

HEX_RE = re.compile(r"^#[0-9a-f]{6}$")
ANSI_BASE_TOKENS = ("red", "green", "yellow", "blue", "magenta", "cyan")


class ThemeDocumentTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.palette = build_builtin_palette(
            "#3584e4", "expressive", ["#3584e4", "#7a3e9d"], 1
        )
        self.document = ThemeDocument.from_palette(self.palette)

    def test_metadata_and_modes(self) -> None:
        document = self.document
        self.assertEqual(document.schema_version, SCHEMA_VERSION)
        self.assertEqual(document.engine, "builtin")
        self.assertEqual(document.scheme, "expressive")
        self.assertEqual(document.scheme_label, "Expressive")
        self.assertEqual(document.seed, "#3584e4")
        self.assertEqual(document.source_index, 1)
        self.assertEqual(document.source_colors, ("#3584e4", "#7a3e9d"))
        self.assertIs(document.mode("dark"), document.dark)
        self.assertIs(document.mode("light"), document.light)
        self.assertIs(document.mode("anything else"), document.light)

    def test_token_keys_and_order(self) -> None:
        self.assertEqual(len(TERMINAL_ANSI_TOKENS), 16)
        for theme in (self.document.light, self.document.dark):
            self.assertEqual(tuple(theme.ui), UI_TOKENS)
            self.assertEqual(tuple(theme.terminal), TERMINAL_TOKENS)
            self.assertEqual(tuple(theme.syntax), SYNTAX_TOKENS)

    def test_palette_roles_are_complete_and_copied(self) -> None:
        expected = set(MATERIAL_ROLES) | set(SEMANTIC_ROLES)
        for mode, theme in (("light", self.document.light), ("dark", self.document.dark)):
            source = self.palette.roles(mode)
            self.assertEqual(set(theme.palette), expected)
            for role in expected:
                self.assertEqual(theme.palette[role], source[role])

        # Later mutations of the Palette must not leak into the document.
        original = self.document.light.palette["primary"]
        self.palette.light["primary"] = "#123456"
        self.palette.source_colors.append("#ffffff")
        self.assertEqual(self.document.light.palette["primary"], original)
        self.assertEqual(self.document.source_colors, ("#3584e4", "#7a3e9d"))

    def test_all_tokens_are_lowercase_hex(self) -> None:
        for theme in (self.document.light, self.document.dark):
            for mapping in (theme.palette, theme.ui, theme.terminal, theme.syntax):
                for name, value in mapping.items():
                    self.assertRegex(value, HEX_RE, name)

    def test_ui_mapping(self) -> None:
        roles = self.palette.light
        ui = self.document.light.ui
        self.assertEqual(ui["background"], roles["background"])
        self.assertEqual(ui["foreground"], roles["on_background"])
        self.assertEqual(ui["surface"], roles["surface"])
        self.assertEqual(ui["surface_lowest"], roles["surface_container_lowest"])
        self.assertEqual(ui["accent"], roles["primary"])
        self.assertEqual(ui["on_accent"], roles["on_primary"])
        self.assertEqual(ui["accent_container"], roles["primary_container"])
        self.assertEqual(ui["selection"], roles["primary_container"])
        self.assertEqual(ui["selection_foreground"], roles["on_primary_container"])
        self.assertEqual(ui["border"], roles["outline_variant"])
        self.assertEqual(ui["border_focus"], roles["primary"])
        self.assertEqual(ui["warning"], roles["warning"])
        self.assertEqual(ui["on_warning"], roles["on_warning"])
        self.assertEqual(ui["warning_container"], roles["warning_container"])

    def test_terminal_mapping(self) -> None:
        for mode in ("light", "dark"):
            roles = self.palette.roles(mode)
            terminal = self.document.mode(mode).terminal
            self.assertEqual(terminal["foreground"], roles["on_surface"])
            self.assertEqual(terminal["background"], roles["surface"])
            self.assertEqual(terminal["cursor"], roles["primary"])
            self.assertEqual(terminal["cursor_foreground"], roles["on_primary"])
            self.assertEqual(
                terminal["selection_background"], roles["primary_container"]
            )
            self.assertEqual(
                terminal["selection_foreground"], roles["on_primary_container"]
            )
            self.assertEqual(
                terminal["titlebar_background"], roles["surface_container"]
            )
            self.assertEqual(terminal["titlebar_foreground"], roles["on_surface"])
            self.assertEqual(terminal["red"], roles["error"])
            self.assertEqual(terminal["green"], roles["success"])
            self.assertEqual(terminal["yellow"], roles["warning"])
            self.assertEqual(terminal["blue"], roles["primary"])
            self.assertEqual(terminal["magenta"], roles["tertiary"])
            self.assertEqual(terminal["cyan"], roles["secondary"])

    def test_bright_ansi_colors_differ_from_base(self) -> None:
        for mode in ("light", "dark"):
            terminal = self.document.mode(mode).terminal
            for name in ANSI_BASE_TOKENS:
                self.assertNotEqual(
                    terminal[f"bright_{name}"], terminal[name], f"{mode} {name}"
                )
            self.assertNotEqual(terminal["bright_black"], terminal["black"])
            self.assertNotEqual(terminal["bright_white"], terminal["white"])

    def test_syntax_mapping(self) -> None:
        roles = self.palette.dark
        syntax = self.document.dark.syntax
        self.assertEqual(syntax["text"], roles["on_surface"])
        self.assertEqual(syntax["comment"], roles["on_surface_variant"])
        self.assertEqual(syntax["keyword"], roles["primary"])
        self.assertEqual(syntax["string"], roles["tertiary"])
        self.assertEqual(syntax["function"], roles["primary"])
        self.assertEqual(syntax["invalid"], roles["error"])
        self.assertEqual(syntax["added"], roles["success"])
        self.assertEqual(syntax["deleted"], roles["error"])
        self.assertEqual(syntax["modified"], roles["warning"])

    def test_light_and_dark_tokens_differ(self) -> None:
        self.assertNotEqual(
            self.document.light.ui["surface"], self.document.dark.ui["surface"]
        )
        self.assertNotEqual(
            self.document.light.terminal["background"],
            self.document.dark.terminal["background"],
        )

    def test_to_dict_shape_and_json_roundtrip(self) -> None:
        data = self.document.to_dict()
        self.assertEqual(
            set(data),
            {
                "schema_version",
                "engine",
                "scheme",
                "scheme_label",
                "seed",
                "source_index",
                "source_colors",
                "light",
                "dark",
            },
        )
        self.assertEqual(data["schema_version"], SCHEMA_VERSION)
        self.assertEqual(data["source_colors"], ["#3584e4", "#7a3e9d"])
        for mode in ("light", "dark"):
            self.assertEqual(
                set(data[mode]), {"palette", "ui", "terminal", "syntax"}
            )
        encoded = json.dumps(data, sort_keys=True)
        self.assertEqual(json.loads(encoded), data)

    def test_returned_data_is_a_copy(self) -> None:
        source_colors = self.document.source_colors
        data = self.document.to_dict()
        data["source_colors"].append("#ffffff")
        data["light"]["ui"]["accent"] = "#123456"
        data["dark"]["palette"]["primary"] = "#654321"
        self.assertEqual(self.document.source_colors, source_colors)
        self.assertNotEqual(self.document.light.ui["accent"], "#123456")
        self.assertNotEqual(self.document.dark.palette["primary"], "#654321")


if __name__ == "__main__":
    unittest.main()
