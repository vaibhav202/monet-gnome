"""Pure functions that turn a palette into GUI preview CSS and swatch data."""

from __future__ import annotations

from typing import Any

from . import colors
from .palette import Palette

# Roles shown under the live preview, in display order.
SWATCHES: tuple[tuple[str, str], ...] = (
    ("Primary", "primary"),
    ("On primary", "on_primary"),
    ("Container", "primary_container"),
    ("Secondary", "secondary"),
    ("Tertiary", "tertiary"),
    ("Surface", "surface"),
    ("Error", "error"),
    ("Success", "success"),
)

APP_CSS = """\
.monet-preview-card {
  padding: 18px;
  border-radius: 20px;
  background-color: alpha(currentColor, 0.045);
  border: 1px solid alpha(currentColor, 0.09);
}
.monet-preview-title {
  font-size: 1.25em;
  font-weight: 800;
}
.monet-preview-subtitle {
  font-size: 0.9em;
  opacity: 0.65;
}
.monet-tile {
  padding: 10px;
  border-radius: 16px;
  border: 1px solid alpha(currentColor, 0.10);
  background-color: alpha(currentColor, 0.025);
}
.monet-tile-active {
  border-width: 2px;
  padding: 9px;
}
.monet-tile-caption {
  font-size: 0.82em;
  font-weight: 700;
  opacity: 0.8;
}
.monet-badge {
  border-radius: 99px;
  padding: 1px 9px;
  font-size: 0.72em;
  font-weight: 700;
}
.monet-swatch-dot {
  border-radius: 99px;
  min-width: 30px;
  min-height: 30px;
  border: 1px solid alpha(currentColor, 0.22);
}
button.monet-swatch-cell {
  padding: 6px 2px;
  border-radius: 12px;
  background-color: transparent;
  background-image: none;
  border: none;
  box-shadow: none;
  min-height: 0;
  min-width: 0;
}
button.monet-swatch-cell:hover {
  background-color: alpha(currentColor, 0.08);
}
button.monet-swatch-cell:active {
  background-color: alpha(currentColor, 0.14);
}
.monet-swatch-label {
  font-size: 0.74em;
  opacity: 0.75;
}
.monet-swatch-hex {
  font-size: 0.68em;
  opacity: 0.5;
  font-feature-settings: "tnum";
}
button.monet-source {
  min-width: 28px;
  min-height: 28px;
  padding: 0;
  border-radius: 999px;
  background-image: none;
  box-shadow: none;
}
.monet-preview-error {
  color: #e5a50a;
  font-size: 0.9em;
}
.monet-preview-hint {
  font-size: 0.82em;
  opacity: 0.55;
}
.monet-mono {
  font-feature-settings: "tnum";
}
"""


def swatch_entries(roles: dict[str, str]) -> list[tuple[str, str, str]]:
    return [
        (label, role, roles[role])
        for label, role in SWATCHES
        if isinstance(roles.get(role), str)
    ]


def render_swatch_css(entries: list[tuple[str, str, str]]) -> str:
    lines = []
    for index, (_label, _role, value) in enumerate(entries):
        lines.append(f".monet-swatch-{index} {{ background-color: {value}; }}")
    return "\n".join(lines) + "\n"


def _mode_css(palette: Palette, mode: str) -> list[str]:
    roles = palette.roles(mode)
    prefix = f".mp-{mode}"
    lines = [
        f"{prefix}-canvas {{ background-color: {roles['surface']}; border-radius: 11px; border: 1px solid {roles['outline_variant']}; }}",
        f"{prefix}-chrome {{ background-color: {roles['surface_container']}; border-radius: 10px 10px 0 0; padding: 5px 8px; }}",
        f"{prefix}-chrome-title {{ color: {roles['on_surface_variant']}; font-size: 8px; font-weight: 600; }}",
        f"{prefix}-dot {{ background-color: {roles['primary']}; border-radius: 99px; min-width: 7px; min-height: 7px; }}",
        f"{prefix}-dot2 {{ background-color: {roles['secondary']}; border-radius: 99px; min-width: 7px; min-height: 7px; }}",
        f"{prefix}-dot3 {{ background-color: {roles['tertiary']}; border-radius: 99px; min-width: 7px; min-height: 7px; }}",
        f"{prefix}-sidebar {{ background-color: {roles['surface_container_low']}; border-radius: 0 0 0 10px; padding: 9px 7px; }}",
        f"{prefix}-side-item {{ background-color: {roles['on_surface_variant']}; opacity: 0.32; border-radius: 99px; min-height: 4px; min-width: 28px; }}",
        f"{prefix}-side-item-active {{ background-color: {roles['primary']}; border-radius: 99px; min-height: 4px; min-width: 36px; }}",
        f"{prefix}-main {{ background-color: {roles['surface']}; border-radius: 0 0 10px 0; padding: 10px; }}",
        f"{prefix}-heading {{ color: {roles['on_surface']}; font-weight: 700; font-size: 11px; }}",
        f"{prefix}-subtext {{ color: {roles['on_surface_variant']}; font-size: 8px; }}",
        f"{prefix}-card {{ background-color: {roles['surface_container_high']}; border-radius: 8px; padding: 8px; }}",
        f"{prefix}-card-title {{ color: {roles['on_surface']}; font-weight: 600; font-size: 9px; }}",
        f"{prefix}-card-line {{ background-color: {roles['on_surface_variant']}; opacity: 0.30; border-radius: 99px; min-height: 4px; }}",
        f"{prefix}-primary-button {{ background-color: {roles['primary']}; color: {roles['on_primary']}; border-radius: 99px; padding: 3px 11px; font-size: 9px; font-weight: 700; }}",
        f"{prefix}-tonal-button {{ background-color: {roles['secondary_container']}; color: {roles['on_secondary_container']}; border-radius: 99px; padding: 3px 11px; font-size: 9px; font-weight: 600; }}",
        f"{prefix}-icon-button {{ background-color: {roles['tertiary_container']}; border-radius: 99px; min-width: 20px; min-height: 20px; }}",
    ]
    return lines


def render_preview_css(palette: Palette) -> str:
    """CSS for the miniature light and dark app previews and active badges."""
    lines: list[str] = []
    for mode in ("light", "dark"):
        roles = palette.roles(mode)
        lines.extend(_mode_css(palette, mode))
        lines.append(
            f".monet-badge-{mode} {{ background-color: {roles['primary']}; color: {roles['on_primary']}; }}"
        )
    return "\n".join(lines) + "\n"


def render_source_css(colors_list: list[str], selected_index: int) -> str:
    """CSS for the circular wallpaper-color picker buttons."""
    lines = [
        "button.monet-source {"
        " min-width: 28px; min-height: 28px; padding: 0;"
        " border-radius: 999px; background-image: none; box-shadow: none;"
        "}",
        "button.monet-source:hover { box-shadow: 0 0 0 2px alpha(currentColor, 0.25); }",
    ]
    for index, color in enumerate(colors_list):
        foreground = colors.best_foreground(color)
        lines.append(
            f"button.monet-src-{index} {{ background-color: {color}; border: 1px solid alpha(currentColor, 0.30); }}"
        )
        if index == selected_index:
            lines.append(f"button.monet-src-{index}.selected {{ border: 2px solid {foreground}; }}")
        lines.append(f"button.monet-src-{index} image {{ color: {foreground}; }}")
    return "\n".join(lines) + "\n"


def describe_active(active: dict[str, Any]) -> str:
    if not active:
        return "Not applied yet"
    if active.get("reset"):
        return f"Reset at {active.get('timestamp', '?')}"
    scheme = active.get("scheme_label") or active.get("scheme") or "?"
    mode = active.get("mode") or "?"
    seed = active.get("seed") or "?"
    engine = active.get("engine") or "?"
    suffix = "" if active.get("ok", True) else " (with errors)"
    return f"{scheme} · {mode} · seed {seed} · {engine}{suffix}"
