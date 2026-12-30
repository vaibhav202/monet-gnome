"""Regression tests for the GUI Apply/Reset flows staying responsive.

The Apply button used to run palette building, ``Engine.apply`` and
``Engine.reset`` synchronously on the GTK main thread.  In a real session a
single apply can block for tens of seconds (resident-app refresh, Firefox
helpers, the GDM status wait), which froze the whole app until GNOME offered
to force-close it.  These tests pin the contract: none of that work may run
on the thread that handles the button click.
"""

from __future__ import annotations

import json
import os
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.common import patch_user_systemd, reset_environment
from monet_gnome import shell_extension, shell_theme
from monet_gnome.config import Config, load_config, save_config
from monet_gnome.engine import Engine

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import GLib  # noqa: F401

    from monet_gnome.app import MonetWindow

    GTK_AVAILABLE = True
except Exception:  # noqa: BLE001 - CI may lack GTK/introspection
    GTK_AVAILABLE = False


def _pump_until(predicate, timeout: float = 15.0) -> bool:
    """Run the default GLib main context until *predicate* is true."""
    from gi.repository import GLib

    context = GLib.MainContext.default()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        context.iteration(False)
        if predicate():
            return True
        time.sleep(0.01)
    return False


@unittest.skipUnless(GTK_AVAILABLE, "GTK4/libadwaita are unavailable")
class AppWindowApplyTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.systemd_env, self.systemd_update = patch_user_systemd(self)
        # Keep the backend deterministic: never ask the live Shell over D-Bus.
        is_running_patch = mock.patch.object(
            shell_extension, "is_running", return_value=False
        )
        is_running_patch.start()
        self.addCleanup(is_running_patch.stop)

        save_config(Config(seed="#3584e4", mode="light", auto_apply=False))
        try:
            self.app = _make_application()
            self.window = MonetWindow(self.app)
        except Exception as error:  # noqa: BLE001 - headless CI without widgets
            self.skipTest(f"GTK widgets unavailable: {error}")
        self.addCleanup(self._teardown_window)

    def _teardown_window(self) -> None:
        window = getattr(self, "window", None)
        if window is not None:
            window._closed = True
            try:
                window._executor.shutdown(wait=False, cancel_futures=True)
            except Exception:  # noqa: BLE001
                pass

    # -- helpers ------------------------------------------------------------
    def _wait_preview_ready(self) -> bool:
        return _pump_until(lambda: self.window._preview_ready, timeout=15.0)

    def _wait_apply_settled(self) -> bool:
        return _pump_until(
            lambda: self.window.apply_button.get_sensitive()
            and not getattr(self.window, "_apply_in_flight", False),
            timeout=30.0,
        )

    def _wait_reset_settled(self) -> bool:
        return _pump_until(
            lambda: self.window.apply_button.get_sensitive()
            and not getattr(self.window, "_reset_in_flight", False),
            timeout=30.0,
        )

    # -- apply --------------------------------------------------------------
    def test_apply_runs_off_the_main_thread(self) -> None:
        self._wait_preview_ready()
        original = Engine.apply
        threads: list[threading.Thread] = []

        def spy(engine, **kwargs):
            threads.append(threading.current_thread())
            return original(engine, **kwargs)

        with mock.patch.object(Engine, "apply", autospec=True, side_effect=spy):
            self.window._on_apply()
            self._wait_apply_settled()

        self.assertEqual(len(threads), 1, "Engine.apply must run exactly once")
        self.assertIsNot(
            threads[0], threading.main_thread(), "apply blocked the GTK main thread"
        )
        self.assertTrue(self.window.apply_button.get_sensitive())
        self.assertFalse(self.window.warning_label.get_visible())

    def test_palette_build_for_apply_runs_off_the_main_thread(self) -> None:
        # Pretend the preview never completed so the apply has to build one.
        self.window._preview_ready = False
        self.window.preview_palette = None
        original = Engine.build_palette
        threads: list[threading.Thread] = []

        def spy(engine, *args, **kwargs):
            threads.append(threading.current_thread())
            return original(engine, *args, **kwargs)

        with mock.patch.object(Engine, "build_palette", autospec=True, side_effect=spy):
            self.window._on_apply()
            self._wait_apply_settled()

        self.assertTrue(threads, "apply never built a palette")
        self.assertIsNot(
            threads[0],
            threading.main_thread(),
            "palette build blocked the GTK main thread",
        )

    def test_apply_is_not_reentrant_while_in_flight(self) -> None:
        self._wait_preview_ready()
        original = Engine.apply
        threads: list[threading.Thread] = []
        entered = threading.Event()
        release = threading.Event()

        def spy(engine, **kwargs):
            threads.append(threading.current_thread())
            entered.set()
            release.wait(10)
            return original(engine, **kwargs)

        with mock.patch.object(Engine, "apply", autospec=True, side_effect=spy):
            # A watchdog releases a stalled apply so even the old synchronous
            # code cannot hang this test forever; the assertions still fail.
            watchdog = threading.Timer(1.5, release.set)
            watchdog.daemon = True
            watchdog.start()
            try:
                self.window._on_apply()
                self.assertTrue(entered.wait(10), "apply never started")
                self.window._on_apply()  # must be ignored while one is running
            finally:
                release.set()
                watchdog.join(5)
            self._wait_apply_settled()

        self.assertEqual(
            len(threads), 1, "a second Apply ran while the first was in flight"
        )

    def test_apply_failure_shows_error_and_reenables_button(self) -> None:
        self._wait_preview_ready()

        def boom(engine, **kwargs):
            raise RuntimeError("boom")

        with mock.patch.object(Engine, "apply", autospec=True, side_effect=boom):
            self.window._on_apply()
            settled = self._wait_apply_settled()

        self.assertTrue(settled, "apply never settled after a failure")
        self.assertTrue(self.window.apply_button.get_sensitive())
        self.assertTrue(self.window.warning_label.get_visible())
        self.assertIn("boom", self.window.warning_label.get_label())

    def test_close_during_apply_does_not_touch_the_ui(self) -> None:
        self._wait_preview_ready()
        entered = threading.Event()
        release = threading.Event()
        original = Engine.apply

        def spy(engine, **kwargs):
            entered.set()
            release.wait(10)
            return original(engine, **kwargs)

        with mock.patch.object(Engine, "apply", autospec=True, side_effect=spy):
            self.window._on_apply()
            self.assertTrue(entered.wait(10))
            self.window._on_close()  # user closes the window mid-apply
            release.set()

        self.assertTrue(self.window._closed)
        # Pump whatever completion callbacks are already queued; they must not
        # raise or update widgets of a closed window.
        _pump_until(lambda: False, timeout=0.3)

    def test_apply_does_not_overwrite_newer_settings(self) -> None:
        # An Apply waiting on the cross-process lock used to call
        # engine.apply(..., save=True), rewriting the click-time config after
        # the user had already changed a setting; _apply_done then replaced the
        # preview with the stale palette.
        import fcntl

        from monet_gnome import paths
        from monet_gnome.palette import SCHEME_KEYS

        self._wait_preview_ready()
        paths.ensure_directories()
        lock_fd = os.open(paths.STATE_DIR / "apply.lock", os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        entered = threading.Event()
        original = Engine.apply

        def spy(engine, **kwargs):
            entered.set()
            return original(engine, **kwargs)

        try:
            with mock.patch.object(Engine, "apply", autospec=True, side_effect=spy):
                self.window._on_apply()
                self.assertTrue(entered.wait(10), "apply never reached the lock")
                # User picks a new scheme while Apply is waiting.
                self.window.scheme_row.set_selected(SCHEME_KEYS.index("vibrant"))
                self.assertEqual(
                    json.loads(paths.CONFIG_FILE.read_text(encoding="utf-8"))["scheme"],
                    "vibrant",
                )
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

        self.assertTrue(self._wait_apply_settled())
        self.assertEqual(
            json.loads(paths.CONFIG_FILE.read_text(encoding="utf-8"))["scheme"],
            "vibrant",
            "a finishing Apply overwrote newer settings on disk",
        )
        self.assertEqual(self.window.config.scheme, "vibrant")
        self.assertTrue(
            _pump_until(
                lambda: self.window.preview_palette is not None
                and self.window.preview_palette.scheme == "vibrant",
                timeout=15.0,
            ),
            "preview was rebuilt from stale applied settings",
        )

    def test_apply_writes_the_light_shell_theme(self) -> None:
        self._wait_preview_ready()
        self.window._on_apply()
        self._wait_apply_settled()

        css_path = shell_theme.css_path()
        self.assertTrue(css_path.is_file(), "shell CSS was never written")
        css = css_path.read_text(encoding="utf-8")
        self.assertEqual(
            css,
            shell_theme.render_shell_css(self.window.preview_palette, "light"),
        )

    # -- reset --------------------------------------------------------------
    def test_reset_runs_off_the_main_thread(self) -> None:
        original = Engine.reset
        threads: list[threading.Thread] = []

        def spy(engine, *args, **kwargs):
            threads.append(threading.current_thread())
            return original(engine, *args, **kwargs)

        with mock.patch.object(Engine, "reset", autospec=True, side_effect=spy):
            self.window._on_reset_response(None, "reset")
            self._wait_reset_settled()

        self.assertEqual(len(threads), 1, "Engine.reset must run exactly once")
        self.assertIsNot(
            threads[0], threading.main_thread(), "reset blocked the GTK main thread"
        )
        # Reset turns automatic re-theming off and the UI must reflect that.
        self.assertFalse(load_config().auto_apply)
        self.assertFalse(self.window._switch_rows["auto_apply"].get_active())

    def test_reset_is_not_reentrant_while_in_flight(self) -> None:
        original = Engine.reset
        threads: list[threading.Thread] = []
        entered = threading.Event()
        release = threading.Event()

        def spy(engine, *args, **kwargs):
            threads.append(threading.current_thread())
            entered.set()
            release.wait(10)
            return original(engine, *args, **kwargs)

        with mock.patch.object(Engine, "reset", autospec=True, side_effect=spy):
            watchdog = threading.Timer(1.5, release.set)
            watchdog.daemon = True
            watchdog.start()
            try:
                self.window._on_reset_response(None, "reset")
                self.assertTrue(entered.wait(10), "reset never started")
                self.window._on_reset_response(None, "reset")
            finally:
                release.set()
                watchdog.join(5)
            self._wait_reset_settled()

        self.assertEqual(
            len(threads), 1, "a second Reset ran while the first was in flight"
        )

    def test_settings_changes_during_reset_cannot_reenable_auto_apply(self) -> None:
        # Reset turns auto_apply off on disk, but self.config still had True
        # until _reset_done reloaded it.  Changing any setting while a slow
        # Reset was in flight saved that stale object and re-enabled the
        # daemon, which could immediately undo the Reset.
        self.window.config.auto_apply = True
        self.window._updating = True
        try:
            self.window._hydrate()
        finally:
            self.window._updating = False
        save_config(self.window.config)
        self.assertTrue(load_config().auto_apply)

        entered = threading.Event()
        release = threading.Event()
        original = Engine.reset

        def slow_reset(engine, *args, **kwargs):
            result = original(engine, *args, **kwargs)
            entered.set()
            release.wait(10)
            return result

        with mock.patch.object(Engine, "reset", autospec=True, side_effect=slow_reset):
            self.window._on_reset_response(None, "reset")
            self.assertTrue(entered.wait(10), "reset never reached the backend")
            self.assertFalse(load_config().auto_apply)

            # User (or programmatic widget change) touches a setting mid-reset.
            self.window.accent_folders_row.set_active(
                not self.window.accent_folders_row.get_active()
            )
            self.assertFalse(
                self.window.accent_folders_row.get_sensitive(),
                "settings controls must be insensitive during Reset",
            )
            self.assertFalse(
                load_config().auto_apply,
                "changing a setting during Reset re-enabled auto_apply",
            )
            release.set()
            settled = self._wait_reset_settled()

        self.assertTrue(settled)
        self.assertFalse(load_config().auto_apply)
        self.assertFalse(self.window._switch_rows["auto_apply"].get_active())

    def test_reset_failure_shows_error_and_reenables_button(self) -> None:
        def boom(engine, *args, **kwargs):
            raise RuntimeError("reset boom")

        with mock.patch.object(Engine, "reset", autospec=True, side_effect=boom):
            self.window._on_reset_response(None, "reset")
            settled = self._wait_reset_settled()

        self.assertTrue(settled, "reset never settled after a failure")
        self.assertTrue(self.window.apply_button.get_sensitive())


def _make_application():
    from gi.repository import Adw

    return Adw.Application(application_id="io.github.monetgnome.Monet.Tests")


if __name__ == "__main__":
    unittest.main()
