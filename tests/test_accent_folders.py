"""Tests for accent-tinted default folder icons."""

from __future__ import annotations

import shutil
import unittest

from tests.common import reset_environment
from monet_gnome import colors, folder_icons, gsettings
from monet_gnome.state import State

SCHEMA = "org.gnome.desktop.interface"


class AccentFolderTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        shutil.rmtree(folder_icons.theme_dir(), ignore_errors=True)
        shutil.rmtree(folder_icons.legacy_theme_dir(), ignore_errors=True)
        self.state = State()

    def test_available_on_adwaita_systems(self) -> None:
        available, _detail = folder_icons.available()
        self.assertTrue(available)

    def test_recolor_svg_shifts_hue_and_preserves_structure(self) -> None:
        source = (
            '<svg><path fill="#438de6" d="M0 0h10v10z"/>'
            '<stop stop-color="#62a0ea"/><stop stop-color="#a4caee"/>'
            '<path fill="#888888" d="M2 2h2"/></svg>'
        )
        accent = "#e08a2d"
        _l, _c, accent_hue = colors.hex_to_oklch(accent)
        out = folder_icons.recolor_svg(source, accent)
        self.assertNotIn("#438de6", out)
        self.assertNotIn("#62a0ea", out)
        self.assertNotIn("#a4caee", out)
        # Neutrals are left alone.
        self.assertIn("#888888", out)
        # Geometry is untouched.
        self.assertIn('d="M0 0h10v10z"', out)
        for token in ("#438de6", "#62a0ea", "#a4caee"):
            self.assertNotIn(token, out)
        import re

        for hexvalue in re.findall(r"#[0-9a-f]{6}", out):
            if hexvalue == "#888888":
                continue
            _l2, _c2, hue2 = colors.hex_to_oklch(hexvalue)
            self.assertLessEqual(colors.circular_hue_distance(hue2, accent_hue), 20.0)

    def test_apply_and_remove_roundtrip_inherits_previous_theme(self) -> None:
        gsettings.set_string(SCHEMA, "icon-theme", "Adwaita-dark")
        applied, warnings = folder_icons.apply_theme(self.state, accent_hex="#f3bd6e")
        self.assertTrue(applied)
        self.assertEqual(warnings, [])
        self.assertEqual(
            gsettings.get_string(SCHEMA, "icon-theme"), folder_icons.THEME_NAME
        )
        index = folder_icons.index_path().read_text(encoding="utf-8")
        self.assertIn("Inherits=Adwaita-dark,hicolor", index)
        self.assertIn("scalable/places", index)
        folder = folder_icons.theme_dir() / "scalable" / "places" / "folder.svg"
        self.assertTrue(folder.is_file())
        self.assertNotIn("#62a0ea", folder.read_text(encoding="utf-8"))
        # Special-place folders (Desktop/Home/...) share the blue artwork
        # and must be tinted too, or the Desktop icon stays blue.
        for name in ("user-desktop", "user-home", "folder-documents"):
            special = (
                folder_icons.theme_dir()
                / "scalable"
                / "places"
                / f"{name}.svg"
            )
            self.assertTrue(special.is_file(), name)
            self.assertNotIn("#62a0ea", special.read_text(encoding="utf-8"), name)
        self.assertTrue(folder_icons.has_state(self.state))

        warnings = folder_icons.remove_theme(self.state)
        self.assertEqual(warnings, [])
        self.assertEqual(gsettings.get_string(SCHEMA, "icon-theme"), "Adwaita-dark")
        self.assertFalse(folder_icons.theme_dir().exists())
        self.assertFalse(folder_icons.has_state(self.state))

    def test_third_party_theme_is_left_alone(self) -> None:
        gsettings.set_string(SCHEMA, "icon-theme", "Papirus")
        applied, warnings = folder_icons.apply_theme(self.state, accent_hex="#f3bd6e")
        self.assertFalse(applied)
        self.assertEqual(warnings, [])
        self.assertEqual(gsettings.get_string(SCHEMA, "icon-theme"), "Papirus")
        self.assertFalse(folder_icons.theme_dir().exists())
        self.assertFalse(folder_icons.has_state(self.state))

    def test_switching_away_from_adwaita_cleans_up(self) -> None:
        gsettings.set_string(SCHEMA, "icon-theme", "Adwaita")
        applied, _warnings = folder_icons.apply_theme(self.state, accent_hex="#f3bd6e")
        self.assertTrue(applied)
        # User (or a previous Monet version) leaves ours active over a
        # third-party recorded original: applying must restore theirs.
        self.state.data["original"][folder_icons.STATE_KEY] = "Papirus"
        self.state.save()
        applied, _warnings = folder_icons.apply_theme(self.state, accent_hex="#f3bd6e")
        self.assertFalse(applied)
        self.assertEqual(gsettings.get_string(SCHEMA, "icon-theme"), "Papirus")
        self.assertFalse(folder_icons.theme_dir().exists())
        self.assertNotIn(folder_icons.STATE_KEY, State().data["original"])

    def test_legacy_material_theme_is_migrated(self) -> None:
        legacy = folder_icons.legacy_theme_dir()
        (legacy / "symbolic" / "actions").mkdir(parents=True, exist_ok=True)
        (legacy / "index.theme").write_text("[Icon Theme]\n", encoding="utf-8")
        self.state.data["original"][folder_icons.LEGACY_STATE_KEY] = "Adwaita"
        self.state.data["files"][str(legacy / "index.theme")] = {"existed": False}
        gsettings.set_string(SCHEMA, "icon-theme", folder_icons.LEGACY_THEME_NAME)
        self.state.save()

        applied, warnings = folder_icons.apply_theme(self.state, accent_hex="#7ab648")
        self.assertTrue(applied)
        self.assertEqual(warnings, [])
        self.assertFalse(legacy.exists())
        self.assertNotIn(
            folder_icons.LEGACY_STATE_KEY, State().data["original"]
        )
        self.assertEqual(
            gsettings.get_string(SCHEMA, "icon-theme"), folder_icons.THEME_NAME
        )
        index = folder_icons.index_path().read_text(encoding="utf-8")
        self.assertIn("Inherits=Adwaita,hicolor", index)


if __name__ == "__main__":
    unittest.main()
