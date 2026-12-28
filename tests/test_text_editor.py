"""Tests for GNOME Text Editor (GtkSourceView) theming."""

from __future__ import annotations

import shutil
import unittest
import xml.etree.ElementTree as ET

from tests.common import reset_environment
from monet_gnome import colors, gsettings, text_editor
from monet_gnome.palette import build_builtin_palette
from monet_gnome.state import State
from monet_gnome.theme_document import ThemeDocument

SCHEMA = "org.gnome.TextEditor"
STYLE_ATTRIBUTES = frozenset(
    {
        "name",
        "foreground",
        "background",
        "line-background",
        "bold",
        "italic",
        "underline",
        "strikethrough",
        "scale",
    }
)
EXPANDED_STYLE_NAMES = (
    "background-pattern",
    "selection-unfocused",
    "def:doc-comment",
    "def:doc-comment-element",
    "def:reserved",
    "def:boolean",
    "def:decimal",
    "def:floating-point",
    "def:base-n-integer",
    "def:float",
    "def:hexadecimal",
    "def:octal",
    "def:complex",
    "def:line-continue",
    "def:punctuation",
    "def:specials",
    "def:preformatted-section",
    "def:inline-code",
    "def:emphasis",
    "def:strong-emphasis",
    "def:underlined",
    "def:list-marker",
    "def:thematic-break",
    "def:link-destination",
    "def:link-symbol",
    "def:net-address",
    "def:email-address",
    "def:deletion",
)


def _contrast(first: str, second: str) -> float:
    def channel(value: int) -> float:
        value /= 255.0
        return (
            value / 12.92
            if value <= 0.04045
            else ((value + 0.055) / 1.055) ** 2.4
        )

    first_rgb = colors.hex_to_rgb(first)
    second_rgb = colors.hex_to_rgb(second)
    first_lum = sum(
        weight * channel(component)
        for weight, component in zip((0.2126, 0.7152, 0.0722), first_rgb)
    )
    second_lum = sum(
        weight * channel(component)
        for weight, component in zip((0.2126, 0.7152, 0.0722), second_rgb)
    )
    higher, lower = max(first_lum, second_lum), min(first_lum, second_lum)
    return (higher + 0.05) / (lower + 0.05)


class TextEditorTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        shutil.rmtree(text_editor.styles_dir(), ignore_errors=True)
        palette = build_builtin_palette("#3584e4", "expressive")
        self.document = ThemeDocument.from_palette(palette)
        self.state = State()
        available, _detail = text_editor.available()
        if not available:
            self.skipTest("GNOME Text Editor schema not installed")

    def test_render_scheme_is_valid_xml_with_syntax_colors(self) -> None:
        for mode, sid in (("light", "monet-light"), ("dark", "monet-dark")):
            xml_text = text_editor.render_scheme(self.document, mode)
            root = ET.fromstring(xml_text)
            self.assertEqual(root.tag, "style-scheme")
            self.assertEqual(root.get("id"), sid)
            styles = {s.get("name"): s for s in root.iter("style")}
            syntax = self.document.mode(mode).syntax
            self.assertEqual(styles["def:keyword"].get("foreground"), syntax["keyword"])
            self.assertEqual(styles["def:string"].get("foreground"), syntax["string"])
            self.assertEqual(styles["def:comment"].get("foreground"), syntax["comment"])
            self.assertEqual(styles["text"].get("foreground"), syntax["text"])
            self.assertEqual(
                styles["text"].get("background"),
                self.document.mode(mode).ui["background"],
            )

    def test_render_scheme_expanded_styles_and_schema_shape(self) -> None:
        for mode, sid in (("light", "monet-light"), ("dark", "monet-dark")):
            with self.subTest(mode=mode):
                theme = self.document.mode(mode)
                root = ET.fromstring(text_editor.render_scheme(self.document, mode))
                self.assertEqual(root.tag, "style-scheme")
                self.assertEqual(root.get("id"), sid)
                self.assertRegex(root.get("id", ""), r"^[a-zA-Z0-9_-]+$")
                self.assertEqual(root.get("version"), "1.0")
                self.assertEqual(
                    root.get("name") or root.get("_name"),
                    "Monet Dark" if mode == "dark" else "Monet Light",
                )
                self.assertTrue((root.findtext("author") or "").strip())
                self.assertTrue((root.findtext("description") or "").strip())
                styles = list(root.iter("style"))
                names = [style.get("name") for style in styles]
                self.assertEqual(len(names), len(set(names)))
                for style in styles:
                    self.assertTrue(style.get("name"))
                    self.assertLessEqual(
                        set(style.attrib), STYLE_ATTRIBUTES, style.get("name")
                    )
                    for boolean in ("bold", "italic", "strikethrough"):
                        if boolean in style.attrib:
                            self.assertIn(style.attrib[boolean], ("true", "false"))
                    for color_attr in ("foreground", "background", "line-background"):
                        if color_attr in style.attrib:
                            self.assertRegex(
                                style.attrib[color_attr], r"^#[0-9a-fA-F]{6}$"
                            )
                by_name = {style.get("name"): style for style in styles}
                for name in EXPANDED_STYLE_NAMES:
                    self.assertIn(name, by_name, name)
                self.assertEqual(
                    by_name["background-pattern"].get("background"),
                    theme.ui["surface_low"],
                )
                self.assertEqual(
                    by_name["selection-unfocused"].get("background"),
                    theme.ui["surface_high"],
                )
                self.assertEqual(
                    theme.syntax["punctuation"], theme.ui["on_surface_variant"]
                )
                self.assertEqual(
                    by_name["def:punctuation"].get("foreground"),
                    theme.syntax["punctuation"],
                )
                self.assertEqual(
                    by_name["def:underlined"].get("underline"), "single"
                )
                self.assertEqual(
                    by_name["def:deletion"].get("strikethrough"), "true"
                )
                self.assertEqual(
                    by_name["def:link-destination"].get("italic"), "true"
                )

    def test_rendered_styles_meet_contrast_targets(self) -> None:
        for seed in ("#3584e4", "#e08a2d", "#2a9d8f", "#b3261e"):
            document = ThemeDocument.from_palette(
                build_builtin_palette(seed, "tonal-spot")
            )
            for mode in ("light", "dark"):
                with self.subTest(seed=seed, mode=mode):
                    theme = document.mode(mode)
                    root = ET.fromstring(text_editor.render_scheme(document, mode))
                    base = theme.ui["background"]
                    current = theme.ui["surface_container"]
                    for style in root.iter("style"):
                        name = style.get("name")
                        foreground = style.get("foreground")
                        if not foreground or name == "draw-spaces":
                            continue
                        background = style.get("background") or base
                        self.assertGreaterEqual(
                            _contrast(foreground, background),
                            4.5,
                            f"{name} on its background",
                        )
                        if not style.get("background"):
                            self.assertGreaterEqual(
                                _contrast(foreground, current),
                                4.0,
                                f"{name} on the current-line background",
                            )

    def test_apply_selects_mode_scheme_and_reset_restores(self) -> None:
        gsettings.set_string(SCHEMA, "style-scheme", "Adwaita")
        detail, warnings = text_editor.apply(self.document, self.state, mode="dark")
        self.assertEqual(warnings, [])
        self.assertIn("editor schemes", detail)
        for sid in ("monet-light", "monet-dark"):
            path = text_editor.styles_dir() / f"{sid}.xml"
            self.assertTrue(path.is_file(), sid)
            ET.parse(str(path))
        self.assertEqual(
            gsettings.get_string(SCHEMA, "style-scheme"), "monet-dark"
        )
        self.assertTrue(text_editor.has_state(self.state))

        detail, _warnings = text_editor.reset(self.state)
        self.assertIn("Restored", detail)
        self.assertEqual(gsettings.get_string(SCHEMA, "style-scheme"), "Adwaita")
        for sid in ("monet-light", "monet-dark"):
            self.assertFalse((text_editor.styles_dir() / f"{sid}.xml").exists(), sid)

    def test_apply_light_mode_selects_light_scheme(self) -> None:
        _detail, warnings = text_editor.apply(self.document, self.state, mode="light")
        self.assertEqual(warnings, [])
        self.assertEqual(
            gsettings.get_string(SCHEMA, "style-scheme"), "monet-light"
        )

    def test_dry_run_writes_nothing(self) -> None:
        detail, warnings = text_editor.apply(
            self.document, self.state, mode="dark", dry_run=True
        )
        self.assertEqual(warnings, [])
        self.assertIn("(dry run)", detail)
        self.assertFalse((text_editor.styles_dir() / "monet-dark.xml").exists())


if __name__ == "__main__":
    unittest.main()
