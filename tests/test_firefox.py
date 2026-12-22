"""Tests for the Firefox userChrome/userContent CSS adapter."""

from __future__ import annotations

import shutil
import unittest
from unittest import mock

from tests.common import HOME_DIR, reset_environment
from monet_gnome import firefox, paths
from monet_gnome.palette import build_builtin_palette
from monet_gnome.state import State
from monet_gnome.theme_document import ThemeDocument


class FirefoxTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        palette = build_builtin_palette(
            "#3584e4", "tonal-spot", ["#3584e4", "#7a3e9d"], 1
        )
        self.document = ThemeDocument.from_palette(palette)
        self.state = State()

    def _base(self):
        return HOME_DIR / ".mozilla" / "firefox"

    def _profile(self):
        profiles = firefox.profiles()
        self.assertTrue(profiles)
        return profiles[0]

    def test_render_user_chrome_and_newtab_stylesheets(self) -> None:
        chrome = firefox.render_user_chrome(self.document)
        content = firefox.render_user_content(self.document)
        light = self.document.light
        dark = self.document.dark

        self.assertIn("@media (prefers-color-scheme: dark)", chrome)
        self.assertIn("--lwt-accent-color:", chrome)
        self.assertIn(f"--lwt-accent-color: {light.ui['surface']};", chrome)
        self.assertIn(
            f"--tab-selected-bgcolor: {light.ui['surface']};", chrome
        )
        self.assertIn(
            f"--tab-selected-bgcolor: {dark.ui['surface']};", chrome
        )
        self.assertIn(".tabbrowser-tab:not([selected]) .tab-background", chrome)
        self.assertIn("background-color: transparent !important;", chrome)
        self.assertIn("#navigator-toolbox", chrome)
        self.assertNotIn(f"--lwt-accent-color: {dark.ui['surface']};", chrome.split("@media")[0])

        self.assertIn(
            '@-moz-document url-prefix("about:newtab"), url-prefix("about:home")',
            content,
        )
        self.assertIn("@media (prefers-color-scheme: dark)", content)
        self.assertIn(
            f"--newtab-background-color: {light.ui['background']};", content
        )
        self.assertIn(
            f"--newtab-background-color: {dark.ui['background']};", content
        )
        self.assertIn(
            f"--newtab-primary-action-background: {light.ui['accent']};",
            content,
        )
        self.assertNotEqual(chrome, content)

    def test_profiles_discovers_relative_absolute_and_install_defaults(self) -> None:
        base = self._base()
        shutil.rmtree(base, ignore_errors=True)
        base.mkdir(parents=True)
        relative = base / "relative.default"
        relative.mkdir()
        absolute = HOME_DIR / "absolute-profile"
        absolute.mkdir()
        install_default = base / "install.default"
        install_default.mkdir()
        (base / "profiles.ini").write_text(
            "[Profile0]\n"
            "Name=Relative\n"
            "IsRelative=1\n"
            "Path=relative.default\n"
            "Default=1\n"
            "\n"
            "[Profile1]\n"
            "Name=Absolute\n"
            "IsRelative=0\n"
            f"Path={absolute}\n"
            "\n"
            "[Profile2]\n"
            "Name=Missing\n"
            "IsRelative=1\n"
            "Path=missing.default\n"
            "\n"
            "[Install4F96D1932A9F858E]\n"
            "Default=install.default\n"
            "Locked=1\n",
            encoding="utf-8",
        )

        found = firefox.profiles()

        self.assertEqual(
            found,
            [relative, absolute, install_default],
        )
        self.assertEqual(firefox.profiles(), found)

    def test_profiles_discovers_xdg_config_root(self) -> None:
        shutil.rmtree(HOME_DIR / ".mozilla", ignore_errors=True)
        xdg_base = paths.CONFIG_HOME / "mozilla" / "firefox"
        profile = xdg_base / "xdg.default-esr"
        profile.mkdir(parents=True)
        (xdg_base / "profiles.ini").write_text(
            "[Profile0]\n"
            "Name=default-esr\n"
            "IsRelative=1\n"
            "Path=xdg.default-esr\n"
            "Default=1\n",
            encoding="utf-8",
        )
        self.addCleanup(shutil.rmtree, paths.CONFIG_HOME / "mozilla", True)

        self.assertIn(xdg_base, firefox.profile_bases())
        self.assertEqual(firefox.profiles(), [profile])

    def test_profiles_discovers_flatpak_and_snap_roots(self) -> None:
        shutil.rmtree(HOME_DIR / ".mozilla", ignore_errors=True)
        roots = (
            (
                HOME_DIR
                / ".var"
                / "app"
                / "org.mozilla.firefox"
                / ".mozilla"
                / "firefox",
                "flatpak.profile",
            ),
            (
                HOME_DIR
                / "snap"
                / "firefox"
                / "common"
                / ".mozilla"
                / "firefox",
                "snap.profile",
            ),
        )
        expected = []
        for base, name in roots:
            profile = base / name
            profile.mkdir(parents=True)
            (base / "profiles.ini").write_text(
                "[Profile0]\n"
                "Name=Default\n"
                "IsRelative=1\n"
                f"Path={name}\n",
                encoding="utf-8",
            )
            expected.append(profile)

        self.assertEqual(firefox.profiles(), expected)

    def test_profiles_ignores_missing_or_invalid_ini(self) -> None:
        base = self._base()
        (base / "profiles.ini").write_text("not a profiles file\n", encoding="utf-8")
        self.assertEqual(firefox.profiles(), [])
        shutil.rmtree(HOME_DIR / ".mozilla", ignore_errors=True)
        self.assertEqual(firefox.profiles(), [])

    def test_available_checks_binary_and_profile_roots(self) -> None:
        with mock.patch.object(firefox.shutil, "which", return_value=None):
            available, detail = firefox.available()
        self.assertTrue(available)
        self.assertIn("Firefox", detail)

        shutil.rmtree(HOME_DIR / ".mozilla", ignore_errors=True)
        with mock.patch.object(firefox.shutil, "which", return_value=None):
            available, detail = firefox.available()
        self.assertFalse(available)
        self.assertIn("not installed", detail)

        with mock.patch.object(
            firefox.shutil, "which", side_effect=lambda name: "/usr/bin/firefox"
        ):
            available, _ = firefox.available()
        self.assertTrue(available)

    def test_apply_and_reset_roundtrip_on_profile(self) -> None:
        profile = self._profile()
        chrome = profile / "chrome"

        detail, warnings = firefox.apply(self.document, self.state)

        self.assertEqual(warnings, [])
        self.assertIn("1 profile(s)", detail)
        self.assertEqual(
            (chrome / firefox.CHROME_STYLESHEET).read_text(encoding="utf-8"),
            firefox.render_user_chrome(self.document),
        )
        self.assertEqual(
            (chrome / firefox.NEWTAB_STYLESHEET).read_text(encoding="utf-8"),
            firefox.render_user_content(self.document),
        )
        user_chrome = (chrome / "userChrome.css").read_text(encoding="utf-8")
        self.assertTrue(user_chrome.startswith(firefox.CSS_START))
        self.assertIn('@import url("monet-theme.css");', user_chrome)
        self.assertEqual(user_chrome.count(firefox.CSS_START), 1)
        user_content = (chrome / "userContent.css").read_text(encoding="utf-8")
        self.assertTrue(user_content.startswith(firefox.CSS_START))
        self.assertIn('@import url("monet-newtab.css");', user_content)
        user_js = (profile / "user.js").read_text(encoding="utf-8")
        self.assertIn(firefox.PREF_LINE, user_js)
        self.assertIn(firefox.JS_START, user_js)
        self.assertTrue(firefox.has_state(self.state))
        marker_keys = [
            key
            for key in State().data["original"]
            if key.startswith(firefox.STATE_MARKER_PREFIX)
        ]
        self.assertEqual(len(marker_keys), 3)
        stored = State().data["original"]
        self.assertTrue(all(stored[key]["created"] for key in marker_keys))

        firefox.apply(self.document, self.state)
        self.assertEqual(
            (chrome / "userChrome.css").read_text(encoding="utf-8").count(
                firefox.CSS_START
            ),
            1,
        )
        self.assertEqual(
            (profile / "user.js").read_text(encoding="utf-8").count(
                firefox.JS_START
            ),
            1,
        )

        detail, warnings = firefox.reset(self.state)

        self.assertEqual(warnings, [])
        self.assertIn("Restored Firefox profiles", detail)
        self.assertFalse((chrome / firefox.CHROME_STYLESHEET).exists())
        self.assertFalse((chrome / firefox.NEWTAB_STYLESHEET).exists())
        self.assertFalse((chrome / "userChrome.css").exists())
        self.assertFalse((chrome / "userContent.css").exists())
        self.assertFalse((profile / "user.js").exists())
        self.assertFalse(chrome.exists())
        self.assertFalse(firefox.has_state(self.state))
        self.assertEqual(State().data["original"], {})
        self.assertEqual(State().data["files"], {})

    def test_apply_preserves_existing_user_files_and_generated_css(self) -> None:
        profile = self._profile()
        chrome = profile / "chrome"
        chrome.mkdir(parents=True, exist_ok=True)
        user_chrome = "/* user chrome */\n#nav-bar { color: red; }\n"
        user_content = "/* user content */\nbody { color: blue; }\n"
        user_js = "// user prefs\nuser_pref(\"browser.startup.page\", 3);\n"
        old_theme = "/* old user theme css */\n"
        (chrome / "userChrome.css").write_text(user_chrome, encoding="utf-8")
        (chrome / "userContent.css").write_text(user_content, encoding="utf-8")
        (profile / "user.js").write_text(user_js, encoding="utf-8")
        (chrome / firefox.CHROME_STYLESHEET).write_text(old_theme, encoding="utf-8")

        firefox.apply(self.document, self.state)

        applied_chrome = (chrome / "userChrome.css").read_text(encoding="utf-8")
        self.assertTrue(applied_chrome.startswith(firefox.CSS_START))
        self.assertIn(user_chrome, applied_chrome)
        self.assertIn(
            user_content, (chrome / "userContent.css").read_text(encoding="utf-8")
        )
        applied_js = (profile / "user.js").read_text(encoding="utf-8")
        self.assertTrue(applied_js.startswith(user_js.rstrip("\n")))
        self.assertIn(firefox.PREF_LINE, applied_js)
        self.assertNotEqual(
            (chrome / firefox.CHROME_STYLESHEET).read_text(encoding="utf-8"),
            old_theme,
        )

        firefox.reset(self.state)

        self.assertEqual(
            (chrome / "userChrome.css").read_text(encoding="utf-8"), user_chrome
        )
        self.assertEqual(
            (chrome / "userContent.css").read_text(encoding="utf-8"), user_content
        )
        self.assertEqual(
            (profile / "user.js").read_text(encoding="utf-8"), user_js
        )
        self.assertEqual(
            (chrome / firefox.CHROME_STYLESHEET).read_text(encoding="utf-8"),
            old_theme,
        )
        self.assertFalse((chrome / firefox.NEWTAB_STYLESHEET).exists())

    def test_apply_rethemes_multiple_profiles_and_reset_cleans_all(self) -> None:
        base = self._base()
        second = base / "second.default"
        second.mkdir()
        with (base / "profiles.ini").open("a", encoding="utf-8") as handle:
            handle.write(
                "\n[Profile1]\n"
                "Name=Second\n"
                "IsRelative=1\n"
                "Path=second.default\n"
            )
        profiles = firefox.profiles()
        self.assertEqual(len(profiles), 2)

        detail, warnings = firefox.apply(self.document, self.state)

        self.assertEqual(warnings, [])
        self.assertIn("2 profile(s)", detail)
        for profile in profiles:
            self.assertTrue(
                (profile / "chrome" / firefox.CHROME_STYLESHEET).is_file()
            )
            self.assertTrue((profile / "chrome" / "userChrome.css").is_file())
            self.assertTrue((profile / "user.js").is_file())

        firefox.reset(self.state)

        for profile in profiles:
            self.assertFalse(
                (profile / "chrome" / firefox.CHROME_STYLESHEET).exists()
            )
            self.assertFalse((profile / "chrome" / "userChrome.css").exists())
            self.assertFalse((profile / "user.js").exists())

    def test_apply_without_profiles_warns_and_writes_nothing(self) -> None:
        shutil.rmtree(HOME_DIR / ".mozilla", ignore_errors=True)
        detail, warnings = firefox.apply(self.document, self.state)

        self.assertEqual(
            warnings,
            ["Launch Firefox once to create a profile, then apply again"],
        )
        self.assertEqual(detail, "Firefox CSS")
        self.assertEqual(self.state.data["files"], {})
        self.assertEqual(self.state.data["original"], {})
        self.assertFalse(firefox.has_state(self.state))

        dry_detail, dry_warnings = firefox.apply(
            self.document, self.state, dry_run=True
        )
        self.assertEqual(dry_warnings, warnings)
        self.assertIn("(dry run)", dry_detail)

    def test_dry_run_writes_nothing(self) -> None:
        profile = self._profile()
        detail, warnings = firefox.apply(
            self.document, self.state, dry_run=True
        )
        self.assertEqual(warnings, [])
        self.assertIn("1 profile(s)", detail)
        self.assertIn("(dry run)", detail)
        self.assertFalse((profile / "chrome").exists())
        self.assertFalse((profile / "user.js").exists())
        self.assertEqual(self.state.data["files"], {})
        self.assertEqual(self.state.data["original"], {})
        reset_detail, reset_warnings = firefox.reset(self.state, dry_run=True)
        self.assertEqual(reset_warnings, [])
        self.assertIn("Would remove", reset_detail)

    def test_reset_handles_removed_profile_directory(self) -> None:
        profile = self._profile()
        firefox.apply(self.document, self.state)
        shutil.rmtree(profile)

        detail, warnings = firefox.reset(self.state)

        self.assertEqual(warnings, [])
        self.assertIn("Restored Firefox profiles", detail)
        self.assertEqual(State().data["original"], {})
        self.assertEqual(State().data["files"], {})


if __name__ == "__main__":
    unittest.main()
