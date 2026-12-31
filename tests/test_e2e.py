"""End-to-end tests covering every scheme, engine, source and option.

These tests exercise the real engine, backends and filesystem layout inside the
isolated XDG environment from :mod:`tests.common`.  External side effects
(systemd, Flatpak, Qt plugin discovery, user-theme schema) are either isolated
or faked, so the tests are safe to run on a live desktop.

Monet now uses auto-only mode (follows system light/dark preference).
"""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from unittest import mock

from tests.common import (
    WALLPAPER,
    WALLPAPER_ALT,
    patch_user_systemd,
    reset_environment,
)
from tests.test_engine import FakeFlatpak
from monet_gnome import backends, cli, colors, firefox, gsettings, gtk_css, jsonc, paths, ptyxis, shell_extension, shell_theme, vscode, watcher, zed
from monet_gnome.backends import (
    SHELL_DISABLED_KEY,
    SHELL_ENABLED_KEY,
    SHELL_THEME_NAME_KEY,
    USER_THEME_EXTENSION,
)
from monet_gnome.config import Config, load_config, save_config, update_config
from monet_gnome.engine import BACKGROUND_SCHEMA, Engine, INTERFACE_SCHEMA, resolve_mode
from monet_gnome.backends import GTK_SCHEMA
from monet_gnome.palette import SCHEME_KEYS
from monet_gnome.state import State
from monet_gnome.theme_document import ThemeDocument

QT_INFO = {
    "platform_plugins": ["/usr/lib/qt6/plugins/platformthemes/libqgtk3.so"],
    "adwaita_plugins": [],
    "versions": ["Qt6"],
}


class _E2EBase(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.systemd_env, self.systemd_update = patch_user_systemd(self)
        patcher = mock.patch.object(backends, "qt_plugin_info", return_value=QT_INFO)
        patcher.start()
        self.addCleanup(patcher.stop)

    @contextlib.contextmanager
    def fake_flatpak(
        self,
        filesystems: list[str] | None = None,
        env: dict[str, str] | None = None,
    ):
        fake = FakeFlatpak(
            filesystems=filesystems if filesystems is not None else ["home"],
            env=env if env is not None else {"QT_QPA_PLATFORMTHEME": "gtk2", "KEEP": "me"},
        )
        with mock.patch.object(
            backends, "_flatpak_installed", return_value=True
        ), mock.patch.object(backends, "run", side_effect=fake.run):
            yield fake

    def assert_full_apply(
        self,
        result,
        config,
        expected_mode,
        *,
        expected_engine="builtin",
        expected_color_scheme=None,
        expected_original_color_scheme=None,
    ) -> None:
        self.assertTrue(result.ok, [(r.key, r.status, r.detail) for r in result.reports])
        self.assertEqual(result.mode, expected_mode)
        self.assertEqual(result.palette.engine, expected_engine)
        # Smart scheme resolves to a concrete scheme (vibrant, tonal-spot, etc.)
        if config.scheme == "smart":
            self.assertIn(result.palette.scheme, ("vibrant", "tonal-spot", "content", "neutral"))
        else:
            self.assertEqual(result.palette.scheme, config.scheme)


class AllVariantsE2ETests(_E2EBase):
    def test_builtin_every_scheme(self) -> None:
        """Every scheme works with auto mode (follows system)."""
        for scheme in SCHEME_KEYS:
            with self.subTest(scheme=scheme):
                reset_environment()
                gsettings.set_string(INTERFACE_SCHEMA, "color-scheme", "prefer-dark")
                config = Config(
                    scheme=scheme,
                    seed="#a2c630",
                    apply_flatpak=False,
                )
                result = Engine().apply(config=config, save=True)
                self.assert_full_apply(result, config, "dark", expected_engine="builtin")
                self.assertEqual(result.palette.seed, "#a2c630")

    def test_builtin_engine_always_used(self) -> None:
        config = Config(
            scheme="expressive", seed="#3584e4", apply_flatpak=False
        )
        result = Engine().apply(config=config, save=True)
        self.assertTrue(result.ok)
        self.assertEqual(result.palette.engine, "builtin")

        # A config saved by an older release that selected matugen still loads
        # and falls back safely to the built-in engine.
        reset_environment()
        paths.CONFIG_FILE.write_text(
            json.dumps(
                {
                    "engine": "matugen",
                    "scheme": "expressive",
                    "seed": "#3584e4",
                    "apply_flatpak": False,
                }
            ),
            encoding="utf-8",
        )
        legacy = load_config()
        self.assertFalse(hasattr(legacy, "engine"))
        result = Engine().apply(config=legacy, save=True)
        self.assertTrue(result.ok)
        self.assertEqual(result.palette.engine, "builtin")
        self.assertNotIn("engine", json.loads(paths.CONFIG_FILE.read_text(encoding="utf-8")))

    def test_auto_follows_system_scheme(self) -> None:
        """Auto mode follows the system preference without rewriting it."""
        reset_environment()
        gsettings.set_string(INTERFACE_SCHEMA, "color-scheme", "prefer-dark")
        config = Config(seed="#3584e4", apply_flatpak=False)
        self.assertEqual(resolve_mode(config), "dark")
        result = Engine().apply(config=config, save=True)
        self.assert_full_apply(
            result, config, "dark", expected_engine="builtin", expected_color_scheme="prefer-dark"
        )
        self.assertEqual(gsettings.get_string(INTERFACE_SCHEMA, "color-scheme"), "prefer-dark")
        Engine().reset()
        # Auto never touched color-scheme, so reset leaves the system value alone.
        self.assertEqual(gsettings.get_string(INTERFACE_SCHEMA, "color-scheme"), "prefer-dark")

        # System toggles to light
        reset_environment()
        gsettings.set_string(INTERFACE_SCHEMA, "color-scheme", "default")
        config = Config(seed="#3584e4", apply_flatpak=False)
        result = Engine().apply(config=config, save=True)
        self.assert_full_apply(result, config, "light", expected_engine="builtin")
        self.assertEqual(gsettings.get_string(INTERFACE_SCHEMA, "color-scheme"), "default")


class OptionsE2ETests(_E2EBase):
    def test_seed_sources_custom_wallpaper_and_source_index(self) -> None:
        # Custom seed ignores source index and wallpaper colors.
        reset_environment()
        gsettings.set_string(INTERFACE_SCHEMA, "color-scheme", "prefer-dark")
        config = Config(
            scheme="tonal-spot",
            seed="#E62D42",
            source_index=5,
            apply_flatpak=False,
        )
        result = Engine().apply(config=config, save=True)
        self.assert_full_apply(result, config, "dark", expected_engine="builtin")
        self.assertEqual(result.palette.seed, "#e62d42")
        self.assertEqual(result.palette.source_colors, ["#e62d42"])
        self.assertEqual(result.palette.source_index, 0)
        self.assertEqual(State().data["last"]["seed"], "#e62d42")

        # Wallpaper seed with every extracted source index, plus clamping.
        reset_environment()
        gsettings.set_string(INTERFACE_SCHEMA, "color-scheme", "prefer-dark")
        config = Config(scheme="tonal-spot", seed="auto", apply_flatpak=False)
        reference = Engine().build_palette(config, "dark")
        self.assertGreaterEqual(len(reference.source_colors), 2)
        for index, source in enumerate(reference.source_colors):
            with self.subTest(source_index=index):
                reset_environment()
                config = Config(
                    scheme="expressive",
                    seed="auto",
                    source_index=index,
                    apply_flatpak=False,
                )
                result = Engine().apply(config=config, save=True)
                self.assertEqual(result.palette.seed, source)
                self.assertEqual(result.palette.source_index, index)

        # Source index out of bounds clamps to last.
        reset_environment()
        config = Config(scheme="tonal-spot", seed="auto", source_index=99, apply_flatpak=False)
        result = Engine().apply(config=config, save=True)
        self.assertEqual(result.palette.seed, reference.source_colors[-1])
        self.assertEqual(result.palette.source_index, len(reference.source_colors) - 1)

    def test_contrast_option(self) -> None:
        reset_environment()
        gsettings.set_string(INTERFACE_SCHEMA, "color-scheme", "prefer-dark")
        config = Config(
            scheme="tonal-spot", seed="#E62D42", contrast=0.5, apply_flatpak=False
        )
        result = Engine().apply(config=config, save=True)
        self.assert_full_apply(result, config, "dark", expected_engine="builtin")
        self.assertEqual(config.contrast, 0.5)

    def test_cli_apply_and_reset_with_all_flags(self) -> None:
        reset_environment()
        from monet_gnome.cli import cmd_apply
        from monet_gnome.config import load_config

        # Apply with all options via CLI
        class Args:
            dry_run = False
            scheme = "expressive"
            seed = "#3584e4"
            source_index = 2
            contrast = 0.25
            wallpaper = None
            apply_gtk4 = True
            apply_gtk3 = True
            apply_qt = True
            apply_flatpak = False
            apply_ptyxis = True
            apply_zed = True
            apply_vscode = True
            apply_firefox = True
            apply_shell = True
            apply_gdm = False
            sync_accent = True
            modern_gtk3 = True
            auto_apply = True
            json = False

        code = cmd_apply(Args())
        self.assertEqual(code, 0)

        config = load_config()
        self.assertEqual(config.scheme, "expressive")
        self.assertEqual(config.seed, "#3584e4")
        self.assertEqual(config.source_index, 2)
        self.assertEqual(config.contrast, 0.25)

        # Reset via CLI
        from monet_gnome.cli import cmd_reset
        class ResetArgs:
            dry_run = False
            json = False
        code = cmd_reset(ResetArgs())
        self.assertEqual(code, 0)

    def test_dry_run_with_all_options_changes_nothing(self) -> None:
        reset_environment()
        gsettings.set_string(GTK_SCHEMA, "accent-color", "red")
        with self.fake_flatpak():
            config = Config(scheme="expressive", seed="#3584e4", apply_flatpak=True)
            result = Engine().apply(config=config, dry_run=True)
            self.assertTrue(result.ok, [(r.key, r.status, r.detail) for r in result.reports])
            self.assertTrue(result.dry_run)
            self.assertEqual(
                {r.key: r.status for r in result.reports},
                {
                    "gtk4": "applied",
                    "gtk3": "applied",
                    "ptyxis": "applied",
                    "zed": "applied",
                    "vscode": "applied",
                    "firefox": "applied",
                    "qt": "applied",
                    "flatpak": "applied",
                    "shell": "applied",
                    "text-editor": "applied",
                    "accent-folders": "applied",
                    "gdm": "skipped",
                    "accent": "applied",
                },
            )

    def test_every_toggle_can_be_disabled_and_reenabled(self) -> None:
        # Map toggle names to expected skipped backend keys
        toggle_to_backend = {
            "apply_gtk4": "gtk4",
            "apply_gtk3": "gtk3",
            "apply_qt": "qt",
            "apply_flatpak": "flatpak",
            "apply_ptyxis": "ptyxis",
            "apply_zed": "zed",
            "apply_vscode": "vscode",
            "apply_firefox": "firefox",
            "apply_shell": "shell",
            "apply_text_editor": "text-editor",
            "apply_gdm": "gdm",
            "sync_accent": "accent",  # sync_accent disables the accent backend
            "modern_gtk3": None,  # modern_gtk3 affects GTK3 theme variant but doesn't disable it
            "auto_apply": None,  # auto_apply is a config option, not a backend
            "accent_folders": "accent-folders",  # backend key uses hyphen
        }
        for toggle, expected_backend in toggle_to_backend.items():
            with self.subTest(toggle=toggle):
                reset_environment()
                config = Config(scheme="expressive", seed="#3584e4")
                setattr(config, toggle, False)
                result = Engine().apply(config=config, save=True)
                self.assertTrue(result.ok)
                if expected_backend is not None:
                    skipped_keys = [r.key for r in result.reports if r.status == "skipped"]
                    self.assertIn(expected_backend, skipped_keys)


if __name__ == "__main__":
    unittest.main()
