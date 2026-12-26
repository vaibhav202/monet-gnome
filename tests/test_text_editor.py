"""Tests for GNOME Text Editor (GtkSourceView) theming."""

from __future__ import annotations

import shutil
import unittest
import xml.etree.ElementTree as ET

from tests.common import reset_environment
from monet_gnome import gsettings, text_editor
from monet_gnome.palette import build_builtin_palette
from monet_gnome.state import State
from monet_gnome.theme_document import ThemeDocument

SCHEMA = "org.gnome.TextEditor"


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
