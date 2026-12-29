"""Tests for Ptyxis terminal palette rendering and profile integration."""

from __future__ import annotations

import unittest
from unittest import mock

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio  # noqa: E402

from tests.common import reset_environment
from monet_gnome import gsettings, ptyxis
from monet_gnome.palette import build_builtin_palette
from monet_gnome.state import State
from monet_gnome.theme_document import TERMINAL_ANSI_TOKENS, ThemeDocument

PROFILE_UUID = "test-profile-uuid"


def _profile_settings(uuid: str) -> Gio.Settings:
    return Gio.Settings.new_with_path(
        ptyxis.PROFILE_SCHEMA, f"{ptyxis.PROFILE_ROOT}/{uuid}/"
    )


def _parse_palette(text: str) -> dict[str, dict[str, str]]:
    sections: dict[str, dict[str, str]] = {}
    current = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
            sections[current] = {}
        else:
            key, value = line.split("=", 1)
            sections[current][key] = value
    return sections


class PtyxisTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        available, _detail = ptyxis.available()
        if not available:
            self.skipTest("Ptyxis schema not installed")
        palette = build_builtin_palette(
            "#3584e4", "expressive", ["#3584e4", "#7a3e9d"], 1
        )
        self.document = ThemeDocument.from_palette(palette)
        self.state = State()

    def tearDown(self) -> None:
        settings = _profile_settings(PROFILE_UUID)
        settings.set_string("palette", "gnome")
        gsettings.set_strv(ptyxis.SCHEMA, "profile-uuids", [])
        gsettings.set_string(ptyxis.SCHEMA, "default-profile-uuid", "")
        gsettings.sync()

    def test_render_palette_sections_and_values(self) -> None:
        text = ptyxis.render_palette(self.document)
        self.assertTrue(text.endswith("\n"))
        sections = _parse_palette(text)
        self.assertEqual(list(sections), ["Palette", "Light", "Dark"])
        self.assertEqual(sections["Palette"]["Name"], ptyxis.PALETTE_NAME)
        self.assertEqual(sections["Palette"]["UseSystemAccent"], "false")
        expected_keys = [
            "Foreground",
            "Background",
            "TitlebarBackground",
            "TitlebarForeground",
            "Cursor",
            *(f"Color{i}" for i in range(16)),
        ]
        self.assertEqual(list(sections["Light"]), expected_keys)
        self.assertEqual(list(sections["Dark"]), expected_keys)
        for mode, section in (("light", "Light"), ("dark", "Dark")):
            terminal = self.document.mode(mode).terminal
            values = sections[section]
            self.assertEqual(values["Foreground"], terminal["foreground"])
            self.assertEqual(values["Background"], terminal["background"])
            self.assertEqual(
                values["TitlebarBackground"], terminal["titlebar_background"]
            )
            self.assertEqual(
                values["TitlebarForeground"], terminal["titlebar_foreground"]
            )
            self.assertEqual(values["Cursor"], terminal["cursor"])
            for index, token in enumerate(TERMINAL_ANSI_TOKENS):
                self.assertEqual(values[f"Color{index}"], terminal[token])

    def test_render_palette_light_and_dark_differ(self) -> None:
        sections = _parse_palette(ptyxis.render_palette(self.document))
        self.assertNotEqual(
            sections["Light"]["Background"], sections["Dark"]["Background"]
        )
        self.assertNotEqual(
            sections["Light"]["Foreground"], sections["Dark"]["Foreground"]
        )

    def test_profile_uuids_deduplicates_default_and_list(self) -> None:
        gsettings.set_string(ptyxis.SCHEMA, "default-profile-uuid", "default")
        gsettings.set_strv(
            ptyxis.SCHEMA, "profile-uuids", ["default", "second", "", "third"]
        )
        self.assertEqual(ptyxis.profile_uuids(), ["default", "second", "third"])

    def test_apply_renders_palette_and_selects_profile(self) -> None:
        gsettings.set_string(ptyxis.SCHEMA, "default-profile-uuid", PROFILE_UUID)
        gsettings.set_strv(ptyxis.SCHEMA, "profile-uuids", [PROFILE_UUID])
        settings = _profile_settings(PROFILE_UUID)
        settings.set_string("palette", "gnome")
        gsettings.sync()

        detail, warnings = ptyxis.apply(self.document, self.state)

        self.assertEqual(warnings, [])
        self.assertIn("1 profile(s)", detail)
        self.assertIn("1 updated", detail)
        self.assertEqual(
            ptyxis.palette_path().read_text(encoding="utf-8"),
            ptyxis.render_palette(self.document),
        )
        self.assertEqual(settings.get_string("palette"), ptyxis.PALETTE_ID)
        self.assertEqual(
            self.state.data["original"][f"{ptyxis.STATE_PREFIX}{PROFILE_UUID}"],
            "gnome",
        )
        self.assertTrue(ptyxis.has_state(self.state))

        self.state.save()
        second_detail, _ = ptyxis.apply(self.document, self.state)
        self.assertNotIn("updated", second_detail)
        self.assertEqual(
            State().data["original"][f"{ptyxis.STATE_PREFIX}{PROFILE_UUID}"],
            "gnome",
        )

    def test_dry_run_writes_nothing(self) -> None:
        gsettings.set_string(ptyxis.SCHEMA, "default-profile-uuid", PROFILE_UUID)
        gsettings.set_strv(ptyxis.SCHEMA, "profile-uuids", [PROFILE_UUID])
        settings = _profile_settings(PROFILE_UUID)
        settings.set_string("palette", "gnome")
        gsettings.sync()

        detail, warnings = ptyxis.apply(self.document, self.state, dry_run=True)

        self.assertEqual(warnings, [])
        self.assertIn("(dry run)", detail)
        self.assertFalse(ptyxis.palette_path().exists())
        self.assertEqual(settings.get_string("palette"), "gnome")
        self.assertEqual(self.state.data["files"], {})
        self.assertEqual(self.state.data["original"], {})

    def test_apply_without_profiles_warns(self) -> None:
        detail, warnings = ptyxis.apply(self.document, self.state)
        self.assertIn("Launch Ptyxis once", warnings[0])
        self.assertIn("palette", detail)
        self.assertTrue(ptyxis.palette_path().is_file())

    def test_reset_restores_profile_and_removes_palette(self) -> None:
        gsettings.set_string(ptyxis.SCHEMA, "default-profile-uuid", PROFILE_UUID)
        gsettings.set_strv(ptyxis.SCHEMA, "profile-uuids", [PROFILE_UUID])
        settings = _profile_settings(PROFILE_UUID)
        settings.set_string("palette", "tango")
        gsettings.sync()
        ptyxis.apply(self.document, self.state)
        self.assertTrue(ptyxis.palette_path().is_file())

        detail, warnings = ptyxis.reset(self.state)

        self.assertEqual(warnings, [])
        self.assertIn("Restored 1", detail)
        self.assertEqual(settings.get_string("palette"), "tango")
        self.assertFalse(ptyxis.palette_path().exists())
        self.assertFalse(ptyxis.has_state(self.state))
        self.assertEqual(State().data["original"], {})

    def test_reset_preserves_user_palette_backup(self) -> None:
        path = ptyxis.palette_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        original = "[Palette]\nName=Monet\n"
        path.write_text(original, encoding="utf-8")
        gsettings.set_string(ptyxis.SCHEMA, "default-profile-uuid", PROFILE_UUID)
        gsettings.set_strv(ptyxis.SCHEMA, "profile-uuids", [PROFILE_UUID])
        gsettings.sync()
        ptyxis.apply(self.document, self.state)
        self.assertNotEqual(path.read_text(encoding="utf-8"), original)

        ptyxis.reset(self.state)

        self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_unavailable_without_schema(self) -> None:
        with mock.patch.object(gsettings, "has_schema", return_value=False):
            available, detail = ptyxis.available()
        self.assertFalse(available)
        self.assertIn("not installed", detail)


if __name__ == "__main__":
    unittest.main()
