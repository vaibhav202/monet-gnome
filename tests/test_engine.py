"""Engine, backend and reset integration tests in an isolated environment."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.common import WALLPAPER, WALLPAPER_ALT, reset_environment, patch_user_systemd  # noqa: F401
from monet_gnome import backends, colors, engine, extract, firefox, gsettings, gtk_css, paths, shell_theme, vscode
from monet_gnome.config import Config, load_config, save_config
from monet_gnome.engine import Engine, clear_source_color_cache, resolve_mode, uri_to_path
from monet_gnome.palette import build_builtin_palette
from monet_gnome.state import State

QT_SCHEMA = "org.gnome.desktop.interface"


def _qt_info(adwaita: bool = False) -> dict:
    return {
        "platform_plugins": ["/usr/lib/x86_64-linux-gnu/qt6/plugins/platformthemes/libqgtk3.so"],
        "adwaita_plugins": (
            ["/usr/lib/x86_64-linux-gnu/qt6/plugins/styles/adwaita.so"] if adwaita else []
        ),
        "versions": ["Qt6"],
    }


class EngineFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.systemd_env, self.systemd_update = patch_user_systemd(self)
        self.qt_patch = mock.patch.object(backends, "qt_plugin_info", return_value=_qt_info())
        self.qt_patch.start()
        self.addCleanup(self.qt_patch.stop)

    def test_apply_builtin_writes_everything_and_preserves_originals(self) -> None:
        config = Config(
            scheme="expressive",
            apply_flatpak=False,
        )
        result = Engine().apply(config=config, save=True)

        self.assertTrue(result.ok, [(r.key, r.status, r.detail) for r in result.reports])
        # Mode follows the system color-scheme (reset_environment sets light).
        self.assertEqual(result.mode, "light")
        self.assertEqual(result.palette.engine, "builtin")
        self.assertEqual(result.palette.scheme, "expressive")
        palette = result.palette
        statuses = {report.key: report.status for report in result.reports}
        self.assertEqual(
            statuses,
            {
                "gtk4": "applied",
                "gtk3": "applied",
                "ptyxis": "applied",
                "zed": "applied",
                "vscode": "applied",
                "firefox": "applied",
                "qt": "applied",
                "flatpak": "skipped",
                "shell": "applied",
                "text-editor": "applied",
                "accent-folders": "applied",
                "gdm": "skipped",
                "accent": "applied",
            },
        )

        # The generated Shell theme is installed for the User Themes extension.
        self.assertTrue(shell_theme.css_path().is_file())
        shell_css = shell_theme.css_path().read_text(encoding="utf-8")
        self.assertIn(palette.dark["primary"], shell_css)
        self.assertNotIn("-st-accent", shell_css)
        self.assertEqual(
            gsettings.get_string(
                backends.USER_THEME_SCHEMA,
                "name",
                "",
                schema_dir=backends.locate_user_theme_schema()[1],
            ),
            shell_theme.SHELL_THEME_NAME,
        )

        # CSS files carry exactly one Monet block.
        for path in gtk_css.gtk4_targets() + gtk_css.gtk3_targets():
            self.assertTrue(path.is_file(), path)
            text = path.read_text(encoding="utf-8")
            self.assertEqual(text.count(gtk_css.START_MARKER), 1, path)
            self.assertEqual(text.count(gtk_css.END_MARKER), 1, path)

        # Qt environment file and systemd user environment are updated.
        env_text = backends.QT_ENV_FILE.read_text(encoding="utf-8")
        self.assertIn("QT_QPA_PLATFORMTHEME=gtk3", env_text)
        self.assertNotIn("QT_STYLE_OVERRIDE", env_text)
        self.systemd_update.assert_called_with({"QT_QPA_PLATFORMTHEME": "gtk3"})

        # GNOME settings follow the palette; system color-scheme is unchanged.
        # (Auto mode follows system; Monet doesn't override it.)
        self.assertEqual(
            gsettings.get_string(QT_SCHEMA, "accent-color"), colors.nearest_accent(palette.seed)
        )
        self.assertEqual(
            gsettings.get_string(QT_SCHEMA, "gtk-theme"),
            backends.choose_gtk3_theme("Adwaita", "light"),
        )

        state = State()
        # With auto-only mode, Monet doesn't override color-scheme.
        self.assertEqual(state.data["original"]["accent-color"], "blue")
        self.assertEqual(state.data["original"]["gtk-theme"], "Adwaita")
        self.assertEqual(state.data["qt"]["QT_QPA_PLATFORMTHEME"], {"original": None})
        self.assertEqual(state.data["last"]["scheme"], "expressive")
        self.assertEqual(state.data["last"]["engine"], "builtin")
        self.assertEqual(state.data["last"]["mode"], "light")
        self.assertTrue(state.data["last"]["ok"])
        self.assertIn(str(backends.QT_ENV_FILE), state.data["files"])
        self.assertFalse(state.data["files"][str(backends.QT_ENV_FILE)]["existed"])

        # Config was saved, while the watched "last_*" fields stay empty on disk.
        saved = json.loads(paths.CONFIG_FILE.read_text(encoding="utf-8"))
        self.assertEqual(saved["scheme"], "expressive")
        self.assertEqual(saved["last_seed"], "")
        self.assertEqual(saved["last_mode"], "")

        # Re-applying must not overwrite the remembered originals.
        second = Engine().apply(config=load_config(), save=True)
        self.assertTrue(second.ok, [(r.key, r.status, r.detail) for r in second.reports])
        state = State()
        # With auto-only mode, Monet doesn't override color-scheme.
        self.assertEqual(state.data["original"]["accent-color"], "blue")
        self.assertEqual(state.data["original"]["gtk-theme"], "Adwaita")
        for path in gtk_css.gtk4_targets() + gtk_css.gtk3_targets():
            self.assertEqual(path.read_text(encoding="utf-8").count(gtk_css.START_MARKER), 1)
        self.assertEqual(
            backends.QT_ENV_FILE.read_text(encoding="utf-8").count("QT_QPA_PLATFORMTHEME=gtk3"), 1
        )

    def test_qt_style_override_when_adwaita_qt_present(self) -> None:
        self.qt_patch.stop()
        with mock.patch.object(backends, "qt_plugin_info", return_value=_qt_info(adwaita=True)):
            result = Engine().apply(
                config=Config(seed="#3584e4", apply_gtk4=False, apply_gtk3=False, sync_accent=False),
                save=True,
            )
        self.assertTrue(result.ok, [(r.key, r.status, r.detail) for r in result.reports])
        env_text = backends.QT_ENV_FILE.read_text(encoding="utf-8")
        self.assertIn("QT_QPA_PLATFORMTHEME=gtk3", env_text)
        self.assertIn("QT_STYLE_OVERRIDE=Adwaita", env_text)
        self.qt_patch.start()  # restore for addCleanup symmetry

    def test_auto_mode_follows_system_color_scheme(self) -> None:
        """Auto mode (only mode) follows the system color-scheme."""
        base = dict(
            seed="#3584e4",
            apply_gtk3=False,
            apply_qt=False,
            apply_flatpak=False,
            sync_accent=False,
        )
        config = Config(**base)

        # System starts in light mode
        gsettings.set_string(QT_SCHEMA, "color-scheme", "default")
        first = Engine().apply(config=config, save=True)
        self.assertTrue(first.ok, [(r.key, r.status, r.detail) for r in first.reports])
        self.assertEqual(first.mode, "light")
        self.assertIn("light", first.reports[0].detail)

        # System toggles to dark
        gsettings.set_string(QT_SCHEMA, "color-scheme", "prefer-dark")
        second = Engine().apply(config=config, save=True)
        self.assertTrue(second.ok)
        self.assertEqual(second.mode, "dark")
        self.assertIn("dark", second.reports[0].detail)

        # System toggles back to light
        gsettings.set_string(QT_SCHEMA, "color-scheme", "default")
        third = Engine().apply(config=config, save=True)
        self.assertTrue(third.ok)
        self.assertEqual(third.mode, "light")
        self.assertIn("light", third.reports[0].detail)

    def test_apply_never_writes_color_scheme_even_with_stale_original(self) -> None:
        # Upgrading from the old explicit Light/Dark mode can leave a stale
        # original["color-scheme"] behind.  No apply (manual or daemon) may
        # restore it over the system's current preference.
        from monet_gnome import watcher

        paths.ensure_directories()
        state = State()
        state.data["original"]["color-scheme"] = "default"
        state.save()
        gsettings.set_string(QT_SCHEMA, "color-scheme", "prefer-dark")
        base = dict(
            seed="#3584e4",
            apply_gtk3=False,
            apply_qt=False,
            apply_flatpak=False,
            sync_accent=False,
        )
        manual = Engine().apply(config=Config(**base), save=True)
        self.assertTrue(manual.ok)
        self.assertEqual(manual.mode, "dark")
        self.assertEqual(gsettings.get_string(QT_SCHEMA, "color-scheme"), "prefer-dark")

        daemon = watcher.apply_now("system light/dark mode changed")
        self.assertTrue(daemon.ok)
        self.assertEqual(daemon.mode, "dark")
        self.assertEqual(gsettings.get_string(QT_SCHEMA, "color-scheme"), "prefer-dark")

    def test_disabling_backends_removes_their_changes(self) -> None:
        config = Config(seed="#ff5500", apply_flatpak=False)
        first = Engine().apply(config=config, save=True)
        self.assertTrue(first.ok, [(r.key, r.status, r.detail) for r in first.reports])
        self.assertEqual(gsettings.get_string(QT_SCHEMA, "accent-color"), "orange")

        config.apply_gtk4 = False
        config.apply_gtk3 = False
        config.apply_ptyxis = False
        config.apply_zed = False
        config.apply_vscode = False
        config.apply_firefox = False
        config.apply_qt = False
        config.apply_shell = False
        config.apply_text_editor = False
        config.accent_folders = False
        config.sync_accent = False
        second = Engine().apply(config=config, save=True)
        self.assertTrue(second.ok, [(r.key, r.status, r.detail) for r in second.reports])
        statuses = {report.key: report.status for report in second.reports}
        self.assertEqual(
            statuses,
            {
                "gtk4": "skipped",
                "gtk3": "skipped",
                "ptyxis": "skipped",
                "zed": "skipped",
                "vscode": "skipped",
                "firefox": "skipped",
                "qt": "skipped",
                "flatpak": "skipped",
                "shell": "skipped",
                "text-editor": "skipped",
                "accent-folders": "skipped",
                "gdm": "skipped",
                "accent": "skipped",
            },
        )
        details = {report.key: report.detail for report in second.reports}
        self.assertIn("removed", details["gtk4"])
        self.assertIn("restored", details["gtk3"])
        self.assertIn("removed", details["ptyxis"].lower())
        self.assertIn("removed", details["zed"].lower())
        self.assertIn("removed", details["vscode"].lower())
        self.assertIn("removed", details["firefox"].lower())
        self.assertIn("removed", details["qt"])
        self.assertIn("removed", details["shell"])
        self.assertIn("restored", details["shell"])
        self.assertIn("restored", details["accent"])

        for path in gtk_css.gtk4_targets() + gtk_css.gtk3_targets():
            self.assertFalse(path.exists(), path)
        self.assertFalse(backends.ptyxis.palette_path().exists())
        self.assertFalse(backends.zed.theme_path().exists())
        self.assertFalse(backends.zed.settings_path().exists())
        for target in vscode.targets():
            self.assertFalse(target.settings.exists())
            self.assertFalse((target.extensions / vscode.THEME_DIR_NAME).exists())
        for profile in firefox.profiles():
            self.assertFalse((profile / "chrome" / firefox.CHROME_STYLESHEET).exists())
            self.assertFalse((profile / "chrome" / firefox.NEWTAB_STYLESHEET).exists())
            self.assertFalse((profile / "chrome" / "userChrome.css").exists())
            self.assertFalse((profile / "chrome" / "userContent.css").exists())
            self.assertFalse((profile / "user.js").exists())
        self.assertFalse(backends.QT_ENV_FILE.exists())
        self.assertFalse(shell_theme.css_path().exists())
        self.assertFalse(shell_theme.theme_root().exists())
        self.assertEqual(gsettings.get_string(QT_SCHEMA, "gtk-theme"), "Adwaita")
        self.assertEqual(gsettings.get_string(QT_SCHEMA, "accent-color"), "blue")
        schema_dir = backends.locate_user_theme_schema()[1]
        self.assertEqual(
            gsettings.get_string(backends.USER_THEME_SCHEMA, "name", "", schema_dir), ""
        )
        self.assertEqual(
            gsettings.get_strv(backends.SHELL_SCHEMA, "enabled-extensions", []), []
        )

        state = State()
        # With auto-only mode, Monet doesn't override color-scheme.
        self.assertEqual(state.data["original"], {})
        self.assertEqual(state.data["qt"], {})
        self.assertEqual(state.data["files"], {})
        # System color-scheme is unchanged.
        self.systemd_update.assert_called_with({"QT_QPA_PLATFORMTHEME": None})

        # A third apply stays a quiet no-op for disabled backends.
        third = Engine().apply(config=config, save=True)
        self.assertTrue(third.ok)
        self.assertNotIn("removed", {r.detail for r in third.reports})

    def test_queued_auto_apply_skips_stale_system_mode(self) -> None:
        # Rapid quick-settings toggles can queue several daemon applies behind
        # the apply lock.  One that waited for the lock while the user toggled
        # again must not replay the stale mode (which made the Shell appear to
        # lag behind or briefly flip back to the previous theme).
        import fcntl

        from monet_gnome import paths, watcher

        paths.ensure_directories()
        lock_fd = os.open(paths.STATE_DIR / "apply.lock", os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        gsettings.set_string(QT_SCHEMA, "color-scheme", "default")
        save_config(Config(seed="#3584e4", apply_flatpak=False))
        results: list = []
        retry = threading.Event()

        def run_with_retry():
            while True:
                try:
                    results.append(
                        watcher.apply_now("system light/dark mode changed")
                    )
                    return
                except engine.ApplyLockError:
                    retry.wait(10)

        thread = threading.Thread(target=run_with_retry)
        try:
            thread.start()
            time.sleep(0.3)
            # The user toggles to dark while that apply is still queued.
            gsettings.set_string(QT_SCHEMA, "color-scheme", "prefer-dark")
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)
            retry.set()
        thread.join(30)

        self.assertEqual(len(results), 1)
        result = results[0]
        self.assertEqual(
            result.mode,
            "dark",
            "daemon apply replayed the stale light mode",
        )
        # Nothing was themed light by the stale apply.
        self.assertNotIn(
            result.palette.light["primary"],
            shell_theme.css_path().read_text(encoding="utf-8"),
        )

    def test_queued_daemon_apply_honors_auto_apply_turned_off(self) -> None:
        # Reset turns auto_apply off on disk; a daemon apply that was waiting
        # on the apply lock must not reload the old config from before the lock
        # and re-theme the desktop.  `daemon --once` (reason="manual") is an
        # explicit request and must still apply with auto_apply off.
        import fcntl

        from monet_gnome import paths, watcher

        paths.ensure_directories()
        lock_fd = os.open(paths.STATE_DIR / "apply.lock", os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        save_config(Config(seed="#3584e4", auto_apply=True))
        results: list = []
        retry = threading.Event()

        def run_with_retry():
            while True:
                try:
                    results.append(
                        watcher.apply_now("system light/dark mode changed")
                    )
                    return
                except engine.ApplyLockError:
                    retry.wait(10)

        thread = threading.Thread(target=run_with_retry)
        try:
            thread.start()
            time.sleep(0.3)
            config = load_config()
            config.auto_apply = False
            save_config(config)
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)
            retry.set()
        thread.join(30)

        self.assertEqual(len(results), 1)
        self.assertTrue(
            getattr(results[0], "skipped", False),
            "waiting daemon apply ignored auto_apply=False",
        )
        self.assertIsNone(results[0].palette)

        once = watcher.apply_now("manual")
        self.assertTrue(once.ok)
        self.assertFalse(once.skipped)

    def test_engine_skips_stale_coalesced_apply_after_lock(self) -> None:
        # When a coalesced apply actually holds the lock, its requested mode
        # (captured before waiting) must match the current system mode; if the
        # user toggled meanwhile, the apply is skipped rather than replaying
        # a stale theme.
        import fcntl

        from monet_gnome import paths

        paths.ensure_directories()
        lock_fd = os.open(paths.STATE_DIR / "apply.lock", os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        gsettings.set_string(QT_SCHEMA, "color-scheme", "default")
        config = Config(seed="#3584e4", apply_flatpak=False)
        results: list = []

        def queued():
            results.append(Engine().apply(config=config, coalesce=True))

        thread = threading.Thread(target=queued)
        try:
            thread.start()
            time.sleep(0.3)
            gsettings.set_string(QT_SCHEMA, "color-scheme", "prefer-dark")
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)
        thread.join(30)

        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].skipped)
        self.assertEqual(results[0].mode, "dark")
        self.assertIsNone(results[0].palette)

    def test_queued_apply_resolves_latest_mode_after_lock(self) -> None:
        # A GUI/CLI apply resolved its mode before waiting on the lock; if the
        # system toggled meanwhile it must theme for the latest mode, not the
        # stale one it was created with.
        import fcntl

        from monet_gnome import paths

        paths.ensure_directories()
        lock_fd = os.open(paths.STATE_DIR / "apply.lock", os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        gsettings.set_string(QT_SCHEMA, "color-scheme", "default")
        config = Config(seed="#3584e4", apply_flatpak=False)
        results: list = []
        thread = threading.Thread(
            target=lambda: results.append(Engine().apply(config=config))
        )
        try:
            thread.start()
            time.sleep(0.3)
            gsettings.set_string(QT_SCHEMA, "color-scheme", "prefer-dark")
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)
        thread.join(30)

        self.assertEqual(len(results), 1)
        result = results[0]
        self.assertEqual(result.mode, "dark", "queued apply used a stale mode")
        self.assertIn(
            result.palette.dark["primary"],
            shell_theme.css_path().read_text(encoding="utf-8"),
        )

    def test_apply_lock_timeout_exceeds_gdm_helper_timeout_and_is_patchable(self) -> None:
        import fcntl

        from monet_gnome import engine

        self.assertGreater(
            engine.APPLY_LOCK_TIMEOUT,
            backends.GDM_HELPER_TIMEOUT,
            "lock waiters time out before work done under the lock can finish",
        )
        paths.ensure_directories()
        lock_fd = os.open(paths.STATE_DIR / "apply.lock", os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        errors: list[Exception] = []

        def wait_for_lock():
            try:
                with engine._apply_lock():
                    pass
            except Exception as error:  # noqa: BLE001
                errors.append(error)

        try:
            with mock.patch.object(engine, "APPLY_LOCK_TIMEOUT", 0.1):
                thread = threading.Thread(target=wait_for_lock)
                thread.start()
                thread.join(5)
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)
        self.assertEqual(len(errors), 1, "patching APPLY_LOCK_TIMEOUT had no effect")
        self.assertIsInstance(errors[0], engine.ApplyLockError)

    def test_concurrent_applies_are_serialized(self) -> None:
        # Toggling the system theme and clicking Apply at the same time can
        # run the daemon and the GUI's Engine.apply concurrently.  Both stage
        # GDM requests and wait for a single status file by content hash, so
        # overlapping applies overwrite each other's status and stall for the
        # full GDM_SYNC_TIMEOUT (60 s).  Applies must be serialized.
        active = 0
        peak = 0
        original = backends.Gtk4Backend.apply

        def slow_apply(self_backend, context):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            try:
                time.sleep(0.25)
                return original(self_backend, context)
            finally:
                active -= 1

        config = Config(seed="#3584e4", apply_flatpak=False)
        with mock.patch.object(backends.Gtk4Backend, "apply", autospec=True, side_effect=slow_apply):
            threads = [
                threading.Thread(target=Engine().apply, kwargs={"config": config, "save": True})
                for _ in range(2)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(30)

        self.assertEqual(peak, 1, "two applies overlapped; GDM status can be clobbered")

    def test_system_mode_changes_are_followed(self) -> None:
        """System color-scheme changes are followed by auto mode."""
        gsettings.set_string(QT_SCHEMA, "color-scheme", "prefer-dark")
        config = Config(seed="#3584e4", apply_flatpak=False)

        # System is dark, apply should follow and theme dark
        result = Engine().apply(config=config, save=True)
        self.assertEqual(result.mode, "dark")
        self.assertEqual(gsettings.get_string(QT_SCHEMA, "color-scheme"), "prefer-dark")

        # System toggles to light
        gsettings.set_string(QT_SCHEMA, "color-scheme", "default")
        config = load_config()
        switched = Engine().apply(config=config, save=True)

        self.assertEqual(gsettings.get_string(QT_SCHEMA, "color-scheme"), "default")
        self.assertEqual(
            switched.mode,
            "light",
            "apply followed system toggle to light",
        )

        # System toggles back to dark
        gsettings.set_string(QT_SCHEMA, "color-scheme", "prefer-dark")
        again = Engine().apply(config=load_config(), save=True)
        self.assertEqual(again.mode, "dark")

    def test_reset_restores_user_files_and_originals(self) -> None:
        # Pre-existing user customisations that Monet must preserve.
        user_gtk4 = "/* my custom gtk4 css */\nwindow { color: pink; }\n"
        user_gtk3 = "/* my custom gtk3 css */\nbutton { padding: 2px; }\n"
        user_env = "# my own environment\nMY_VAR=1\n"
        for path, content in (
            (gtk_css.GTK4_CSS, user_gtk4),
            (gtk_css.GTK3_CSS, user_gtk3),
            (backends.QT_ENV_FILE, user_env),
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

        config = Config(scheme="rainbow", seed="#e62d42",
                        apply_flatpak=False, modern_gtk3=False)
        result = Engine().apply(config=config, save=True)
        self.assertTrue(result.ok, [(r.key, r.status, r.detail) for r in result.reports])

        # During apply, user CSS is kept ahead of the Monet block.
        applied_gtk4 = gtk_css.GTK4_CSS.read_text(encoding="utf-8")
        self.assertTrue(applied_gtk4.startswith(user_gtk4))
        self.assertIn(gtk_css.START_MARKER, applied_gtk4)
        self.assertTrue(gtk_css.GTK3_CSS.read_text(encoding="utf-8").startswith(user_gtk3))
        # Both theme-variant files are written so whichever GTK loads carries
        # the active palette.
        for path in (gtk_css.GTK4_DARK_CSS, gtk_css.GTK3_DARK_CSS):
            self.assertTrue(gtk_css.has_css_block(path), path)
        # Both variant files are written with the current system mode (light).
        self.assertIn("mode: light", gtk_css.GTK4_DARK_CSS.read_text(encoding="utf-8"))
        self.assertFalse(user_gtk3 in gtk_css.GTK3_DARK_CSS.read_text(encoding="utf-8"))

        reset = Engine().reset()
        self.assertTrue(reset.ok, [(r.key, r.status, r.detail) for r in reset.reports])

        self.assertEqual(gtk_css.GTK4_CSS.read_text(encoding="utf-8"), user_gtk4)
        self.assertEqual(gtk_css.GTK3_CSS.read_text(encoding="utf-8"), user_gtk3)
        self.assertFalse(gtk_css.GTK4_DARK_CSS.exists())
        self.assertFalse(gtk_css.GTK3_DARK_CSS.exists())
        self.assertEqual(backends.QT_ENV_FILE.read_text(encoding="utf-8"), user_env)
        self.assertFalse(backends.ptyxis.palette_path().exists())
        self.assertFalse(backends.zed.theme_path().exists())
        self.assertFalse(backends.zed.settings_path().exists())
        self.assertFalse(shell_theme.css_path().exists())
        self.assertFalse(shell_theme.theme_root().exists())
        schema_dir = backends.locate_user_theme_schema()[1]
        self.assertEqual(
            gsettings.get_string(backends.USER_THEME_SCHEMA, "name", "", schema_dir), ""
        )
        self.assertEqual(
            gsettings.get_strv(backends.SHELL_SCHEMA, "enabled-extensions", []), []
        )
        self.assertEqual(gsettings.get_string(QT_SCHEMA, "color-scheme"), "default")
        self.assertEqual(gsettings.get_string(QT_SCHEMA, "gtk-theme"), "Adwaita")
        self.assertEqual(gsettings.get_string(QT_SCHEMA, "accent-color"), "blue")

        state = State()
        self.assertEqual(state.data["original"], {})
        self.assertEqual(state.data["files"], {})
        self.assertEqual(state.data["qt"], {})
        self.assertTrue(state.data["last"]["reset"])
        # Preferences are kept, not wiped.
        self.assertEqual(load_config().scheme, "rainbow")

    def test_reset_disables_auto_apply_so_daemon_cannot_undo_it(self) -> None:
        # The daemon re-applies whenever it notices reset's dconf restores
        # (icon theme, fonts) or the config rewrite, which silently undid a
        # reset.  Reset must switch automatic re-theming off first.
        config = Config(scheme="rainbow", seed="#e62d42")
        self.assertTrue(config.auto_apply)
        result = Engine().apply(config=config, save=True)
        self.assertTrue(result.ok, [(r.key, r.status, r.detail) for r in result.reports])
        self.assertTrue(load_config().auto_apply)

        Engine().reset()
        self.assertFalse(load_config().auto_apply)

        # Dry runs never touch the flag; a later dry reset keeps it off.
        Engine().reset(dry_run=True)
        self.assertFalse(load_config().auto_apply)

    def test_dry_run_changes_nothing(self) -> None:
        config = Config(seed="#ff5500", apply_flatpak=False)
        result = Engine().apply(config=config, dry_run=True)
        self.assertTrue(result.ok, [(r.key, r.status, r.detail) for r in result.reports])
        for path in gtk_css.gtk4_targets() + gtk_css.gtk3_targets():
            self.assertFalse(path.exists(), path)
        self.assertFalse(backends.ptyxis.palette_path().exists())
        self.assertFalse(backends.zed.theme_path().exists())
        self.assertFalse(backends.zed.settings_path().exists())
        for target in vscode.targets():
            self.assertFalse(target.settings.exists())
            self.assertFalse((target.extensions / vscode.THEME_DIR_NAME).exists())
        for profile in firefox.profiles():
            self.assertFalse((profile / "chrome" / firefox.CHROME_STYLESHEET).exists())
            self.assertFalse((profile / "chrome" / firefox.NEWTAB_STYLESHEET).exists())
            self.assertFalse((profile / "chrome" / "userChrome.css").exists())
            self.assertFalse((profile / "chrome" / "userContent.css").exists())
            self.assertFalse((profile / "user.js").exists())
        self.assertFalse(backends.QT_ENV_FILE.exists())
        self.assertFalse(shell_theme.css_path().exists())
        self.assertFalse(paths.STATE_FILE.exists())
        self.assertEqual(gsettings.get_string(QT_SCHEMA, "color-scheme"), "default")
        self.assertEqual(gsettings.get_string(QT_SCHEMA, "accent-color"), "blue")
        self.assertIn("dry run", {r.detail for r in result.reports if r.key == "gtk4"}.pop())

    def test_apply_auto_palette_from_wallpaper(self) -> None:
        config = Config(apply_gtk3=False, apply_qt=False,
                        apply_flatpak=False, sync_accent=False)
        result = Engine().apply(config=config, save=True)
        self.assertTrue(result.ok, [(r.key, r.status, r.detail) for r in result.reports])
        palette = result.palette
        self.assertIsNotNone(palette)
        self.assertEqual(palette.engine, "builtin")
        self.assertGreaterEqual(len(palette.source_colors), 2)
        self.assertIn(palette.seed, palette.source_colors)
        self.assertEqual(palette.source_index, 0)
        css = gtk_css.GTK4_CSS.read_text(encoding="utf-8")
        self.assertIn(f"@define-color accent_bg_color {palette.light['primary']};", css)
        self.assertFalse(gtk_css.GTK3_CSS.exists())
        self.assertEqual(gsettings.get_string(QT_SCHEMA, "color-scheme"), "default")


class PaletteSelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()

    def test_smart_scheme_resolves_from_seed_chroma(self) -> None:
        engine = Engine()
        vibrant = engine.build_palette(
            Config(seed="#e53935", scheme="smart"), "dark"
        )
        self.assertEqual(vibrant.scheme, "vibrant")
        self.assertEqual(vibrant.scheme_label, "Vibrant")

        tonal = engine.build_palette(
            Config(seed="#4a6fa5", scheme="smart"), "dark"
        )
        self.assertEqual(tonal.scheme, "tonal-spot")

        muted = engine.build_palette(
            Config(seed="#546e7a", scheme="smart"), "dark"
        )
        self.assertEqual(muted.scheme, "content")

        gray = engine.build_palette(
            Config(seed="#808080", scheme="smart"), "dark"
        )
        self.assertEqual(gray.scheme, "neutral")

    def test_custom_seed_and_source_index(self) -> None:
        config = Config(seed="#ff5500", source_index=2)
        engine = Engine()
        palette = engine.build_palette(config, "dark")
        self.assertEqual(palette.seed, "#ff5500")
        self.assertEqual(palette.source_colors, ["#ff5500"])
        self.assertEqual(palette.source_index, 0)

        auto = Config(source_index=1)
        engine._wallpaper_for = lambda cfg, mode: WALLPAPER  # type: ignore[method-assign]
        palette = engine.build_palette(auto, "dark")
        self.assertEqual(palette.source_index, 1)
        self.assertEqual(palette.seed, palette.source_colors[1])
        # An out-of-range index is clamped instead of crashing.
        auto.source_index = 99
        clamped = engine.build_palette(auto, "dark")
        self.assertEqual(clamped.source_index, len(clamped.source_colors) - 1)

    def test_legacy_engine_setting_is_ignored_and_builtin_used(self) -> None:
        paths.ensure_directories()
        paths.CONFIG_FILE.write_text(
            json.dumps({"engine": "matugen", "seed": "#ff5500", "mode": "light"}),
            encoding="utf-8",
        )
        config = load_config()
        self.assertFalse(hasattr(config, "engine"))
        self.assertEqual(config.seed, "#ff5500")
        warnings: list[str] = []
        palette = Engine().build_palette(config, "light", warnings=warnings)
        self.assertEqual(palette.engine, "builtin")
        self.assertEqual(warnings, [])

    def test_wallpaper_extraction_is_cached_across_modes(self) -> None:
        engine = Engine()
        engine._wallpaper_for = lambda cfg, mode: WALLPAPER  # type: ignore[method-assign]
        config = Config(seed="auto")
        with mock.patch.object(
            extract, "extract_clusters", wraps=extract.extract_clusters
        ) as mocked:
            light = engine.build_palette(config, "light")
            dark = engine.build_palette(config, "dark")
            colors_again = engine.source_colors(config, "dark")
            self.assertEqual(mocked.call_count, 1)
        self.assertEqual(light.seed, dark.seed)
        self.assertEqual(light.source_colors, dark.source_colors)
        self.assertEqual(colors_again, light.source_colors)
        self.assertNotEqual(light.light["surface"], dark.dark["surface"])

        # A different wallpaper file has its own cache entry.
        engine._wallpaper_for = lambda cfg, mode: WALLPAPER_ALT  # type: ignore[method-assign]
        with mock.patch.object(
            extract, "extract_clusters", wraps=extract.extract_clusters
        ) as mocked:
            alt = engine.build_palette(config, "light")
            self.assertEqual(mocked.call_count, 1)
        self.assertNotEqual(alt.source_colors, light.source_colors)

        # Clearing the cache forces a fresh extraction.
        clear_source_color_cache()
        engine._wallpaper_for = lambda cfg, mode: WALLPAPER  # type: ignore[method-assign]
        with mock.patch.object(
            extract, "extract_clusters", wraps=extract.extract_clusters
        ) as mocked:
            engine.build_palette(config, "light")
            self.assertEqual(mocked.call_count, 1)

    def test_wallpaper_setting_resolution(self) -> None:
        self.assertEqual(uri_to_path("file:///tmp/a%20b.png"), Path("/tmp/a b.png"))
        self.assertIsNone(uri_to_path("https://example.com/wall.jpg"))
        uri = WALLPAPER.as_uri()
        gsettings.set_string("org.gnome.desktop.background", "picture-uri", uri)
        gsettings.set_string("org.gnome.desktop.background", "picture-uri-dark", uri)
        config = Config()
        self.assertEqual(Engine().wallpaper_for(config, "light"), WALLPAPER)
        self.assertEqual(Engine().wallpaper_for(config, "dark"), WALLPAPER)
        # An explicit config wallpaper overrides the GNOME setting.
        config.wallpaper = str(paths.CONFIG_DIR / "missing.png")
        self.assertEqual(Engine().wallpaper_for(config, "light"), WALLPAPER)


class FailingRun:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = ""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class FakeFlatpak:
    """In-memory fake of the flatpak CLI used by FlatpakBackend."""

    def __init__(self, filesystems: list[str] | None = None, env: dict[str, str] | None = None):
        self.filesystems = list(filesystems or [])
        self.env = dict(env or {})
        self.calls: list[list[str]] = []
        self.fail = False

    def show(self) -> str:
        lines = ["[Context]", f"filesystems={';'.join(self.filesystems)};", "", "[Environment]"]
        lines.extend(f"{key}={value}" for key, value in self.env.items())
        return "\n".join(lines) + "\n"

    def run(self, arguments, **_kwargs):
        arguments = list(arguments)
        self.calls.append(arguments)
        if "--show" in arguments:
            return FailingRun(0, stdout=self.show())
        if self.fail:
            return FailingRun(1, stderr="error: boom\n")
        for argument in arguments[3:]:
            if argument.startswith("--filesystem="):
                value = argument.split("=", 1)[1].removesuffix(":ro")
                if value not in self.filesystems:
                    self.filesystems.append(value)
            elif argument.startswith("--nofilesystem="):
                value = argument.split("=", 1)[1]
                self.filesystems = [item for item in self.filesystems if value not in item]
            elif argument.startswith("--env="):
                key, value = argument.split("=", 1)[1].split("=", 1)
                self.env[key] = value
            elif argument.startswith("--unset-env="):
                self.env.pop(argument.split("=", 1)[1], None)
        return FailingRun(0)


class FlatpakBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.palette = build_builtin_palette("#3584e4", "tonal-spot")

    def _context(self, state: State, apply_flatpak: bool = True, dry_run: bool = False):
        return backends.ApplyContext(
            palette=self.palette,
            mode=resolve_mode(Config()),
            config=Config(apply_flatpak=apply_flatpak),
            state=state,
            dry_run=dry_run,
        )

    def test_apply_and_reset_roundtrip(self) -> None:
        fake = FakeFlatpak(filesystems=["home"], env={"QT_QPA_PLATFORMTHEME": "gtk2", "KEEP": "me"})
        backend = backends.FlatpakBackend()
        state = State()
        with mock.patch.object(backends, "_flatpak_installed", return_value=True), \
                mock.patch.object(backends, "run", side_effect=fake.run):
            report = backend.apply(self._context(state))
            self.assertEqual(report.status, "applied", report.detail)
            self.assertEqual(
                fake.filesystems,
                [
                    "home",
                    "xdg-config/gtk-3.0",
                    "xdg-config/gtk-4.0",
                    "xdg-config/kdeglobals",
                    "xdg-data/color-schemes",
                ],
            )
            self.assertEqual(fake.env["QT_QPA_PLATFORMTHEME"], "gtk3")
            self.assertEqual(fake.env["KEEP"], "me")
            # Snapshot of the pre-Monet state was saved.
            self.assertEqual(
                State().data["flatpak"],
                {"filesystems": ["home"], "env": {"QT_QPA_PLATFORMTHEME": "gtk2", "KEEP": "me"}},
            )

            reset = backend.reset(state)
            self.assertEqual(reset.status, "applied", reset.detail)
            self.assertEqual(fake.filesystems, ["home"])
            # The previous env value is restored.
            self.assertEqual(fake.env["QT_QPA_PLATFORMTHEME"], "gtk2")
            self.assertEqual(fake.env["KEEP"], "me")
            self.assertEqual(State().data["flatpak"], {})

    def test_reset_unsets_env_when_absent_before(self) -> None:
        fake = FakeFlatpak()
        backend = backends.FlatpakBackend()
        state = State()
        with mock.patch.object(backends, "_flatpak_installed", return_value=True), \
                mock.patch.object(backends, "run", side_effect=fake.run):
            backend.apply(self._context(state))
            self.assertEqual(fake.env.get("QT_QPA_PLATFORMTHEME"), "gtk3")
            backend.reset(state)
            self.assertNotIn("QT_QPA_PLATFORMTHEME", fake.env)
            self.assertEqual(fake.filesystems, [])
            reset_commands = [call for call in fake.calls if "--nofilesystem=xdg-config/gtk-3.0" in call]
            self.assertEqual(len(reset_commands), 1)
            self.assertIn("--unset-env=QT_QPA_PLATFORMTHEME", reset_commands[0])

    def test_disabling_flatpak_removes_overrides(self) -> None:
        fake = FakeFlatpak(env={"KEEP": "me"})
        backend = backends.FlatpakBackend()
        state = State()
        with mock.patch.object(backends, "_flatpak_installed", return_value=True), \
                mock.patch.object(backends, "run", side_effect=fake.run):
            backend.apply(self._context(state))
            report = backend.apply(self._context(state, apply_flatpak=False))
            self.assertEqual(report.status, "skipped")
            self.assertIn("removed", report.detail)
            self.assertEqual(fake.env, {"KEEP": "me"})
            self.assertEqual(fake.filesystems, [])
            self.assertEqual(State().data["flatpak"], {})

    def test_unavailable_and_failure_are_reported(self) -> None:
        backend = backends.FlatpakBackend()
        state = State()
        with mock.patch.object(backends, "_flatpak_installed", return_value=False):
            self.assertFalse(backend.available()[0])
            report = backend.apply(self._context(state))
            self.assertEqual(report.status, "unavailable")
            self.assertTrue(report.ok)
            reset = backend.reset(state)
            self.assertEqual(reset.status, "skipped")

        fake = FakeFlatpak()
        fake.fail = True
        with mock.patch.object(backends, "_flatpak_installed", return_value=True), \
                mock.patch.object(backends, "run", side_effect=fake.run):
            report = backend.apply(self._context(state))
            self.assertEqual(report.status, "error")
            self.assertIn("boom", report.detail)
            self.assertFalse(report.ok)

    def test_dry_run_does_not_call_flatpak(self) -> None:
        fake = FakeFlatpak()
        backend = backends.FlatpakBackend()
        state = State()
        with mock.patch.object(backends, "_flatpak_installed", return_value=True), \
                mock.patch.object(backends, "run", side_effect=fake.run):
            report = backend.apply(self._context(state, dry_run=True))
            self.assertEqual(report.status, "applied")
            self.assertIn("dry run", report.detail)
            self.assertEqual(fake.calls, [])
            self.assertEqual(State().data["flatpak"], {})


class Gtk3ThemeChoiceTests(unittest.TestCase):
    def test_choose_gtk3_theme(self) -> None:
        available = {"Adwaita", "Adwaita-dark", "adw-gtk3", "adw-gtk3-dark"}
        with mock.patch.object(backends, "_theme_exists", side_effect=lambda name: name in available):
            # The Adwaita family canonicalizes to the bundled adw-gtk3 base.
            self.assertEqual(backends.choose_gtk3_theme("Adwaita", "dark"), "adw-gtk3-dark")
            self.assertEqual(backends.choose_gtk3_theme("Adwaita-dark", "light"), "adw-gtk3")
            self.assertEqual(backends.choose_gtk3_theme("adw-gtk3", "dark"), "adw-gtk3-dark")
            self.assertEqual(backends.choose_gtk3_theme("adw-gtk3-dark", "light"), "adw-gtk3")
            self.assertEqual(backends.choose_gtk3_theme("Unknown", "light"), "Adwaita")
            self.assertEqual(backends.choose_gtk3_theme("Unknown", "dark"), "Adwaita-dark")
            self.assertEqual(backends.choose_gtk3_theme("", "light"), "adw-gtk3")

    def test_choose_falls_back_to_adwaita_without_bundle(self) -> None:
        available = {"Adwaita", "Adwaita-dark"}
        with mock.patch.object(backends, "_theme_exists", side_effect=lambda name: name in available), \
                mock.patch.object(backends, "_bundled_gtk3_available", return_value=False):
            self.assertEqual(backends.choose_gtk3_theme("Adwaita", "dark"), "Adwaita-dark")
            self.assertEqual(backends.choose_gtk3_theme("adw-gtk3-dark", "light"), "Adwaita")

    def test_bundled_adw_gtk3_installs_per_user(self) -> None:
        reset_environment()
        for name in backends.ADW_GTK3_THEMES:
            self.assertTrue(backends._bundled_gtk3_available(name), name)
        backends._install_bundled_gtk3_themes()
        for name in backends.ADW_GTK3_THEMES:
            installed = paths.DATA_HOME / "themes" / name / "gtk-3.0" / "gtk.css"
            self.assertTrue(installed.is_file(), name)
            self.assertTrue(backends._theme_exists(name), name)
            # gtk-4.0 sheet ships too: without it plain GTK4 apps fall
            # back to a bare light theme in dark mode.
            self.assertTrue(
                (paths.DATA_HOME / "themes" / name / "gtk-4.0" / "gtk.css").is_file(),
                name,
            )


class QtBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.palette = build_builtin_palette("#a2c630", "tonal-spot")
        self.systemd_env, self.systemd_update = patch_user_systemd(self)

    def test_apply_and_reset_qt_environment(self) -> None:
        state = State()
        backend = backends.QtBackend()
        context = backends.ApplyContext(
            palette=self.palette,
            mode=resolve_mode(Config()),
            config=Config(apply_qt=True),
            state=state
        )
        with mock.patch.object(backends, "qt_plugin_info", return_value=_qt_info()):
            report = backend.apply(context)
            self.assertEqual(report.status, "applied", report.detail)
            self.assertIn("QT_QPA_PLATFORMTHEME=gtk3", backends.QT_ENV_FILE.read_text(encoding="utf-8"))
            self.assertEqual(State().data["qt"], {"QT_QPA_PLATFORMTHEME": {"original": None}})

            reset = backend.reset(state)
            self.assertEqual(reset.status, "applied")
            self.assertFalse(backends.QT_ENV_FILE.exists())
            self.assertEqual(State().data["qt"], {})
            self.systemd_update.assert_any_call({"QT_QPA_PLATFORMTHEME": None})

    def test_adwaita_style_override_follows_mode(self) -> None:
        with mock.patch.object(
            backends, "qt_plugin_info", return_value=_qt_info(adwaita=True)
        ):
            for mode, expected_style in (
                ("dark", "Adwaita-Dark"),
                ("light", "Adwaita"),
            ):
                with self.subTest(mode=mode):
                    state = State()
                    context = backends.ApplyContext(
                        palette=self.palette,
                        mode=mode,
                        config=Config(apply_qt=True),
                        state=state,
                    )
                    report = backends.QtBackend().apply(context)
                    self.assertEqual(report.status, "applied", report.detail)
                    env_text = backends.QT_ENV_FILE.read_text(encoding="utf-8")
                    self.assertIn("QT_QPA_PLATFORMTHEME=gtk3", env_text)
                    self.assertIn(
                        f"QT_STYLE_OVERRIDE={expected_style}", env_text
                    )
                    self.systemd_update.assert_any_call(
                        {
                            "QT_QPA_PLATFORMTHEME": "gtk3",
                            "QT_STYLE_OVERRIDE": expected_style,
                        }
                    )
                    self.assertEqual(
                        State().data["qt"],
                        {
                            "QT_QPA_PLATFORMTHEME": {"original": None},
                            "QT_STYLE_OVERRIDE": {"original": None},
                        },
                    )
                    reset = backends.QtBackend().reset(state)
                    self.assertEqual(reset.status, "applied")
                    self.assertFalse(backends.QT_ENV_FILE.exists())
                    self.systemd_update.assert_any_call(
                        {
                            "QT_QPA_PLATFORMTHEME": None,
                            "QT_STYLE_OVERRIDE": None,
                        }
                    )

    def test_missing_plugins_reported_as_unavailable(self) -> None:
        state = State()
        backend = backends.QtBackend()
        with mock.patch.object(backends, "qt_plugin_info", return_value={"platform_plugins": [], "adwaita_plugins": [], "versions": []}):
            self.assertFalse(backend.available()[0])
            context = backends.ApplyContext(
                palette=self.palette,
                mode=resolve_mode(Config()),
                config=Config(apply_qt=True),
                state=state
            )
            report = backend.apply(context)
            self.assertEqual(report.status, "unavailable")
            self.assertFalse(backends.QT_ENV_FILE.exists())


class QtEnvironmentPropagationTests(unittest.TestCase):
    def test_updates_dbus_activation_environment_best_effort(self) -> None:
        calls: list[list[str]] = []

        def fake_run(command, **kwargs):
            calls.append(list(command))
            return mock.Mock(returncode=0, stderr="")

        def fake_which(name):
            if name in ("systemctl", "dbus-update-activation-environment"):
                return f"/usr/bin/{name}"
            return None

        with (
            mock.patch.object(backends.shutil, "which", side_effect=fake_which),
            mock.patch.object(backends, "run", side_effect=fake_run),
        ):
            ok, message = backends._update_user_manager_environment(
                {
                    "QT_QPA_PLATFORMTHEME": "gtk3",
                    "QT_STYLE_OVERRIDE": "Adwaita-Dark",
                }
            )
        self.assertTrue(ok, message)
        self.assertIn(
            [
                "systemctl",
                "--user",
                "set-environment",
                "QT_QPA_PLATFORMTHEME=gtk3",
                "QT_STYLE_OVERRIDE=Adwaita-Dark",
            ],
            calls,
        )
        self.assertIn(
            [
                "/usr/bin/dbus-update-activation-environment",
                "QT_QPA_PLATFORMTHEME=gtk3",
                "QT_STYLE_OVERRIDE=Adwaita-Dark",
            ],
            calls,
        )


if __name__ == "__main__":
    unittest.main()
