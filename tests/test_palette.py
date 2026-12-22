import re
import unittest

from tests.common import reset_environment
from monet_gnome import colors
from monet_gnome.matugen import MatugenEngine
from monet_gnome.palette import (
    MATERIAL_ROLES,
    SCHEME_KEYS,
    TONES,
    PaletteError,
    build_builtin_palette,
    normalize_matugen,
    source_colors_from_clusters,
)

HEX_RE = re.compile(r"^#[0-9a-f]{6}$")


class BuiltinPaletteTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()

    def test_all_schemes_have_every_role(self) -> None:
        for scheme in SCHEME_KEYS:
            palette = build_builtin_palette("#a2c630", scheme, ["#a2c630", "#36341b"], 1)
            self.assertEqual(palette.engine, "builtin")
            self.assertEqual(palette.scheme, scheme)
            self.assertIn(scheme.replace("-", " "), palette.to_dict()["scheme_label"].lower())
            for mode in ("light", "dark"):
                roles = palette.roles(mode)
                for role in MATERIAL_ROLES:
                    self.assertIn(role, roles, f"{scheme} {mode} missing {role}")
                    self.assertRegex(roles[role], HEX_RE)
                for semantic in (
                    "success",
                    "on_success",
                    "success_container",
                    "warning",
                    "on_warning",
                    "warning_container",
                    "outline",
                    "outline_variant",
                ):
                    self.assertIn(semantic, roles)
            for name in ("primary", "secondary", "tertiary", "neutral", "neutral_variant", "error"):
                self.assertEqual(set(palette.tonal[name]), set(TONES))
            self.assertEqual(palette.seed, "#a2c630")
            self.assertEqual(palette.source_index, 1)
            self.assertEqual(palette.source_colors, ["#a2c630", "#36341b"])

    def test_light_and_dark_surfaces_make_sense(self) -> None:
        palette = build_builtin_palette("#3584e4", "tonal-spot")
        light = palette.light
        dark = palette.dark
        self.assertGreater(colors.relative_luminance(light["surface"]), 0.7)
        self.assertLess(colors.relative_luminance(dark["surface"]), 0.05)
        self.assertLess(colors.relative_luminance(light["on_surface"]), 0.1)
        self.assertGreater(colors.relative_luminance(dark["on_surface"]), 0.5)
        # Containers should step away from the base surface.
        self.assertNotEqual(light["surface_container"], light["surface"])
        self.assertNotEqual(dark["surface_container"], dark["surface"])
        # Text on primary must stay readable in both modes.
        for roles in (light, dark):
            self.assertGreaterEqual(colors.contrast_ratio(roles["on_primary"], roles["primary"]), 3.0)
            self.assertGreaterEqual(colors.contrast_ratio(roles["on_surface"], roles["surface"]), 4.5)

    def test_schemes_differ(self) -> None:
        primaries = {
            scheme: build_builtin_palette("#a2c630", scheme).dark["primary"]
            for scheme in SCHEME_KEYS
        }
        mono_r, mono_g, mono_b = colors.hex_to_rgb(primaries["monochrome"])
        self.assertLessEqual(max(mono_r, mono_g, mono_b) - min(mono_r, mono_g, mono_b), 1)
        self.assertGreater(len(set(primaries.values())), 5, primaries)
        self.assertNotEqual(
            build_builtin_palette("#a2c630", "rainbow").dark["secondary"],
            build_builtin_palette("#a2c630", "tonal-spot").dark["secondary"],
        )

    def test_monochrome_is_gray(self) -> None:
        palette = build_builtin_palette("#e62d42", "monochrome")
        for mode in ("light", "dark"):
            value = palette.roles(mode)["primary"]
            red, green, blue = colors.hex_to_rgb(value)
            self.assertLessEqual(max(red, green, blue) - min(red, green, blue), 1, value)

    def test_manual_seed_sources(self) -> None:
        palette = build_builtin_palette("#ff5500", "expressive")
        self.assertEqual(palette.seed, "#ff5500")
        self.assertEqual(palette.source_colors, ["#ff5500"])

    def test_source_colors_from_clusters(self) -> None:
        clusters = [
            {"hex": "#111111"},
            {"hex": "#111111"},
            {"hex": "#222222"},
            {"no": "hex"},
            {"hex": "#333333"},
        ]
        self.assertEqual(source_colors_from_clusters(clusters, limit=2), ["#111111", "#222222"])


class NormalizeMatugenTests(unittest.TestCase):
    def _data(self) -> dict:
        colors_data = {
            role: {"dark": {"color": "#102030"}, "default": {"color": "#405060"}, "light": {"color": "#708090"}}
            for role in MATERIAL_ROLES
        }
        colors_data["source_color"] = {"default": {"color": "#a2c630"}}
        return {
            "colors": colors_data,
            "palettes": {
                "primary": {"0": {"color": "#000000"}, "40": {"color": "#112233"}, "100": {"color": "#ffffff"}},
            },
        }

    def test_normalizes_roles_and_palettes(self) -> None:
        data = self._data()
        palette = normalize_matugen(
            data, scheme="tonal-spot", source_colors=["#a2c630", "#36341b"], source_index=1
        )
        self.assertEqual(palette.engine, "matugen")
        for role in MATERIAL_ROLES:
            self.assertEqual(palette.light[role], "#708090")
            self.assertEqual(palette.dark[role], "#102030")
        self.assertEqual(palette.seed, "#a2c630")
        self.assertEqual(palette.source_colors, ["#a2c630", "#36341b"])
        self.assertEqual(palette.source_index, 1)
        self.assertEqual(palette.tonal["primary"], {0: "#000000", 40: "#112233", 100: "#ffffff"})

    def test_default_fallback_and_missing_roles(self) -> None:
        data = self._data()
        # Remove dark for most roles; remove whole roles except surface/primary.
        for role in MATERIAL_ROLES:
            if role not in ("surface", "primary"):
                data["colors"].pop(role, None)
        data["colors"]["primary"].pop("dark")
        del data["colors"]["surface"]["dark"]["color"]
        palette = normalize_matugen(data, scheme="rainbow")
        self.assertEqual(palette.light["primary"], "#708090")
        self.assertEqual(palette.dark["primary"], "#405060")
        self.assertEqual(palette.dark["surface"], "#405060")
        # Missing container roles fall back to the surface color.
        self.assertEqual(palette.dark["surface_container_high"], palette.dark["surface"])
        self.assertIn("primary", palette.light)
        self.assertIn("error", palette.light)
        self.assertIn("success", palette.light)
        self.assertNotIn("not_set", palette.light)

    def test_invalid_input_raises(self) -> None:
        with self.assertRaises(PaletteError):
            normalize_matugen({}, "tonal-spot")
        with self.assertRaises(PaletteError):
            normalize_matugen({"colors": []}, "tonal-spot")


class MatugenOptionalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.matugen = MatugenEngine()
        if not cls.matugen.available:
            raise unittest.SkipTest("matugen binary is not available")

    def test_manual_seed_and_schemes(self) -> None:
        for scheme in ("tonal-spot", "expressive", "monochrome"):
            palette = self.matugen.generate(seed="#ff5500", scheme=scheme, mode="dark")
            self.assertEqual(palette.engine, "matugen")
            self.assertEqual(palette.seed, "#ff5500")
            self.assertEqual(palette.scheme, scheme)
            self.assertEqual(len(palette.light), 61)
            self.assertEqual(len(palette.dark), 61)
            self.assertIn("error", palette.light)
            self.assertIn("inverse_on_surface", palette.dark)
        mono = self.matugen.generate(seed="#ff5500", scheme="monochrome", mode="dark")
        for mode in ("light", "dark"):
            r, g, b = colors.hex_to_rgb(mono.roles(mode)["primary"])
            self.assertLessEqual(max(r, g, b) - min(r, g, b), 3)

    def test_contrast_changes_palette(self) -> None:
        normal = self.matugen.generate(seed="#3584e4", scheme="tonal-spot", mode="dark", contrast=0.0)
        high = self.matugen.generate(seed="#3584e4", scheme="tonal-spot", mode="dark", contrast=0.8)
        self.assertNotEqual(normal.dark, high.dark)

    def test_wallpaper_source_colors_and_indices(self) -> None:
        from tests.common import WALLPAPER

        colors_list = self.matugen.source_colors(WALLPAPER)
        self.assertGreaterEqual(len(colors_list), 2)
        palette = self.matugen.generate(
            wallpaper=WALLPAPER, scheme="rainbow", mode="dark", source_index=1, source_colors=colors_list
        )
        self.assertEqual(palette.seed, colors_list[1])
        self.assertEqual(palette.source_index, 1)
        self.assertEqual(palette.source_colors, colors_list)
        self.assertEqual(len(palette.tonal["primary"]), 18)


if __name__ == "__main__":
    unittest.main()
