"""Tests for the GNOME Shell backend: files, GSettings, cleanup and restoration."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from tests.common import SHELL_SCHEMA_DIR, SHELL_SCHEMA_READY, reset_environment
from monet_gnome import backends, gsettings, shell_extension, shell_theme
from monet_gnome.backends import (
    ApplyContext,
    SHELL_DISABLED_KEY,
    SHELL_ENABLED_KEY,
    SHELL_LOGIN_WARNING,
    SHELL_THEME_NAME_KEY,
    ShellBackend,
    USER_THEME_EXTENSION,
)
from monet_gnome.config import Config
from monet_gnome.palette import build_builtin_palette
from monet_gnome.state import State


def _user_theme_name() -> str:
    schema_ok, schema_dir = backends.locate_user_theme_schema()
    if not schema_ok:
        return ""
    return gsettings.get_string(backends.USER_THEME_SCHEMA, "name", "", schema_dir=schema_dir)


def _set_user_theme_name(value: str) -> None:
    ok, schema_dir = backends.locate_user_theme_schema()
    if ok:
        gsettings.set_string(backends.USER_THEME_SCHEMA, "name", value, schema_dir=schema_dir)


def _enabled() -> list[str]:
    return gsettings.get_strv(backends.SHELL_SCHEMA, "enabled-extensions", [])


def _disabled() -> list[str]:
    return gsettings.get_strv(backends.SHELL_SCHEMA, "disabled-extensions", [])


class ShellBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        if not SHELL_SCHEMA_READY:
            self.skipTest("glib-compile-schemas is not available")
        self.palette = build_builtin_palette("#a2c630", "tonal-spot")
        self.backend = ShellBackend()
        self.state = State()

    def _context(
        self,
        *,
        mode: str = "dark",
        apply_shell: bool = True,
        dry_run: bool = False,
        state: State | None = None,
    ) -> ApplyContext:
        return ApplyContext(
            palette=self.palette,
            mode=mode,
            config=Config(apply_flatpak=False, apply_shell=apply_shell),
            state=state or self.state,
            dry_run=dry_run,
        )

    def _seed_settings(
        self,
        *,
        name: str = "Adwaita-old",
        enabled: list[str] | None = None,
        disabled: list[str] | None = None,
    ) -> None:
        _set_user_theme_name(name)
        if enabled is None:
            enabled = ["dash-to-dock@example.com"]
        if disabled is None:
            disabled = [USER_THEME_EXTENSION, "other@example.com"]
        if gsettings.has_key(backends.SHELL_SCHEMA, "enabled-extensions"):
            gsettings.set_strv(backends.SHELL_SCHEMA, "enabled-extensions", enabled)
        if gsettings.has_key(backends.SHELL_SCHEMA, "disabled-extensions"):
            gsettings.set_strv(backends.SHELL_SCHEMA, "disabled-extensions", disabled)

    def test_available_reports_template_and_optional_user_themes(self) -> None:
        available, detail = self.backend.available()
        self.assertTrue(available)
        self.assertIn("lock screen", detail)
        with mock.patch.object(
            shell_theme, "available", return_value=(False, "no Shell stylesheet")
        ):
            self.assertEqual(
                self.backend.available(), (False, "no Shell stylesheet")
            )
        # User Themes is only an optional bridge now; Monet's own extension is
        # what keeps the desktop and lock screen themed.
        with mock.patch.object(
            backends, "locate_user_theme_schema", return_value=(False, None)
        ):
            available, detail = self.backend.available()
            self.assertTrue(available)
            self.assertIn("lock screen", detail)

    def test_locates_fixture_user_theme_schema(self) -> None:
        available, schema_dir = backends.locate_user_theme_schema()
        self.assertTrue(available)
        self.assertEqual(schema_dir, SHELL_SCHEMA_DIR)
        self.assertTrue((schema_dir / "gschemas.compiled").is_file())

    def test_apply_creates_theme_sets_gsettings_and_enables_extension(self) -> None:
        self._seed_settings()
        report = self.backend.apply(self._context(mode="light"))
        self.assertEqual(report.status, "applied")
        self.assertEqual(report.detail, "monet-gnome · light")
        self.assertEqual(report.warnings, [SHELL_LOGIN_WARNING])

        css_path = shell_theme.css_path()
        self.assertTrue(css_path.is_file())
        self.assertEqual(
            css_path, backends.paths.DATA_HOME / "themes" / "monet-gnome" / "gnome-shell" / "gnome-shell.css"
        )
        css = css_path.read_text(encoding="utf-8")
        self.assertEqual(css, shell_theme.render_shell_css(self.palette, "light"))
        self.assertIn(self.palette.light["primary"], css)
        self.assertNotIn("-st-accent", css)

        extension_dir = shell_extension.extension_dir()
        metadata = json.loads(
            (extension_dir / "metadata.json").read_text(encoding="utf-8")
        )
        self.assertEqual(metadata["uuid"], shell_extension.EXTENSION_UUID)
        self.assertEqual(metadata["session-modes"], ["user", "unlock-dialog"])
        extension_js = (extension_dir / "extension.js").read_text(encoding="utf-8")
        self.assertIn("Main.setThemeStylesheet", extension_js)
        self.assertIn("Main.loadTheme", extension_js)

        self.assertEqual(_user_theme_name(), shell_theme.SHELL_THEME_NAME)
        expected_enabled = [
            "dash-to-dock@example.com",
            shell_extension.EXTENSION_UUID,
            USER_THEME_EXTENSION,
        ]
        self.assertEqual(_enabled(), expected_enabled)
        self.assertEqual(_disabled(), ["other@example.com"])

        state = State()
        original = state.data["original"]
        self.assertEqual(original[SHELL_THEME_NAME_KEY], "Adwaita-old")
        self.assertEqual(original[SHELL_ENABLED_KEY], ["dash-to-dock@example.com"])
        self.assertEqual(
            original[SHELL_DISABLED_KEY], [USER_THEME_EXTENSION, "other@example.com"]
        )
        self.assertIn(str(css_path), state.data["files"])
        self.assertFalse(state.data["files"][str(css_path)]["existed"])
        for path in shell_extension.files():
            self.assertIn(str(path), state.data["files"])
            self.assertFalse(state.data["files"][str(path)]["existed"])

        # Re-applying must not overwrite the remembered originals and must not
        # duplicate the extension entry.
        second_state = State()
        second = self.backend.apply(self._context(mode="dark", state=second_state))
        self.assertEqual(second.status, "applied")
        self.assertEqual(second.detail, "monet-gnome · dark")
        self.assertEqual(second.warnings, [])
        self.assertEqual(_enabled(), expected_enabled)
        self.assertEqual(_disabled(), ["other@example.com"])
        self.assertEqual(
            second_state.data["original"][SHELL_THEME_NAME_KEY], "Adwaita-old"
        )
        self.assertIn(self.palette.dark["primary"], css_path.read_text(encoding="utf-8"))

    def test_apply_remembers_extension_lists_when_our_extension_is_added(self) -> None:
        self._seed_settings(
            name="",
            enabled=[USER_THEME_EXTENSION],
            disabled=["other@example.com"],
        )
        report = self.backend.apply(self._context())
        self.assertEqual(report.status, "applied")
        state = State()
        self.assertEqual(state.data["original"].get(SHELL_THEME_NAME_KEY), "")
        self.assertEqual(
            state.data["original"][SHELL_ENABLED_KEY], [USER_THEME_EXTENSION]
        )
        self.assertNotIn(SHELL_DISABLED_KEY, state.data["original"])
        self.assertEqual(
            _enabled(), [USER_THEME_EXTENSION, shell_extension.EXTENSION_UUID]
        )

    def test_apply_without_user_theme_extension(self) -> None:
        if gsettings.has_key(backends.SHELL_SCHEMA, "enabled-extensions"):
            gsettings.set_strv(
                backends.SHELL_SCHEMA, "enabled-extensions", ["dash-to-dock@example.com"]
            )
        if gsettings.has_key(backends.SHELL_SCHEMA, "disabled-extensions"):
            gsettings.set_strv(backends.SHELL_SCHEMA, "disabled-extensions", ["other@example.com"])
        with mock.patch.object(
            backends, "locate_user_theme_schema", return_value=(False, None)
        ):
            report = self.backend.apply(self._context(mode="dark"))
            self.assertEqual(report.status, "applied")
            self.assertEqual(report.warnings, [SHELL_LOGIN_WARNING])
            self.assertEqual(
                _enabled(),
                ["dash-to-dock@example.com", shell_extension.EXTENSION_UUID],
            )
            self.assertEqual(_disabled(), ["other@example.com"])
            self.assertEqual(_user_theme_name(), "")
            for path in shell_extension.files():
                self.assertTrue(path.is_file(), path)
            state = State()
            self.assertNotIn(SHELL_THEME_NAME_KEY, state.data["original"])
            self.assertEqual(
                state.data["original"][SHELL_ENABLED_KEY], ["dash-to-dock@example.com"]
            )
            self.assertNotIn(SHELL_DISABLED_KEY, state.data["original"])

            reset = self.backend.reset(State())
            self.assertEqual(reset.status, "applied")
            self.assertFalse(shell_extension.extension_dir().exists())
            self.assertFalse(shell_theme.css_path().exists())
            self.assertEqual(_user_theme_name(), "")
            self.assertEqual(_enabled(), ["dash-to-dock@example.com"])
            self.assertEqual(_disabled(), ["other@example.com"])

    def test_reset_restores_original_non_empty_name_and_extension_lists(self) -> None:
        self._seed_settings()
        self.backend.apply(self._context())
        state = State()
        self.assertEqual(shell_theme.css_path().is_file(), True)

        report = self.backend.reset(State())
        self.assertEqual(report.status, "applied")
        self.assertIn("Removed Monet Shell theme", report.detail)

        self.assertEqual(_user_theme_name(), "Adwaita-old")
        self.assertEqual(_enabled(), ["dash-to-dock@example.com"])
        self.assertEqual(
            _disabled(), [USER_THEME_EXTENSION, "other@example.com"]
        )
        self.assertFalse(shell_theme.css_path().exists())
        self.assertFalse(shell_theme.theme_root().exists())
        self.assertFalse(shell_extension.extension_dir().exists())
        state = State()
        self.assertEqual(state.data["original"], {})
        self.assertEqual(state.data["files"], {})

        # Resetting again is harmless.
        clean_state = State()
        second = self.backend.reset(clean_state)
        self.assertEqual(second.status, "applied")
        self.assertEqual(_user_theme_name(), "Adwaita-old")
        self.assertEqual(_enabled(), ["dash-to-dock@example.com"])
        self.assertEqual(
            _disabled(), [USER_THEME_EXTENSION, "other@example.com"]
        )

    def test_reset_restores_empty_original_theme_name(self) -> None:
        report = self.backend.apply(self._context())
        self.assertEqual(report.status, "applied")
        state = State()
        self.assertIn(SHELL_THEME_NAME_KEY, state.data["original"])
        self.assertEqual(state.data["original"][SHELL_THEME_NAME_KEY], "")
        self.assertEqual(_user_theme_name(), shell_theme.SHELL_THEME_NAME)
        self.assertTrue(shell_theme.theme_root().exists())

        self.backend.reset(State())
        self.assertEqual(_user_theme_name(), "")
        self.assertFalse(shell_theme.css_path().exists())
        self.assertFalse(shell_theme.theme_root().exists())
        self.assertFalse(shell_extension.extension_dir().exists())

    def test_light_apply_after_dark_rewrites_shell_css_while_extension_running(self) -> None:
        # Reported regression: after switching to light mode the Shell kept
        # its dark colors.  With Monet's extension running the User Themes
        # blank/re-set is skipped, so the CSS file rewrite is the only live
        # signal the Shell gets — it must actually flip dark → light.
        _set_user_theme_name(shell_theme.SHELL_THEME_NAME)
        with mock.patch.object(shell_extension, "is_running", return_value=True):
            self.backend.apply(self._context(mode="dark"))
            dark_css = shell_theme.css_path().read_text(encoding="utf-8")

            self.backend.apply(self._context(mode="light"))
            light_css = shell_theme.css_path().read_text(encoding="utf-8")

        self.assertEqual(dark_css, shell_theme.render_shell_css(self.palette, "dark"))
        self.assertEqual(
            light_css, shell_theme.render_shell_css(self.palette, "light")
        )
        self.assertNotEqual(dark_css, light_css)
        # The skip must not have touched the User Themes name.
        self.assertEqual(_user_theme_name(), shell_theme.SHELL_THEME_NAME)

    def test_apply_when_monet_extension_loaded_does_not_toggle_user_theme(self) -> None:
        # Monet's own extension watches the CSS file and reloads by itself;
        # blanking the User Themes name would force GNOME Shell to rebuild its
        # whole stylesheet on every re-apply (the reported light/dark freeze).
        _set_user_theme_name(shell_theme.SHELL_THEME_NAME)
        original_set_string = gsettings.set_string
        calls: list[tuple[str, str, str | None]] = []

        def spy(schema_name, key, value, *args, **kwargs):
            calls.append((schema_name, key, value))
            return original_set_string(schema_name, key, value, *args, **kwargs)

        with mock.patch.object(
            gsettings, "set_string", side_effect=spy
        ), mock.patch.object(shell_extension, "is_running", return_value=True):
            report = self.backend.apply(self._context())
        self.assertEqual(report.status, "applied")
        name_calls = [value for schema, key, value in calls if schema == backends.USER_THEME_SCHEMA and key == "name"]
        self.assertEqual(name_calls, [])
        state = State()
        self.assertEqual(
            state.data["original"][SHELL_THEME_NAME_KEY], shell_theme.SHELL_THEME_NAME
        )

        # Reset restores the remembered value, even if it was monet-gnome.
        self.backend.reset(State())
        self.assertEqual(_user_theme_name(), shell_theme.SHELL_THEME_NAME)

    def test_apply_without_loaded_extension_still_toggles_through_empty(self) -> None:
        # A new extension is listed in enabled-extensions right away, but the
        # Shell only loads it after the next login.  Until then User Themes is
        # the only live bridge, so the blank/re-set fallback must stay.
        _set_user_theme_name(shell_theme.SHELL_THEME_NAME)
        original_set_string = gsettings.set_string
        calls: list[tuple[str, str, str | None]] = []

        def spy(schema_name, key, value, *args, **kwargs):
            calls.append((schema_name, key, value))
            return original_set_string(schema_name, key, value, *args, **kwargs)

        with mock.patch.object(
            gsettings, "set_string", side_effect=spy
        ), mock.patch.object(shell_extension, "is_running", return_value=False):
            report = self.backend.apply(self._context())
        self.assertEqual(report.status, "applied")
        self.assertIn(
            shell_extension.EXTENSION_UUID,
            gsettings.get_strv(backends.SHELL_SCHEMA, "enabled-extensions", []),
        )
        name_calls = [
            value
            for schema, key, value in calls
            if schema == backends.USER_THEME_SCHEMA and key == "name"
        ]
        self.assertEqual(name_calls, ["", shell_theme.SHELL_THEME_NAME])

    def test_disable_in_settings_removes_theme_and_restores_settings(self) -> None:
        self._seed_settings()
        # Nothing applied yet: disabled reports a plain skip and touches nothing.
        skipped = self.backend.apply(self._context(apply_shell=False))
        self.assertEqual(skipped.status, "skipped")
        self.assertEqual(skipped.detail, "Disabled in settings")
        self.assertFalse(shell_theme.css_path().exists())
        self.assertEqual(State().data["original"], {})

        self.backend.apply(self._context())
        self.assertTrue(shell_theme.css_path().is_file())

        # Dry-run disabling reports what would happen without changing anything.
        dry = self.backend.apply(self._context(apply_shell=False, dry_run=True))
        self.assertEqual(dry.status, "skipped")
        self.assertIn("would remove theme and restore settings", dry.detail)
        self.assertTrue(shell_theme.css_path().is_file())
        self.assertEqual(_user_theme_name(), shell_theme.SHELL_THEME_NAME)

        disabled = self.backend.apply(self._context(apply_shell=False))
        self.assertEqual(disabled.status, "skipped")
        self.assertIn("theme removed and settings restored", disabled.detail)
        self.assertFalse(shell_theme.css_path().exists())
        self.assertFalse(shell_extension.extension_dir().exists())
        self.assertEqual(_user_theme_name(), "Adwaita-old")
        self.assertEqual(_enabled(), ["dash-to-dock@example.com"])
        self.assertEqual(
            _disabled(), [USER_THEME_EXTENSION, "other@example.com"]
        )

        # Once cleaned up, a further disabled apply is a plain skip again.
        again = self.backend.apply(self._context(apply_shell=False))
        self.assertEqual(again.status, "skipped")
        self.assertEqual(again.detail, "Disabled in settings")

    def test_dry_run_writes_nothing(self) -> None:
        self._seed_settings()
        report = self.backend.apply(self._context(dry_run=True, mode="light"))
        self.assertEqual(report.status, "applied")
        self.assertEqual(report.detail, "monet-gnome · light (dry run)")
        self.assertFalse(shell_theme.css_path().exists())
        self.assertFalse(shell_theme.theme_root().exists())
        self.assertFalse(shell_extension.extension_dir().exists())
        self.assertEqual(_user_theme_name(), "Adwaita-old")
        self.assertEqual(_enabled(), ["dash-to-dock@example.com"])
        self.assertEqual(
            _disabled(), [USER_THEME_EXTENSION, "other@example.com"]
        )
        state = State()
        self.assertEqual(state.data["original"], {})
        self.assertEqual(state.data["files"], {})

    def test_warns_when_user_extensions_are_disabled(self) -> None:
        if not gsettings.has_key(backends.SHELL_SCHEMA, "disable-user-extensions"):
            self.skipTest("org.gnome.shell schema has no disable-user-extensions key")
        settings = gsettings._settings(backends.SHELL_SCHEMA)
        settings.set_boolean("disable-user-extensions", True)
        gsettings.sync()
        self.addCleanup(self._reset_user_extensions_flag)

        self._seed_settings()
        report = self.backend.apply(self._context())
        self.assertEqual(report.status, "applied")
        self.assertTrue(
            any("User extensions are disabled" in warning for warning in report.warnings),
            report.warnings,
        )
        # The theme is still installed and selected.
        self.assertTrue(shell_theme.css_path().is_file())
        self.assertTrue((shell_extension.extension_dir() / "extension.js").is_file())
        self.assertEqual(_user_theme_name(), shell_theme.SHELL_THEME_NAME)

    def _reset_user_extensions_flag(self) -> None:
        settings = gsettings._settings(backends.SHELL_SCHEMA)
        if settings is not None:
            settings.set_boolean("disable-user-extensions", False)
            gsettings.sync()

    def test_unavailable_template_reports_and_cleans_up(self) -> None:
        self._seed_settings()
        self.backend.apply(self._context())
        self.assertTrue(shell_theme.css_path().is_file())
        self.assertTrue((shell_extension.extension_dir() / "extension.js").is_file())

        # Missing stylesheet resources while a previous theme is active.
        with mock.patch.object(
            shell_theme, "available", return_value=(False, "Shell resources missing")
        ):
            dry = self.backend.apply(self._context(dry_run=True))
            self.assertEqual(dry.status, "unavailable")
            self.assertEqual(dry.detail, "Shell resources missing · would remove previous theme")
            self.assertTrue(shell_theme.css_path().is_file())
            self.assertTrue((shell_extension.extension_dir() / "extension.js").is_file())

            report = self.backend.apply(self._context())
            self.assertEqual(report.status, "unavailable")
            self.assertEqual(report.detail, "Shell resources missing · previous theme removed")
            self.assertFalse(shell_theme.css_path().exists())
            self.assertFalse(shell_extension.extension_dir().exists())
            self.assertEqual(_enabled(), ["dash-to-dock@example.com"])
            self.assertEqual(
                _disabled(), [USER_THEME_EXTENSION, "other@example.com"]
            )
            self.assertEqual(_user_theme_name(), "Adwaita-old")

        # A rendering error leaves a previous theme untouched.
        self.backend.apply(self._context())
        before = shell_theme.css_path().read_text(encoding="utf-8")
        with mock.patch.object(
            shell_theme,
            "render_shell_css",
            side_effect=shell_theme.ShellThemeError("render failed"),
        ):
            report = self.backend.apply(self._context())
            self.assertEqual(report.status, "error")
            self.assertEqual(report.detail, "render failed")
            self.assertEqual(shell_theme.css_path().read_text(encoding="utf-8"), before)
            self.assertTrue((shell_extension.extension_dir() / "extension.js").is_file())

    def test_reset_dry_run_changes_nothing(self) -> None:
        self._seed_settings()
        self.backend.apply(self._context())
        report = self.backend.reset(State(), dry_run=True)
        self.assertEqual(report.status, "applied")
        self.assertIn("dry run", report.detail)
        self.assertTrue(shell_theme.css_path().is_file())
        self.assertTrue((shell_extension.extension_dir() / "extension.js").is_file())
        self.assertEqual(_user_theme_name(), shell_theme.SHELL_THEME_NAME)
        self.assertEqual(
            _enabled(),
            [
                "dash-to-dock@example.com",
                shell_extension.EXTENSION_UUID,
                USER_THEME_EXTENSION,
            ],
        )
        self.assertEqual(State().data["original"][SHELL_THEME_NAME_KEY], "Adwaita-old")

    def test_existing_theme_file_is_backed_up_and_restored(self) -> None:
        original_css = "/* my custom theme */\n.panel { color: red; }\n"
        css_path = shell_theme.css_path()
        css_path.parent.mkdir(parents=True, exist_ok=True)
        css_path.write_text(original_css, encoding="utf-8")
        self.backend.apply(self._context())
        self.assertNotEqual(css_path.read_text(encoding="utf-8"), original_css)
        state = State()
        self.assertTrue(state.data["files"][str(css_path)]["existed"])
        self.backend.reset(State())
        self.assertEqual(css_path.read_text(encoding="utf-8"), original_css)
        # A directory holding the restored file is not removed.
        self.assertTrue(css_path.parent.is_dir())

    def test_existing_extension_files_are_backed_up_and_restored(self) -> None:
        extension_dir = shell_extension.extension_dir()
        extension_dir.mkdir(parents=True, exist_ok=True)
        old_js = extension_dir / "extension.js"
        old_metadata = extension_dir / "metadata.json"
        old_js.write_text("// custom extension\n", encoding="utf-8")
        old_metadata.write_text("{}\n", encoding="utf-8")
        report = self.backend.apply(self._context())
        self.assertEqual(report.status, "applied")
        self.assertIn(SHELL_LOGIN_WARNING, report.warnings)
        self.assertNotEqual(old_js.read_text(encoding="utf-8"), "// custom extension\n")
        state = State()
        self.assertTrue(state.data["files"][str(old_js)]["existed"])
        self.assertTrue(state.data["files"][str(old_metadata)]["existed"])
        self.backend.reset(State())
        self.assertEqual(old_js.read_text(encoding="utf-8"), "// custom extension\n")
        self.assertEqual(old_metadata.read_text(encoding="utf-8"), "{}\n")
        self.assertTrue(extension_dir.is_dir())

    def test_extension_update_warns_until_next_apply(self) -> None:
        first = self.backend.apply(self._context())
        self.assertEqual(first.warnings, [SHELL_LOGIN_WARNING])
        second = self.backend.apply(self._context(mode="light"))
        self.assertEqual(second.warnings, [])
        extension_js = shell_extension.extension_dir() / "extension.js"
        extension_js.write_text("// stale\n", encoding="utf-8")
        updated = self.backend.apply(self._context(mode="dark"))
        self.assertEqual(updated.warnings, [SHELL_LOGIN_WARNING])
        self.assertEqual(
            extension_js.read_text(encoding="utf-8"), shell_extension.extension_js()
        )
        again = self.backend.apply(self._context(mode="light"))
        self.assertEqual(again.warnings, [])

    def test_render_error_does_not_write_or_alter_settings(self) -> None:
        self._seed_settings()
        with mock.patch.object(
            shell_theme,
            "render_shell_css",
            side_effect=shell_theme.ShellThemeError("boom"),
        ):
            report = self.backend.apply(self._context())
        self.assertEqual(report.status, "error")
        self.assertFalse(shell_theme.css_path().exists())
        self.assertEqual(_user_theme_name(), "Adwaita-old")
        self.assertEqual(_enabled(), ["dash-to-dock@example.com"])


if __name__ == "__main__":
    unittest.main()
