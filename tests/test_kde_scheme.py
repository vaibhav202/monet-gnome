"""Tests for the generated KDE color scheme used by Qt/Kirigami apps."""

from __future__ import annotations

import unittest
from unittest import mock

from tests.common import patch_user_systemd, reset_environment
from monet_gnome import backends, colors, kde_scheme
from monet_gnome.config import Config
from monet_gnome.palette import build_builtin_palette
from monet_gnome.state import State
from monet_gnome.theme_document import ThemeDocument


def _sections(text: str) -> dict[str, dict[str, str]]:
    sections: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            current = sections.setdefault(stripped[1:-1], {})
        elif current is not None and "=" in stripped and not stripped.startswith("#"):
            key, value = stripped.split("=", 1)
            current[key] = value
    return sections


def _rgb_hex(value: str) -> str:
    red, green, blue = (int(part) for part in value.split(","))
    return colors.rgb_to_hex(red, green, blue)


class KdeSchemeRenderTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.palette = build_builtin_palette("#0859b5", "vibrant")
        self.document = ThemeDocument.from_palette(self.palette)

    def test_render_scheme_maps_mode_roles(self) -> None:
        for mode in ("light", "dark"):
            with self.subTest(mode=mode):
                theme = self.document.mode(mode)
                ui = theme.ui
                sections = _sections(kde_scheme.render_scheme(self.document, mode))
                for name in (
                    "Colors:Window",
                    "Colors:View",
                    "Colors:Button",
                    "Colors:Selection",
                    "Colors:Tooltip",
                    "Colors:Header",
                    "Colors:Header][Inactive",
                    "Colors:Complementary",
                ):
                    self.assertIn(name, sections)
                window = sections["Colors:Window"]
                self.assertEqual(
                    _rgb_hex(window["BackgroundNormal"]),
                    ui["surface_low"] if mode == "dark" else ui["surface"],
                )
                self.assertEqual(_rgb_hex(window["ForegroundNormal"]), ui["on_surface"])
                self.assertEqual(_rgb_hex(window["ForegroundInactive"]), ui["on_surface_variant"])
                self.assertEqual(_rgb_hex(window["ForegroundActive"]), ui["accent"])
                self.assertEqual(_rgb_hex(window["ForegroundNegative"]), ui["error"])
                self.assertEqual(_rgb_hex(window["ForegroundNeutral"]), ui["warning"])
                self.assertEqual(_rgb_hex(window["ForegroundPositive"]), ui["success"])
                self.assertEqual(_rgb_hex(window["DecorationFocus"]), ui["accent"])

                button = sections["Colors:Button"]
                self.assertEqual(_rgb_hex(button["BackgroundNormal"]), ui["surface_container"])
                selection = sections["Colors:Selection"]
                self.assertEqual(_rgb_hex(selection["BackgroundNormal"]), ui["accent"])
                self.assertEqual(_rgb_hex(selection["ForegroundNormal"]), ui["on_accent"])
                self.assertEqual(_rgb_hex(selection["ForegroundActive"]), ui["on_accent"])
                view = sections["Colors:View"]
                self.assertEqual(
                    _rgb_hex(view["BackgroundNormal"]),
                    ui["surface_low"] if mode == "dark" else ui["surface_lowest"],
                )
                general = sections["General"]
                self.assertEqual(general["ColorScheme"], kde_scheme.SCHEME_ID)
                self.assertEqual(general["Name"], kde_scheme.SCHEME_NAME)

    def test_render_scheme_foregrounds_stay_readable(self) -> None:
        for mode in ("light", "dark"):
            with self.subTest(mode=mode):
                sections = _sections(kde_scheme.render_scheme(self.document, mode))
                for name in (
                    "Colors:Window",
                    "Colors:View",
                    "Colors:Button",
                    "Colors:Selection",
                    "Colors:Tooltip",
                    "Colors:Header",
                    "Colors:Complementary",
                ):
                    group = sections[name]
                    background = _rgb_hex(group["BackgroundNormal"])
                    for key in (
                        "ForegroundNormal",
                        "ForegroundActive",
                        "ForegroundLink",
                        "ForegroundNegative",
                        "ForegroundNeutral",
                        "ForegroundPositive",
                    ):
                        foreground = _rgb_hex(group[key])
                        ratio = colors.contrast_ratio(foreground, background)
                        self.assertGreaterEqual(
                            ratio, 4.5, f"{mode} {name} {key}: {ratio:.2f}"
                        )

    def test_render_scheme_has_no_breeze_literals(self) -> None:
        for mode in ("light", "dark"):
            text = kde_scheme.render_scheme(self.document, mode)
            self.assertNotIn("61,174,233", text)
            self.assertNotIn("35,38,41", text)
            self.assertTrue(text.startswith("# Generated by Monet GNOME"))


class KdeGlobalsUpdateTests(unittest.TestCase):
    def test_creates_section_when_missing(self) -> None:
        out = kde_scheme.update_kdeglobals("")
        self.assertEqual(out, "[UiSettings]\nColorScheme=Monet\n")
        out = kde_scheme.update_kdeglobals("[General]\nfoo=bar\n")
        self.assertIn("foo=bar", out)
        self.assertTrue(out.endswith("[UiSettings]\nColorScheme=Monet\n"))

    def test_preserves_comments_and_other_keys(self) -> None:
        original = (
            "# my KDE settings\n"
            "[General]\n"
            "ColorScheme=Custom\n"
            "foo=bar\n"
            "\n"
            "[UiSettings]\n"
            "ColorScheme=BreezeDark\n"
            "ShowIconsInMenu=true\n"
            "\n"
            "[Icons]\n"
            "Theme=Adwaita\n"
        )
        out = kde_scheme.update_kdeglobals(original)
        self.assertIn("# my KDE settings", out)
        self.assertIn("[General]\nColorScheme=Custom", out)
        self.assertIn("ShowIconsInMenu=true", out)
        self.assertIn("[Icons]\nTheme=Adwaita", out)
        sections = _sections(out)
        self.assertEqual(sections["UiSettings"]["ColorScheme"], "Monet")
        self.assertEqual(sections["General"]["ColorScheme"], "Custom")
        self.assertEqual(out.count("ColorScheme=Monet"), 1)

    def test_deduplicates_existing_ui_scheme_keys(self) -> None:
        original = "[UiSettings]\nColorScheme=One\nColorScheme=Two\nfoo=bar\n"
        out = kde_scheme.update_kdeglobals(original)
        self.assertEqual(out.count("ColorScheme="), 1)
        self.assertIn("ColorScheme=Monet", out)
        self.assertIn("foo=bar", out)


class KdeSchemeBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.palette = build_builtin_palette("#a2c630", "tonal-spot")
        self.systemd_env, self.systemd_update = patch_user_systemd(self)
        self.info = {
            "platform_plugins": ["/usr/lib/qt6/plugins/platformthemes/libqgtk3.so"],
            "adwaita_plugins": [],
            "versions": ["Qt6"],
        }

    def test_qt_backend_installs_and_restores_kde_scheme(self) -> None:
        globals_path = kde_scheme.kdeglobals_path()
        scheme_path = kde_scheme.scheme_path()
        globals_path.parent.mkdir(parents=True, exist_ok=True)
        user_globals = (
            "# keep me\n[General]\nfoo=bar\n\n[UiSettings]\n"
            "ColorScheme=BreezeDark\nOther=1\n"
        )
        globals_path.write_text(user_globals, encoding="utf-8")
        state = State()
        context = backends.ApplyContext(
            palette=self.palette,
            mode="dark",
            config=Config(apply_qt=True),
            state=state,
        )
        with mock.patch.object(backends, "qt_plugin_info", return_value=self.info):
            report = backends.QtBackend().apply(context)
            self.assertEqual(report.status, "applied", report.detail)
            self.assertTrue(scheme_path.is_file())
            globals_text = globals_path.read_text(encoding="utf-8")
            self.assertIn("ColorScheme=Monet", globals_text)
            self.assertIn("Other=1", globals_text)
            self.assertIn("# keep me", globals_text)
            self.assertIn("ColorScheme=Monet", scheme_path.read_text(encoding="utf-8"))
            saved = State()
            self.assertIn(str(scheme_path), saved.data["files"])
            self.assertIn(str(globals_path), saved.data["files"])

            # Light mode rewrites the same scheme with the light mode roles.
            light_context = backends.ApplyContext(
                palette=self.palette,
                mode="light",
                config=Config(apply_qt=True),
                state=saved,
            )
            backends.QtBackend().apply(light_context)
            light_ui = ThemeDocument.from_palette(self.palette).mode("light").ui
            scheme = _sections(scheme_path.read_text(encoding="utf-8"))
            self.assertEqual(
                _rgb_hex(scheme["Colors:Window"]["BackgroundNormal"]), light_ui["surface"]
            )

            reset = backends.QtBackend().reset(State())
            self.assertEqual(reset.status, "applied")
            self.assertEqual(globals_path.read_text(encoding="utf-8"), user_globals)
            self.assertFalse(scheme_path.exists())
            self.assertNotIn(str(scheme_path), State().data["files"])

    def test_disabling_qt_removes_kde_scheme(self) -> None:
        state = State()
        context = backends.ApplyContext(
            palette=self.palette,
            mode="dark",
            config=Config(apply_qt=True),
            state=state,
        )
        with mock.patch.object(backends, "qt_plugin_info", return_value=self.info):
            backends.QtBackend().apply(context)
            self.assertTrue(kde_scheme.scheme_path().is_file())
            disabled = backends.ApplyContext(
                palette=self.palette,
                mode="dark",
                config=Config(apply_qt=False),
                state=State(),
            )
            report = backends.QtBackend().apply(disabled)
            self.assertEqual(report.status, "skipped")
            self.assertIn("removed", report.detail)
            self.assertFalse(kde_scheme.scheme_path().exists())
            self.assertFalse(kde_scheme.kdeglobals_path().exists())


if __name__ == "__main__":
    unittest.main()
