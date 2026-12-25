"""End-to-end tests covering every scheme, mode, engine, source and option.

These tests exercise the real engine, backends and filesystem layout inside the
isolated XDG environment from :mod:`tests.common`.  External side effects
(systemd, Flatpak, Qt plugin discovery, user-theme schema) are either isolated
or faked, so the tests are safe to run on a live desktop.
"""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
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
from monet_gnome.engine import BACKGROUND_SCHEMA, Engine, resolve_mode
from monet_gnome.matugen import MatugenEngine, MatugenError
from monet_gnome.palette import SCHEME_KEYS
from monet_gnome.state import State
from monet_gnome.theme_document import ThemeDocument

QT_INFO = {
    "platform_plugins": ["/usr/lib/qt6/plugins/platformthemes/libqgtk3.so"],
    "adwaita_plugins": [],
    "versions": ["Qt6"],
}


class _MissingMatugen:
    available = False
    version = None
    binary = None


class _FailingMatugen:
    available = True
    version = "test"
    binary = Path("/nonexistent/matugen")

    def generate(self, **_kwargs):
        raise MatugenError("synthetic failure")

    def source_colors(self, _wallpaper):
        raise MatugenError("synthetic failure")


class _E2EBase(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.systemd_env, self.systemd_update = patch_user_systemd(self)
        patcher = mock.patch.object(backends, "qt_plugin_info", return_value=QT_INFO)
        patcher.start()
        self.addCleanup(patcher.stop)

    # -- helpers ------------------------------------------------------------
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

    def _user_theme_name(self) -> str:
        ok, schema_dir = backends.locate_user_theme_schema()
        if not ok:
            return ""
        return gsettings.get_string(backends.USER_THEME_SCHEMA, "name", "", schema_dir=schema_dir)

    def _set_user_theme_name(self, value: str) -> None:
        ok, schema_dir = backends.locate_user_theme_schema()
        if ok:
            gsettings.set_string(backends.USER_THEME_SCHEMA, "name", value, schema_dir=schema_dir)

    def _seed_shell_originals(self) -> None:
        self._set_user_theme_name("OriginalTheme")
        gsettings.set_strv(
            backends.SHELL_SCHEMA, "enabled-extensions", ["dash-to-dock@example.com"]
        )
        gsettings.set_strv(
            backends.SHELL_SCHEMA,
            "disabled-extensions",
            [USER_THEME_EXTENSION, "other@example.com"],
        )

    def assert_full_apply(
        self,
        result,
        config: Config,
        mode: str,
        *,
        expected_engine: str | None = None,
        fake: FakeFlatpak | None = None,
        expected_color_scheme: str | None = None,
        expected_original_color_scheme: str = "default",
    ) -> None:
        """Assert that a fresh apply produced every enabled artifact."""
        palette = result.palette
        self.assertIsNotNone(palette)
        self.assertTrue(result.ok, [(r.key, r.status, r.detail) for r in result.reports])
        self.assertEqual(result.mode, mode)
        if config.scheme == "smart":
            # Smart resolves to a concrete scheme carried by the palette.
            self.assertIn(
                palette.scheme, {"vibrant", "tonal-spot", "content", "neutral"}
            )
        else:
            self.assertEqual(palette.scheme, config.scheme)
        if expected_engine is not None:
            self.assertEqual(palette.engine, expected_engine)
        roles = palette.roles(mode)
        document = ThemeDocument.from_palette(palette)

        expected_statuses = {
            "gtk4": "applied" if config.apply_gtk4 else "skipped",
            "gtk3": "applied" if config.apply_gtk3 else "skipped",
            "ptyxis": "applied" if config.apply_ptyxis else "skipped",
            "zed": "applied" if config.apply_zed else "skipped",
            "vscode": "applied" if config.apply_vscode else "skipped",
            "firefox": "applied" if config.apply_firefox else "skipped",
            "qt": "applied" if config.apply_qt else "skipped",
            "flatpak": "applied" if config.apply_flatpak else "skipped",
            "shell": "applied" if config.apply_shell else "skipped",
            "accent-folders": "applied" if config.accent_folders else "skipped",
            "gdm": "applied" if config.apply_gdm else "skipped",
            "accent": "applied" if config.sync_accent else "skipped",
        }
        self.assertEqual(
            {report.key: report.status for report in result.reports},
            expected_statuses,
            [(report.key, report.status, report.detail) for report in result.reports],
        )

        # GTK4 / libadwaita layer.
        if config.apply_gtk4:
            window_bg = roles["surface_container_low"] if mode == "dark" else roles["surface"]
            view_bg = (
                roles["surface_container_low"]
                if mode == "dark"
                else roles["surface_container_lowest"]
            )
            for path in gtk_css.gtk4_targets():
                self.assertTrue(path.is_file(), path)
                text = path.read_text(encoding="utf-8")
                self.assertEqual(text.count(gtk_css.START_MARKER), 1)
                self.assertEqual(text.count(gtk_css.END_MARKER), 1)
                self.assertIn(
                    f"/* Monet GNOME · scheme: {palette.scheme} · mode: {mode} · engine: {palette.engine} */",
                    text,
                )
                self.assertIn(f"@define-color accent_bg_color {roles['primary']};", text)
                self.assertIn(f"@define-color accent_fg_color {roles['on_primary']};", text)
                self.assertIn(f"@define-color error_color {roles['error']};", text)
                self.assertIn(f"@define-color window_bg_color {window_bg};", text)
                self.assertIn(f"@define-color view_bg_color {view_bg};", text)
                self.assertIn(f"@define-color window_fg_color {roles['on_surface']};", text)
        else:
            for path in gtk_css.gtk4_targets():
                self.assertFalse(path.exists(), path)

        # GTK3 layer (with or without modern tweaks).
        if config.apply_gtk3:
            window_bg = roles["surface_container_low"] if mode == "dark" else roles["surface"]
            for path in gtk_css.gtk3_targets():
                self.assertTrue(path.is_file(), path)
                text = path.read_text(encoding="utf-8")
                self.assertEqual(text.count(gtk_css.START_MARKER), 1)
                self.assertIn(f"@define-color theme_selected_bg_color {roles['primary']};", text)
                self.assertIn(f"@define-color theme_bg_color {window_bg};", text)
                self.assertIn(f"@define-color borders {roles['outline_variant']};", text)
                self.assertEqual("headerbar, .titlebar" in text, config.modern_gtk3)
        else:
            for path in gtk_css.gtk3_targets():
                self.assertFalse(path.exists(), path)

        # Ptyxis terminal palette.
        if config.apply_ptyxis:
            palette_text = ptyxis.palette_path().read_text(encoding="utf-8")
            self.assertEqual(palette_text, ptyxis.render_palette(document))
            for section in ("[Palette]", "[Light]", "[Dark]"):
                self.assertIn(section, palette_text)
            self.assertIn(f"Foreground={roles['on_surface']}", palette_text)
            self.assertIn(f"Background={roles['surface']}", palette_text)
        else:
            self.assertFalse(ptyxis.palette_path().exists())

        # Zed editor theme family and settings selection.
        if config.apply_zed:
            theme_text = zed.theme_path().read_text(encoding="utf-8")
            self.assertEqual(theme_text, zed.render_theme(document))
            theme_data = json.loads(theme_text)
            self.assertEqual(theme_data["name"], zed.THEME_FAMILY)
            self.assertEqual(
                [item["name"] for item in theme_data["themes"]],
                [zed.LIGHT_THEME, zed.DARK_THEME],
            )
            settings_data = zed.parse_jsonc(
                zed.settings_path().read_text(encoding="utf-8")
            )
            self.assertEqual(
                settings_data["theme"],
                {
                    "mode": "system",
                    "light": zed.LIGHT_THEME,
                    "dark": zed.DARK_THEME,
                },
            )
        else:
            self.assertFalse(zed.theme_path().exists())
            self.assertFalse(zed.settings_path().exists())

        # VS Code theme-only extension and settings selection.
        vscode_targets = vscode.targets()
        self.assertTrue(vscode_targets)
        if config.apply_vscode:
            for target in vscode_targets:
                settings_data = jsonc.parse_jsonc(
                    target.settings.read_text(encoding="utf-8")
                )
                self.assertEqual(
                    settings_data["workbench.colorTheme"],
                    vscode.theme_name(mode),
                )
                self.assertIs(settings_data["window.autoDetectColorScheme"], False)
                root = target.extensions / vscode.THEME_DIR_NAME
                self.assertEqual(
                    (root / "package.json").read_text(encoding="utf-8"),
                    vscode.render_package(),
                )
                self.assertEqual(
                    (root / "themes" / "monet-dark.json").read_text(encoding="utf-8"),
                    vscode.render_theme(document, "dark"),
                )
                self.assertEqual(
                    (root / "themes" / "monet-light.json").read_text(encoding="utf-8"),
                    vscode.render_theme(document, "light"),
                )
        else:
            for target in vscode_targets:
                self.assertFalse(target.settings.exists())
                self.assertFalse((target.extensions / vscode.THEME_DIR_NAME).exists())

        # Firefox browser chrome, new-tab CSS and legacy stylesheet pref.
        firefox_profiles = firefox.profiles()
        self.assertTrue(firefox_profiles)
        profile = firefox_profiles[0]
        chrome_dir = profile / "chrome"
        if config.apply_firefox:
            self.assertEqual(
                (chrome_dir / firefox.CHROME_STYLESHEET).read_text(encoding="utf-8"),
                firefox.render_user_chrome(document),
            )
            self.assertEqual(
                (chrome_dir / firefox.NEWTAB_STYLESHEET).read_text(encoding="utf-8"),
                firefox.render_user_content(document),
            )
            user_chrome = (chrome_dir / "userChrome.css").read_text(encoding="utf-8")
            self.assertTrue(user_chrome.startswith(firefox.CSS_START))
            self.assertIn('@import url("monet-theme.css");', user_chrome)
            user_content = (chrome_dir / "userContent.css").read_text(encoding="utf-8")
            self.assertIn('@import url("monet-newtab.css");', user_content)
            user_js = (profile / "user.js").read_text(encoding="utf-8")
            self.assertIn(firefox.PREF_LINE, user_js)
            self.assertIn(firefox.JS_START, user_js)
        else:
            self.assertFalse((chrome_dir / firefox.CHROME_STYLESHEET).exists())
            self.assertFalse((chrome_dir / firefox.NEWTAB_STYLESHEET).exists())
            self.assertFalse((chrome_dir / "userChrome.css").exists())
            self.assertFalse((chrome_dir / "userContent.css").exists())
            self.assertFalse((profile / "user.js").exists())

        # Qt environment file.
        if config.apply_qt:
            env_text = backends.QT_ENV_FILE.read_text(encoding="utf-8")
            self.assertIn("QT_QPA_PLATFORMTHEME=gtk3", env_text)
            self.assertNotIn("QT_STYLE_OVERRIDE", env_text)
        else:
            self.assertFalse(backends.QT_ENV_FILE.exists())

        # Flatpak overrides.
        if config.apply_flatpak:
            self.assertIsNotNone(fake)
            for filesystem in backends.FLATPAK_FILESYSTEMS:
                self.assertTrue(
                    backends._flatpak_has_filesystem(fake.filesystems, filesystem),
                    fake.filesystems,
                )
            self.assertEqual(fake.env.get("QT_QPA_PLATFORMTHEME"), "gtk3")
            self.assertEqual(fake.env.get("KEEP"), "me")

        # GNOME Shell theme, Monet's extension and User Themes wiring.
        schema_ok, schema_dir = backends.locate_user_theme_schema()
        self.assertTrue(schema_ok)
        if config.apply_shell:
            css_path = shell_theme.css_path()
            self.assertTrue(css_path.is_file())
            css = css_path.read_text(encoding="utf-8")
            self.assertTrue(css.startswith("/* Generated by Monet GNOME"))
            self.assertIn(roles["primary"].lower(), css.lower())
            self.assertIn(roles["error"].lower(), css.lower())
            self.assertIn(roles["on_surface"].lower(), css.lower())
            self.assertNotIn("-st-accent", css)
            self.assertEqual(self._user_theme_name(), shell_theme.SHELL_THEME_NAME)
            for path, content in shell_extension.files().items():
                self.assertTrue(path.is_file(), path)
                self.assertEqual(path.read_text(encoding="utf-8"), content)
            metadata = json.loads(
                (shell_extension.extension_dir() / "metadata.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(metadata["session-modes"], ["user", "unlock-dialog"])
            enabled = gsettings.get_strv(backends.SHELL_SCHEMA, "enabled-extensions", [])
            disabled = gsettings.get_strv(backends.SHELL_SCHEMA, "disabled-extensions", [])
            self.assertIn(shell_extension.EXTENSION_UUID, enabled)
            self.assertNotIn(shell_extension.EXTENSION_UUID, disabled)
            self.assertIn(USER_THEME_EXTENSION, enabled)
            self.assertNotIn(USER_THEME_EXTENSION, disabled)
        else:
            self.assertFalse(shell_theme.css_path().exists())
            self.assertFalse(shell_theme.theme_root().exists())
            self.assertFalse(shell_extension.extension_dir().exists())
            self.assertEqual(self._user_theme_name(), "")
            self.assertEqual(
                gsettings.get_strv(backends.SHELL_SCHEMA, "enabled-extensions", []), []
            )

        # GSettings: mode/color-scheme, accent, GTK theme.
        expected_scheme = expected_color_scheme
        if expected_scheme is None:
            expected_scheme = "prefer-dark" if config.mode == "dark" else "default"
        self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "color-scheme"), expected_scheme)
        expected_accent = colors.nearest_accent(palette.seed) if config.sync_accent else "blue"
        self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "accent-color"), expected_accent)
        expected_gtk_theme = (
            backends.choose_gtk3_theme("Adwaita", mode) if config.apply_gtk3 else "Adwaita"
        )
        self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "gtk-theme"), expected_gtk_theme)

        # Saved state and config.
        state = State()
        original = state.data["original"]
        if config.mode == "auto":
            self.assertNotIn("color-scheme", original)
        else:
            self.assertEqual(original.get("color-scheme"), expected_original_color_scheme)
        if config.sync_accent:
            self.assertEqual(original.get("accent-color"), "blue")
        if config.apply_gtk3:
            self.assertEqual(original.get("gtk-theme"), "Adwaita")
        if config.apply_shell:
            self.assertEqual(original.get(SHELL_THEME_NAME_KEY), "")
            self.assertEqual(original.get(SHELL_ENABLED_KEY), [])
            self.assertNotIn(SHELL_DISABLED_KEY, original)
        last = state.data["last"]
        self.assertTrue(last["ok"])
        self.assertEqual(last["scheme"], palette.scheme)
        self.assertEqual(last["engine"], palette.engine)
        self.assertEqual(last["mode"], mode)
        saved = json.loads(paths.CONFIG_FILE.read_text(encoding="utf-8"))
        self.assertEqual(saved["last_seed"], "")
        self.assertEqual(saved["last_mode"], "")


class AllVariantsE2ETests(_E2EBase):
    def test_builtin_every_scheme_and_mode(self) -> None:
        for scheme in SCHEME_KEYS:
            for mode in ("light", "dark"):
                with self.subTest(scheme=scheme, mode=mode):
                    reset_environment()
                    config = Config(
                        engine="builtin",
                        scheme=scheme,
                        mode=mode,
                        seed="#a2c630",
                        apply_flatpak=False,
                    )
                    result = Engine().apply(config=config, save=True)
                    self.assert_full_apply(result, config, mode, expected_engine="builtin")
                    self.assertEqual(result.palette.seed, "#a2c630")

    def test_matugen_every_scheme_and_mode(self) -> None:
        if not MatugenEngine().available:
            self.skipTest("matugen binary is not available")
        for scheme in SCHEME_KEYS:
            for mode in ("light", "dark"):
                with self.subTest(scheme=scheme, mode=mode):
                    reset_environment()
                    config = Config(
                        engine="matugen",
                        scheme=scheme,
                        mode=mode,
                        seed="#3584e4",
                        apply_flatpak=False,
                    )
                    result = Engine().apply(config=config, save=True)
                    self.assert_full_apply(result, config, mode, expected_engine="matugen")
                    self.assertEqual(result.palette.seed, "#3584e4")

    def test_auto_engine_uses_matugen_or_falls_back(self) -> None:
        config = Config(
            engine="auto", scheme="expressive", mode="light", seed="#3584e4", apply_flatpak=False
        )
        result = Engine().apply(config=config, save=True)
        self.assertTrue(result.ok)
        expected = "matugen" if MatugenEngine().available else "builtin"
        self.assertEqual(result.palette.engine, expected)
        if expected == "builtin":
            self.assertTrue(
                any("matugen was not found" in warning for warning in result.warnings),
                result.warnings,
            )

        with mock.patch("monet_gnome.engine._get_matugen", return_value=_MissingMatugen()):
            reset_environment()
            result = Engine().apply(config=config, save=True)
            self.assertTrue(result.ok)
            self.assertEqual(result.palette.engine, "builtin")
            self.assertTrue(any("not found" in warning for warning in result.warnings))
            strict = Engine().apply(
                config=Config(engine="matugen", seed="#3584e4", mode="light"), dry_run=True
            )
            self.assertFalse(strict.ok)
            self.assertIn("matugen is not installed", strict.error)

        with mock.patch("monet_gnome.engine._get_matugen", return_value=_FailingMatugen()):
            reset_environment()
            result = Engine().apply(config=config, save=True)
            self.assertTrue(result.ok)
            self.assertEqual(result.palette.engine, "builtin")
            self.assertTrue(any("matugen failed" in warning for warning in result.warnings))
            strict = Engine().apply(
                config=Config(engine="matugen", seed="#3584e4", mode="light"), dry_run=True
            )
            self.assertFalse(strict.ok)
            self.assertIn("matugen failed", strict.error)

    def test_mode_options_follow_or_update_system_scheme(self) -> None:
        # Auto follows the system preference without rewriting it.
        reset_environment()
        gsettings.set_string(backends.GTK_SCHEMA, "color-scheme", "prefer-dark")
        auto = Config(engine="builtin", seed="#3584e4", mode="auto", apply_flatpak=False)
        self.assertEqual(resolve_mode(auto), "dark")
        result = Engine().apply(config=auto, save=True)
        self.assert_full_apply(
            result, auto, "dark", expected_engine="builtin", expected_color_scheme="prefer-dark"
        )
        self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "color-scheme"), "prefer-dark")
        Engine().reset()
        # Auto never touched color-scheme, so reset leaves the system value alone.
        self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "color-scheme"), "prefer-dark")

        reset_environment()
        auto = Config(engine="builtin", seed="#3584e4", mode="auto", apply_flatpak=False)
        result = Engine().apply(config=auto, save=True)
        self.assert_full_apply(result, auto, "light", expected_engine="builtin")

        # Explicit light overrides a dark system preference but remembers it.
        reset_environment()
        gsettings.set_string(backends.GTK_SCHEMA, "color-scheme", "prefer-dark")
        light = Config(engine="builtin", seed="#3584e4", mode="light", apply_flatpak=False)
        result = Engine().apply(config=light, save=True)
        self.assert_full_apply(
            result,
            light,
            "light",
            expected_engine="builtin",
            expected_original_color_scheme="prefer-dark",
        )
        self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "color-scheme"), "default")
        self.assertEqual(State().data["original"]["color-scheme"], "prefer-dark")
        Engine().reset()
        self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "color-scheme"), "prefer-dark")

        # Explicit dark overrides a light system preference and restores it.
        reset_environment()
        dark = Config(engine="builtin", seed="#3584e4", mode="dark", apply_flatpak=False)
        result = Engine().apply(config=dark, save=True)
        self.assert_full_apply(result, dark, "dark", expected_engine="builtin")
        self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "color-scheme"), "prefer-dark")
        Engine().reset()
        self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "color-scheme"), "default")

    def test_seed_sources_custom_wallpaper_and_source_index(self) -> None:
        # Custom seed ignores source index and wallpaper colors.
        reset_environment()
        config = Config(
            engine="builtin",
            scheme="tonal-spot",
            mode="dark",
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
        config = Config(
            engine="builtin", scheme="tonal-spot", mode="light", seed="auto", apply_flatpak=False
        )
        reference = Engine().build_palette(config, "light")
        self.assertGreaterEqual(len(reference.source_colors), 2)
        for index, source in enumerate(reference.source_colors):
            with self.subTest(source_index=index):
                reset_environment()
                config = Config(
                    engine="builtin",
                    scheme="expressive",
                    mode="light",
                    seed="auto",
                    source_index=index,
                    apply_flatpak=False,
                )
                result = Engine().apply(config=config, save=True)
                self.assert_full_apply(result, config, "light", expected_engine="builtin")
                self.assertEqual(result.palette.seed, source)
                self.assertEqual(result.palette.source_index, index)
                self.assertEqual(State().data["last"]["source_index"], index)

        reset_environment()
        clamped = Config(
            engine="builtin",
            scheme="tonal-spot",
            mode="light",
            seed="auto",
            source_index=99,
            apply_flatpak=False,
        ).validate()
        self.assertEqual(clamped.source_index, 7)
        result = Engine().apply(config=clamped, save=True)
        self.assertTrue(result.ok)
        self.assertEqual(result.palette.source_index, len(reference.source_colors) - 1)
        self.assertEqual(result.palette.seed, reference.source_colors[-1])

        # Explicit wallpaper path overrides GNOME's current wallpaper.
        reset_environment()
        default_result = Engine().apply(
            config=Config(
                engine="builtin", scheme="tonal-spot", mode="light", seed="auto",
                apply_flatpak=False,
            ),
            dry_run=True,
        )
        alt_config = Config(
            engine="builtin",
            scheme="tonal-spot",
            mode="light",
            seed="auto",
            wallpaper=str(WALLPAPER_ALT),
            apply_flatpak=False,
        )
        alt_result = Engine().apply(config=alt_config, save=True)
        self.assert_full_apply(alt_result, alt_config, "light", expected_engine="builtin")
        self.assertNotEqual(alt_result.palette.seed, default_result.palette.seed)
        self.assertNotEqual(alt_result.palette.source_colors, default_result.palette.source_colors)
        self.assertEqual(alt_result.palette.seed, alt_result.palette.source_colors[0])

        # Invalid seeds and indexes are sanitised by Config.validate().
        self.assertEqual(Config(seed="not-a-color").validate().seed, "auto")
        self.assertEqual(Config(seed="#ABCDEF").validate().seed, "#abcdef")
        self.assertEqual(Config(contrast=5).validate().contrast, 1.0)
        self.assertEqual(Config(contrast=-5).validate().contrast, -1.0)
        self.assertEqual(Config(source_index=-3).validate().source_index, 0)

    def test_contrast_option(self) -> None:
        self.assertEqual(Config(contrast=0.25).validate().contrast, 0.25)
        matugen = MatugenEngine()
        if not matugen.available:
            self.skipTest("matugen binary is not available")
        palettes = [
            matugen.generate(seed="#3584e4", scheme="tonal-spot", mode="dark", contrast=value)
            for value in (-0.4, 0.0, 0.4)
        ]
        self.assertNotEqual(palettes[0].dark, palettes[1].dark)
        self.assertNotEqual(palettes[1].dark, palettes[2].dark)

        reset_environment()
        config = Config(
            engine="matugen",
            scheme="tonal-spot",
            mode="dark",
            seed="#3584e4",
            contrast=0.3,
            apply_flatpak=False,
        )
        result = Engine().apply(config=config, save=True)
        self.assert_full_apply(result, config, "dark", expected_engine="matugen")
        self.assertEqual(load_config().contrast, 0.3)
        self.assertIn(result.palette.dark["primary"], gtk_css.GTK4_CSS.read_text(encoding="utf-8"))
        self.assertIn(result.palette.dark["primary"], shell_theme.css_path().read_text(encoding="utf-8"))

    def test_modern_gtk3_toggle(self) -> None:
        config = Config(
            engine="builtin",
            scheme="tonal-spot",
            mode="dark",
            seed="#3584e4",
            modern_gtk3=True,
            apply_flatpak=False,
        )
        result = Engine().apply(config=config, save=True)
        self.assert_full_apply(result, config, "dark", expected_engine="builtin")
        self.assertIn("headerbar, .titlebar", gtk_css.GTK3_CSS.read_text(encoding="utf-8"))
        self.assertIn("headerbar, .titlebar", gtk_css.GTK3_DARK_CSS.read_text(encoding="utf-8"))
        with_tweaks = gtk_css.GTK3_CSS.read_text(encoding="utf-8")

        config.modern_gtk3 = False
        result = Engine().apply(config=config, save=True)
        self.assert_full_apply(result, config, "dark", expected_engine="builtin")
        plain = gtk_css.GTK3_CSS.read_text(encoding="utf-8")
        self.assertNotIn("headerbar, .titlebar", plain)
        self.assertNotIn("headerbar, .titlebar", gtk_css.GTK3_DARK_CSS.read_text(encoding="utf-8"))
        self.assertIn("@define-color theme_bg_color", plain)
        # Defined colors are unchanged, only the optional tweak block is gone.
        color_lines = [line for line in with_tweaks.splitlines() if line.startswith("@define-color")]
        for line in color_lines:
            self.assertIn(line, plain)
        report = {item.key: item for item in result.reports}["gtk3"]
        self.assertNotIn("modern tweaks", report.detail)

        config.modern_gtk3 = True
        Engine().apply(config=config, save=True)
        self.assertIn("headerbar, .titlebar", gtk_css.GTK3_CSS.read_text(encoding="utf-8"))


class OptionsE2ETests(_E2EBase):
    TOGGLES = (
        "apply_gtk4",
        "apply_gtk3",
        "modern_gtk3",
        "apply_ptyxis",
        "apply_zed",
        "apply_vscode",
        "apply_firefox",
        "apply_qt",
        "apply_flatpak",
        "apply_shell",
        "sync_accent",
        "auto_apply",
    )

    def _base_config(self, **overrides) -> Config:
        values = dict(
            engine="builtin",
            scheme="expressive",
            mode="dark",
            seed="#ff5500",
            apply_gtk4=True,
            apply_gtk3=True,
            modern_gtk3=True,
            apply_ptyxis=True,
            apply_zed=True,
            apply_vscode=True,
            apply_firefox=True,
            apply_qt=True,
            apply_flatpak=True,
            apply_shell=True,
            sync_accent=True,
            auto_apply=True,
        )
        values.update(overrides)
        return Config(**values)

    def test_every_toggle_can_be_disabled_and_reenabled(self) -> None:
        for toggle in self.TOGGLES:
            with self.subTest(toggle=toggle):
                reset_environment()
                self.systemd_update.reset_mock()
                self._seed_shell_originals()
                gsettings.set_string(backends.GTK_SCHEMA, "accent-color", "red")
                with self.fake_flatpak() as fake:
                    config = self._base_config()
                    first = Engine().apply(config=config, save=True)
                    self.assertTrue(
                        first.ok, [(r.key, r.status, r.detail) for r in first.reports]
                    )
                    self.assertTrue(shell_theme.css_path().is_file())
                    self.assertEqual(self._user_theme_name(), shell_theme.SHELL_THEME_NAME)
                    self.assertEqual(
                        gsettings.get_string(backends.GTK_SCHEMA, "accent-color"),
                        colors.nearest_accent("#ff5500"),
                    )

                    setattr(config, toggle, False)
                    disabled = Engine().apply(config=config, save=True)
                    self.assertTrue(disabled.ok)
                    report = {item.key: item for item in disabled.reports}
                    self.assertEqual(load_config().auto_apply, toggle != "auto_apply")

                    if toggle == "apply_gtk4":
                        self.assertEqual(report["gtk4"].status, "skipped")
                        for path in gtk_css.gtk4_targets():
                            self.assertFalse(path.exists())
                        for path in gtk_css.gtk3_targets():
                            self.assertTrue(gtk_css.has_css_block(path))
                    elif toggle == "apply_gtk3":
                        self.assertEqual(report["gtk3"].status, "skipped")
                        for path in gtk_css.gtk3_targets():
                            self.assertFalse(path.exists())
                        for path in gtk_css.gtk4_targets():
                            self.assertTrue(gtk_css.has_css_block(path))
                        self.assertEqual(
                            gsettings.get_string(backends.GTK_SCHEMA, "gtk-theme"), "Adwaita"
                        )
                    elif toggle == "modern_gtk3":
                        self.assertEqual(report["gtk3"].status, "applied")
                        self.assertNotIn("modern tweaks", report["gtk3"].detail)
                        for path in gtk_css.gtk3_targets():
                            text = path.read_text(encoding="utf-8")
                            self.assertTrue(gtk_css.has_css_block(path))
                            self.assertNotIn("headerbar, .titlebar", text)
                    elif toggle == "apply_ptyxis":
                        self.assertEqual(report["ptyxis"].status, "skipped")
                        self.assertIn("removed", report["ptyxis"].detail.lower())
                        self.assertFalse(ptyxis.palette_path().exists())
                    elif toggle == "apply_zed":
                        self.assertEqual(report["zed"].status, "skipped")
                        self.assertIn("removed", report["zed"].detail.lower())
                        self.assertFalse(zed.theme_path().exists())
                        self.assertFalse(zed.settings_path().exists())
                    elif toggle == "apply_vscode":
                        self.assertEqual(report["vscode"].status, "skipped")
                        self.assertIn("removed", report["vscode"].detail.lower())
                        for target in vscode.targets():
                            self.assertFalse(target.settings.exists())
                            self.assertFalse(
                                (target.extensions / vscode.THEME_DIR_NAME).exists()
                            )
                    elif toggle == "apply_firefox":
                        self.assertEqual(report["firefox"].status, "skipped")
                        self.assertIn("removed", report["firefox"].detail.lower())
                        profile = firefox.profiles()[0]
                        self.assertFalse((profile / "chrome" / firefox.CHROME_STYLESHEET).exists())
                        self.assertFalse((profile / "chrome" / firefox.NEWTAB_STYLESHEET).exists())
                        self.assertFalse((profile / "chrome" / "userChrome.css").exists())
                        self.assertFalse((profile / "chrome" / "userContent.css").exists())
                        self.assertFalse((profile / "user.js").exists())
                    elif toggle == "apply_qt":
                        self.assertEqual(report["qt"].status, "skipped")
                        self.assertFalse(backends.QT_ENV_FILE.exists())
                        self.assertEqual(
                            self.systemd_update.call_args,
                            mock.call({"QT_QPA_PLATFORMTHEME": None}),
                        )
                    elif toggle == "apply_flatpak":
                        self.assertEqual(report["flatpak"].status, "skipped")
                        self.assertEqual(fake.filesystems, ["home"])
                        self.assertEqual(
                            fake.env, {"QT_QPA_PLATFORMTHEME": "gtk2", "KEEP": "me"}
                        )
                    elif toggle == "apply_shell":
                        self.assertEqual(report["shell"].status, "skipped")
                        self.assertIn("theme removed", report["shell"].detail)
                        self.assertFalse(shell_theme.css_path().exists())
                        self.assertFalse(shell_theme.theme_root().exists())
                        self.assertFalse(shell_extension.extension_dir().exists())
                        self.assertEqual(self._user_theme_name(), "OriginalTheme")
                        self.assertEqual(
                            gsettings.get_strv(backends.SHELL_SCHEMA, "enabled-extensions", []),
                            ["dash-to-dock@example.com"],
                        )
                        self.assertEqual(
                            gsettings.get_strv(backends.SHELL_SCHEMA, "disabled-extensions", []),
                            [USER_THEME_EXTENSION, "other@example.com"],
                        )
                    elif toggle == "sync_accent":
                        self.assertEqual(report["accent"].status, "skipped")
                        self.assertEqual(
                            gsettings.get_string(backends.GTK_SCHEMA, "accent-color"), "red"
                        )
                        self.assertNotIn("accent-color", State().data["original"])
                    elif toggle == "auto_apply":
                        # auto_apply does not block a manual apply; it only gates the watcher.
                        self.assertEqual(report["shell"].status, "applied")
                        self.assertTrue(load_config().auto_apply is False)

                    # Re-enable the toggle and confirm the artifact comes back.
                    setattr(config, toggle, True)
                    enabled = Engine().apply(config=config, save=True)
                    self.assertTrue(
                        enabled.ok, [(r.key, r.status, r.detail) for r in enabled.reports]
                    )
                    self.assertTrue(load_config().auto_apply)
                    self.assertTrue(shell_theme.css_path().is_file())
                    self.assertEqual(self._user_theme_name(), shell_theme.SHELL_THEME_NAME)
                    self.assertEqual(
                        gsettings.get_string(backends.GTK_SCHEMA, "accent-color"),
                        colors.nearest_accent("#ff5500"),
                    )
                    if toggle in ("apply_gtk4",):
                        for path in gtk_css.gtk4_targets():
                            self.assertTrue(gtk_css.has_css_block(path))
                    if toggle in ("apply_gtk3", "modern_gtk3"):
                        self.assertIn(
                            "headerbar, .titlebar", gtk_css.GTK3_CSS.read_text(encoding="utf-8")
                        )
                        self.assertEqual(
                            gsettings.get_string(backends.GTK_SCHEMA, "gtk-theme"),
                            backends.choose_gtk3_theme("Adwaita", "dark"),
                        )
                    if toggle == "apply_ptyxis":
                        self.assertTrue(ptyxis.palette_path().is_file())
                    if toggle == "apply_zed":
                        self.assertTrue(zed.theme_path().is_file())
                        self.assertTrue(zed.settings_path().is_file())
                    if toggle == "apply_vscode":
                        for target in vscode.targets():
                            self.assertTrue(target.settings.is_file())
                            self.assertTrue(
                                (target.extensions / vscode.THEME_DIR_NAME / "package.json").is_file()
                            )
                    if toggle == "apply_firefox":
                        profile = firefox.profiles()[0]
                        self.assertTrue((profile / "chrome" / firefox.CHROME_STYLESHEET).is_file())
                        self.assertTrue((profile / "chrome" / "userChrome.css").is_file())
                        self.assertTrue((profile / "user.js").is_file())
                    if toggle == "apply_qt":
                        self.assertIn(
                            "QT_QPA_PLATFORMTHEME=gtk3",
                            backends.QT_ENV_FILE.read_text(encoding="utf-8"),
                        )
                    if toggle == "apply_flatpak":
                        self.assertIn("xdg-config/gtk-4.0", fake.filesystems)
                        self.assertEqual(fake.env.get("QT_QPA_PLATFORMTHEME"), "gtk3")
                    if toggle == "apply_shell":
                        self.assertTrue((shell_extension.extension_dir() / "extension.js").is_file())
                        enabled_now = gsettings.get_strv(
                            backends.SHELL_SCHEMA, "enabled-extensions", []
                        )
                        self.assertIn(shell_extension.EXTENSION_UUID, enabled_now)
                        self.assertIn(USER_THEME_EXTENSION, enabled_now)
                        self.assertFalse(
                            USER_THEME_EXTENSION
                            in gsettings.get_strv(
                                backends.SHELL_SCHEMA, "disabled-extensions", []
                            )
                        )

    def test_dry_run_with_all_options_changes_nothing(self) -> None:
        reset_environment()
        self._seed_shell_originals()
        gsettings.set_string(backends.GTK_SCHEMA, "accent-color", "red")
        with self.fake_flatpak() as fake:
            config = self._base_config(mode="dark", seed="#e62d42")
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
                    "accent-folders": "applied",
                    "gdm": "skipped",
                    "accent": "applied",
                },
            )
            for report in result.reports:
                if report.key == "gdm":
                    self.assertEqual(report.status, "skipped")
                    continue
                self.assertEqual(report.status, "applied")
                self.assertIn("(dry run)", report.detail, report.key)
            self.assertEqual(fake.calls, [])
            for path in gtk_css.gtk4_targets() + gtk_css.gtk3_targets():
                self.assertFalse(path.exists(), path)
            self.assertFalse(ptyxis.palette_path().exists())
            self.assertFalse(zed.theme_path().exists())
            self.assertFalse(zed.settings_path().exists())
            for target in vscode.targets():
                self.assertFalse(target.settings.exists())
                self.assertFalse((target.extensions / vscode.THEME_DIR_NAME).exists())
            for profile in firefox.profiles():
                self.assertFalse((profile / "chrome" / firefox.CHROME_STYLESHEET).exists())
                self.assertFalse((profile / "chrome" / "userChrome.css").exists())
                self.assertFalse((profile / "user.js").exists())
            self.assertFalse(backends.QT_ENV_FILE.exists())
            self.assertFalse(shell_theme.css_path().exists())
            self.assertFalse(shell_theme.theme_root().exists())
            self.assertFalse(shell_extension.extension_dir().exists())
            self.assertFalse(paths.STATE_FILE.exists())
            self.assertFalse(paths.CONFIG_FILE.exists())
            self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "color-scheme"), "default")
            self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "accent-color"), "red")
            self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "gtk-theme"), "Adwaita")
            self.assertEqual(self._user_theme_name(), "OriginalTheme")
            self.assertEqual(
                gsettings.get_strv(backends.SHELL_SCHEMA, "enabled-extensions", []),
                ["dash-to-dock@example.com"],
            )
            self.assertEqual(
                gsettings.get_strv(backends.SHELL_SCHEMA, "disabled-extensions", []),
                [USER_THEME_EXTENSION, "other@example.com"],
            )
            self.assertFalse(self.systemd_update.called)

    def test_reset_restores_every_original_after_all_options(self) -> None:
        reset_environment()
        user_gtk4 = "/* user gtk4 */\nwindow { color: pink; }\n"
        user_gtk3 = "/* user gtk3 */\nbutton { padding: 2px; }\n"
        user_env = "# user env\nMY_VAR=1\n"
        vscode_target = vscode.targets()[0]
        user_vscode = (
            "// user VS Code settings\n"
            "{\n"
            "  // Keep this comment.\n"
            "  \"editor.fontSize\": 15,\n"
            "  \"workbench.colorTheme\": \"Default Dark Modern\",\n"
            "}\n"
        )
        firefox_profile = firefox.profiles()[0]
        firefox_chrome = firefox_profile / "chrome"
        user_chrome = "/* user chrome */\n#nav-bar { color: red; }\n"
        user_content = "/* user content */\nbody { color: blue; }\n"
        user_js = "// user prefs\nuser_pref(\"browser.startup.page\", 3);\n"
        for path, content in (
            (gtk_css.GTK4_CSS, user_gtk4),
            (gtk_css.GTK3_CSS, user_gtk3),
            (backends.QT_ENV_FILE, user_env),
            (vscode_target.settings, user_vscode),
            (firefox_chrome / "userChrome.css", user_chrome),
            (firefox_chrome / "userContent.css", user_content),
            (firefox_profile / "user.js", user_js),
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        self._seed_shell_originals()
        gsettings.set_string(backends.GTK_SCHEMA, "accent-color", "red")
        gsettings.set_string(backends.GTK_SCHEMA, "color-scheme", "prefer-light")
        with self.fake_flatpak() as fake:
            config = self._base_config()
            applied = Engine().apply(config=config, save=True)
            self.assertTrue(applied.ok, [(r.key, r.status, r.detail) for r in applied.reports])
            self.assertNotEqual(gtk_css.GTK4_CSS.read_text(encoding="utf-8"), user_gtk4)
            self.assertEqual(fake.filesystems, ["home", "xdg-config/gtk-3.0", "xdg-config/gtk-4.0"])
            self.assertEqual(fake.env.get("QT_QPA_PLATFORMTHEME"), "gtk3")

            reset = Engine().reset()
            self.assertTrue(reset.ok, [(r.key, r.status, r.detail) for r in reset.reports])
            self.assertEqual(gtk_css.GTK4_CSS.read_text(encoding="utf-8"), user_gtk4)
            self.assertEqual(gtk_css.GTK3_CSS.read_text(encoding="utf-8"), user_gtk3)
            self.assertEqual(backends.QT_ENV_FILE.read_text(encoding="utf-8"), user_env)
            self.assertFalse(ptyxis.palette_path().exists())
            self.assertFalse(zed.theme_path().exists())
            self.assertFalse(zed.settings_path().exists())
            self.assertEqual(
                vscode_target.settings.read_text(encoding="utf-8"), user_vscode
            )
            self.assertFalse(
                (vscode_target.extensions / vscode.THEME_DIR_NAME).exists()
            )
            self.assertEqual(
                (firefox_chrome / "userChrome.css").read_text(encoding="utf-8"),
                user_chrome,
            )
            self.assertEqual(
                (firefox_chrome / "userContent.css").read_text(encoding="utf-8"),
                user_content,
            )
            self.assertEqual(
                (firefox_profile / "user.js").read_text(encoding="utf-8"),
                user_js,
            )
            self.assertFalse((firefox_chrome / firefox.CHROME_STYLESHEET).exists())
            self.assertFalse((firefox_chrome / firefox.NEWTAB_STYLESHEET).exists())
            for path in (gtk_css.GTK4_DARK_CSS, gtk_css.GTK3_DARK_CSS):
                self.assertFalse(path.exists(), path)
            self.assertFalse(shell_theme.css_path().exists())
            self.assertFalse(shell_theme.theme_root().exists())
            self.assertFalse(shell_extension.extension_dir().exists())
            self.assertEqual(self._user_theme_name(), "OriginalTheme")
            self.assertEqual(
                gsettings.get_strv(backends.SHELL_SCHEMA, "enabled-extensions", []),
                ["dash-to-dock@example.com"],
            )
            self.assertEqual(
                gsettings.get_strv(backends.SHELL_SCHEMA, "disabled-extensions", []),
                [USER_THEME_EXTENSION, "other@example.com"],
            )
            self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "accent-color"), "red")
            self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "color-scheme"), "prefer-light")
            self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "gtk-theme"), "Adwaita")
            self.assertEqual(fake.filesystems, ["home"])
            self.assertEqual(fake.env, {"QT_QPA_PLATFORMTHEME": "gtk2", "KEEP": "me"})
            self.assertEqual(
                self.systemd_update.call_args, mock.call({"QT_QPA_PLATFORMTHEME": None})
            )
            state = State()
            self.assertEqual(state.data["original"], {})
            self.assertEqual(state.data["files"], {})
            self.assertEqual(state.data["qt"], {})
            self.assertEqual(state.data["flatpak"], {})
            self.assertTrue(state.data["last"]["reset"])
            saved = load_config()
            self.assertEqual(saved.scheme, "expressive")
            self.assertEqual(saved.seed, "#ff5500")
            self.assertTrue(saved.apply_flatpak)

    def test_daemon_reapplies_on_system_changes_and_respects_auto_apply(self) -> None:
        # Custom seed: a system dark-mode flip is picked up on the next apply.
        reset_environment()
        save_config(
            Config(
                engine="builtin",
                scheme="tonal-spot",
                mode="auto",
                seed="#3584e4",
                apply_flatpak=False,
            )
        )
        first = watcher.apply_now("startup")
        self.assertTrue(first.ok)
        self.assertEqual(first.mode, "light")
        self.assertTrue(shell_theme.css_path().is_file())
        self.assertIn("#3584e4", json.dumps(State().data["last"]))

        gsettings.set_string(backends.GTK_SCHEMA, "color-scheme", "prefer-dark")
        second = watcher.apply_now("system light/dark mode changed")
        self.assertTrue(second.ok)
        self.assertEqual(second.mode, "dark")
        shell_css = shell_theme.css_path().read_text(encoding="utf-8")
        self.assertIn(second.palette.dark["primary"], shell_css)
        self.assertEqual(State().data["last"]["mode"], "dark")
        log_text = (paths.STATE_DIR / "monet-gnome.log").read_text(encoding="utf-8")
        self.assertIn("applied Tonal spot / dark", log_text)

        # Wallpaper seed: changing picture-uri and source_index updates the theme.
        reset_environment()
        save_config(
            Config(
                engine="builtin",
                scheme="tonal-spot",
                mode="light",
                seed="auto",
                source_index=0,
                apply_flatpak=False,
            )
        )
        before = watcher.apply_now("startup")
        self.assertTrue(before.ok)
        self.assertEqual(before.palette.source_colors[0], before.palette.seed)
        self.assertIn(before.palette.light["primary"], gtk_css.GTK4_CSS.read_text(encoding="utf-8"))

        gsettings.set_string(BACKGROUND_SCHEMA, "picture-uri", WALLPAPER_ALT.as_uri())
        gsettings.set_string(
            BACKGROUND_SCHEMA, "picture-uri-dark", WALLPAPER_ALT.as_uri()
        )
        after = watcher.apply_now("wallpaper setting changed")
        self.assertTrue(after.ok)
        self.assertNotEqual(after.palette.seed, before.palette.seed)
        self.assertIn(after.palette.light["primary"], gtk_css.GTK4_CSS.read_text(encoding="utf-8"))
        self.assertIn(after.palette.light["primary"], shell_theme.css_path().read_text(encoding="utf-8"))

        update_config(source_index=1)
        indexed = watcher.apply_now("configuration changed")
        self.assertTrue(indexed.ok)
        self.assertEqual(indexed.palette.source_index, 1)
        self.assertEqual(indexed.palette.seed, indexed.palette.source_colors[1])

        # auto_apply=False makes the debounced watcher callback a no-op.
        update_config(auto_apply=False)
        instance = watcher.Watcher(log_changes=False)
        instance._pending_reason = "configuration changed"
        instance._refresh_wallpaper_monitor = lambda: None  # type: ignore[method-assign]
        with mock.patch.object(watcher, "apply_now") as apply_mock:
            self.assertEqual(instance._run_pending(), False)
            apply_mock.assert_not_called()
        update_config(auto_apply=True)
        with mock.patch.object(watcher, "apply_now") as apply_mock:
            self.assertEqual(instance._run_pending(), False)
            apply_mock.assert_called_once_with("configuration changed")

    def test_cli_apply_and_reset_with_all_flags(self) -> None:
        reset_environment()
        self._seed_shell_originals()

        def invoke(*argv: str) -> tuple[int, str, str]:
            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = cli.main(list(argv))
            return code, stdout.getvalue(), stderr.getvalue()

        code, out, err = invoke(
            "apply",
            "--engine", "builtin",
            "--scheme", "fruit-salad",
            "--mode", "dark",
            "--seed", "#e62d42",
            "--source-index", "4",
            "--contrast", "0.15",
            "--wallpaper", str(WALLPAPER_ALT),
            "--no-apply-flatpak",
            "--no-modern-gtk3",
            "--apply-shell",
            "--sync-accent",
            "--auto-apply",
            "--no-apply-qt",
            "--json",
        )
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertTrue(data["ok"])
        self.assertEqual(data["mode"], "dark")
        self.assertEqual(data["palette"]["scheme"], "fruit-salad")
        self.assertEqual(data["palette"]["engine"], "builtin")
        self.assertEqual(data["palette"]["seed"], "#e62d42")
        statuses = {item["key"]: item["status"] for item in data["backends"]}
        self.assertEqual(statuses["gtk4"], "applied")
        self.assertEqual(statuses["gtk3"], "applied")
        self.assertEqual(statuses["shell"], "applied")
        self.assertEqual(statuses["accent"], "applied")
        self.assertEqual(statuses["qt"], "skipped")
        self.assertEqual(statuses["flatpak"], "skipped")

        saved = load_config()
        self.assertEqual(saved.scheme, "fruit-salad")
        self.assertEqual(saved.mode, "dark")
        self.assertEqual(saved.engine, "builtin")
        self.assertEqual(saved.seed, "#e62d42")
        self.assertEqual(saved.source_index, 4)
        self.assertAlmostEqual(saved.contrast, 0.15)
        self.assertEqual(saved.wallpaper, str(WALLPAPER_ALT.resolve()))
        self.assertFalse(saved.apply_qt)
        self.assertFalse(saved.modern_gtk3)
        self.assertFalse(saved.apply_flatpak)
        self.assertTrue(saved.apply_shell)
        self.assertTrue(saved.sync_accent)
        self.assertTrue(saved.auto_apply)
        self.assertTrue(gtk_css.GTK4_CSS.is_file())
        self.assertTrue(gtk_css.GTK3_CSS.is_file())
        self.assertNotIn("headerbar, .titlebar", gtk_css.GTK3_CSS.read_text(encoding="utf-8"))
        self.assertFalse(backends.QT_ENV_FILE.exists())
        self.assertTrue(shell_theme.css_path().is_file())
        self.assertTrue((shell_extension.extension_dir() / "extension.js").is_file())
        self.assertEqual(self._user_theme_name(), shell_theme.SHELL_THEME_NAME)
        self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "color-scheme"), "prefer-dark")
        self.assertEqual(
            gsettings.get_string(backends.GTK_SCHEMA, "accent-color"),
            colors.nearest_accent("#e62d42"),
        )

        code, out, err = invoke("reset", "--json")
        self.assertEqual(code, 0, err)
        reset = json.loads(out)
        self.assertTrue(reset["ok"])
        for path in gtk_css.gtk4_targets() + gtk_css.gtk3_targets():
            self.assertFalse(path.exists(), path)
        self.assertFalse(shell_theme.css_path().exists())
        self.assertFalse(shell_extension.extension_dir().exists())
        self.assertEqual(self._user_theme_name(), "OriginalTheme")
        self.assertEqual(
            gsettings.get_strv(backends.SHELL_SCHEMA, "enabled-extensions", []),
            ["dash-to-dock@example.com"],
        )
        self.assertEqual(gsettings.get_string(backends.GTK_SCHEMA, "color-scheme"), "default")
        # Preferences survive a reset.
        self.assertEqual(load_config().scheme, "fruit-salad")


if __name__ == "__main__":
    unittest.main()
