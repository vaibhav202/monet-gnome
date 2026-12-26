"""Accent-tinted default folder icons.

Monet's only icon-theme intervention: a tiny per-user theme that inherits
the default Adwaita icon theme and overrides just the folder glyphs
(``folder``, ``folder-open``, ``inode-directory`` and Adwaita's special
place folders such as ``user-desktop``/``folder-documents``) recolored
from the system Adwaita artwork into the active Monet accent.  It only
applies while the Adwaita family is the selected icon theme; third-party
themes keep their own folder designs untouched.  The source SVGs and
PNG are read from the installed Adwaita theme at apply time and recolored
in OKLCH (accent hue/chroma, source lightness preserved), so nothing
icon-artwork is vendored or redistributed and every other icon keeps
following the user's chosen theme.
"""

from __future__ import annotations

import fcntl
import os
import re
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import colors, gsettings, paths
from .state import State
from .util import atomic_write

THEME_NAME = "MonetAccentFolders"
SCHEMA = "org.gnome.desktop.interface"
KEY = "icon-theme"
STATE_KEY = "accent-folders.icon-theme"
INDEX_NAME = "index.theme"
DEFAULT_ICON_THEME = "Adwaita"
# Accent folders only apply on the default GNOME icon theme.  Third-party
# themes (Papirus etc.) have their own folder designs and are left alone.
ADWAITA_FAMILY = ("Adwaita", "Adwaita-dark")

# Legacy MonetMaterialSymbols theme (removed feature): migrated on apply.
LEGACY_THEME_NAME = "MonetMaterialSymbols"
LEGACY_STATE_KEY = "material-icons.icon-theme"

_HEX_RE = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![0-9a-fA-F])")
_THEME_NAME_RE = re.compile(r"[A-Za-z0-9._-]+")

# Adwaita's special-place folder icons: same blue folder artwork with a
# different emblem (Desktop/Home/Documents/Downloads/...).  Without these
# overrides the Desktop icon on the desktop stays blue while every other
# folder follows the accent.
_SPECIAL_PLACE_ICONS = (
    "folder-documents",
    "folder-download",
    "folder-drag-accept",
    "folder-music",
    "folder-pictures",
    "folder-publicshare",
    "folder-remote",
    "folder-templates",
    "folder-videos",
    "user-bookmarks",
    "user-desktop",
    "user-home",
)

# (source subdir in Adwaita, filename) -> same relative path in our theme.
_SOURCES = (
    ("scalable/places", "folder.svg"),
    ("scalable/status", "folder-open.svg"),
    ("scalable/mimetypes", "inode-directory.svg"),
    ("16x16/places", "folder.png"),
    ("16x16/mimetypes", "inode-directory.png"),
    ("16x16/status", "folder-open.png"),
) + tuple(
    ("scalable/places", f"{name}.svg") for name in _SPECIAL_PLACE_ICONS
) + tuple(
    ("16x16/places", f"{name}.png") for name in _SPECIAL_PLACE_ICONS
)


def theme_dir() -> Path:
    return paths.DATA_HOME / "icons" / THEME_NAME


def legacy_theme_dir() -> Path:
    return paths.DATA_HOME / "icons" / LEGACY_THEME_NAME


def index_path() -> Path:
    return theme_dir() / INDEX_NAME


def _adwaita_dir() -> Path | None:
    roots = [Path(entry) for entry in
             os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
             if entry]
    roots.append(Path("/usr/share"))
    roots.append(Path("/usr/local/share"))
    seen: set[Path] = set()
    for root in roots:
        if root in seen:
            continue
        seen.add(root)
        candidate = root / "icons" / "Adwaita"
        if (candidate / "scalable" / "places" / "folder.svg").is_file():
            return candidate
    return None


def available() -> tuple[bool, str]:
    if _adwaita_dir() is not None:
        return True, "Default GNOME folders tinted with the accent color"
    return False, "Adwaita icon theme not found for folder tinting"


def has_state(state: State) -> bool:
    if str(index_path()) in state.data.get("files", {}):
        return True
    if STATE_KEY in state.data.get("original", {}):
        return True
    if LEGACY_STATE_KEY in state.data.get("original", {}):
        return True
    return str(legacy_theme_dir() / INDEX_NAME) in state.data.get("files", {})


@contextmanager
def _install_lock() -> Iterator[None]:
    """Serialize theme installs between concurrent applies (CLI + daemon)."""
    lock_path = paths.STATE_DIR / "accent-folders.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _recolor_hex(value: str, accent_hue: float, accent_chroma: float) -> str:
    value = value.lower()
    if len(value) == 4:
        value = "#" + "".join(char * 2 for char in value[1:])
    lightness, chroma, _hue = colors.hex_to_oklch(value)
    if chroma < 0.02:
        return value  # leave neutrals (shadows, outlines) untouched
    new_chroma = min(0.32, chroma * (accent_chroma / 0.14)) if accent_chroma > 0 else chroma * 0.4
    return colors.oklch_to_hex(lightness, new_chroma, accent_hue)


def recolor_svg(text: str, accent_hex: str) -> str:
    """Recolor every saturated hex paint in an SVG toward the accent."""
    _lightness, accent_chroma, accent_hue = colors.hex_to_oklch(accent_hex)
    cache: dict[str, str] = {}

    def replace(match: re.Match[str]) -> str:
        original = match.group(0)
        if original not in cache:
            cache[original] = _recolor_hex(original, accent_hue, accent_chroma)
        return cache[original]

    return _HEX_RE.sub(replace, text)


def _recolor_png(data: bytes, accent_hex: str) -> bytes | None:
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf, GLib

        loader = GdkPixbuf.PixbufLoader.new()
        loader.write(data)
        loader.close()
        pixbuf = loader.get_pixbuf()
        if pixbuf is None:
            return None
        width, height = pixbuf.get_width(), pixbuf.get_height()
        channels = pixbuf.get_n_channels()
        if channels < 3 or width < 1 or height < 1:
            return None
        _l, accent_chroma, accent_hue = colors.hex_to_oklch(accent_hex)
        rowstride = pixbuf.get_rowstride()
        pixels = bytearray(pixbuf.get_pixels())
        cache: dict[tuple[int, int, int], tuple[int, int, int]] = {}
        for y in range(height):
            base = y * rowstride
            for x in range(width):
                offset = base + x * channels
                if channels == 4 and pixels[offset + 3] == 0:
                    continue
                key = (pixels[offset], pixels[offset + 1], pixels[offset + 2])
                if key not in cache:
                    lightness, chroma, _hue = colors.hex_to_oklch(
                        colors.rgb_to_hex(key[0] / 255, key[1] / 255, key[2] / 255)
                    )
                    if chroma < 0.02:
                        cache[key] = key
                    else:
                        new_chroma = (
                            min(0.32, chroma * (accent_chroma / 0.14))
                            if accent_chroma > 0
                            else chroma * 0.4
                        )
                        recolored = colors.oklch_to_hex(lightness, new_chroma, accent_hue)
                        cache[key] = colors.hex_to_rgb(recolored)
                pixels[offset], pixels[offset + 1], pixels[offset + 2] = cache[key]
        out = GdkPixbuf.Pixbuf.new_from_bytes(
            GLib.Bytes.new(bytes(pixels)),
            GdkPixbuf.Colorspace.RGB,
            channels == 4,
            8,
            width,
            height,
            rowstride,
        )
        ok, raw = out.save_to_bufferv("png", [])
        if not ok:
            return None
        data_out = raw.get_data() if hasattr(raw, "get_data") else raw
        return bytes(data_out) if isinstance(data_out, (bytes, bytearray)) else None
    except Exception:  # noqa: BLE001 - raster tinting is best-effort
        return None


def _valid_theme_name(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or len(cleaned) > 128 or not _THEME_NAME_RE.fullmatch(cleaned):
        return None
    return cleaned


def _cleanup_legacy(state: State) -> str | None:
    """Remove the old MonetMaterialSymbols per-user theme, if present.

    Returns the icon theme it had originally replaced, when known and
    still sane, so folder tinting can inherit it instead of Adwaita.
    """
    original = state.data.get("original", {}).pop(LEGACY_STATE_KEY, None)
    state.data.get("files", {}).pop(str(legacy_theme_dir() / INDEX_NAME), None)
    with _install_lock():
        shutil.rmtree(legacy_theme_dir(), ignore_errors=True)
    repaired = _valid_theme_name(original)
    if repaired == LEGACY_THEME_NAME:
        repaired = None
    current = _valid_theme_name(gsettings.get_string(SCHEMA, KEY, "")) \
        if gsettings.has_key(SCHEMA, KEY) else None
    if current == LEGACY_THEME_NAME:
        gsettings.set_string(SCHEMA, KEY, repaired or DEFAULT_ICON_THEME)
        return repaired
    return repaired


def _index_text(inherits: str, installed_dirs: list[str]) -> str:
    lines = [
        "[Icon Theme]",
        f"Name={THEME_NAME}",
        "Comment=Default GNOME folders tinted with the Monet accent.",
        f"Inherits={inherits},hicolor",
        "Directories=" + ",".join(installed_dirs),
        "",
    ]
    for directory in installed_dirs:
        lines.append(f"[{directory}]")
        if directory.startswith("scalable/"):
            lines.extend(["Size=48", "MinSize=16", "MaxSize=512", "Type=Scalable"])
        else:
            lines.extend(["Size=16", "Type=Fixed"])
        lines.append("")
    return "\n".join(lines)


def apply_theme(state: State, accent_hex: str) -> tuple[bool, list[str]]:
    """Install the accent folders when the Adwaita family is selected.

    Returns ``(applied, warnings)``.  When the user has picked a
    third-party icon theme, Monet steps aside: any previously installed
    MonetAccentFolders theme is removed (restoring the user's own theme
    selection if ours was active) and ``applied`` is False.
    """
    warnings: list[str] = []
    adwaita = _adwaita_dir()
    if adwaita is None:
        return False, ["Adwaita icon theme not found for folder tinting"]

    with _install_lock():
        legacy_original = None
        # Inline legacy cleanup under the same lock (avoids re-entry).
        original_legacy = state.data.get("original", {}).pop(LEGACY_STATE_KEY, None)
        state.data.get("files", {}).pop(str(legacy_theme_dir() / INDEX_NAME), None)
        shutil.rmtree(legacy_theme_dir(), ignore_errors=True)
        legacy_original = _valid_theme_name(original_legacy)
        if legacy_original == LEGACY_THEME_NAME:
            legacy_original = None

        current = _valid_theme_name(gsettings.get_string(SCHEMA, KEY, "")) \
            if gsettings.has_key(SCHEMA, KEY) else None
        recorded = _valid_theme_name(state.data.get("original", {}).get(STATE_KEY))
        if current == LEGACY_THEME_NAME:
            gsettings.set_string(SCHEMA, KEY, legacy_original or DEFAULT_ICON_THEME)
            current = legacy_original
        if current in (None, THEME_NAME, LEGACY_THEME_NAME):
            inherits = recorded or legacy_original or DEFAULT_ICON_THEME
        else:
            inherits = current
        if inherits in (THEME_NAME, LEGACY_THEME_NAME):
            inherits = DEFAULT_ICON_THEME

        if inherits not in ADWAITA_FAMILY:
            record = state.data.get("files", {}).get(str(index_path()))
            existed = bool(record.get("existed")) if isinstance(record, dict) else False
            state.data["original"].pop(STATE_KEY, None)
            state.restore_file(index_path())
            if not existed:
                shutil.rmtree(theme_dir(), ignore_errors=True)
            if current == THEME_NAME:
                gsettings.set_string(SCHEMA, KEY, inherits)
            return False, warnings

        state.backup_file(index_path())
        target = theme_dir()
        target.mkdir(parents=True, exist_ok=True)
        generated: set[Path] = set()
        installed_dirs: list[str] = []
        for subdir, filename in _SOURCES:
            source = adwaita / subdir / filename
            if not source.is_file():
                continue
            destination = target / subdir / filename
            destination.parent.mkdir(parents=True, exist_ok=True)
            if filename.endswith(".svg"):
                content = recolor_svg(
                    source.read_text(encoding="utf-8", errors="ignore"), accent_hex
                )
                atomic_write(destination, content, mode=0o644)
            elif filename.endswith(".png"):
                tinted = _recolor_png(source.read_bytes(), accent_hex)
                if tinted is None:
                    continue
                atomic_write(destination, tinted, mode=0o644)
            else:
                continue
            generated.add(destination)
            if subdir not in installed_dirs:
                installed_dirs.append(subdir)

        # Prune overrides that a newer Adwaita no longer ships.
        for existing in target.rglob("*"):
            if existing.is_file() and existing != index_path() and existing not in generated:
                existing.unlink()

        atomic_write(index_path(), _index_text(inherits, installed_dirs), mode=0o644)

    if not gsettings.set_string(SCHEMA, KEY, THEME_NAME, state=state, remember_key=STATE_KEY):
        warnings.append("Could not set the MonetAccentFolders icon theme")
    return True, warnings


def remove_theme(state: State) -> list[str]:
    warnings: list[str] = []
    record = state.data.get("files", {}).get(str(index_path()))
    existed = bool(record.get("existed")) if isinstance(record, dict) else False

    _cleanup_legacy(state)
    original = state.data["original"].pop(STATE_KEY, None)
    if gsettings.has_key(SCHEMA, KEY):
        if isinstance(original, str) and original and original != THEME_NAME:
            gsettings.set_string(SCHEMA, KEY, original)
        elif gsettings.get_string(SCHEMA, KEY, "") == THEME_NAME:
            gsettings.set_string(SCHEMA, KEY, DEFAULT_ICON_THEME)

    with _install_lock():
        state.restore_file(index_path())
        if not existed:
            shutil.rmtree(theme_dir(), ignore_errors=True)
    return warnings
