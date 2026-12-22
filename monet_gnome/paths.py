"""Application paths and constants."""

from __future__ import annotations

import os
from pathlib import Path

APP_ID = "io.github.monetgnome.Monet"
APP_NAME = "Monet"
APP_SUMMARY = "Material You theming for GNOME"
VERSION = "0.1.0"

_XDG_CONFIG = os.environ.get("XDG_CONFIG_HOME")
_XDG_DATA = os.environ.get("XDG_DATA_HOME")
_XDG_STATE = os.environ.get("XDG_STATE_HOME")
_XDG_CACHE = os.environ.get("XDG_CACHE_HOME")
_HOME = Path(os.path.expanduser("~"))

CONFIG_HOME = Path(_XDG_CONFIG) if _XDG_CONFIG else _HOME / ".config"
DATA_HOME = Path(_XDG_DATA) if _XDG_DATA else _HOME / ".local" / "share"
STATE_HOME = Path(_XDG_STATE) if _XDG_STATE else _HOME / ".local" / "state"
CACHE_HOME = Path(_XDG_CACHE) if _XDG_CACHE else _HOME / ".cache"

CONFIG_DIR = CONFIG_HOME / "monet-gnome"
STATE_DIR = STATE_HOME / "monet-gnome"
CACHE_DIR = CACHE_HOME / "monet-gnome"
BACKUP_DIR = STATE_DIR / "backup"

CONFIG_FILE = CONFIG_DIR / "config.json"
STATE_FILE = STATE_DIR / "state.json"
MATUGEN_CONFIG_FILE = STATE_DIR / "matugen.toml"

INSTALL_DIR = DATA_HOME / "monet-gnome"
VENDORED_MATUGEN = INSTALL_DIR / "bin" / "matugen"

SYSTEMD_UNIT = "monet-gnome.service"
SYSTEMD_UNIT_FILE = CONFIG_HOME / "systemd" / "user" / SYSTEMD_UNIT
DESKTOP_FILE = DATA_HOME / "applications" / f"{APP_ID}.desktop"
ICON_FILE = DATA_HOME / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"


def ensure_directories() -> None:
    for directory in (CONFIG_DIR, STATE_DIR, CACHE_DIR, BACKUP_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def project_root() -> Path:
    """Return the root of the source tree (or installed data directory)."""
    return Path(__file__).resolve().parent.parent


def matugen_candidates() -> list[Path]:
    candidates: list[Path] = []
    env_value = os.environ.get("MONET_MATUGEN")
    if env_value:
        candidates.append(Path(env_value).expanduser())

    # A vendored binary installed by install.sh.
    candidates.append(VENDORED_MATUGEN)

    # A binary installed by the user next to the app.
    candidates.append(_HOME / ".local" / "bin" / "matugen")
    candidates.append(project_root() / "bin" / "matugen")

    # System locations.
    candidates.extend(
        [
            Path("/usr/local/bin/matugen"),
            Path("/usr/bin/matugen"),
            Path("/bin/matugen"),
        ]
    )
    return candidates
