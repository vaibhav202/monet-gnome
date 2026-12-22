"""Color science helpers for Monet GNOME.

The implementation is deliberately small and dependency-free.  It uses the
OKLab/OKLCH color space (Björn Ottosson) to build Material-3-style tonal
palettes.  OKLab is perceptually uniform and close enough to Material's HCT
for theming purposes, while being only a few dozen lines of math.
"""

from __future__ import annotations

import math
import re

__all__ = [
    "ACCENT_COLORS",
    "best_foreground",
    "circular_hue_distance",
    "clamp",
    "contrast_ratio",
    "hex_to_oklab",
    "hex_to_oklch",
    "hex_to_rgb",
    "hex_to_rgb01",
    "linear_to_srgb",
    "nearest_accent",
    "oklab_to_hex",
    "oklab_to_rgb01",
    "oklch_to_hex",
    "oklch_to_rgb01",
    "relative_luminance",
    "rgb01_to_hex",
    "rgb_to_hex",
    "srgb_to_linear",
    "wrap_hue",
]

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")

# GNOME 47+ accent presets.  Values match the libadwaita/Adwaita palette.
ACCENT_COLORS: dict[str, str] = {
    "blue": "#3584e4",
    "teal": "#2190a4",
    "green": "#3a944a",
    "yellow": "#c88800",
    "orange": "#ed5b00",
    "red": "#e62d42",
    "pink": "#d56199",
    "purple": "#9141ac",
    "slate": "#6f8396",
}


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return low if value < low else high if value > high else value


def wrap_hue(hue: float) -> float:
    return hue % 360.0


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    match = _HEX_RE.match(value.strip())
    if not match:
        raise ValueError(f"Not a six-digit hex color: {value!r}")
    number = int(match.group(1), 16)
    return (number >> 16) & 0xFF, (number >> 8) & 0xFF, number & 0xFF


def hex_to_rgb01(value: str) -> tuple[float, float, float]:
    return tuple(channel / 255.0 for channel in hex_to_rgb(value))  # type: ignore[return-value]


def rgb_to_hex(red: float, green: float, blue: float) -> str:
    channels = []
    for channel in (red, green, blue):
        channels.append(max(0, min(255, int(round(channel)))))
    return f"#{channels[0]:02x}{channels[1]:02x}{channels[2]:02x}"


def rgb01_to_hex(red: float, green: float, blue: float) -> str:
    return rgb_to_hex(red * 255.0, green * 255.0, blue * 255.0)


def srgb_to_linear(channel: float) -> float:
    if channel <= 0.04045:
        return channel / 12.92
    return ((channel + 0.055) / 1.055) ** 2.4


def linear_to_srgb(channel: float) -> float:
    if channel <= 0.0031308:
        return channel * 12.92
    return 1.055 * (channel ** (1.0 / 2.4)) - 0.055


def rgb_to_oklab(red: float, green: float, blue: float) -> tuple[float, float, float]:
    r = srgb_to_linear(clamp(red))
    g = srgb_to_linear(clamp(green))
    b = srgb_to_linear(clamp(blue))

    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b

    l_ = math.copysign(abs(l) ** (1.0 / 3.0), l)
    m_ = math.copysign(abs(m) ** (1.0 / 3.0), m)
    s_ = math.copysign(abs(s) ** (1.0 / 3.0), s)

    return (
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
    )


def oklab_to_rgb01(lightness: float, a: float, b: float) -> tuple[float, float, float]:
    l_ = lightness + 0.3963377774 * a + 0.2158037573 * b
    m_ = lightness - 0.1055613458 * a - 0.0638541728 * b
    s_ = lightness - 0.0894841775 * a - 1.2914855480 * b

    l = l_ ** 3
    m = m_ ** 3
    s = s_ ** 3

    r = 4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    b_ = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s

    return linear_to_srgb(r), linear_to_srgb(g), linear_to_srgb(b_)


def hex_to_oklab(value: str) -> tuple[float, float, float]:
    return rgb_to_oklab(*hex_to_rgb01(value))


def oklab_to_hex(lightness: float, a: float, b: float) -> str:
    red, green, blue = oklab_to_rgb01(lightness, a, b)
    return rgb01_to_hex(clamp(red), clamp(green), clamp(blue))


def hex_to_oklch(value: str) -> tuple[float, float, float]:
    lightness, a, b = hex_to_oklab(value)
    chroma = math.hypot(a, b)
    hue = math.degrees(math.atan2(b, a)) % 360.0
    return lightness, chroma, hue


def oklch_to_rgb01(lightness: float, chroma: float, hue: float) -> tuple[float, float, float]:
    radians = math.radians(wrap_hue(hue))
    return oklab_to_rgb01(lightness, chroma * math.cos(radians), chroma * math.sin(radians))


def _in_gamut(lightness: float, chroma: float, hue: float) -> bool:
    red, green, blue = oklch_to_rgb01(lightness, chroma, hue)
    epsilon = 1e-4
    return (
        -epsilon <= red <= 1.0 + epsilon
        and -epsilon <= green <= 1.0 + epsilon
        and -epsilon <= blue <= 1.0 + epsilon
    )


def oklch_to_hex(lightness: float, chroma: float, hue: float) -> str:
    """Convert OKLCH to sRGB hex, reducing chroma until it fits the gamut."""
    lightness = clamp(lightness)
    if lightness <= 0.0:
        return "#000000"
    if lightness >= 1.0:
        return "#ffffff"

    chroma = max(0.0, chroma)
    if not _in_gamut(lightness, chroma, hue):
        low, high = 0.0, chroma
        for _ in range(20):
            middle = (low + high) / 2.0
            if _in_gamut(lightness, middle, hue):
                low = middle
            else:
                high = middle
        chroma = low

    red, green, blue = oklch_to_rgb01(lightness, chroma, hue)
    return rgb01_to_hex(clamp(red), clamp(green), clamp(blue))


def relative_luminance(value: str) -> float:
    red, green, blue = hex_to_rgb01(value)
    return (
        0.2126 * srgb_to_linear(red)
        + 0.7152 * srgb_to_linear(green)
        + 0.0722 * srgb_to_linear(blue)
    )


def contrast_ratio(first: str, second: str) -> float:
    one = relative_luminance(first)
    two = relative_luminance(second)
    lighter, darker = max(one, two), min(one, two)
    return (lighter + 0.05) / (darker + 0.05)


def best_foreground(background: str, dark: str = "#000000", light: str = "#ffffff") -> str:
    """Return whichever of *dark*/*light* has the higher contrast."""
    if contrast_ratio(background, dark) >= contrast_ratio(background, light):
        return dark
    return light


def circular_hue_distance(first: float, second: float) -> float:
    difference = abs(wrap_hue(first) - wrap_hue(second))
    return min(difference, 360.0 - difference)


def nearest_accent(value: str) -> str:
    """Pick the closest GNOME accent preset for a seed color."""
    lightness, chroma, hue = hex_to_oklch(value)
    if chroma < 0.035:
        return "slate"

    best_name = "blue"
    best_score = math.inf
    for name, reference in ACCENT_COLORS.items():
        ref_l, ref_c, ref_h = hex_to_oklch(reference)
        score = (
            circular_hue_distance(hue, ref_h) / 180.0
            + 0.35 * abs(chroma - ref_c)
            + 0.15 * abs(lightness - ref_l)
        )
        if name == "slate":
            # Slate is the fallback for near-neutral colors, not a hue target.
            continue
        if score < best_score:
            best_score = score
            best_name = name
    return best_name
