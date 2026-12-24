"""Google Material Symbols (rounded) as a symbolic-only icon theme.

The theme ships a mapped subset of Material Symbols Rounded SVGs
(Apache-2.0, see ``data/icons/material-symbols/LICENSE``) under familiar
GNOME ``*-symbolic`` names.  It contains only symbolic icons and inherits
Adwaita/hicolor for everything else, so app logos and other colorful
icons are unchanged — panel indicators, buttons and menu icons follow
the Material style when the theme is selected.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from . import gsettings, paths
from .state import State
from .util import atomic_write

THEME_NAME = "MonetMaterialSymbols"
SCHEMA = "org.gnome.desktop.interface"
KEY = "icon-theme"
STATE_KEY = "material-icons.icon-theme"
INDEX_NAME = "index.theme"
DEFAULT_ICON_THEME = "Adwaita"


def source_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "icons" / "material-symbols"


def theme_dir() -> Path:
    return paths.DATA_HOME / "icons" / THEME_NAME


def index_path() -> Path:
    return theme_dir() / INDEX_NAME


def available() -> tuple[bool, str]:
    if (source_dir() / INDEX_NAME).is_file():
        return True, "Material Symbols rounded symbolic icon theme"
    return False, "Material Symbols icon set is missing"


def has_state(state: State) -> bool:
    if str(index_path()) in state.data.get("files", {}):
        return True
    return STATE_KEY in state.data.get("original", {})


def apply_theme(state: State) -> list[str]:
    warnings: list[str] = []
    source = source_dir()
    target = theme_dir()
    state.backup_file(index_path())
    target.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source / "symbolic", target / "symbolic", dirs_exist_ok=True)
    atomic_write(index_path(), (source / INDEX_NAME).read_text(encoding="utf-8"), mode=0o644)
    if not gsettings.set_string(SCHEMA, KEY, THEME_NAME, state=state, remember_key=STATE_KEY):
        warnings.append("Could not set the MonetMaterialSymbols icon theme")
    return warnings


def remove_theme(state: State) -> list[str]:
    warnings: list[str] = []
    record = state.data.get("files", {}).get(str(index_path()))
    existed = bool(record.get("existed")) if isinstance(record, dict) else False

    original = state.data["original"].pop(STATE_KEY, None)
    if gsettings.has_key(SCHEMA, KEY):
        if isinstance(original, str) and original:
            gsettings.set_string(SCHEMA, KEY, original)
        elif gsettings.get_string(SCHEMA, KEY, "") == THEME_NAME:
            gsettings.set_string(SCHEMA, KEY, DEFAULT_ICON_THEME)

    state.restore_file(index_path())
    if not existed:
        shutil.rmtree(theme_dir(), ignore_errors=True)
    return warnings
