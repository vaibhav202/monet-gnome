"""Palette model and the built-in fallback generator.

Matugen is the preferred provider because it implements the full Material You
scheme family exactly.  This module normalises matugen's JSON and also contains
a small OKLCH generator so the app still works when matugen is unavailable.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from typing import Any, Iterable

from . import colors

SCHEMES: tuple[tuple[str, str], ...] = (
    ("tonal-spot", "Tonal spot"),
    ("vibrant", "Vibrant"),
    ("expressive", "Expressive"),
    ("content", "Content"),
    ("fidelity", "Fidelity"),
    ("rainbow", "Rainbow"),
    ("fruit-salad", "Fruit salad"),
    ("monochrome", "Monochrome"),
    ("neutral", "Neutral"),
    ("smart", "Smart"),
)
SCHEME_LABELS = dict(SCHEMES)
SCHEME_KEYS = [key for key, _label in SCHEMES]

TONES: tuple[int, ...] = (
    0,
    4,
    5,
    6,
    10,
    12,
    15,
    17,
    20,
    22,
    24,
    25,
    30,
    35,
    40,
    50,
    60,
    70,
    80,
    87,
    90,
    92,
    94,
    95,
    96,
    98,
    99,
    100,
)

MATERIAL_ROLES: tuple[str, ...] = (
    "primary",
    "on_primary",
    "primary_container",
    "on_primary_container",
    "primary_fixed",
    "primary_fixed_dim",
    "on_primary_fixed",
    "on_primary_fixed_variant",
    "secondary",
    "on_secondary",
    "secondary_container",
    "on_secondary_container",
    "secondary_fixed",
    "secondary_fixed_dim",
    "on_secondary_fixed",
    "on_secondary_fixed_variant",
    "tertiary",
    "on_tertiary",
    "tertiary_container",
    "on_tertiary_container",
    "tertiary_fixed",
    "tertiary_fixed_dim",
    "on_tertiary_fixed",
    "on_tertiary_fixed_variant",
    "error",
    "on_error",
    "error_container",
    "on_error_container",
    "background",
    "on_background",
    "surface",
    "on_surface",
    "surface_variant",
    "on_surface_variant",
    "surface_dim",
    "surface_bright",
    "surface_container_lowest",
    "surface_container_low",
    "surface_container",
    "surface_container_high",
    "surface_container_highest",
    "surface_tint",
    "outline",
    "outline_variant",
    "shadow",
    "scrim",
    "inverse_surface",
    "inverse_on_surface",
    "inverse_primary",
)

SEMANTIC_ROLES: tuple[str, ...] = (
    "success",
    "on_success",
    "success_container",
    "on_success_container",
    "warning",
    "on_warning",
    "warning_container",
    "on_warning_container",
)

SEMANTIC_COLORS: dict[str, dict[str, str]] = {
    "light": {
        "success": "#00713f",
        "on_success": "#ffffff",
        "success_container": "#b8f5d0",
        "on_success_container": "#00210f",
        "warning": "#785900",
        "on_warning": "#ffffff",
        "warning_container": "#ffdf9e",
        "on_warning_container": "#241a00",
    },
    "dark": {
        "success": "#57e389",
        "on_success": "#00210f",
        "success_container": "#00522a",
        "on_success_container": "#b8f5d0",
        "warning": "#f5c211",
        "on_warning": "#241a00",
        "warning_container": "#5c4300",
        "on_warning_container": "#ffdf9e",
    },
}


class PaletteError(RuntimeError):
    """Raised when a palette cannot be generated or parsed."""


@dataclass
class Palette:
    engine: str
    scheme: str
    seed: str
    light: dict[str, str]
    dark: dict[str, str]
    tonal: dict[str, dict[int, str]] = field(default_factory=dict)
    source_colors: list[str] = field(default_factory=list)
    source_index: int = 0
    warnings: list[str] = field(default_factory=list)

    def roles(self, mode: str) -> dict[str, str]:
        return self.dark if mode == "dark" else self.light

    @property
    def scheme_label(self) -> str:
        return SCHEME_LABELS.get(self.scheme, self.scheme)

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "scheme": self.scheme,
            "scheme_label": SCHEME_LABELS.get(self.scheme, self.scheme),
            "seed": self.seed,
            "source_index": self.source_index,
            "source_colors": list(self.source_colors),
            "light": dict(self.light),
            "dark": dict(self.dark),
            "tonal": {
                name: {str(tone): value for tone, value in tones.items()}
                for name, tones in self.tonal.items()
            },
            "warnings": list(self.warnings),
        }


def _matugen_color(data: dict[str, Any], role: str, mode: str) -> str | None:
    entry = data.get("colors", {}).get(role)
    if not isinstance(entry, dict):
        return None
    item = entry.get(mode) or entry.get("default")
    if isinstance(item, dict):
        value = item.get("color")
        if isinstance(value, str):
            return value
    return None


def normalize_matugen(
    data: dict[str, Any],
    scheme: str,
    source_colors: Iterable[str] = (),
    source_index: int = 0,
    warnings: Iterable[str] = (),
) -> Palette:
    """Convert matugen's v4 JSON into a :class:`Palette`."""
    if not isinstance(data, dict) or not isinstance(data.get("colors"), dict):
        raise PaletteError("matugen did not return a colors object")

    light: dict[str, str] = {}
    dark: dict[str, str] = {}
    for role in MATERIAL_ROLES:
        light_value = _matugen_color(data, role, "light")
        dark_value = _matugen_color(data, role, "dark")
        if light_value:
            light[role] = light_value
        if dark_value:
            dark[role] = dark_value

    # A few defensive fallbacks so every Material role always exists, even if
    # a future matugen version renames or drops something.
    for mode, roles in (("light", light), ("dark", dark)):
        surface = roles.get("surface") or ("#fef7ff" if mode == "light" else "#141218")
        roles["surface"] = surface
        on_surface = roles.get("on_surface") or colors.best_foreground(surface)
        roles["on_surface"] = on_surface
        for name in (
            "surface_container_lowest",
            "surface_container_low",
            "surface_container",
            "surface_container_high",
            "surface_container_highest",
            "surface_dim",
            "surface_bright",
            "surface_variant",
            "background",
        ):
            roles.setdefault(name, surface)
        roles.setdefault("on_background", on_surface)
        roles.setdefault("on_surface_variant", on_surface)
        roles.setdefault("outline", on_surface)
        roles.setdefault("outline_variant", roles["outline"])

        families = (
            ("primary", "#6750a4", "#d0bcff"),
            ("secondary", "#625b71", "#ccc2dc"),
            ("tertiary", "#7d5260", "#efb8c8"),
            ("error", "#b3261e", "#f2b8b5"),
        )
        for family, light_default, dark_default in families:
            base = roles.get(family) or (light_default if mode == "light" else dark_default)
            roles[family] = base
            roles.setdefault(f"on_{family}", colors.best_foreground(base))
            container = roles.get(f"{family}_container") or base
            roles[f"{family}_container"] = container
            roles.setdefault(f"on_{family}_container", colors.best_foreground(container))
            fixed = roles.get(f"{family}_fixed") or base
            roles[f"{family}_fixed"] = fixed
            roles.setdefault(f"{family}_fixed_dim", fixed)
            roles.setdefault(f"on_{family}_fixed", colors.best_foreground(fixed))
            roles.setdefault(
                f"on_{family}_fixed_variant", roles[f"on_{family}_fixed"]
            )

        roles.setdefault("surface_tint", roles["primary"])
        inverse_surface = roles.get("inverse_surface") or on_surface
        roles["inverse_surface"] = inverse_surface
        roles.setdefault("inverse_on_surface", colors.best_foreground(inverse_surface))
        roles.setdefault("inverse_primary", roles["primary"])
        roles.setdefault("shadow", "#000000")
        roles.setdefault("scrim", "#000000")
        roles.update(SEMANTIC_COLORS[mode])

    tonal: dict[str, dict[int, str]] = {}
    for name, tone_map in data.get("palettes", {}).items():
        if not isinstance(tone_map, dict):
            continue
        tones: dict[int, str] = {}
        for tone, item in tone_map.items():
            try:
                tone_number = int(tone)
            except (TypeError, ValueError):
                continue
            if isinstance(item, dict) and isinstance(item.get("color"), str):
                tones[tone_number] = item["color"]
        if tones:
            tonal[name] = tones

    seed = _matugen_color(data, "source_color", "default") or next(
        (color for color in source_colors if color), light.get("primary", "#6750a4")
    )
    source_list = [color for color in source_colors if color]

    return Palette(
        engine="matugen",
        scheme=scheme,
        seed=seed,
        light=light,
        dark=dark,
        tonal=tonal,
        source_colors=source_list or [seed],
        source_index=source_index,
        warnings=list(warnings),
    )


def _tone_to_lightness(tone: int) -> float:
    """Map a Material tone (CIELAB L*) to OKLab lightness."""
    if tone <= 0:
        return 0.0
    if tone >= 100:
        return 1.0
    lstar = float(tone)
    if lstar > 8.0:
        luminance = ((lstar + 16.0) / 116.0) ** 3
    else:
        luminance = lstar / 903.3
    return luminance ** (1.0 / 3.0)


def _tones(hue: float, chroma: float) -> dict[int, str]:
    return {
        tone: colors.oklch_to_hex(_tone_to_lightness(tone), chroma, hue)
        for tone in TONES
    }


def _scheme_params(scheme: str, seed_hue: float, seed_chroma: float) -> dict[str, tuple[float, float]]:
    """Return (hue, chroma) for primary, secondary, tertiary and neutrals.

    Constants calibrated against reference Material You outputs (black-box
    ΔE2000 comparison, Dec 2026) so the built-in engine tracks the
    canonical schemes without the external binary.
    """
    hue = colors.wrap_hue(seed_hue)
    base = max(seed_chroma, 0.0)

    if scheme == "monochrome":
        primary = (hue, 0.0)
        secondary = (hue, 0.0)
        tertiary = (hue, 0.0)
        neutral = (hue, 0.0)
        neutral_variant = (hue, 0.0)
    elif scheme == "neutral":
        primary = (hue, 0.02)
        secondary = (hue, 0.012)
        tertiary = (hue + 30.0, 0.018)
        neutral = (hue, 0.003)
        neutral_variant = (hue, 0.006)
    elif scheme == "rainbow":
        primary = (hue, 0.09)
        secondary = (hue, 0.045)
        tertiary = (hue + 60.0, 0.07)
        neutral = (hue, 0.004)
        neutral_variant = (hue, 0.004)
    elif scheme == "fruit-salad":
        primary = (hue - 50.0, 0.115)
        secondary = (hue - 50.0, 0.095)
        tertiary = (hue, 0.095)
        neutral = (hue, 0.02)
        neutral_variant = (hue, 0.034)
    elif scheme == "expressive":
        primary = (hue - 120.0, 0.095)
        secondary = (hue + 60.0, 0.07)
        tertiary = (hue + 45.0, 0.09)
        neutral = (hue, 0.016)
        neutral_variant = (hue, 0.03)
    elif scheme == "vibrant":
        primary = (hue, min(max(base * 0.90, 0.02), 0.14))
        secondary = (hue + 20.0, 0.065)
        tertiary = (hue + 30.0, 0.09)
        neutral = (hue, 0.02)
        neutral_variant = (hue, 0.028)
    elif scheme == "content":
        primary = (hue, min(max(base * 1.10, 0.02), 0.18))
        secondary = (hue, 0.09)
        tertiary = (hue + 45.0, min(max(base, 0.07), 0.18))
        neutral = (hue, 0.02)
        neutral_variant = (hue, 0.024)
    elif scheme == "fidelity":
        primary = (hue, min(max(base * 1.10, 0.02), 0.18))
        secondary = (hue, 0.09)
        tertiary = (hue + 180.0, min(max(base, 0.06), 0.18))
        neutral = (hue, 0.02)
        neutral_variant = (hue, 0.024)
    else:  # tonal-spot and smart
        primary = (hue, 0.09)
        secondary = (hue, 0.045)
        tertiary = (hue + 60.0, 0.07)
        neutral = (hue, 0.013)
        neutral_variant = (hue, 0.021)

    return {
        "primary": primary,
        "secondary": secondary,
        "tertiary": tertiary,
        "neutral": neutral,
        "neutral_variant": neutral_variant,
    }


def resolve_smart_scheme(seed_hex: str) -> str:
    """Pick the concrete scheme the Smart scheme resolves to for a seed.

    Smart adapts to the wallpaper: highly saturated seeds go Vibrant,
    clean mid-chroma seeds keep the balanced Tonal Spot, muted seeds go
    Content (faithful, low-key), and near-gray seeds go Neutral.  The
    resolved name is what palettes carry, so previews/status can show
    which scheme is actually in use.
    """
    try:
        _lightness, chroma, _hue = colors.hex_to_oklch(seed_hex)
    except (ValueError, IndexError):
        return "tonal-spot"
    if chroma >= 0.15:
        return "vibrant"
    if chroma >= 0.07:
        return "tonal-spot"
    if chroma >= 0.03:
        return "content"
    return "neutral"


def _roles_from_tonal(tonal: dict[str, dict[int, str]], dark: bool) -> dict[str, str]:
    primary = tonal["primary"]
    secondary = tonal["secondary"]
    tertiary = tonal["tertiary"]
    neutral = tonal["neutral"]
    variant = tonal["neutral_variant"]
    error = tonal["error"]
    success = tonal["success"]
    warning = tonal["warning"]

    if not dark:
        roles = {
            "primary": primary[40],
            "on_primary": primary[100],
            "primary_container": primary[90],
            "on_primary_container": primary[10],
            "primary_fixed": primary[90],
            "primary_fixed_dim": primary[80],
            "on_primary_fixed": primary[10],
            "on_primary_fixed_variant": primary[30],
            "secondary": secondary[40],
            "on_secondary": secondary[100],
            "secondary_container": secondary[90],
            "on_secondary_container": secondary[10],
            "secondary_fixed": secondary[90],
            "secondary_fixed_dim": secondary[80],
            "on_secondary_fixed": secondary[10],
            "on_secondary_fixed_variant": secondary[30],
            "tertiary": tertiary[40],
            "on_tertiary": tertiary[100],
            "tertiary_container": tertiary[90],
            "on_tertiary_container": tertiary[10],
            "tertiary_fixed": tertiary[90],
            "tertiary_fixed_dim": tertiary[80],
            "on_tertiary_fixed": tertiary[10],
            "on_tertiary_fixed_variant": tertiary[30],
            "error": error[40],
            "on_error": error[100],
            "error_container": error[90],
            "on_error_container": error[10],
            "background": neutral[98],
            "on_background": neutral[10],
            "surface": neutral[98],
            "on_surface": neutral[10],
            "surface_variant": variant[90],
            "on_surface_variant": variant[30],
            "surface_dim": neutral[87],
            "surface_bright": neutral[98],
            "surface_container_lowest": neutral[100],
            "surface_container_low": neutral[96],
            "surface_container": neutral[94],
            "surface_container_high": neutral[92],
            "surface_container_highest": neutral[90],
            "surface_tint": primary[40],
            "outline": variant[50],
            "outline_variant": variant[80],
            "shadow": "#000000",
            "scrim": "#000000",
            "inverse_surface": neutral[20],
            "inverse_on_surface": neutral[95],
            "inverse_primary": primary[80],
            "success": success[40],
            "on_success": success[100],
            "success_container": success[94],
            "on_success_container": success[10],
            "warning": warning[40],
            "on_warning": warning[100],
            "warning_container": warning[90],
            "on_warning_container": warning[10],
        }
    else:
        roles = {
            "primary": primary[80],
            "on_primary": primary[20],
            "primary_container": primary[30],
            "on_primary_container": primary[90],
            "primary_fixed": primary[90],
            "primary_fixed_dim": primary[80],
            "on_primary_fixed": primary[10],
            "on_primary_fixed_variant": primary[30],
            "secondary": secondary[80],
            "on_secondary": secondary[20],
            "secondary_container": secondary[30],
            "on_secondary_container": secondary[90],
            "secondary_fixed": secondary[90],
            "secondary_fixed_dim": secondary[80],
            "on_secondary_fixed": secondary[10],
            "on_secondary_fixed_variant": secondary[30],
            "tertiary": tertiary[80],
            "on_tertiary": tertiary[20],
            "tertiary_container": tertiary[30],
            "on_tertiary_container": tertiary[90],
            "tertiary_fixed": tertiary[90],
            "tertiary_fixed_dim": tertiary[80],
            "on_tertiary_fixed": tertiary[10],
            "on_tertiary_fixed_variant": tertiary[30],
            "error": error[80],
            "on_error": error[22],
            "error_container": error[30],
            "on_error_container": error[90],
            "background": neutral[6],
            "on_background": neutral[90],
            "surface": neutral[6],
            "on_surface": neutral[90],
            "surface_variant": variant[30],
            "on_surface_variant": variant[80],
            "surface_dim": neutral[6],
            "surface_bright": neutral[24],
            "surface_container_lowest": neutral[4],
            "surface_container_low": neutral[10],
            "surface_container": neutral[12],
            "surface_container_high": neutral[17],
            "surface_container_highest": neutral[22],
            "surface_tint": primary[80],
            "outline": variant[60],
            "outline_variant": variant[30],
            "shadow": "#000000",
            "scrim": "#000000",
            "inverse_surface": neutral[90],
            "inverse_on_surface": neutral[20],
            "inverse_primary": primary[40],
            "success": success[80],
            "on_success": success[10],
            "success_container": success[30],
            "on_success_container": success[94],
            "warning": warning[80],
            "on_warning": warning[10],
            "warning_container": warning[30],
            "on_warning_container": warning[90],
        }

    return roles


# Lightness shift per unit of user contrast, per role/mode.  Fitted from
# reference Material You outputs (black-box ΔL measurements at contrast
# -1/-0.5/0.5/1, Dec 2026); success/warning/surface stay fixed, matching
# the reference behavior.
_CONTRAST_COEFFS: dict[str, dict[str, float]] = {
    "light": {
        "primary": -0.1399, "on_primary": 0.018, "primary_container": -0.2382,
        "secondary": -0.1401, "tertiary": -0.1399, "surface": 0.0,
        "surface_container": -0.017, "surface_container_highest": -0.0431,
        "on_surface": -0.2427, "outline": -0.2257, "error": -0.1458,
        "success": 0.0,
    },
    "dark": {
        "primary": 0.1535, "on_primary": -0.0835, "primary_container": 0.2575,
        "secondary": 0.1534, "tertiary": 0.1544, "surface": 0.0,
        "surface_container": 0.0338, "surface_container_highest": 0.0345,
        "on_surface": 0.1861, "outline": 0.2217, "error": 0.1419,
        "success": 0.0,
    },
}


def _contrast_coeff(role: str, mode: str) -> float:
    table = _CONTRAST_COEFFS[mode]
    if role in table:
        return table[role]
    if role.startswith("on_") and role.endswith("_container"):
        return 0.0
    if role.startswith(("success", "warning")):
        return 0.0
    if role.endswith("_container"):
        return table["primary_container"]
    if role.startswith("on_"):
        return table["on_primary"]
    if role.startswith("error"):
        return table["error"]
    if role.startswith(("primary", "secondary", "tertiary")):
        return table["primary"]
    if role == "surface_container_low":
        return table["surface_container"] * 0.5
    if role == "surface_container_high":
        return table["surface_container_highest"]
    if role == "surface_variant":
        return table["outline"] * 0.5
    if role == "on_surface_variant":
        return table["on_surface"] * 0.6
    return 0.0


def _apply_contrast(roles: dict[str, str], mode: str, contrast: float) -> dict[str, str]:
    if not contrast:
        return roles
    adjusted: dict[str, str] = {}
    for role, value in roles.items():
        coeff = _contrast_coeff(role, mode)
        if not coeff:
            adjusted[role] = value
            continue
        try:
            lightness, chroma, hue = colors.hex_to_oklch(value)
        except (ValueError, IndexError):
            adjusted[role] = value
            continue
        adjusted[role] = colors.oklch_to_hex(
            colors.clamp(lightness + coeff * contrast), chroma, hue
        )
    return adjusted


def build_builtin_palette(
    seed_hex: str,
    scheme: str = "tonal-spot",
    source_colors: Iterable[str] = (),
    source_index: int = 0,
    contrast: float = 0.0,
) -> Palette:
    """Generate a Material-like palette using the built-in OKLCH engine."""
    lightness, chroma, hue = colors.hex_to_oklch(seed_hex)
    params = _scheme_params(scheme, hue, chroma)

    tonal: dict[str, dict[int, str]] = {}
    for name in ("primary", "secondary", "tertiary", "neutral", "neutral_variant"):
        tonal[name] = _tones(*params[name])
    tonal["error"] = _tones(28.0, 0.17)
    tonal["success"] = _tones(155.0, 0.16)
    tonal["warning"] = _tones(85.0, 0.16)

    source_list = [color for color in source_colors if color]
    return Palette(
        engine="builtin",
        scheme=scheme,
        seed=seed_hex,
        light=_apply_contrast(_roles_from_tonal(tonal, dark=False), "light", contrast),
        dark=_apply_contrast(_roles_from_tonal(tonal, dark=True), "dark", contrast),
        tonal=tonal,
        source_colors=source_list or [seed_hex],
        source_index=source_index,
        warnings=[],
    )


def source_colors_from_clusters(clusters: Iterable[dict[str, Any]], limit: int = 5) -> list[str]:
    """Extract a de-duplicated list of seed colors from extraction clusters."""
    result: list[str] = []
    for cluster in clusters:
        value = cluster.get("hex")
        if not isinstance(value, str) or value in result:
            continue
        result.append(value)
        if len(result) >= limit:
            break
    return result
