"""Tests for accent-tinted default folder icons."""

from __future__ import annotations

import shutil
import unittest

from tests.common import reset_environment
from monet_gnome import colors, folder_icons, gsettings
from monet_gnome.state import State

SCHEMA = "org.gnome.desktop.interface"


class AccentFolderTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        shutil.rmtree(folder_icons.theme_dir(), ignore_errors=True)
        shutil.rmtree(folder_icons.legacy_theme_dir(), ignore_errors=True)
        self.state = State()

    def test_available_on_adwaita_systems(self) -> None:
        available, _detail = folder_icons.available()
        self.assertTrue(available)

    def test_recolor_svg_shifts_hue_and_preserves_structure(self) -> None:
        source = (
            '<svg><path fill="#438de6" d="M0 0h10v10z"/>'
            '<stop stop-color="#62a0ea"/><stop stop-color="#a4caee"/>'
            '<path fill="#888888" d="M2 2h2"/></svg>'
        )
        accent = "#e08a2d"
        _l, _c, accent_hue = colors.hex_to_oklch(accent)
        out = folder_icons.recolor_svg(source, accent)
        self.assertNotIn("#438de6", out)
        self.assertNotIn("#62a0ea", out)
        self.assertNotIn("#a4caee", out)
        # Neutrals are left alone.
        self.assertIn("#888888", out)
        # Geometry is untouched.
        self.assertIn('d="M0 0h10v10z"', out)
        for token in ("#438de6", "#62a0ea", "#a4caee"):
            self.assertNotIn(token, out)
        import re

        for hexvalue in re.findall(r"#[0-9a-f]{6}", out):
            if hexvalue == "#888888":
                continue
            _l2, _c2, hue2 = colors.hex_to_oklch(hexvalue)
            self.assertLessEqual(colors.circular_hue_distance(hue2, accent_hue), 20.0)

    def test_recolor_png_shifts_hue_but_not_neutrals(self) -> None:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf, GLib

        # 2x1 image: one saturated Adwaita blue pixel, one neutral pixel.
        pixels = bytes([53, 132, 228, 255, 40, 40, 40, 255])
        source = GdkPixbuf.Pixbuf.new_from_bytes(
            GLib.Bytes.new(pixels),
            GdkPixbuf.Colorspace.RGB,
            True,
            8,
            2,
            1,
            8,
        )
        ok, raw = source.save_to_bufferv("png", [])
        self.assertTrue(ok)
        accent = "#e08a2d"
        _l, _c, accent_hue = colors.hex_to_oklch(accent)
        tinted = folder_icons._recolor_png(bytes(raw), accent)
        self.assertIsNotNone(tinted)

        loader = GdkPixbuf.PixbufLoader.new()
        loader.write(tinted)
        loader.close()
        pixbuf = loader.get_pixbuf()
        self.assertIsNotNone(pixbuf)
        out = pixbuf.get_pixels()
        channels = pixbuf.get_n_channels()
        self.assertEqual((pixbuf.get_width(), pixbuf.get_height()), (2, 1))
        blue_pixel = tuple(out[0:3])
        neutral_pixel = tuple(out[channels:channels + 3])
        self.assertNotEqual(blue_pixel, (53, 132, 228))
        _l2, chroma2, hue2 = colors.hex_to_oklch(colors.rgb_to_hex(*blue_pixel))
        self.assertGreater(chroma2, 0.02)
        self.assertLessEqual(colors.circular_hue_distance(hue2, accent_hue), 20.0)
        self.assertEqual(neutral_pixel, (40, 40, 40))

    def test_recolor_symbolic_svg_maps_neutral_and_keeps_semantic_colors(self) -> None:
        source = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
            '<path fill="#2e3436" d="M0 0h1v1z"/>'
            '<path fill="#e01b24" d="M0 0h1v1z"/>'
            '<path fill="#ffffff" d="M0 0h1v1z"/>'
            "</svg>"
        )
        out = folder_icons.recolor_symbolic_svg(source, "#f2f2f2", "#1d1d1d")
        self.assertIn('fill="#f2f2f2"', out)
        self.assertIn('fill="#e01b24"', out)
        self.assertIn('fill="#1d1d1d"', out)
        self.assertNotIn("#2e3436", out)
        self.assertNotIn("#ffffff", out)
        unpainted = (
            '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0h1v1z"/></svg>'
        )
        self.assertIn(
            '<svg fill="#f2f2f2"',
            folder_icons.recolor_symbolic_svg(unpainted, "#f2f2f2", "#1d1d1d"),
        )

    def test_legacy_action_icons_replaced_with_modern_symbolic_versions(self) -> None:
        gsettings.set_string(SCHEMA, "icon-theme", "Adwaita")
        applied, warnings = folder_icons.apply_theme(
            self.state,
            accent_hex="#e08a2d",
            foreground_hex="#f2f2f2",
            background_hex="#1d1d1d",
        )
        self.assertTrue(applied)
        self.assertEqual(warnings, [])
        actions = folder_icons.theme_dir() / "scalable" / "actions"
        self.assertTrue((actions / "document-open.svg").is_file())
        self.assertTrue((actions / "gtk-ok.svg").is_file())
        self.assertTrue((actions / "dialog-cancel.svg").is_file())
        # Adwaita's own full-color icons and folder overrides are not shadowed.
        self.assertFalse((actions / "folder.svg").exists())
        self.assertFalse((actions / "folder-open.svg").exists())
        for name in ("document-open", "gtk-ok", "dialog-cancel"):
            text = (actions / f"{name}.svg").read_text(encoding="utf-8")
            self.assertIn("#f2f2f2", text.lower(), name)
            self.assertNotIn("#2e3436", text.lower(), name)
        index = folder_icons.index_path().read_text(encoding="utf-8")
        self.assertIn("scalable/actions", index)
        self.assertIn("[scalable/actions]", index)
        # Every non-symbolic icon name embedded in GTK3's fallback table is
        # now provided by Adwaita's full-color set or our modern fallbacks,
        # so no GNOME-classic bitmap remains reachable.  Query GTK3's
        # embedded resources in a child process so this test does not load
        # Gtk 3.0 into the shared interpreter (other tests load Gtk 4.0).
        import json
        import subprocess
        import sys

        script = (
            "import gi, json\n"
            "gi.require_version('Gtk', '3.0')\n"
            "from gi.repository import Gio, Gtk\n"
            "names = set()\n"
            "def walk(path):\n"
            "    for child in Gio.resources_enumerate_children(path, 0):\n"
            "        full = path.rstrip('/') + '/' + child.rstrip('/')\n"
            "        if child.endswith('/'):\n"
            "            walk(full)\n"
            "        else:\n"
            "            names.add(child.rsplit('.', 1)[0])\n"
            "walk('/org/gtk/libgtk/icons')\n"
            "print(json.dumps(sorted(names)))\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            check=True,
        )
        builtin = {name for name in json.loads(result.stdout) if "symbolic" not in name}
        adwaita = folder_icons._adwaita_dir()
        self.assertIsNotNone(adwaita)
        fullcolor = folder_icons._fullcolor_names(adwaita)
        sources = set(folder_icons.legacy_icon_sources(adwaita))
        self.assertTrue(builtin)
        self.assertEqual(sorted(builtin - fullcolor - sources), [])

    def test_apply_and_remove_roundtrip_inherits_previous_theme(self) -> None:
        gsettings.set_string(SCHEMA, "icon-theme", "Adwaita-dark")
        applied, warnings = folder_icons.apply_theme(self.state, accent_hex="#f3bd6e")
        self.assertTrue(applied)
        self.assertEqual(warnings, [])
        self.assertEqual(
            gsettings.get_string(SCHEMA, "icon-theme"), folder_icons.THEME_NAME
        )
        index = folder_icons.index_path().read_text(encoding="utf-8")
        self.assertIn("Inherits=Adwaita-dark,hicolor", index)
        self.assertIn("scalable/places", index)
        self.assertIn("scalable/actions", index)
        folder = folder_icons.theme_dir() / "scalable" / "places" / "folder.svg"
        self.assertTrue(folder.is_file())
        self.assertNotIn("#62a0ea", folder.read_text(encoding="utf-8"))
        # Special-place folders (Desktop/Home/...) share the blue artwork
        # and must be tinted too, or the Desktop icon stays blue.
        for name in ("user-desktop", "user-home", "folder-documents"):
            special = (
                folder_icons.theme_dir()
                / "scalable"
                / "places"
                / f"{name}.svg"
            )
            self.assertTrue(special.is_file(), name)
            self.assertNotIn("#62a0ea", special.read_text(encoding="utf-8"), name)
        # folder-bookmarks is raster-only in current Adwaita: its 16x16 PNG
        # is tinted while the absent scalable SVG is skipped, and the theme
        # index still advertises the 16x16/places directory.
        self.assertIn("16x16/places", index)
        adwaita = folder_icons._adwaita_dir()
        self.assertIsNotNone(adwaita)
        source_bookmarks = adwaita / "16x16" / "places" / "folder-bookmarks.png"
        output_bookmarks = (
            folder_icons.theme_dir() / "16x16" / "places" / "folder-bookmarks.png"
        )
        if source_bookmarks.is_file():
            self.assertTrue(output_bookmarks.is_file())
            self.assertNotEqual(
                output_bookmarks.read_bytes(), source_bookmarks.read_bytes()
            )
        else:
            self.assertFalse(output_bookmarks.exists())
        source_bookmarks_svg = (
            adwaita / "scalable" / "places" / "folder-bookmarks.svg"
        )
        self.assertEqual(
            (
                folder_icons.theme_dir()
                / "scalable"
                / "places"
                / "folder-bookmarks.svg"
            ).is_file(),
            source_bookmarks_svg.is_file(),
        )
        self.assertTrue(folder_icons.has_state(self.state))

        warnings = folder_icons.remove_theme(self.state)
        self.assertEqual(warnings, [])
        self.assertEqual(gsettings.get_string(SCHEMA, "icon-theme"), "Adwaita-dark")
        self.assertFalse(folder_icons.theme_dir().exists())
        self.assertFalse(folder_icons.has_state(self.state))

    def test_third_party_theme_is_left_alone(self) -> None:
        gsettings.set_string(SCHEMA, "icon-theme", "Papirus")
        applied, warnings = folder_icons.apply_theme(self.state, accent_hex="#f3bd6e")
        self.assertFalse(applied)
        self.assertEqual(warnings, [])
        self.assertEqual(gsettings.get_string(SCHEMA, "icon-theme"), "Papirus")
        self.assertFalse(folder_icons.theme_dir().exists())
        self.assertFalse(folder_icons.has_state(self.state))

    def test_switching_away_from_adwaita_cleans_up(self) -> None:
        gsettings.set_string(SCHEMA, "icon-theme", "Adwaita")
        applied, _warnings = folder_icons.apply_theme(self.state, accent_hex="#f3bd6e")
        self.assertTrue(applied)
        # User (or a previous Monet version) leaves ours active over a
        # third-party recorded original: applying must restore theirs.
        self.state.data["original"][folder_icons.STATE_KEY] = "Papirus"
        self.state.save()
        applied, _warnings = folder_icons.apply_theme(self.state, accent_hex="#f3bd6e")
        self.assertFalse(applied)
        self.assertEqual(gsettings.get_string(SCHEMA, "icon-theme"), "Papirus")
        self.assertFalse(folder_icons.theme_dir().exists())
        self.assertNotIn(folder_icons.STATE_KEY, State().data["original"])

    def test_legacy_material_theme_is_migrated(self) -> None:
        legacy = folder_icons.legacy_theme_dir()
        (legacy / "symbolic" / "actions").mkdir(parents=True, exist_ok=True)
        (legacy / "index.theme").write_text("[Icon Theme]\n", encoding="utf-8")
        self.state.data["original"][folder_icons.LEGACY_STATE_KEY] = "Adwaita"
        self.state.data["files"][str(legacy / "index.theme")] = {"existed": False}
        gsettings.set_string(SCHEMA, "icon-theme", folder_icons.LEGACY_THEME_NAME)
        self.state.save()

        applied, warnings = folder_icons.apply_theme(self.state, accent_hex="#7ab648")
        self.assertTrue(applied)
        self.assertEqual(warnings, [])
        self.assertFalse(legacy.exists())
        self.assertNotIn(
            folder_icons.LEGACY_STATE_KEY, State().data["original"]
        )
        self.assertEqual(
            gsettings.get_string(SCHEMA, "icon-theme"), folder_icons.THEME_NAME
        )
        index = folder_icons.index_path().read_text(encoding="utf-8")
        self.assertIn("Inherits=Adwaita,hicolor", index)


    def test_icon_cache_signature_changes_with_recolor_code(self) -> None:
        # Upgrading Monet can change the SVG recoloring while the palette
        # colors and installed Adwaita stay identical.  The cache key must
        # include the recolor code, otherwise old artwork is reused forever.
        from unittest import mock

        adwaita = folder_icons._adwaita_dir()
        args = ("#7ab648", "#1d1d1d", "#fafafa")
        before = folder_icons._set_signature(adwaita, *args)
        with mock.patch.object(
            folder_icons, "_recolor_version", return_value="new-recolor-code"
        ):
            after = folder_icons._set_signature(adwaita, *args)
        self.assertNotEqual(
            before, after, "icon cache reused artwork across recolor changes"
        )


if __name__ == "__main__":
    unittest.main()
