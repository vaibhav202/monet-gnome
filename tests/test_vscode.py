"""Tests for the VS Code theme extension and JSONC settings adapter."""

from __future__ import annotations

import json
import re
import shutil
import unittest
from unittest import mock

from tests.common import HOME_DIR, reset_environment
from monet_gnome import jsonc, paths, vscode
from monet_gnome.palette import build_builtin_palette
from monet_gnome.state import State
from monet_gnome.theme_document import ThemeDocument

HEX_RE = re.compile(r"^#[0-9a-f]{6}([0-9a-f]{2})?$")
SETTINGS_FIXTURE = (
    "// VS Code user settings\n"
    "{\n"
    "  // Keep these comments.\n"
    "  \"editor.fontSize\": 15,\n"
    "  \"workbench.colorTheme\": \"Default Dark Modern\",\n"
    "}\n"
)


class VSCodeTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        running = mock.patch.object(vscode, "_vscode_running", return_value=False)
        running.start()
        self.addCleanup(running.stop)
        palette = build_builtin_palette(
            "#3584e4", "expressive", ["#3584e4", "#7a3e9d"], 1
        )
        self.document = ThemeDocument.from_palette(palette)
        self.state = State()

    def _target(self) -> vscode.Target:
        targets = vscode.targets()
        self.assertTrue(targets)
        return targets[0]

    def test_render_theme_structure_and_colors(self) -> None:
        for mode in ("light", "dark"):
            data = json.loads(vscode.render_theme(self.document, mode))
            self.assertEqual(data["$schema"], "vscode://schemas/color-theme")
            self.assertEqual(data["name"], vscode.theme_name(mode))
            self.assertEqual(data["type"], mode)
            self.assertGreaterEqual(len(data["colors"]), 200)
            self.assertGreaterEqual(len(data["tokenColors"]), 20)
            for name, value in data["colors"].items():
                self.assertRegex(value, HEX_RE, name)
            for entry in data["tokenColors"]:
                self.assertRegex(entry["settings"]["foreground"], HEX_RE)
                self.assertTrue(entry["scope"])

        dark = json.loads(vscode.render_theme(self.document, "dark"))
        light = json.loads(vscode.render_theme(self.document, "light"))
        dark_theme = self.document.dark
        light_theme = self.document.light
        self.assertEqual(
            dark["colors"]["editor.background"],
            dark_theme.ui["surface_lowest"],
        )
        self.assertEqual(
            light["colors"]["editor.background"],
            light_theme.ui["surface_lowest"],
        )
        self.assertEqual(
            dark["colors"]["tab.inactiveBackground"],
            dark_theme.ui["surface_low"],
        )
        self.assertEqual(
            dark["colors"]["tab.activeBackground"],
            dark_theme.ui["surface"],
        )
        self.assertEqual(
            dark["colors"]["terminal.ansiRed"], dark_theme.terminal["red"]
        )
        self.assertEqual(
            light["colors"]["terminal.ansiBrightBlue"],
            light_theme.terminal["bright_blue"],
        )
        self.assertEqual(
            dark["colors"]["focusBorder"], dark_theme.ui["border_focus"]
        )
        self.assertNotEqual(
            dark["colors"]["editor.background"],
            light["colors"]["editor.background"],
        )
        comment = next(
            entry for entry in dark["tokenColors"] if entry["name"] == "Comments"
        )
        self.assertEqual(
            comment["settings"]["foreground"], dark_theme.syntax["comment"]
        )
        self.assertEqual(comment["settings"]["fontStyle"], "italic")
        keyword = next(
            entry for entry in dark["tokenColors"] if entry["name"] == "Keywords"
        )
        self.assertEqual(
            keyword["settings"]["foreground"], dark_theme.syntax["keyword"]
        )
        with self.assertRaises(ValueError):
            vscode.render_theme(self.document, "sepia")

    def test_package_manifest_contributes_both_themes(self) -> None:
        package = json.loads(vscode.render_package())
        self.assertEqual(package["name"], vscode.THEME_EXTENSION_NAME)
        self.assertEqual(package["publisher"], vscode.THEME_PUBLISHER)
        self.assertEqual(package["version"], vscode.THEME_VERSION)
        self.assertIn("engines", package)
        themes = package["contributes"]["themes"]
        self.assertEqual(
            [theme["label"] for theme in themes],
            [vscode.DARK_THEME, vscode.LIGHT_THEME],
        )
        self.assertEqual(
            [theme["uiTheme"] for theme in themes], ["vs-dark", "vs"]
        )
        self.assertEqual(
            [theme["path"] for theme in themes],
            ["./themes/monet-dark.json", "./themes/monet-light.json"],
        )

    def test_targets_detects_native_flatpak_and_snap(self) -> None:
        native = vscode.targets()
        self.assertEqual(native[0].name, "VS Code")
        self.assertEqual(
            native[0].settings,
            paths.CONFIG_HOME / "Code" / "User" / "settings.json",
        )
        self.assertEqual(
            native[0].extensions,
            HOME_DIR / ".vscode" / "extensions",
        )

        flatpak_base = HOME_DIR / ".var" / "app" / "com.visualstudio.code"
        flatpak_settings = flatpak_base / "config" / "Code" / "User"
        flatpak_settings.mkdir(parents=True, exist_ok=True)
        snap_settings = (
            HOME_DIR / "snap" / "code" / "current" / ".config" / "Code" / "User"
        )
        snap_settings.mkdir(parents=True, exist_ok=True)

        names = {target.name for target in vscode.targets()}
        self.assertIn("VS Code (Flatpak)", names)
        self.assertIn("VS Code (Snap)", names)
        self.assertTrue(vscode.available()[0])

    def test_available_without_installations(self) -> None:
        shutil.rmtree(paths.CONFIG_HOME / "Code", ignore_errors=True)
        with mock.patch.object(vscode.shutil, "which", return_value=None):
            available, detail = vscode.available()
        self.assertFalse(available)
        self.assertIn("not installed", detail)

    def test_apply_without_targets_warns(self) -> None:
        shutil.rmtree(paths.CONFIG_HOME / "Code", ignore_errors=True)
        with mock.patch.object(vscode.shutil, "which", return_value=None):
            detail, warnings = vscode.apply(self.document, self.state)
        self.assertIn("Monet theme family", detail)
        self.assertEqual(warnings, ["No VS Code installation found"])
        self.assertEqual(self.state.data["files"], {})

    def test_apply_and_reset_roundtrip_preserves_jsonc(self) -> None:
        target = self._target()
        target.settings.parent.mkdir(parents=True, exist_ok=True)
        target.settings.write_text(SETTINGS_FIXTURE, encoding="utf-8")

        detail, warnings = vscode.apply(
            self.document, self.state, mode="dark"
        )

        self.assertEqual(warnings, [])
        self.assertIn("1 installation(s)", detail)
        root = target.extensions / vscode.THEME_DIR_NAME
        self.assertEqual(
            (root / "package.json").read_text(encoding="utf-8"),
            vscode.render_package(),
        )
        self.assertEqual(
            (root / "themes" / "monet-dark.json").read_text(encoding="utf-8"),
            vscode.render_theme(self.document, "dark"),
        )
        self.assertEqual(
            (root / "themes" / "monet-light.json").read_text(encoding="utf-8"),
            vscode.render_theme(self.document, "light"),
        )
        updated_text = target.settings.read_text(encoding="utf-8")
        self.assertIn("// Keep these comments.", updated_text)
        parsed = jsonc.parse_jsonc(updated_text)
        self.assertEqual(parsed["editor.fontSize"], 15)
        self.assertEqual(parsed["workbench.colorTheme"], vscode.DARK_THEME)
        self.assertIs(parsed["window.autoDetectColorScheme"], False)
        self.assertTrue(vscode.has_state(self.state))
        record = State().data["original"][f"{vscode.STATE_PREFIX}{target.settings}"]
        self.assertEqual(
            record["values"],
            {
                "workbench.colorTheme": "Default Dark Modern",
                "window.autoDetectColorScheme": None,
            },
        )
        self.assertEqual(
            record["present"],
            {
                "workbench.colorTheme": True,
                "window.autoDetectColorScheme": False,
            },
        )
        self.assertTrue(record["settings_existed"])

        detail, warnings = vscode.apply(
            self.document, self.state, mode="light"
        )
        self.assertEqual(warnings, [])
        parsed = jsonc.parse_jsonc(target.settings.read_text(encoding="utf-8"))
        self.assertEqual(parsed["workbench.colorTheme"], vscode.LIGHT_THEME)
        stored = State().data["original"][f"{vscode.STATE_PREFIX}{target.settings}"]
        self.assertEqual(stored["values"]["workbench.colorTheme"], "Default Dark Modern")

        detail, warnings = vscode.reset(self.state)

        self.assertEqual(warnings, [])
        self.assertIn("Restored VS Code settings", detail)
        self.assertEqual(target.settings.read_text(encoding="utf-8"), SETTINGS_FIXTURE)
        self.assertFalse(root.exists())
        self.assertFalse(vscode.has_state(self.state))
        self.assertEqual(State().data["original"], {})
        self.assertEqual(State().data["files"], {})

    def test_apply_registers_extension_and_clears_obsolete(self) -> None:
        target = self._target()
        target.extensions.mkdir(parents=True, exist_ok=True)
        other = {
            "identifier": {"id": "someone.other", "uuid": "11111111-1111-1111-1111-111111111111"},
            "version": "2.0.0",
            "relativeLocation": "someone.other-2.0.0",
        }
        (target.extensions / "extensions.json").write_text(
            json.dumps([other]), encoding="utf-8"
        )
        (target.extensions / ".obsolete").write_text(
            json.dumps({vscode.THEME_DIR_NAME: True}), encoding="utf-8"
        )

        _detail, warnings = vscode.apply(self.document, self.state, mode="dark")
        self.assertEqual(warnings, [])

        entries = json.loads(
            (target.extensions / "extensions.json").read_text(encoding="utf-8")
        )
        by_id = {e["identifier"]["id"]: e for e in entries}
        self.assertIn("someone.other", by_id)
        self.assertIn(vscode.THEME_EXTENSION_ID, by_id)
        monet = by_id[vscode.THEME_EXTENSION_ID]
        self.assertEqual(monet["relativeLocation"], vscode.THEME_DIR_NAME)
        self.assertEqual(monet["version"], vscode.THEME_VERSION)
        obsolete = json.loads(
            (target.extensions / ".obsolete").read_text(encoding="utf-8")
        )
        self.assertNotIn(vscode.THEME_DIR_NAME, obsolete)

        # Re-applying keeps a single, stable entry.
        uuid_before = monet["identifier"]["uuid"]
        vscode.apply(self.document, self.state, mode="dark")
        entries = json.loads(
            (target.extensions / "extensions.json").read_text(encoding="utf-8")
        )
        monet_entries = [
            e for e in entries
            if e["identifier"]["id"] == vscode.THEME_EXTENSION_ID
        ]
        self.assertEqual(len(monet_entries), 1)
        self.assertEqual(monet_entries[0]["identifier"]["uuid"], uuid_before)

        vscode.reset(self.state)
        entries = json.loads(
            (target.extensions / "extensions.json").read_text(encoding="utf-8")
        )
        self.assertEqual([e["identifier"]["id"] for e in entries], ["someone.other"])
        obsolete = json.loads(
            (target.extensions / ".obsolete").read_text(encoding="utf-8")
        )
        self.assertTrue(obsolete.get(vscode.THEME_DIR_NAME))

    def test_apply_warns_when_vscode_is_running(self) -> None:
        with mock.patch.object(vscode, "_vscode_running", return_value=True):
            _detail, warnings = vscode.apply(self.document, self.state, mode="dark")
        self.assertTrue(any("Restart VS Code" in item for item in warnings))

    def test_apply_creates_files_and_reset_removes_them(self) -> None:
        target = self._target()
        self.assertFalse(target.settings.exists())
        detail, warnings = vscode.apply(
            self.document, self.state, mode="light"
        )
        self.assertEqual(warnings, [])
        self.assertIn("1 installation(s)", detail)
        root = target.extensions / vscode.THEME_DIR_NAME
        self.assertTrue((root / "package.json").is_file())
        self.assertTrue((root / "themes" / "monet-light.json").is_file())
        parsed = jsonc.parse_jsonc(target.settings.read_text(encoding="utf-8"))
        self.assertEqual(parsed["workbench.colorTheme"], vscode.LIGHT_THEME)
        self.assertIs(parsed["window.autoDetectColorScheme"], False)

        vscode.reset(self.state)

        self.assertFalse(target.settings.exists())
        self.assertFalse(root.exists())
        self.assertEqual(State().data["original"], {})
        self.assertEqual(State().data["files"], {})

    def test_reset_preserves_settings_changed_after_apply(self) -> None:
        target = self._target()
        target.settings.parent.mkdir(parents=True, exist_ok=True)
        target.settings.write_text(SETTINGS_FIXTURE, encoding="utf-8")
        vscode.apply(self.document, self.state, mode="dark")
        edited = target.settings.read_text(encoding="utf-8").replace(
            '"editor.fontSize": 15,',
            '"editor.fontSize": 17,\n  "editor.tabSize": 2,',
        )
        target.settings.write_text(edited, encoding="utf-8")

        vscode.reset(self.state)

        text = target.settings.read_text(encoding="utf-8")
        self.assertIn("// Keep these comments.", text)
        parsed = jsonc.parse_jsonc(text)
        self.assertEqual(parsed["editor.fontSize"], 17)
        self.assertEqual(parsed["editor.tabSize"], 2)
        self.assertEqual(parsed["workbench.colorTheme"], "Default Dark Modern")
        self.assertNotIn("window.autoDetectColorScheme", parsed)

    def test_apply_restores_existing_auto_detect_value(self) -> None:
        target = self._target()
        fixture = (
            "{\n"
            "  \"workbench.colorTheme\": \"Default Light Modern\",\n"
            "  \"window.autoDetectColorScheme\": true\n"
            "}\n"
        )
        target.settings.write_text(fixture, encoding="utf-8")
        vscode.apply(self.document, self.state, mode="dark")
        parsed = jsonc.parse_jsonc(target.settings.read_text(encoding="utf-8"))
        self.assertIs(parsed["window.autoDetectColorScheme"], False)

        vscode.reset(self.state)

        self.assertEqual(target.settings.read_text(encoding="utf-8"), fixture)

    def test_invalid_settings_warns_and_is_left_untouched(self) -> None:
        target = self._target()
        broken = '{ "workbench.colorTheme": "Monet Dark"'
        target.settings.write_text(broken, encoding="utf-8")

        detail, warnings = vscode.apply(
            self.document, self.state, mode="dark"
        )

        self.assertTrue(
            any("Could not parse VS Code settings" in item for item in warnings)
        )
        self.assertTrue(
            any("left untouched" in item for item in warnings)
        )
        self.assertEqual(target.settings.read_text(encoding="utf-8"), broken)
        root = target.extensions / vscode.THEME_DIR_NAME
        self.assertTrue((root / "package.json").is_file())
        self.assertFalse(
            any(
                key.startswith(vscode.STATE_PREFIX)
                for key in self.state.data["original"]
            )
        )
        self.assertIn("Monet light/dark themes", detail)

        vscode.reset(self.state)
        self.assertEqual(target.settings.read_text(encoding="utf-8"), broken)
        self.assertFalse(root.exists())

    def test_non_object_settings_warns(self) -> None:
        target = self._target()
        target.settings.write_text("[1, 2, 3]\n", encoding="utf-8")
        _, warnings = vscode.apply(self.document, self.state, mode="dark")
        self.assertTrue(any("JSON object" in item for item in warnings))
        self.assertEqual(
            target.settings.read_text(encoding="utf-8"), "[1, 2, 3]\n"
        )

    def test_dry_run_writes_nothing(self) -> None:
        detail, warnings = vscode.apply(
            self.document, self.state, mode="dark", dry_run=True
        )
        self.assertEqual(warnings, [])
        self.assertIn("(dry run)", detail)
        target = self._target()
        self.assertFalse(target.settings.exists())
        self.assertFalse((target.extensions / vscode.THEME_DIR_NAME).exists())
        self.assertEqual(self.state.data["files"], {})
        self.assertEqual(self.state.data["original"], {})
        reset_detail, reset_warnings = vscode.reset(self.state, dry_run=True)
        self.assertEqual(reset_warnings, [])
        self.assertIn("Would", reset_detail)

    def test_apply_backs_up_and_reset_restores_existing_extension_files(self) -> None:
        target = self._target()
        root = target.extensions / vscode.THEME_DIR_NAME
        package = root / "package.json"
        dark = root / "themes" / "monet-dark.json"
        dark.parent.mkdir(parents=True, exist_ok=True)
        package.write_text('{"name": "user-package"}\n', encoding="utf-8")
        dark.write_text('{"name": "user-dark"}\n', encoding="utf-8")

        vscode.apply(self.document, self.state, mode="dark")
        self.assertIn(
            "monet-theme",
            package.read_text(encoding="utf-8"),
        )
        vscode.reset(self.state)

        self.assertEqual(
            package.read_text(encoding="utf-8"), '{"name": "user-package"}\n'
        )
        self.assertEqual(
            dark.read_text(encoding="utf-8"), '{"name": "user-dark"}\n'
        )
        self.assertFalse((root / "themes" / "monet-light.json").exists())

    def test_multiple_installations_are_themed_and_reset(self) -> None:
        vscodium_settings = (
            paths.CONFIG_HOME / "VSCodium" / "User" / "settings.json"
        )
        vscodium_settings.parent.mkdir(parents=True, exist_ok=True)
        targets = vscode.targets()
        self.assertEqual(
            {target.name for target in targets}, {"VS Code", "VSCodium"}
        )
        detail, warnings = vscode.apply(
            self.document, self.state, mode="dark"
        )
        self.assertEqual(warnings, [])
        self.assertIn("2 installation(s)", detail)
        for target in targets:
            self.assertTrue(target.settings.is_file())
            self.assertTrue(
                (target.extensions / vscode.THEME_DIR_NAME / "package.json").is_file()
            )

        vscode.reset(self.state)

        for target in targets:
            self.assertFalse(target.settings.exists())
            self.assertFalse(
                (target.extensions / vscode.THEME_DIR_NAME).exists()
            )


if __name__ == "__main__":
    unittest.main()
