"""Tests for the Material Symbols symbolic icon theme."""

from __future__ import annotations

import unittest

from tests.common import reset_environment
from monet_gnome import gsettings, material_icons
from monet_gnome.state import State


class MaterialIconsTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.state = State()

    def test_vendored_set_is_complete_and_symbolic(self) -> None:
        available, _detail = material_icons.available()
        self.assertTrue(available)
        source = material_icons.source_dir()
        self.assertTrue((source / "LICENSE").is_file())
        index = (source / "index.theme").read_text(encoding="utf-8")
        self.assertIn("Name=MonetMaterialSymbols", index)
        self.assertIn("Inherits=Adwaita,hicolor", index)
        icons = sorted((source / "symbolic" / "actions").glob("*.svg"))
        self.assertGreaterEqual(len(icons), 130)
        for icon in icons:
            text = icon.read_text(encoding="utf-8")
            self.assertIn('fill="currentColor"', text, icon.name)
            self.assertTrue(icon.stem.endswith("-symbolic"), icon.name)

    def test_apply_and_remove_roundtrip(self) -> None:
        gsettings.set_string(
            "org.gnome.desktop.interface", "icon-theme", "Papirus"
        )

        warnings = material_icons.apply_theme(self.state)

        self.assertEqual(warnings, [])
        self.assertEqual(
            gsettings.get_string("org.gnome.desktop.interface", "icon-theme"),
            material_icons.THEME_NAME,
        )
        self.assertTrue(material_icons.index_path().is_file())
        copied = (
            material_icons.theme_dir()
            / "symbolic"
            / "actions"
            / "audio-volume-high-symbolic.svg"
        )
        self.assertTrue(copied.is_file())
        self.assertTrue(material_icons.has_state(self.state))

        warnings = material_icons.remove_theme(self.state)

        self.assertEqual(warnings, [])
        self.assertEqual(
            gsettings.get_string("org.gnome.desktop.interface", "icon-theme"),
            "Papirus",
        )
        self.assertFalse(material_icons.theme_dir().exists())
        self.assertFalse(material_icons.has_state(self.state))


if __name__ == "__main__":
    unittest.main()
