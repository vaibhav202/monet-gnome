"""Tests for Monet's per-user GNOME Shell extension assets."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.common import TEST_ROOT, reset_environment
from monet_gnome import paths, shell_extension


class ShellExtensionTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()

    def test_metadata_declares_user_and_lock_screen_modes(self) -> None:
        metadata = shell_extension.metadata()
        self.assertEqual(metadata["uuid"], shell_extension.EXTENSION_UUID)
        self.assertEqual(metadata["name"], shell_extension.EXTENSION_NAME)
        self.assertEqual(metadata["session-modes"], ["user", "unlock-dialog"])
        self.assertIn("48", metadata["shell-version"])
        self.assertGreaterEqual(metadata["version"], 1)

    def test_files_live_under_user_extension_directory(self) -> None:
        files = shell_extension.files()
        directory = (
            paths.DATA_HOME
            / "gnome-shell"
            / "extensions"
            / shell_extension.EXTENSION_UUID
        )
        self.assertEqual(shell_extension.extension_dir(), directory)
        self.assertEqual(
            set(files),
            {directory / "metadata.json", directory / "extension.js"},
        )
        parsed = json.loads(files[directory / "metadata.json"])
        self.assertEqual(parsed, shell_extension.metadata())
        self.assertTrue(files[directory / "metadata.json"].endswith("\n"))

    def test_extension_uses_monet_stylesheet_and_reloads_it(self) -> None:
        script = shell_extension.extension_js()
        self.assertIn("GLib.get_user_data_dir()", script)
        self.assertIn("'themes'", script)
        self.assertIn("'monet-gnome'", script)
        self.assertIn("'gnome-shell'", script)
        self.assertIn("'gnome-shell.css'", script)
        self.assertIn("Main.setThemeStylesheet(STYLESHEET)", script)
        self.assertIn("Main.loadTheme()", script)
        self.assertIn("monitor_directory", script)
        self.assertIn("WATCH_MOVES", script)
        # Atomic writes replace the stylesheet via rename; watch both event
        # sides so the new file is picked up live.
        self.assertIn("otherFile?.get_basename?.()", script)
        self.assertIn("names.includes('gnome-shell.css')", script)
        self.assertIn("extension-state-changed", script)
        self.assertIn("user-theme@gnome-shell-extensions.gcampax.github.com", script)
        self.assertIn("GLib.idle_add", script)
        self.assertNotIn("insert_child_at_index", script)
        self.assertNotIn("open-state-changed", script)
        self.assertIn("Main.getThemeStylesheet", script)

    def test_disable_does_not_clear_another_extensions_stylesheet(self) -> None:
        script = shell_extension.extension_js()
        marker = "const current = Main.getThemeStylesheet?.();"
        self.assertIn(marker, script)
        tail = script.split(marker, 1)[1]
        self.assertIn("if (!current || currentPath === STYLESHEET)", tail)
        self.assertIn("Main.setThemeStylesheet(null)", tail)

    def test_extension_javascript_parses(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        workdir = Path(tempfile.mkdtemp(prefix="monet-shell-ext-", dir=str(TEST_ROOT)))
        self.addCleanup(shutil.rmtree, workdir, True)
        script = workdir / "extension.mjs"
        script.write_text(shell_extension.extension_js(), encoding="utf-8")
        result = subprocess.run(
            [node, "--check", str(script)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
