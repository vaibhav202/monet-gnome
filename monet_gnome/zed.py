"""Zed editor theming from Monet's canonical ThemeDocument.

Zed reads theme families from ``<config>/zed/themes/*.json`` and selects themes
in ``<config>/zed/settings.json``.  Monet writes one native family with light
and dark variants and points Zed's theme setting at them, editing only that
top-level property so comments, trailing commas and unknown settings survive.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from . import colors, paths
from .jsonc import parse_jsonc, remove_property, set_property
from .state import State
from .theme_document import TERMINAL_ANSI_TOKENS, ModeTheme, ThemeDocument
from .util import atomic_write, read_text

THEME_FAMILY = "Monet"
LIGHT_THEME = "Monet Light"
DARK_THEME = "Monet Dark"
THEME_ID = "monet"
STATE_KEY = "zed.theme"


def settings_path() -> Path:
    return paths.CONFIG_HOME / "zed" / "settings.json"


def themes_dir() -> Path:
    return paths.CONFIG_HOME / "zed" / "themes"


def theme_path() -> Path:
    return themes_dir() / f"{THEME_ID}.json"


def available() -> tuple[bool, str]:
    config_dir = paths.CONFIG_HOME / "zed"
    executables = [shutil.which("zed"), shutil.which("zeditor")]
    legacy_dirs = (
        Path.home() / ".local" / "zed.app",
        Path.home() / ".local" / "share" / "zed",
    )
    if any(executables) or config_dir.is_dir() or any(p.exists() for p in legacy_dirs):
        return True, "Native Zed theme family and settings selection"
    return False, "Zed is not installed"


def has_state(state: State) -> bool:
    if str(theme_path()) in state.data.get("files", {}):
        return True
    return STATE_KEY in state.data.get("original", {})


# ---------------------------------------------------------------------------
# Theme rendering


def _color(value: str, alpha: str = "ff") -> str:
    return f"#{value.lstrip('#').lower()}{alpha}"


def _mix(first: str, second: str, amount: float) -> str:
    first_rgb = colors.hex_to_rgb(first)
    second_rgb = colors.hex_to_rgb(second)
    mixed = tuple(
        round(a * (1.0 - amount) + b * amount)
        for a, b in zip(first_rgb, second_rgb)
    )
    return colors.rgb_to_hex(*mixed)


def _highlight(
    color: str,
    *,
    font_style: str | None = None,
    font_weight: int | None = None,
) -> dict[str, Any]:
    return {
        "color": _color(color),
        "font_style": font_style,
        "font_weight": font_weight,
    }


def _syntax_style(theme: ModeTheme) -> dict[str, dict[str, Any]]:
    syntax = theme.syntax

    def color(name: str) -> str:
        return syntax[name]

    entries: dict[str, tuple[str, str | None, int | None]] = {
        "attribute": (color("attribute"), None, None),
        "boolean": (color("constant"), None, None),
        "comment": (color("comment"), None, None),
        "comment.doc": (color("comment"), None, None),
        "constant": (color("constant"), None, None),
        "constructor": (color("function"), None, None),
        "diff.minus": (color("deleted"), None, None),
        "diff.plus": (color("added"), None, None),
        "embedded": (color("text"), None, None),
        "emphasis": (color("heading"), "italic", None),
        "emphasis.strong": (color("heading"), None, 700),
        "enum": (color("type"), None, None),
        "function": (color("function"), None, None),
        "hint": (color("comment"), None, None),
        "keyword": (color("keyword"), None, None),
        "label": (color("attribute"), None, None),
        "link_text": (color("link"), "italic", None),
        "link_uri": (color("link"), None, None),
        "namespace": (color("type"), None, None),
        "number": (color("number"), None, None),
        "operator": (color("operator"), None, None),
        "predictive": (color("comment"), "italic", None),
        "preproc": (color("storage"), None, None),
        "primary": (color("text"), None, None),
        "property": (color("property"), None, None),
        "punctuation": (color("punctuation"), None, None),
        "punctuation.bracket": (color("punctuation"), None, None),
        "punctuation.delimiter": (color("punctuation"), None, None),
        "punctuation.list_marker": (color("keyword"), None, None),
        "punctuation.markup": (color("keyword"), None, None),
        "punctuation.special": (color("escape"), None, None),
        "selector": (color("tag"), None, None),
        "selector.pseudo": (color("attribute"), None, None),
        "string": (color("string"), None, None),
        "string.escape": (color("escape"), None, None),
        "string.regex": (color("string"), None, None),
        "string.special": (color("escape"), None, None),
        "string.special.symbol": (color("constant"), None, None),
        "tag": (color("tag"), None, None),
        "text.literal": (color("string"), None, None),
        "title": (color("heading"), None, 400),
        "type": (color("type"), None, None),
        "variable": (color("variable"), None, None),
        "variable.parameter": (color("parameter"), None, None),
        "variable.special": (color("constant"), None, None),
        "variant": (color("type"), None, None),
    }
    return {
        name: _highlight(value, font_style=style, font_weight=weight)
        for name, (value, style, weight) in entries.items()
    }


def _players(theme: ModeTheme) -> list[dict[str, str]]:
    ui = theme.ui
    colors_list = [
        ui["accent"],
        ui["error"],
        ui["tertiary"],
        ui["secondary"],
        ui["success"],
        ui["warning"],
        ui["tertiary_container"],
        ui["secondary_container"],
    ]
    return [
        {
            "background": _color(value),
            "cursor": _color(value),
            "selection": _color(value, "3d"),
        }
        for value in colors_list
    ]


def _style(theme: ModeTheme) -> dict[str, Any]:
    ui = theme.ui
    terminal = theme.terminal

    def c(name: str, alpha: str = "ff") -> str:
        return _color(ui[name], alpha)

    # Material borders: blend the outline role toward the container surface so
    # pane and status borders stay visible without the high-contrast outline
    # colors that made earlier themes look harsh.  Focused borders keep the
    # accent role so focus states remain clearly distinguishable.
    border = _mix(ui["outline_variant"], ui["surface_container"], 0.4)
    border_variant = _mix(ui["outline_variant"], ui["surface_container"], 0.55)

    background = terminal["background"]
    style: dict[str, Any] = {
        "accents": [
            c("accent"),
            c("secondary"),
            c("tertiary"),
            c("error"),
            c("warning"),
            c("success"),
        ],
        "background": c("background"),
        "background.appearance": "opaque",
        "border": _color(border),
        "border.disabled": _color(border, "80"),
        "border.focused": c("border_focus"),
        "border.selected": c("accent"),
        "border.transparent": c("outline_variant", "00"),
        "border.variant": _color(border_variant),
        "conflict": c("warning"),
        "conflict.background": c("warning_container"),
        "conflict.border": c("warning", "66"),
        "created": c("success"),
        "created.background": c("success_container"),
        "created.border": c("success", "66"),
        "deleted": c("error"),
        "deleted.background": c("error_container"),
        "deleted.border": c("error", "66"),
        "drop_target.background": c("accent", "80"),
        "editor.active_line.background": c("surface_high", "80"),
        "editor.active_line_number": c("foreground"),
        "editor.active_wrap_guide": c("outline_variant", "1a"),
        "editor.background": c("surface_lowest"),
        "editor.document_highlight.bracket_background": c("accent", "33"),
        "editor.document_highlight.read_background": c("accent", "1a"),
        "editor.document_highlight.write_background": c("warning", "33"),
        "editor.foreground": c("on_surface"),
        "editor.gutter.background": c("surface_lowest"),
        "editor.highlighted_line.background": c("surface_container", "80"),
        "editor.indent_guide": c("outline_variant", "66"),
        "editor.indent_guide_active": c("outline"),
        "editor.invisible": c("on_surface_variant", "99"),
        "editor.line_number": c("on_surface_variant"),
        "editor.subheader.background": c("surface_container"),
        "editor.wrap_guide": c("outline_variant", "1a"),
        "element.active": c("surface_highest"),
        "element.background": c("surface_container"),
        "element.disabled": c("surface_container", "80"),
        "element.hover": c("surface_high"),
        "element.selected": c("surface_highest"),
        "elevated_surface.background": c("surface_high"),
        "error": c("error"),
        "error.background": c("error_container"),
        "error.border": c("error", "66"),
        "ghost_element.active": c("surface_high"),
        "ghost_element.background": c("surface", "00"),
        "ghost_element.disabled": c("surface_container", "80"),
        "ghost_element.hover": c("surface_high"),
        "ghost_element.selected": c("surface_highest"),
        "hidden": c("on_surface_variant"),
        "hidden.background": c("surface_variant", "1a"),
        "hidden.border": _color(border_variant),
        "hint": c("secondary"),
        "hint.background": c("secondary_container", "1a"),
        "hint.border": c("secondary", "66"),
        "icon": c("on_surface"),
        "icon.accent": c("accent"),
        "icon.disabled": c("on_surface_variant", "80"),
        "icon.muted": c("on_surface_variant"),
        "icon.placeholder": c("on_surface_variant", "cc"),
        "ignored": c("on_surface_variant"),
        "ignored.background": c("surface_variant", "1a"),
        "ignored.border": _color(border_variant),
        "info": c("link"),
        "info.background": c("accent_container", "40"),
        "info.border": c("accent", "66"),
        "link_text.hover": c("accent"),
        "modified": c("warning"),
        "modified.background": c("warning_container"),
        "modified.border": c("warning", "66"),
        "pane.focused_border": c("border_focus"),
        "pane_group.border": _color(border_variant),
        "panel.background": c("surface_low"),
        "panel.focused_border": None,
        "panel.indent_guide": c("outline_variant", "66"),
        "panel.indent_guide_active": c("outline"),
        "panel.indent_guide_hover": c("outline_variant"),
        "players": _players(theme),
        "predictive": c("secondary"),
        "predictive.background": c("secondary_container", "1a"),
        "predictive.border": c("secondary", "66"),
        "renamed": c("accent"),
        "renamed.background": c("accent_container", "40"),
        "renamed.border": c("accent", "66"),
        "scrollbar.thumb.background": c("outline_variant", "80"),
        "scrollbar.thumb.border": _color(border_variant),
        "scrollbar.thumb.hover_background": c("outline_variant"),
        "scrollbar.track.background": c("surface", "00"),
        "scrollbar.track.border": _color(border_variant, "66"),
        "search.match_background": c("accent", "66"),
        "search.active_match_background": c("warning", "66"),
        "status_bar.background": c("surface_container"),
        "success": c("success"),
        "success.background": c("success_container"),
        "success.border": c("success", "66"),
        "surface.background": c("surface_container"),
        "tab.active_background": c("surface"),
        "tab.inactive_background": c("surface_container"),
        "tab_bar.background": c("surface_container"),
        "terminal.background": _color(background),
        "terminal.foreground": _color(terminal["foreground"]),
        "terminal.bright_foreground": _color(terminal["bright_white"]),
        "terminal.dim_foreground": _color(terminal["bright_black"]),
        "terminal.ansi.background": _color(background),
        "text": c("on_surface"),
        "text.accent": c("accent"),
        "text.disabled": c("on_surface_variant", "80"),
        "text.muted": c("on_surface_variant"),
        "text.placeholder": c("on_surface_variant", "cc"),
        "title_bar.background": c("background"),
        "title_bar.inactive_background": c("surface_low"),
        "toolbar.background": c("surface_container"),
        "unreachable": c("on_surface_variant", "99"),
        "unreachable.background": c("surface_variant", "1a"),
        "unreachable.border": _color(border_variant),
        "warning": c("warning"),
        "warning.background": c("warning_container"),
        "warning.border": c("warning", "66"),
        "syntax": _syntax_style(theme),
    }
    for token in TERMINAL_ANSI_TOKENS:
        style[f"terminal.ansi.{token}"] = _color(terminal[token])
    for token in (
        "black",
        "red",
        "green",
        "yellow",
        "blue",
        "magenta",
        "cyan",
        "white",
    ):
        style[f"terminal.ansi.dim_{token}"] = _color(
            _mix(terminal[token], background, 0.55)
        )
    return style


def render_theme(document: ThemeDocument) -> str:
    payload = {
        "$schema": "https://zed.dev/schema/themes/v0.2.0.json",
        "name": THEME_FAMILY,
        "author": "Monet GNOME",
        "themes": [
            {
                "name": LIGHT_THEME,
                "appearance": "light",
                "style": _style(document.light),
            },
            {
                "name": DARK_THEME,
                "appearance": "dark",
                "style": _style(document.dark),
            },
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------------------
# Settings editing

# Keep these aliases: callers and tests use zed's settings helpers.
_set_property = set_property
_remove_property = remove_property


def _theme_setting() -> dict[str, str]:
    return {"mode": "system", "light": LIGHT_THEME, "dark": DARK_THEME}


def apply(
    document: ThemeDocument, state: State, *, dry_run: bool = False
) -> tuple[str, list[str]]:
    warnings: list[str] = []
    settings = settings_path()
    existing = read_text(settings) or ""
    parse_ok = True
    present = False
    original_value: Any = None
    if existing.strip():
        try:
            parsed = parse_jsonc(existing)
        except (ValueError, json.JSONDecodeError) as error:
            parse_ok = False
            warnings.append(f"Could not parse Zed settings.json: {error}")
        else:
            if isinstance(parsed, dict) and "theme" in parsed:
                present = True
                original_value = parsed["theme"]
            elif parsed is not None and not isinstance(parsed, dict):
                parse_ok = False
                warnings.append("Zed settings.json must contain a JSON object")

    if not dry_run:
        path = theme_path()
        state.backup_file(path)
        atomic_write(path, render_theme(document), mode=0o644)
        if parse_ok:
            state.remember_original(
                STATE_KEY,
                {
                    "present": present,
                    "value": original_value,
                    "settings_existed": settings.exists(),
                },
            )
            atomic_write(settings, _set_property(existing, "theme", _theme_setting()))
        else:
            warnings.append(
                "Zed settings.json was left untouched; select Monet Light/Dark manually"
            )

    detail = f"{THEME_FAMILY} theme family"
    if parse_ok:
        detail += " · settings updated"
    if dry_run:
        detail += " (dry run)"
    return detail, warnings


def reset(state: State, *, dry_run: bool = False) -> tuple[str, list[str]]:
    if dry_run:
        return "Would restore Zed settings and remove the Monet theme", []

    warnings: list[str] = []
    record = state.data.get("original", {}).get(STATE_KEY)
    settings = settings_path()
    if isinstance(record, dict):
        existing = read_text(settings) or ""
        try:
            if record.get("present"):
                updated = _set_property(existing, "theme", record.get("value"))
            else:
                updated, _ = _remove_property(existing, "theme")
            should_keep = bool(record.get("settings_existed"))
            if not should_keep:
                try:
                    parsed = parse_jsonc(updated)
                except (ValueError, json.JSONDecodeError):
                    parsed = None
                if parsed is None or parsed == {}:
                    try:
                        settings.unlink()
                    except FileNotFoundError:
                        pass
                else:
                    atomic_write(settings, updated if updated.endswith("\n") else updated + "\n")
            elif updated:
                atomic_write(settings, updated if updated.endswith("\n") else updated + "\n")
            state.data["original"].pop(STATE_KEY, None)
        except (ValueError, json.JSONDecodeError) as error:
            warnings.append(f"Could not restore Zed settings.json: {error}")
    state.save()
    state.restore_file(theme_path())
    if warnings:
        return "Removed the Monet Zed theme; settings need attention", warnings
    return "Restored Zed settings and removed the Monet theme", warnings


__all__ = [
    "DARK_THEME",
    "LIGHT_THEME",
    "STATE_KEY",
    "THEME_FAMILY",
    "THEME_ID",
    "apply",
    "available",
    "has_state",
    "parse_jsonc",
    "render_theme",
    "reset",
    "settings_path",
    "theme_path",
    "themes_dir",
]
