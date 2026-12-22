"""Ptyxis terminal theming from Monet's canonical ThemeDocument.

Ptyxis reads named ``.palette`` files from its XDG data directory and stores the
selected palette id in each profile.  Monet writes one native palette and points
existing profiles at it, remembering their previous choices for Reset.
"""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from . import gsettings, paths
from .state import State
from .theme_document import TERMINAL_ANSI_TOKENS, ThemeDocument
from .util import atomic_write

PALETTE_ID = "Monet"
PALETTE_NAME = "Monet"
SCHEMA = "org.gnome.Ptyxis"
PROFILE_SCHEMA = "org.gnome.Ptyxis.Profile"
PROFILE_ROOT = "/org/gnome/Ptyxis/Profiles"
STATE_PREFIX = "ptyxis.palette:"


def palette_path() -> Path:
    return paths.DATA_HOME / "org.gnome.Ptyxis" / "palettes" / f"{PALETTE_ID}.palette"


def available() -> tuple[bool, str]:
    if not (gsettings.has_schema(SCHEMA) and gsettings.has_schema(PROFILE_SCHEMA)):
        return False, "Ptyxis is not installed"
    return True, "Native ANSI palette and profile selection"


def has_state(state: State) -> bool:
    if str(palette_path()) in state.data.get("files", {}):
        return True
    return any(key.startswith(STATE_PREFIX) for key in state.data.get("original", {}))


def _profile_path(uuid: str) -> str:
    return f"{PROFILE_ROOT}/{uuid}/"


def _profile_settings(uuid: str) -> Gio.Settings | None:
    source = Gio.SettingsSchemaSource.get_default()
    if source is None:
        return None
    try:
        schema = source.lookup(PROFILE_SCHEMA, True)
    except (GLib.Error, TypeError):
        return None
    if schema is None:
        return None
    try:
        return Gio.Settings.new_full(schema, None, _profile_path(uuid))
    except (GLib.Error, TypeError):
        try:
            return Gio.Settings.new_with_path(PROFILE_SCHEMA, _profile_path(uuid))
        except (GLib.Error, TypeError):
            return None


def profile_uuids() -> list[str]:
    uuids: list[str] = []
    default = gsettings.get_string(SCHEMA, "default-profile-uuid", "")
    if default:
        uuids.append(default)
    for uuid in gsettings.get_strv(SCHEMA, "profile-uuids", []):
        if uuid and uuid not in uuids:
            uuids.append(uuid)
    return uuids


def render_palette(document: ThemeDocument) -> str:
    lines = [
        "[Palette]",
        f"Name={PALETTE_NAME}",
        "UseSystemAccent=false",
        "",
    ]
    for mode, section in (("light", "Light"), ("dark", "Dark")):
        terminal = document.mode(mode).terminal
        lines.append(f"[{section}]")
        for token, key in (
            ("foreground", "Foreground"),
            ("background", "Background"),
            ("titlebar_background", "TitlebarBackground"),
            ("titlebar_foreground", "TitlebarForeground"),
            ("cursor", "Cursor"),
        ):
            lines.append(f"{key}={terminal[token]}")
        for index, token in enumerate(TERMINAL_ANSI_TOKENS):
            lines.append(f"Color{index}={terminal[token]}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def apply(
    document: ThemeDocument, state: State, *, dry_run: bool = False
) -> tuple[str, list[str]]:
    uuids = profile_uuids()
    warnings: list[str] = []
    changed = 0

    if not dry_run:
        path = palette_path()
        state.backup_file(path)
        atomic_write(path, render_palette(document), mode=0o644)

    for uuid in uuids:
        settings = _profile_settings(uuid)
        if settings is None:
            warnings.append(f"Could not open Ptyxis profile {uuid}")
            continue
        try:
            current = settings.get_string("palette")
        except (GLib.Error, TypeError):
            warnings.append(f"Could not read the palette of Ptyxis profile {uuid}")
            continue
        if not dry_run:
            state.remember_original(f"{STATE_PREFIX}{uuid}", current)
        if current != PALETTE_ID:
            changed += 1
            if not dry_run:
                try:
                    settings.set_string("palette", PALETTE_ID)
                except (GLib.Error, TypeError):
                    warnings.append(f"Could not update Ptyxis profile {uuid}")

    if not dry_run:
        gsettings.sync()
    if not uuids:
        warnings.append("Launch Ptyxis once to create a profile, then apply again")
        detail = f"{PALETTE_NAME} palette"
    else:
        detail = f"{PALETTE_NAME} palette · {len(uuids)} profile(s)"
    if dry_run:
        detail += " (dry run)"
    elif changed:
        detail += f" · {changed} updated"
    return detail, warnings


def reset(state: State, *, dry_run: bool = False) -> tuple[str, list[str]]:
    keys = [
        key
        for key in state.data.get("original", {})
        if key.startswith(STATE_PREFIX)
    ]
    warnings: list[str] = []
    restored = 0
    for key in keys:
        uuid = key[len(STATE_PREFIX):]
        original = state.data["original"][key]
        if dry_run:
            restored += 1
            continue
        state.data["original"].pop(key, None)
        settings = _profile_settings(uuid)
        if settings is None:
            warnings.append(f"Could not open Ptyxis profile {uuid}")
            continue
        try:
            settings.set_string("palette", str(original))
            restored += 1
        except (GLib.Error, TypeError):
            warnings.append(f"Could not restore Ptyxis profile {uuid}")

    if not dry_run:
        state.save()
        state.restore_file(palette_path())
        gsettings.sync()

    if dry_run:
        return (
            f"Would restore {restored} profile(s) and remove the Monet palette",
            warnings,
        )
    if restored:
        return f"Restored {restored} Ptyxis profile(s) and removed the Monet palette", warnings
    return "Removed the Monet Ptyxis palette", warnings


__all__ = [
    "PALETTE_ID",
    "PALETTE_NAME",
    "PROFILE_SCHEMA",
    "SCHEMA",
    "STATE_PREFIX",
    "apply",
    "available",
    "has_state",
    "palette_path",
    "profile_uuids",
    "render_palette",
    "reset",
]
