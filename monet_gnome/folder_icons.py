"""Monet's per-user icon theme for the default Adwaita icon family.

Two small interventions, both generated at apply time from the system's
installed Adwaita artwork (nothing is vendored or redistributed):

* Folder glyphs (``folder``, ``folder-open``, ``inode-directory`` and
  Adwaita's special place folders such as ``user-desktop``/``folder-documents``)
  are recolored into the active Monet accent.  PNG folders are tinted in
  OKLCH just like the SVGs.
* Modern fallback icons for legacy action names that Adwaita 48+ no longer
  ships as full-color artwork.  GTK3/Qt apps still request names such as
  ``document-open``, ``gtk-ok`` or ``dialog-cancel``; without an override
  GTK's embedded classic bitmaps show up.  Monet renders Adwaita's installed
  symbolic artwork into concrete monochrome SVGs in the current palette
  foreground (preserving semantic accent colors), so those apps get modern
  palette-colored icons instead.

It only applies while the Adwaita family is the selected icon theme;
third-party themes keep their own artwork untouched.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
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
CACHE_MARKER = ".monet-set.json"
KEEP_CACHE_SETS = 4
DEFAULT_ICON_THEME = "Adwaita"
# Accent folders and legacy action fallbacks only apply on the default GNOME
# icon theme.  Third-party themes (Papirus etc.) keep their own artwork.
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
    # folder-bookmarks exists only as a 16x16 PNG in current Adwaita, so its
    # scalable entry is skipped automatically while the raster is tinted.
    "folder-bookmarks",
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

# Legacy/stock icon names requested by GTK3 and Qt (the GTK platform theme
# renders gtk-* stock ids; Qt/KDE widgets ask for dialog-* and
# edit-clear-locationbar).  Adwaita's symbolic set has no file under these
# exact names, so map each one onto the matching installed symbolic icon.
_LEGACY_ALIASES = {
    "gtk-apply": "object-select",
    "gtk-cancel": "window-close",
    "gtk-caps-lock-warning": "dialog-warning",
    "gtk-close": "window-close",
    "gtk-color-picker": "color-select",
    "gtk-connect": "network-transmit-receive",
    "gtk-convert": "object-rotate-right",
    "gtk-delete": "edit-delete",
    "gtk-dialog-error": "dialog-error",
    "gtk-dialog-info": "dialog-information",
    "gtk-dialog-question": "dialog-question",
    "gtk-dialog-warning": "dialog-warning",
    "gtk-disconnect": "network-offline",
    "gtk-edit": "document-edit",
    "gtk-index": "view-list",
    "gtk-no": "window-close",
    "gtk-ok": "object-select",
    "gtk-open": "folder-open",
    "gtk-page-setup": "document-page-setup",
    "gtk-preferences": "preferences-system",
    "gtk-save": "document-save",
    "gtk-select-color": "color-select",
    "gtk-select-font": "font-select",
    "gtk-undelete": "edit-undo",
    "gtk-undelete-rtl": "edit-undo-rtl",
    "gtk-yes": "object-select",
    "dialog-apply": "object-select",
    "dialog-cancel": "window-close",
    "dialog-close": "window-close",
    "dialog-no": "window-close",
    "dialog-ok": "object-select",
    "dialog-ok-apply": "object-select",
    "dialog-yes": "object-select",
    "edit-clear-locationbar": "edit-clear",
    "edit-clear-locationbar-rtl": "edit-clear-rtl",
    "format-text-direction": "format-text-direction",
    "format-text-direction-ltr": "format-text-direction-ltr",
    "format-text-direction-rtl": "format-text-direction-rtl",
    # Remaining GTK3 built-in action names that have no same-name symbolic
    # file, plus common KDE/Kirigami action names.
    "gtk-dnd": "document-send",
    "gtk-dnd-multiple": "edit-copy",
    "gtk-orientation-landscape": "orientation-landscape",
    "gtk-orientation-portrait": "orientation-portrait-left",
    "gtk-orientation-reverse-landscape": "orientation-landscape-inverse",
    "gtk-orientation-reverse-portrait": "orientation-portrait-right",
    "application-menu": "open-menu",
    "configure": "preferences-system",
    "preferences-desktop": "preferences-system",
    "mail-reply": "mail-reply-sender",
    "preferences-desktop-notifications": "preferences-system-notifications",
    "preferences-desktop-privacy": "preferences-system-privacy",
    "preferences-desktop-default-applications": "preferences-desktop-apps",
    "document-export": "document-save",
    "document-import": "document-open",
}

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
        return True, "Accent folders + modern legacy action icons"
    return False, "Adwaita icon theme not found for accent folders and legacy icons"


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


_SVG_HEX_RE = re.compile(
    r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})(?![0-9a-fA-F])"
)


def _symbolic_index(adwaita: Path) -> dict[str, Path]:
    """Map symbolic base names to their installed Adwaita SVG."""
    root = adwaita / "symbolic"
    if not root.is_dir():
        return {}
    index: dict[str, Path] = {}
    for path in sorted(root.rglob("*.svg")):
        stem = path.stem
        base: str | None = None
        if stem.endswith("-symbolic-rtl"):
            base = stem[: -len("-symbolic-rtl")] + "-rtl"
        elif stem.endswith("-rtl-symbolic"):
            base = stem[: -len("-rtl-symbolic")] + "-rtl"
        elif stem.endswith("-symbolic"):
            base = stem[: -len("-symbolic")]
        if base:
            index.setdefault(base, path)
    return index


def _fullcolor_names(adwaita: Path) -> set[str]:
    """Names Adwaita already ships as full-color (non-symbolic) icons."""
    names: set[str] = set()
    for path in adwaita.rglob("*"):
        if path.suffix not in (".svg", ".png"):
            continue
        relative = path.relative_to(adwaita)
        if relative.parts and relative.parts[0] == "symbolic":
            continue
        if "-symbolic" in path.stem or ".symbolic." in path.name:
            continue
        names.add(path.stem)
    return names


def legacy_icon_sources(adwaita: Path) -> dict[str, Path]:
    """Legacy action names -> installed Adwaita symbolic source.

    Every symbolic icon without a full-color counterpart is emitted under its
    base name, plus the explicit GTK/Qt stock-id aliases.  That covers the
    names GTK3's built-in fallback and Qt's GTK platform theme request
    (``document-open``, ``gtk-ok``, ``dialog-cancel``, ...), while leaving
    Adwaita's real full-color icons untouched.
    """
    symbolic = _symbolic_index(adwaita)
    fullcolor = _fullcolor_names(adwaita)
    sources = {
        name: path for name, path in symbolic.items() if name not in fullcolor
    }
    for name, target in _LEGACY_ALIASES.items():
        if name in fullcolor:
            continue
        source = symbolic.get(target)
        if source is not None:
            sources[name] = source
    return sources


def _hex_rgb(value: str) -> tuple[int, int, int]:
    digits = value.lstrip("#")
    if len(digits) in (3, 4):
        digits = "".join(char * 2 for char in digits[:3])
    else:
        digits = digits[:6]
    return int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16)


def recolor_symbolic_svg(
    text: str, foreground_hex: str, background_hex: str | None = None
) -> str:
    """Render symbolic Adwaita artwork in the palette foreground.

    Neutral inks become ``foreground_hex``, near-white cut-out details become
    ``background_hex`` and chromatic semantic accents (error red, warning
    orange, success green) are preserved.
    """
    foreground = foreground_hex.lower()
    background = (background_hex or foreground_hex).lower()

    def replace(match: re.Match[str]) -> str:
        value = match.group(0)
        red, green, blue = _hex_rgb(value)
        spread = max(red, green, blue) - min(red, green, blue)
        if spread >= 28:
            return value
        if min(red, green, blue) >= 240:
            return background
        return foreground

    out = _SVG_HEX_RE.sub(replace, text).replace("currentColor", foreground)
    # Unpainted shapes default to black in SVG; inherit the foreground instead.
    if "<svg" in out and not re.search(r"<svg\b[^>]*\bfill\s*=", out, re.S):
        out = re.sub(r"<svg\b", f'<svg fill="{foreground}"', out, count=1)
    return out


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
                        colors.rgb_to_hex(key[0], key[1], key[2])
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
    still sane, so accent folders can inherit it instead of Adwaita.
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
        "Comment=Default GNOME folders and modern legacy icons themed by Monet.",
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


def _default_icon_colors() -> tuple[str, str]:
    """Session-mode fallback when a caller does not pass palette colors."""
    scheme = (
        gsettings.get_string(SCHEMA, "color-scheme", "")
        if gsettings.has_key(SCHEMA, "color-scheme")
        else ""
    )
    if scheme == "prefer-dark":
        return "#f2f2f2", "#1d1d1d"
    return "#1d1d1d", "#fafafa"


def _recolor_version() -> str:
    """Fingerprint of this module's recoloring code, for cache busting."""
    try:
        return hashlib.sha1(Path(__file__).read_bytes()).hexdigest()[:12]
    except OSError:
        return "unknown"


def _set_signature(
    adwaita: Path, accent_hex: str, foreground_hex: str, background_hex: str
) -> str:
    """Content-address the generated artwork: code + colors + installed Adwaita."""
    index = adwaita / INDEX_NAME
    try:
        info = index.stat()
        source = f"{info.st_mtime_ns}:{info.st_size}"
    except OSError:
        source = "unknown"
    digest = hashlib.sha1(
        f"{_recolor_version()}|{accent_hex}|{foreground_hex}|{background_hex}|{source}".encode(
            "utf-8"
        )
    ).hexdigest()[:16]
    return digest


def _cache_set_dir(signature: str) -> Path:
    return paths.CACHE_DIR / "icon-sets" / signature


def _generate_cached_set(
    adwaita: Path,
    cache: Path,
    accent_hex: str,
    foreground_hex: str,
    background_hex: str,
) -> None:
    """Encode one full icon set into *cache* (once per signature)."""
    generated: set[Path] = set()
    for subdir, filename in _SOURCES:
        source = adwaita / subdir / filename
        if not source.is_file():
            continue
        destination = cache / subdir / filename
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

    for name, source in sorted(legacy_icon_sources(adwaita).items()):
        try:
            source_text = source.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        destination = cache / "scalable" / "actions" / f"{name}.svg"
        destination.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(
            destination,
            recolor_symbolic_svg(source_text, foreground_hex, background_hex),
            mode=0o644,
        )
        generated.add(destination)

    # Marker last: its presence means the set is complete, so a generation
    # interrupted mid-way is simply rebuilt on the next apply.
    atomic_write(
        cache / CACHE_MARKER,
        json.dumps(
            {
                "accent": accent_hex,
                "foreground": foreground_hex,
                "background": background_hex,
            },
            sort_keys=True,
        ),
        mode=0o644,
    )
    # Drop leftovers from an interrupted earlier generation.
    for existing in cache.rglob("*"):
        if (
            existing.is_file()
            and existing.name != CACHE_MARKER
            and existing not in generated
        ):
            existing.unlink()


def _ensure_cached_set(
    adwaita: Path, signature: str, accent_hex: str, foreground_hex: str, background_hex: str
) -> Path:
    cache = _cache_set_dir(signature)
    if (cache / CACHE_MARKER).is_file():
        return cache
    cache.mkdir(parents=True, exist_ok=True)
    _generate_cached_set(adwaita, cache, accent_hex, foreground_hex, background_hex)
    _prune_old_cache_sets()
    return cache


def _prune_old_cache_sets(keep: int = KEEP_CACHE_SETS) -> None:
    root = paths.CACHE_DIR / "icon-sets"
    try:
        sets = [entry for entry in root.iterdir() if entry.is_dir()]
    except OSError:
        return
    for stale in sorted(sets, key=lambda entry: entry.stat().st_mtime)[:-keep]:
        shutil.rmtree(stale, ignore_errors=True)


def _cached_relative_paths(cache: Path) -> list[Path]:
    return sorted(
        entry.relative_to(cache)
        for entry in cache.rglob("*")
        if entry.is_file() and entry.name != CACHE_MARKER
    )


def _link_or_copy(source: Path, destination: Path) -> None:
    """Populate *destination* from the cache without re-encoding artwork."""
    if destination.is_file():
        try:
            if destination.samefile(source):
                return
        except OSError:
            pass
    temporary = destination.parent / f".{destination.name}.link"
    try:
        os.link(source, temporary)
    except OSError:
        atomic_write(destination, source.read_bytes(), mode=0o644)
        return
    try:
        os.replace(temporary, destination)
    except OSError:
        atomic_write(destination, source.read_bytes(), mode=0o644)
        try:
            temporary.unlink()
        except OSError:
            pass


def _link_cached_set(cache: Path, target: Path) -> list[str]:
    """Hardlink the cached set into *target*; returns the used subdirectories."""
    installed_dirs: list[str] = []
    for relative in _cached_relative_paths(cache):
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        _link_or_copy(cache / relative, destination)
        if relative.parent != Path("."):
            subdir = str(relative.parent)
            if subdir not in installed_dirs:
                installed_dirs.append(subdir)
    return installed_dirs


def apply_theme(
    state: State,
    accent_hex: str,
    foreground_hex: str | None = None,
    background_hex: str | None = None,
) -> tuple[bool, list[str]]:
    """Install the accent folders + legacy fallback icons for Adwaita.

    Returns ``(applied, warnings)``.  When the user has picked a
    third-party icon theme, Monet steps aside: any previously installed
    MonetAccentFolders theme is removed (restoring the user's own theme
    selection if ours was active) and ``applied`` is False.
    """
    if foreground_hex is None or background_hex is None:
        default_foreground, default_background = _default_icon_colors()
        foreground_hex = foreground_hex or default_foreground
        background_hex = background_hex or default_background
    warnings: list[str] = []
    adwaita = _adwaita_dir()
    if adwaita is None:
        return False, ["Adwaita icon theme not found for accent folders and legacy icons"]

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
        # The artwork only depends on the palette colors and the installed
        # Adwaita, so each distinct combination is encoded once into a
        # content-addressed cache and linked into the theme directory.  A
        # light/dark toggle then re-links instead of re-encoding ~600 files
        # (every atomic write fsyncs), which used to stall the session right
        # after GNOME switched modes.
        signature = _set_signature(adwaita, accent_hex, foreground_hex, background_hex)
        cache = _ensure_cached_set(
            adwaita, signature, accent_hex, foreground_hex, background_hex
        )
        installed_dirs = _link_cached_set(cache, target)

        # Prune overrides that a newer Adwaita no longer ships.
        generated = {target / relative for relative in _cached_relative_paths(cache)}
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
