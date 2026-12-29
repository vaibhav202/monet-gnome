import math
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


def _lab(hex_color: str) -> tuple[float, float, float]:
    def lin(channel: float) -> float:
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(int(hex_color[i : i + 2], 16) / 255.0) for i in (1, 3, 5))
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def f(t: float) -> float:
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116

    fx, fy, fz = f(x), f(y), f(z)
    return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))


def _delta_e2000(first: str, second: str) -> float:
    l1, a1, b1 = _lab(first)
    l2, a2, b2 = _lab(second)
    c1, c2 = math.hypot(a1, b1), math.hypot(a2, b2)
    cbar = (c1 + c2) / 2
    g = 0.5 * (1 - math.sqrt(cbar**7 / (cbar**7 + 25**7)))
    a1p, a2p = (1 + g) * a1, (1 + g) * a2
    c1p, c2p = math.hypot(a1p, b1), math.hypot(a2p, b2)

    def hp(ap: float, b: float) -> float:
        if ap == 0 and b == 0:
            return 0.0
        h = math.degrees(math.atan2(b, ap))
        return h + 360 if h < 0 else h

    h1p, h2p = hp(a1p, b1), hp(a2p, b2)
    dl, dc = l2 - l1, c2p - c1p
    dhp = h2p - h1p
    if c1p * c2p == 0:
        dhp = 0.0
    elif abs(dhp) > 180:
        dhp -= 360 if dhp > 180 else -360
    dh = 2 * math.sqrt(c1p * c2p) * math.sin(math.radians(dhp / 2))
    lbar, cbarp = (l1 + l2) / 2, (c1p + c2p) / 2
    if c1p * c2p == 0:
        hbar = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hbar = (h1p + h2p) / 2
    elif h1p + h2p < 360:
        hbar = (h1p + h2p + 360) / 2
    else:
        hbar = (h1p + h2p - 360) / 2
    t = (
        1
        - 0.17 * math.cos(math.radians(hbar - 30))
        + 0.24 * math.cos(math.radians(2 * hbar))
        + 0.32 * math.cos(math.radians(3 * hbar + 6))
        - 0.20 * math.cos(math.radians(4 * hbar - 63))
    )
    dtheta = 30 * math.exp(-(((hbar - 275) / 25) ** 2))
    rc = 2 * math.sqrt(cbarp**7 / (cbarp**7 + 25**7))
    sl = 1 + (0.015 * (lbar - 50) ** 2) / math.sqrt(20 + (lbar - 50) ** 2)
    sc = 1 + 0.045 * cbarp
    sh = 1 + 0.015 * cbarp * t
    rt = -rc * math.sin(math.radians(2 * dtheta))
    return math.sqrt((dl / sl) ** 2 + (dc / sc) ** 2 + (dh / sh) ** 2 + rt * (dc / sc) * (dh / sh))


class BuiltinPaletteTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()

    def test_builtin_tracks_matugen_reference_outputs(self) -> None:
        # Golden values recorded from the reference engine (matugen 4.2.0)
        # for seed #1e88e5 / tonal-spot in Dec 2026.  The built-in engine
        # is calibrated to track them within a small ΔE2000 tolerance.
        palette = build_builtin_palette("#1e88e5", "tonal-spot")
        expected = {
            ("light", "primary"): "#39608f",
            ("dark", "primary"): "#a3c9fe",
            ("light", "primary_container"): "#d3e4ff",
            ("dark", "primary_container"): "#1d4875",
            ("light", "surface"): "#f8f9ff",
            ("dark", "surface"): "#111418",
            ("light", "success"): "#00713f",
            ("dark", "on_success"): "#00210f",
            ("light", "warning"): "#785900",
        }
        for (mode, role), reference in expected.items():
            with self.subTest(mode=mode, role=role):
                self.assertLess(_delta_e2000(palette.roles(mode)[role], reference), 5.0)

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

    def test_semantic_colors_are_readable_in_both_modes(self) -> None:
        palette = build_builtin_palette("#755f45", "content")
        for mode, roles in (("light", palette.light), ("dark", palette.dark)):
            surface = roles["surface"]
            for role in ("success", "warning", "error"):
                with self.subTest(mode=mode, role=role):
                    if mode == "light":
                        # Text/status colors must stay legible on light
                        # surfaces and on their own 10% status tint.
                        self.assertGreaterEqual(
                            colors.contrast_ratio(roles[role], surface), 4.5
                        )
                        tint_rgb = [
                            round(surface_channel * 0.9 + role_channel * 0.1)
                            for surface_channel, role_channel in zip(
                                colors.hex_to_rgb(surface),
                                colors.hex_to_rgb(roles[role]),
                            )
                        ]
                        tint = colors.rgb_to_hex(*tint_rgb)
                        self.assertGreaterEqual(
                            colors.contrast_ratio(roles[role], tint), 4.5
                        )
                    else:
                        self.assertGreaterEqual(
                            colors.contrast_ratio(roles[role], surface), 4.5
                        )
                    self.assertGreaterEqual(
                        colors.contrast_ratio(roles[f"on_{role}"], roles[role]), 4.5
                    )

    def test_schemes_differ(self) -> None:
        primaries = {
            scheme: build_builtin_palette("#a2c630", scheme).dark["primary"]
            for scheme in SCHEME_KEYS
        }
        mono_r, mono_g, mono_b = colors.hex_to_rgb(primaries["monochrome"])
        self.assertLessEqual(max(mono_r, mono_g, mono_b) - min(mono_r, mono_g, mono_b), 1)
        self.assertGreater(len(set(primaries.values())), 5, primaries)
        # Rainbow differs from tonal-spot in its neutral surfaces, not its
        # accent palettes (matches the reference engine's behavior).
        self.assertNotEqual(
            build_builtin_palette("#a2c630", "rainbow").dark["surface_container"],
            build_builtin_palette("#a2c630", "tonal-spot").dark["surface_container"],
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


class ExtractClusterTests(unittest.TestCase):
    """Wallpaper cluster ranking: vivid patches must beat large grey areas."""

    def test_grey_background_does_not_outrank_vivid_patches(self) -> None:
        from tests.common import TEST_ROOT, write_wallpaper

        from monet_gnome import extract

        path = TEST_ROOT / "grey-vivid.png"
        # A dark near-grey fills ~98% of the image; a small vivid band holds
        # the rest.  The old ranking let the grey area win the seed.
        write_wallpaper(path, [(90, 90, 95)] * 47 + [(214, 40, 57)])
        clusters = extract.extract_clusters(str(path))
        self.assertTrue(clusters)
        self.assertGreaterEqual(
            clusters[0]["chroma"], extract.MIN_SEED_CHROMA, clusters[0]
        )

    def test_grey_only_wallpaper_still_seeds(self) -> None:
        from tests.common import TEST_ROOT, write_wallpaper

        from monet_gnome import extract

        path = TEST_ROOT / "grey-only.png"
        write_wallpaper(path, [(128, 128, 128)])
        clusters = extract.extract_clusters(str(path))
        self.assertTrue(clusters)
        source = extract.extract_source_colors(str(path), limit=2)
        self.assertTrue(source)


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

    def test_builtin_contrast_changes_palette(self) -> None:
        normal = build_builtin_palette("#3584e4", "tonal-spot", contrast=0.0)
        high = build_builtin_palette("#3584e4", "tonal-spot", contrast=1.0)
        low = build_builtin_palette("#3584e4", "tonal-spot", contrast=-1.0)
        self.assertNotEqual(normal.dark, high.dark)
        self.assertNotEqual(normal.dark, low.dark)
        self.assertNotEqual(high.dark, low.dark)
        # Positive contrast widens on-surface separation in both modes.
        for mode, roles in (("dark", "dark"), ("light", "light")):
            normal_roles = normal.roles(mode)
            high_roles = high.roles(mode)
            self.assertGreater(
                colors.contrast_ratio(high_roles["on_surface"], high_roles["surface"]),
                colors.contrast_ratio(normal_roles["on_surface"], normal_roles["surface"]),
            )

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
