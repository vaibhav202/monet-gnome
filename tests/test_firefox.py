"""Tests for the Firefox userChrome/userContent CSS adapter."""

from __future__ import annotations

import json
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

    @staticmethod
    def _contrast(first: str, second: str) -> float:
        def channel(value: int) -> float:
            value /= 255.0
            return (
                value / 12.92
                if value <= 0.04045
                else ((value + 0.055) / 1.055) ** 2.4
            )

        def luminance(hex_color: str) -> float:
            red, green, blue = (
                int(hex_color[i : i + 2], 16) for i in (1, 3, 5)
            )
            return (
                0.2126 * channel(red)
                + 0.7152 * channel(green)
                + 0.0722 * channel(blue)
            )

        first_lum, second_lum = luminance(first), luminance(second)
        higher, lower = max(first_lum, second_lum), min(first_lum, second_lum)
        return (higher + 0.05) / (lower + 0.05)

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

        # Light and dark root token blocks keyed to the system color scheme.
        self.assertIn("@media (prefers-color-scheme: dark)", chrome)
        self.assertIn(f"--monet-background: {light.ui['background']} !important;", chrome)
        self.assertIn(f"--monet-accent: {dark.ui['accent']} !important;", chrome)
        self.assertNotIn(
            f"--monet-background: {dark.ui['background']} !important;",
            chrome.split("@media")[0],
        )
        # Per-mode derived surfaces for active tabs and text fields.
        self.assertIn(
            f"--monet-active-tab: {light.ui['surface_lowest']} !important;", chrome
        )
        self.assertIn(
            f"--monet-active-tab: {dark.ui['surface_high']} !important;", chrome
        )
        self.assertIn(
            f"--monet-field: {light.ui['surface_lowest']} !important;", chrome
        )
        self.assertIn(
            f"--monet-field: {dark.ui['surface_container']} !important;", chrome
        )
        # Modern design tokens map onto the Monet tokens on :root.
        self.assertIn(
            "--panel-background-color: var(--monet-surface-container) !important;",
            chrome,
        )
        self.assertIn(
            "--toolbox-background-color: var(--monet-surface-low) !important;",
            chrome,
        )
        self.assertIn(
            "--urlbar-background-color: var(--monet-field) !important;", chrome
        )
        self.assertIn(
            "--tab-background-color: transparent !important;", chrome
        )
        self.assertIn(
            "--tab-background-color-selected: var(--monet-active-tab) !important;",
            chrome,
        )
        self.assertIn(
            "--button-background-color-primary: var(--monet-accent) !important;",
            chrome,
        )
        # Legacy lightweight-theme tokens stay mapped for older selectors.
        self.assertIn(
            "--lwt-accent-color: var(--monet-surface-low) !important;", chrome
        )
        # Direct overrides redeclare tokens where Firefox declares them on
        # the elements themselves, and repaint the surfaces Firefox draws.
        self.assertIn("#navigator-toolbox {", chrome)
        self.assertIn("menupopup, panel {", chrome)
        self.assertIn("[_moz-menuactive]", chrome)
        self.assertIn(".urlbarView-background", chrome)
        self.assertIn("#statuspanel-label", chrome)
        self.assertIn("#sidebar-box", chrome)
        self.assertIn(
            ".tabbrowser-tab:is([selected], [multiselected]) .tab-background",
            chrome,
        )
        self.assertIn(
            ".tabbrowser-tab:not([selected]):not([multiselected]):not(:hover) "
            ".tab-background",
            chrome,
        )
        # Borderless buttons like Firefox's foundation defaults: solid values
        # box every toolbar icon and button on hover/open.
        self.assertIn("--button-border-color: transparent !important;", chrome)
        self.assertIn(
            "--button-border-color-hover: transparent !important;", chrome
        )
        self.assertIn(
            "--toolbarbutton-outline-color: transparent !important;", chrome
        )
        self.assertIn(
            "--toolbarbutton-outline-color-hover: transparent !important;",
            chrome,
        )
        # The splitter stays transparent; painting it drew a solid bar.
        self.assertNotIn("#sidebar-splitter", chrome)
        self.assertNotIn(".sidebar-splitter", chrome)
        # Menupopups paint only ::part(content); an element background shows
        # square corners behind the part's rounded ones.
        self.assertIn("menupopup::part(content), panel::part(content) {", chrome)
        self.assertNotIn("\nmenupopup {\n", chrome)

        # The new-tab stylesheet scopes itself to about:newtab/about:home and
        # defines both the design tokens and the newtab tokens.
        self.assertIn(
            '@-moz-document url-prefix("about:newtab"), url-prefix("about:home")',
            content,
        )
        self.assertIn("@media (prefers-color-scheme: dark)", content)
        self.assertIn(
            "--newtab-background-color: var(--monet-background) !important;",
            content,
        )
        self.assertIn(
            "--newtab-primary-action-background: var(--monet-accent) !important;",
            content,
        )
        # Dark tokens apply via the media query and the brighttext attribute.
        self.assertIn(":root[lwt-newtab-brighttext] {", content)
        self.assertEqual(
            content.count(f"--monet-background: {dark.ui['background']} !important;"),
            2,
        )
        # The search handoff component gets its tokens redeclared on the host.
        self.assertIn(".search-wrapper content-search-handoff-ui", content)
        self.assertIn(
            "--content-search-handoff-ui-background-color: "
            "var(--monet-field) !important;",
            content,
        )
        self.assertIn("background-image: none !important;", content)
        self.assertIn(".top-site-outer .tile {", content)
        self.assertIn(".context-menu {", content)
        self.assertIn(".customize-menu {", content)
        self.assertIn("moz-card {", content)
        self.assertNotEqual(chrome, content)

    def test_selected_accent_pair_matches_material_on_accent(self) -> None:
        chrome = firefox.render_user_chrome(self.document)
        tokens = firefox._token_map()
        self.assertEqual(
            tokens["--color-accent-primary-selected"], "var(--monet-accent)"
        )
        self.assertEqual(
            tokens["--text-color-accent-primary-selected"],
            "var(--monet-on-accent)",
        )
        self.assertIn(
            "--color-accent-primary-selected: var(--monet-accent) !important;",
            chrome,
        )
        self.assertIn(
            "--text-color-accent-primary-selected: "
            "var(--monet-on-accent) !important;",
            chrome,
        )
        self.assertNotIn(
            "--color-accent-primary-selected: "
            "var(--monet-accent-container) !important;",
            chrome,
        )
        for theme in (self.document.light, self.document.dark):
            self.assertGreaterEqual(
                self._contrast(theme.ui["accent"], theme.ui["on_accent"]),
                4.5,
            )

    def test_generated_declarations_carry_important(self) -> None:
        # Every declaration must win against Firefox's author-origin rules,
        # including author !important rules, so nothing may ship without it.
        for css in (
            firefox.render_user_chrome(self.document),
            firefox.render_user_content(self.document),
        ):
            for line in css.splitlines():
                stripped = line.strip()
                if stripped.endswith(";"):
                    self.assertIn("!important;", stripped, stripped)

    def _install_fake_pywalfox(self, profile) -> None:
        ext_dir = profile / "extensions"
        ext_dir.mkdir(parents=True, exist_ok=True)
        (ext_dir / f"{firefox.PYWALFOX_EXTENSION_ID}.xpi").write_bytes(b"fake")
        manifest = (
            HOME_DIR / ".mozilla" / "native-messaging-hosts" / "pywalfox.json"
        )
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text("{}", encoding="utf-8")

    def test_render_wal_colors_places_monet_roles(self) -> None:
        # One dual-mode file: dark-template indices carry the dark palette,
        # light-template indices the light palette, so Pywalfox resolves
        # correctly in Dark, Light, and its time-based Auto mode alike.
        dark = self.document.dark
        light = self.document.light
        for mode, theme in (("dark", dark), ("light", light)):
            payload = json.loads(firefox.render_wal_colors(self.document, mode))
            self.assertIn("wallpaper", payload)
            self.assertEqual(payload["special"]["background"], theme.ui["background"])
            colors = payload["colors"]
            self.assertEqual(list(colors), [f"color{i}" for i in range(16)])
            self.assertEqual(colors["color1"], dark.terminal["red"])
            self.assertEqual(colors["color0"], dark.ui["background"])
            self.assertEqual(colors["color10"], dark.ui["accent"])
            self.assertEqual(colors["color13"], dark.ui["tertiary"])
            self.assertEqual(colors["color15"], dark.ui["on_surface"])
            self.assertEqual(colors["color3"], light.ui["accent"])
            self.assertEqual(colors["color5"], light.ui["tertiary"])
            self.assertEqual(colors["color7"], light.ui["surface"])

    def test_apply_uses_pywalfox_when_installed(self) -> None:
        profile = self._profile()
        self._install_fake_pywalfox(profile)
        calls: list[list[str]] = []

        def fake_run(command, **kwargs):
            calls.append(command)
            return mock.Mock(returncode=0)

        with (
            mock.patch.object(
                firefox.shutil, "which", return_value="/usr/bin/pywalfox"
            ),
            mock.patch.object(firefox.subprocess, "run", side_effect=fake_run),
        ):
            detail, warnings = firefox.apply(self.document, self.state)

            self.assertEqual(warnings, [])
            self.assertIn("Pywalfox", detail)
            self.assertIn("1 profile(s)", detail)
            wal = firefox.wal_colors_path()
            self.assertTrue(wal.is_file())
            payload = json.loads(wal.read_text(encoding="utf-8"))
            self.assertEqual(
                payload["colors"]["color10"], self.document.dark.ui["accent"]
            )
            self.assertFalse(
                (profile / "chrome" / firefox.CHROME_STYLESHEET).exists()
            )
            self.assertTrue(firefox.has_state(self.state))
            actions = [command[1] for command in calls]
            self.assertIn("dark", actions)
            self.assertIn("update", actions)

            detail, warnings = firefox.reset(self.state)

            self.assertEqual(warnings, [])
            self.assertIn("Pywalfox", detail)
            self.assertFalse(wal.exists())
            self.assertFalse(firefox.has_state(self.state))

    def test_apply_falls_back_to_css_when_pywalfox_fails(self) -> None:
        profile = self._profile()
        self._install_fake_pywalfox(profile)
        with (
            mock.patch.object(
                firefox.shutil, "which", return_value="/usr/bin/pywalfox"
            ),
            mock.patch.object(
                firefox.subprocess, "run", return_value=mock.Mock(returncode=1)
            ),
        ):
            detail, warnings = firefox.apply(self.document, self.state)

        self.assertIn("Firefox CSS", detail)
        self.assertTrue(warnings)
        self.assertTrue((profile / "chrome" / firefox.CHROME_STYLESHEET).is_file())
        self.assertFalse(firefox.wal_colors_path().exists())

    def test_pywalfox_apply_strips_previously_applied_css(self) -> None:
        profile = self._profile()
        chrome = profile / "chrome"
        chrome.mkdir(parents=True, exist_ok=True)
        user_chrome = "/* user chrome */\n#nav-bar { color: red; }\n"
        (chrome / "userChrome.css").write_text(user_chrome, encoding="utf-8")

        with mock.patch.object(firefox.shutil, "which", return_value=None):
            detail, _ = firefox.apply(self.document, self.state)
        self.assertIn("Firefox CSS", detail)
        self.assertTrue((chrome / firefox.CHROME_STYLESHEET).is_file())

        self._install_fake_pywalfox(profile)
        with (
            mock.patch.object(
                firefox.shutil, "which", return_value="/usr/bin/pywalfox"
            ),
            mock.patch.object(
                firefox.subprocess, "run", return_value=mock.Mock(returncode=0)
            ),
        ):
            detail, warnings = firefox.apply(self.document, self.state)

        self.assertEqual(warnings, [])
        self.assertIn("Pywalfox", detail)
        self.assertFalse((chrome / firefox.CHROME_STYLESHEET).exists())
        self.assertFalse((chrome / firefox.NEWTAB_STYLESHEET).exists())
        self.assertEqual(
            (chrome / "userChrome.css").read_text(encoding="utf-8"), user_chrome
        )
        self.assertTrue(firefox.has_state(self.state))

    def test_apply_uses_css_without_pywalfox_extension(self) -> None:
        profile = self._profile()
        with mock.patch.object(
            firefox.shutil, "which", return_value="/usr/bin/pywalfox"
        ):
            detail, warnings = firefox.apply(self.document, self.state)

        self.assertEqual(warnings, [])
        self.assertIn("Firefox CSS", detail)
        self.assertTrue((profile / "chrome" / firefox.CHROME_STYLESHEET).is_file())
        self.assertFalse(firefox.wal_colors_path().exists())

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
