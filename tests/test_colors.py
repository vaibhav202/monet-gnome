import unittest

from tests.common import reset_environment  # noqa: F401  (sets up XDG + backend first)
from monet_gnome import colors


class ColorMathTests(unittest.TestCase):
    def test_hex_rgb_roundtrip(self) -> None:
        for value in ("#000000", "#ffffff", "#a2c630", "#3584e4", "#ff5500"):
            red, green, blue = colors.hex_to_rgb(value)
            self.assertEqual(colors.rgb_to_hex(red, green, blue), value)

    def test_invalid_hex(self) -> None:
        with self.assertRaises(ValueError):
            colors.hex_to_rgb("#12345")
        with self.assertRaises(ValueError):
            colors.hex_to_rgb("blue")

    def test_oklab_roundtrip(self) -> None:
        for value in ("#a2c630", "#3584e4", "#ff5500", "#9141ac", "#777777"):
            red, green, blue = colors.hex_to_rgb(value)
            lightness, a, b = colors.rgb_to_oklab(red / 255.0, green / 255.0, blue / 255.0)
            result = colors.oklab_to_hex(lightness, a, b)
            channels = [abs(x - y) for x, y in zip(colors.hex_to_rgb(value), colors.hex_to_rgb(result))]
            self.assertLessEqual(max(channels), 2, f"{value} -> {result}")

    def test_oklch_gamut_mapping(self) -> None:
        for hue in range(0, 360, 30):
            value = colors.oklch_to_hex(0.65, 0.6, hue)
            self.assertRegex(value, r"^#[0-9a-f]{6}$")
            lightness, chroma, _hue = colors.hex_to_oklch(value)
            self.assertAlmostEqual(lightness, 0.65, delta=0.05)
            self.assertGreater(chroma, 0.05)

    def test_luminance_and_contrast(self) -> None:
        self.assertAlmostEqual(colors.relative_luminance("#ffffff"), 1.0, places=3)
        self.assertAlmostEqual(colors.relative_luminance("#000000"), 0.0, places=3)
        self.assertAlmostEqual(colors.contrast_ratio("#ffffff", "#000000"), 21.0, places=1)
        self.assertEqual(colors.best_foreground("#000000"), "#ffffff")
        self.assertEqual(colors.best_foreground("#ffffff"), "#000000")

    def test_nearest_gnome_accent(self) -> None:
        expected = {
            "#a2c630": "green",
            "#ff5500": "orange",
            "#3584e4": "blue",
            "#9141ac": "purple",
            "#777777": "slate",
            "#e62d42": "red",
        }
        for value, accent in expected.items():
            self.assertEqual(colors.nearest_accent(value), accent, value)


if __name__ == "__main__":
    unittest.main()
