"""Canonical, app-neutral theme document derived from Monet's Palette.

App integrations consume these stable semantic tokens instead of raw Material
roles. The same document drives every generated native theme file.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import colors
from .palette import MATERIAL_ROLES, SEMANTIC_ROLES, Palette

SCHEMA_VERSION = 1

UI_TOKENS: tuple[str, ...] = (
    "background",
    "foreground",
    "surface",
    "surface_dim",
    "surface_bright",
    "surface_lowest",
    "surface_low",
    "surface_container",
    "surface_high",
    "surface_highest",
    "surface_variant",
    "on_surface",
    "on_surface_variant",
    "outline",
    "outline_variant",
    "accent",
    "on_accent",
    "accent_container",
    "on_accent_container",
    "secondary",
    "on_secondary",
    "secondary_container",
    "on_secondary_container",
    "tertiary",
    "on_tertiary",
    "tertiary_container",
    "on_tertiary_container",
    "error",
    "on_error",
    "error_container",
    "on_error_container",
    "success",
    "on_success",
    "success_container",
    "on_success_container",
    "warning",
    "on_warning",
    "warning_container",
    "on_warning_container",
    "link",
    "selection",
    "selection_foreground",
    "border",
    "border_focus",
    "shadow",
    "scrim",
)

TERMINAL_ANSI_TOKENS: tuple[str, ...] = (
    "black",
    "red",
    "green",
    "yellow",
    "blue",
    "magenta",
    "cyan",
    "white",
    "bright_black",
    "bright_red",
    "bright_green",
    "bright_yellow",
    "bright_blue",
    "bright_magenta",
    "bright_cyan",
    "bright_white",
)

TERMINAL_TOKENS: tuple[str, ...] = (
    "foreground",
    "background",
    "cursor",
    "cursor_foreground",
    "selection_background",
    "selection_foreground",
    "titlebar_background",
    "titlebar_foreground",
    *TERMINAL_ANSI_TOKENS,
)

SYNTAX_TOKENS: tuple[str, ...] = (
    "text",
    "comment",
    "keyword",
    "storage",
    "string",
    "escape",
    "number",
    "constant",
    "function",
    "type",
    "variable",
    "parameter",
    "property",
    "operator",
    "punctuation",
    "tag",
    "attribute",
    "heading",
    "link",
    "invalid",
    "added",
    "deleted",
    "modified",
)


def _shift_lightness(value: str, delta: float) -> str:
    lightness, chroma, hue = colors.hex_to_oklch(value)
    return colors.oklch_to_hex(colors.clamp(lightness + delta), chroma, hue)


def _ui_tokens(roles: dict[str, str]) -> dict[str, str]:
    return {
        "background": roles["background"],
        "foreground": roles["on_background"],
        "surface": roles["surface"],
        "surface_dim": roles["surface_dim"],
        "surface_bright": roles["surface_bright"],
        "surface_lowest": roles["surface_container_lowest"],
        "surface_low": roles["surface_container_low"],
        "surface_container": roles["surface_container"],
        "surface_high": roles["surface_container_high"],
        "surface_highest": roles["surface_container_highest"],
        "surface_variant": roles["surface_variant"],
        "on_surface": roles["on_surface"],
        "on_surface_variant": roles["on_surface_variant"],
        "outline": roles["outline"],
        "outline_variant": roles["outline_variant"],
        "accent": roles["primary"],
        "on_accent": roles["on_primary"],
        "accent_container": roles["primary_container"],
        "on_accent_container": roles["on_primary_container"],
        "secondary": roles["secondary"],
        "on_secondary": roles["on_secondary"],
        "secondary_container": roles["secondary_container"],
        "on_secondary_container": roles["on_secondary_container"],
        "tertiary": roles["tertiary"],
        "on_tertiary": roles["on_tertiary"],
        "tertiary_container": roles["tertiary_container"],
        "on_tertiary_container": roles["on_tertiary_container"],
        "error": roles["error"],
        "on_error": roles["on_error"],
        "error_container": roles["error_container"],
        "on_error_container": roles["on_error_container"],
        "success": roles["success"],
        "on_success": roles["on_success"],
        "success_container": roles["success_container"],
        "on_success_container": roles["on_success_container"],
        "warning": roles["warning"],
        "on_warning": roles["on_warning"],
        "warning_container": roles["warning_container"],
        "on_warning_container": roles["on_warning_container"],
        "link": roles["primary"],
        "selection": roles["primary_container"],
        "selection_foreground": roles["on_primary_container"],
        "border": roles["outline_variant"],
        "border_focus": roles["primary"],
        "shadow": roles["shadow"],
        "scrim": roles["scrim"],
    }


def _terminal_tokens(roles: dict[str, str], mode: str) -> dict[str, str]:
    if mode == "dark":
        black = roles["surface_container_lowest"]
        bright_black = roles["outline"]
        white = roles["on_surface_variant"]
        bright_white = roles["on_surface"]
        bright_shift = 0.12
    else:
        black = roles["on_surface"]
        bright_black = roles["on_surface_variant"]
        white = roles["surface_container_highest"]
        bright_white = roles["surface_container_lowest"]
        bright_shift = -0.10

    base = {
        "red": roles["error"],
        "green": roles["success"],
        "yellow": roles["warning"],
        "blue": roles["primary"],
        "magenta": roles["tertiary"],
        "cyan": roles["secondary"],
    }
    tokens: dict[str, str] = {
        "foreground": roles["on_surface"],
        "background": roles["surface"],
        "cursor": roles["primary"],
        "cursor_foreground": roles["on_primary"],
        "selection_background": roles["primary_container"],
        "selection_foreground": roles["on_primary_container"],
        "titlebar_background": roles["surface_container"],
        "titlebar_foreground": roles["on_surface"],
        "black": black,
        "bright_black": bright_black,
        "white": white,
        "bright_white": bright_white,
    }
    for name, value in base.items():
        tokens[name] = value
        tokens[f"bright_{name}"] = _shift_lightness(value, bright_shift)
    return {token: tokens[token] for token in TERMINAL_TOKENS}


def _syntax_tokens(roles: dict[str, str]) -> dict[str, str]:
    return {
        "text": roles["on_surface"],
        "comment": roles["on_surface_variant"],
        "keyword": roles["primary"],
        "storage": roles["secondary"],
        "string": roles["tertiary"],
        "escape": roles["warning"],
        "number": roles["secondary"],
        "constant": roles["secondary"],
        "function": roles["primary"],
        "type": roles["tertiary"],
        "variable": roles["on_surface"],
        "parameter": roles["on_surface_variant"],
        "property": roles["on_surface_variant"],
        "operator": roles["on_surface_variant"],
        "punctuation": roles["on_surface_variant"],
        "tag": roles["primary"],
        "attribute": roles["secondary"],
        "heading": roles["primary"],
        "link": roles["primary"],
        "invalid": roles["error"],
        "added": roles["success"],
        "deleted": roles["error"],
        "modified": roles["warning"],
    }


@dataclass(frozen=True)
class ModeTheme:
    palette: dict[str, str]
    ui: dict[str, str]
    terminal: dict[str, str]
    syntax: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "palette": dict(self.palette),
            "ui": dict(self.ui),
            "terminal": dict(self.terminal),
            "syntax": dict(self.syntax),
        }


@dataclass(frozen=True)
class ThemeDocument:
    schema_version: int
    engine: str
    scheme: str
    scheme_label: str
    seed: str
    source_index: int
    source_colors: tuple[str, ...]
    light: ModeTheme
    dark: ModeTheme

    def mode(self, mode: str) -> ModeTheme:
        return self.dark if mode == "dark" else self.light

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "engine": self.engine,
            "scheme": self.scheme,
            "scheme_label": self.scheme_label,
            "seed": self.seed,
            "source_index": self.source_index,
            "source_colors": list(self.source_colors),
            "light": self.light.to_dict(),
            "dark": self.dark.to_dict(),
        }

    @classmethod
    def from_palette(cls, palette: Palette) -> "ThemeDocument":
        def build(mode: str) -> ModeTheme:
            source = palette.roles(mode)
            roles = {
                name: source[name]
                for name in (*MATERIAL_ROLES, *SEMANTIC_ROLES)
                if name in source
            }
            return ModeTheme(
                palette=roles,
                ui=_ui_tokens(roles),
                terminal=_terminal_tokens(roles, mode),
                syntax=_syntax_tokens(roles),
            )

        return cls(
            schema_version=SCHEMA_VERSION,
            engine=palette.engine,
            scheme=palette.scheme,
            scheme_label=palette.scheme_label,
            seed=palette.seed,
            source_index=palette.source_index,
            source_colors=tuple(palette.source_colors),
            light=build("light"),
            dark=build("dark"),
        )
