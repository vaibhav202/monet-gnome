"""Smoke tests for the command line interface in an isolated environment."""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from unittest import mock

from tests.common import reset_environment, patch_user_systemd
from monet_gnome import backends, cli, gsettings, gtk_css, shell_theme
from monet_gnome.config import load_config

QT_INFO = {
    "platform_plugins": ["/usr/lib/qt6/plugins/platformthemes/libqgtk3.so"],
    "adwaita_plugins": [],
    "versions": ["Qt6"],
}


def invoke(*argv: str) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = cli.main(list(argv))
    except SystemExit as exit_error:  # --help / --version
        code = exit_error.code if isinstance(exit_error.code, int) else 1
    return code, stdout.getvalue(), stderr.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.systemd_env, self.systemd_update = patch_user_systemd(self)
        patcher = mock.patch.object(backends, "qt_plugin_info", return_value=QT_INFO)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_preview_json_uses_requested_settings(self) -> None:
        code, out, err = invoke(
            "preview",
            "--engine", "builtin",
            "--seed", "#3584e4",
            "--scheme", "expressive",
            "--mode", "dark",
            "--json",
        )
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["engine"], "builtin")
        self.assertEqual(data["scheme"], "expressive")
        self.assertEqual(data["seed"], "#3584e4")
        self.assertIn("primary", data["dark"])
        self.assertIn("surface_container", data["dark"])

    def test_apply_status_and_reset_roundtrip(self) -> None:
        code, out, err = invoke(
            "apply",
            "--engine", "builtin",
            "--seed", "#3584e4",
            "--scheme", "expressive",
            "--mode", "dark",
            "--no-apply-flatpak",
            "--json",
        )
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "dark")
        self.assertEqual(result["palette"]["scheme"], "expressive")
        statuses = {report["key"]: report["status"] for report in result["backends"]}
        self.assertEqual(statuses["gtk4"], "applied")
        self.assertEqual(statuses["gtk3"], "applied")
        self.assertEqual(statuses["qt"], "applied")
        self.assertEqual(statuses["shell"], "applied")
        self.assertTrue(gtk_css.has_css_block(gtk_css.GTK4_CSS))
        self.assertTrue(shell_theme.css_path().is_file())

        code, out, err = invoke("status", "--json")
        self.assertEqual(code, 0, err)
        status = json.loads(out)
        self.assertEqual(status["active"]["scheme"], "expressive")
        self.assertEqual(status["active"]["engine"], "builtin")
        self.assertEqual(status["config"]["scheme"], "expressive")
        self.assertTrue(status["config"]["apply_shell"])
        self.assertIn("shell", {backend["key"] for backend in status["backends"]})

        code, out, err = invoke("reset", "--json")
        self.assertEqual(code, 0, err)
        reset = json.loads(out)
        self.assertTrue(reset["ok"])
        for path in gtk_css.gtk4_targets() + gtk_css.gtk3_targets():
            self.assertFalse(path.exists(), path)
        self.assertFalse(backends.QT_ENV_FILE.exists())
        self.assertFalse(shell_theme.css_path().exists())
        self.assertFalse(shell_theme.theme_root().exists())
        schema_dir = backends.locate_user_theme_schema()[1]
        self.assertEqual(
            gsettings.get_string(backends.USER_THEME_SCHEMA, "name", "", schema_dir), ""
        )
        self.assertEqual(gsettings.get_strv(backends.SHELL_SCHEMA, "enabled-extensions", []), [])

    def test_set_and_config(self) -> None:
        code, out, err = invoke(
            "set",
            "scheme=rainbow",
            "mode=light",
            "apply_flatpak=true",
            "apply_shell=false",
            "contrast=0.25",
        )
        self.assertEqual(code, 0, err)
        self.assertIn("scheme=rainbow", out)
        self.assertIn("Saved", err)

        config = load_config()
        self.assertEqual(config.scheme, "rainbow")
        self.assertEqual(config.mode, "light")
        self.assertTrue(config.apply_flatpak)
        self.assertFalse(config.apply_shell)
        self.assertAlmostEqual(config.contrast, 0.25)

        code, out, err = invoke("config", "--json")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["scheme"], "rainbow")
        self.assertEqual(data["mode"], "light")
        self.assertFalse(data["apply_shell"])
        self.assertEqual(data["last_seed"], "")
        self.assertEqual(data["last_mode"], "")

        code, _out, err = invoke("set", "bogus=1")
        self.assertEqual(code, 2)
        self.assertIn("unknown setting", err)

        code, _out, err = invoke("set", "apply_qt=maybe")
        self.assertEqual(code, 2)
        self.assertIn("true/false", err)

    def test_apply_dry_run_does_not_persist(self) -> None:
        code, out, err = invoke(
            "apply",
            "--engine", "builtin",
            "--seed", "#3584e4",
            "--scheme", "rainbow",
            "--dry-run",
            "--json",
        )
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["dry_run"])
        self.assertEqual(load_config().scheme, "tonal-spot")
        self.assertFalse(gtk_css.GTK4_CSS.exists())
        for path in gtk_css.gtk4_targets() + gtk_css.gtk3_targets():
            self.assertFalse(path.exists(), path)

    def test_doctor_and_schemes(self) -> None:
        code, out, err = invoke("doctor", "--json")
        self.assertEqual(code, 0, err)
        checks = {item["name"]: item["ok"] for item in json.loads(out)}
        self.assertTrue(checks["GTK4"])
        self.assertTrue(checks["libadwaita"])
        self.assertTrue(checks["GTK3 runtime"])
        self.assertTrue(checks["Wallpaper readable"])
        self.assertTrue(checks["Wallpaper color extraction"])
        self.assertIn("GNOME Shell theming", checks)

        code, out, err = invoke("schemes")
        self.assertEqual(code, 0, err)
        for key in ("tonal-spot", "expressive", "rainbow", "monochrome", "neutral"):
            self.assertIn(key, out)

        code, out, err = invoke("--version")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("Monet "))


if __name__ == "__main__":
    unittest.main()
