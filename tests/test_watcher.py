"""Tests for the background watcher's file and configuration monitoring."""

from __future__ import annotations

import json
import os
import unittest

from tests.common import WALLPAPER, reset_environment
from monet_gnome import paths, watcher
from monet_gnome.config import update_config
from gi.repository import Gio, GLib


class WatcherMonitorTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.watcher = watcher.Watcher(log_changes=False)
        self.reasons: list[str] = []
        self.loop: GLib.MainLoop | None = None

        def schedule(reason: str) -> None:
            self.reasons.append(reason)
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
        self.reasons.clear()
        update_config(mode="dark")
        self.watcher._on_color_scheme()
        self.assertEqual(self.reasons, [])

        self.watcher._on_wallpaper_uri()
        self.assertEqual(self.reasons, ["wallpaper setting changed"])
        self.reasons.clear()
        update_config(seed="#ff5500")
        self.watcher._on_wallpaper_uri()
        self.assertEqual(self.reasons, [])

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


if __name__ == "__main__":
    unittest.main()
