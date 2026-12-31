"""Tests for the background watcher's file and configuration monitoring."""

from __future__ import annotations

import fcntl
import json
import os
import threading
import unittest
from unittest import mock

from tests.common import WALLPAPER, reset_environment
from monet_gnome import paths, watcher
from monet_gnome.config import Config, load_config, save_config, update_config
from gi.repository import Gio, GLib


class WatcherMonitorTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.watcher = watcher.Watcher(log_changes=False)
        self.reasons: list[str] = []
        self.delays: list[int] = []
        self.loop: GLib.MainLoop | None = None

        def schedule(reason: str, *, delay_ms: int = watcher.DEBOUNCE_MS) -> None:
            self.reasons.append(reason)
            self.delays.append(delay_ms)
            if self.loop is not None and self.loop.is_running():
                self.loop.quit()

        self.watcher._schedule = schedule  # type: ignore[method-assign]
        self.addCleanup(self._cancel_monitors)

    def _cancel_monitors(self) -> None:
        for monitor in self.watcher._monitors:
            monitor.cancel()

    def _pump(self, trigger, timeout_ms: int = 2000) -> None:
        """Run *trigger* on the main loop and stop when a change is scheduled."""
        self.loop = GLib.MainLoop()
        fired = False

        def fire() -> bool:
            trigger()
            return GLib.SOURCE_REMOVE

        def give_up() -> bool:
            nonlocal fired
            fired = True
            self.loop.quit()
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(80, fire)
        timeout_id = GLib.timeout_add(timeout_ms, give_up)
        self.loop.run()
        self.loop = None
        if not fired:
            GLib.source_remove(timeout_id)

    def test_atomic_config_save_is_detected(self) -> None:
        monitor = self.watcher._monitor_directory(paths.CONFIG_DIR, self.watcher._on_config_changed)
        self.assertIsNotNone(monitor)

        self._pump(lambda: update_config(scheme="rainbow"))
        self.assertEqual(self.reasons, ["configuration changed"])
        self.assertEqual(
            json.loads(paths.CONFIG_FILE.read_text(encoding="utf-8"))["scheme"],
            "rainbow",
        )

    def test_unrelated_files_in_config_dir_are_ignored(self) -> None:
        monitor = self.watcher._monitor_directory(paths.CONFIG_DIR, self.watcher._on_config_changed)
        self.assertIsNotNone(monitor)

        def write_other() -> None:
            (paths.CONFIG_DIR / "notes.txt").write_text("hello", encoding="utf-8")

        self._pump(write_other, timeout_ms=350)
        self.assertEqual(self.reasons, [])

    def test_renamed_config_and_wallpaper_events(self) -> None:
        target = Gio.File.new_for_path(str(paths.CONFIG_FILE))
        temporary = Gio.File.new_for_path(str(paths.CONFIG_DIR / ".config.json.tmp"))
        self.watcher._on_config_changed(
            None, temporary, target, Gio.FileMonitorEvent.RENAMED
        )
        self.assertEqual(self.reasons, ["configuration changed"])

        self.reasons.clear()
        self.watcher._on_wallpaper_changed(
            None, temporary, target, Gio.FileMonitorEvent.RENAMED
        )
        self.assertEqual(self.reasons, ["wallpaper file changed"])

    def test_color_scheme_and_wallpaper_setting_callbacks(self) -> None:
        self.watcher._on_color_scheme()
        self.assertEqual(self.reasons, ["system light/dark mode changed"])
        self.assertEqual(self.delays, [watcher.MODE_DEBOUNCE_MS])
        self.assertLess(watcher.MODE_DEBOUNCE_MS, watcher.DEBOUNCE_MS)
        self.reasons.clear()
        self.delays.clear()
        # Config.mode no longer exists; color scheme changes always schedule
        update_config(scheme="rainbow")  # any config change
        self.watcher._on_color_scheme()
        self.assertEqual(self.reasons, ["system light/dark mode changed"])

        self.watcher._on_wallpaper_uri()
        self.assertEqual(self.reasons, ["system light/dark mode changed", "wallpaper setting changed"])
        self.assertEqual(self.delays, [watcher.MODE_DEBOUNCE_MS, watcher.DEBOUNCE_MS])
        self.reasons.clear()
        self.delays.clear()
        update_config(seed="auto")
        self.watcher._on_wallpaper_uri()
        self.assertEqual(self.reasons, ["wallpaper setting changed"])

    def test_scheme_only_config_change_uses_short_debounce(self) -> None:
        save_config(Config(scheme="tonal-spot", seed="#3584e4"))
        self.watcher._config_snapshot = Config(
            scheme="tonal-spot", seed="#3584e4"
        ).to_dict()
        target = Gio.File.new_for_path(str(paths.CONFIG_FILE))

        update_config(scheme="expressive")  # scheme change only
        self.watcher._on_config_changed(
            None, target, None, Gio.FileMonitorEvent.CHANGED
        )
        # A duplicate event for the same save must not lengthen the delay.
        self.watcher._on_config_changed(
            None, target, None, Gio.FileMonitorEvent.CHANGED
        )
        self.assertEqual(self.reasons, ["configuration changed", "configuration changed"])
        self.assertEqual(
            self.delays, [watcher.MODE_DEBOUNCE_MS, watcher.MODE_DEBOUNCE_MS]
        )

        self.reasons.clear()
        self.delays.clear()
        update_config(scheme="rainbow")  # scheme change only
        self.watcher._on_config_changed(
            None, target, None, Gio.FileMonitorEvent.CHANGED
        )
        self.assertEqual(self.delays, [watcher.MODE_DEBOUNCE_MS])

        # _run_pending accepts the new configuration as the baseline.
        self.watcher._pending_reason = "configuration changed"
        self.watcher._refresh_wallpaper_monitor = lambda: None  # type: ignore[method-assign]
        with mock.patch.object(watcher, "apply_now"):
            self.assertEqual(self.watcher._run_pending(), False)
        self.assertEqual(self.watcher._config_snapshot, load_config().to_dict())

    def test_wallpaper_file_replacement_is_detected(self) -> None:
        monitor = self.watcher._monitor_file(WALLPAPER, self.watcher._on_wallpaper_changed)
        self.assertIsNotNone(monitor)
        contents = WALLPAPER.read_bytes()

        def replace() -> None:
            temporary = WALLPAPER.with_suffix(".new.png")
            temporary.write_bytes(contents)
            os.replace(temporary, WALLPAPER)

        self._pump(replace)
        self.assertEqual(self.reasons, ["wallpaper file changed"])


class WatcherLockContentionTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.w = watcher.Watcher(log_changes=False)
        self.addCleanup(self._cleanup)

    def test_lock_wait_is_logged_once_per_wait(self) -> None:
        # A slow password prompt can hold the lock for minutes; retrying once
        # a second must not spam the log with a line per retry.
        self.w._log_changes = True
        self.w._pending_reason = "system light/dark mode changed"
        with mock.patch.object(
            watcher, "apply_now", side_effect=watcher.ApplyLockError("busy")
        ), mock.patch.object(watcher, "log") as log_mock:
            for _ in range(4):
                self.w._run_pending()
                if self.w._timeout_id is not None:
                    GLib.source_remove(self.w._timeout_id)
                    self.w._timeout_id = None
            waited = [
                call
                for call in log_mock.call_args_list
                if "waiting for another apply" in call.args[0]
            ]
            self.assertEqual(len(waited), 1, waited)

            # A successful apply ends the wait; a later contended apply logs
            # once again.
            with mock.patch.object(watcher, "apply_now", return_value=mock.Mock()):
                self.w._run_pending()
            for _ in range(3):
                self.w._run_pending()
                if self.w._timeout_id is not None:
                    GLib.source_remove(self.w._timeout_id)
                    self.w._timeout_id = None
            waited = [
                call
                for call in log_mock.call_args_list
                if "waiting for another apply" in call.args[0]
            ]
            self.assertEqual(len(waited), 2, waited)

    def _cleanup(self) -> None:
        for monitor in self.w._monitors:
            monitor.cancel()
        if self.w._timeout_id is not None:
            GLib.source_remove(self.w._timeout_id)

    def test_run_pending_reschedules_when_another_apply_holds_the_lock(self) -> None:
        # If a daemon apply is triggered while another process holds the
        # apply lock (e.g. a GUI Apply waiting on its GDM sync), the watcher
        # must reschedule instead of dropping the change or blocking the
        # main loop for the whole lock timeout.
        paths.ensure_directories()
        lock_fd = os.open(paths.STATE_DIR / "apply.lock", os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)

        def release() -> None:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

        timer = threading.Timer(0.4, release)
        timer.daemon = True
        timer.start()
        self.w._pending_reason = "system light/dark mode changed"
        try:
            self.w._run_pending()
        finally:
            if timer.is_alive():
                timer.cancel()
                release()
        self.assertIsNotNone(
            self.w._timeout_id, "lock contention dropped the pending change"
        )


if __name__ == "__main__":
    unittest.main()
