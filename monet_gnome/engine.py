"""Theme engine: resolves settings, builds palettes and runs backends."""

from __future__ import annotations

import datetime as _dt
import os
import threading
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import extract, gsettings, paths
from .paths import VERSION
from .backends import BACKENDS, ApplyContext, BackendReport
from .config import Config, load_config, save_config
from .palette import Palette, PaletteError, build_builtin_palette, resolve_smart_scheme, source_colors_from_clusters
from .state import State

INTERFACE_SCHEMA = "org.gnome.desktop.interface"
BACKGROUND_SCHEMA = "org.gnome.desktop.background"

# Wallpaper extraction (decode + k-means) is the expensive part of palette
# generation. Cache the extracted source colors per file identity so switching
# light/dark mode, scheme or seed on the same wallpaper is cheap for both the
# app preview and the daemon.
_SOURCE_COLOR_CACHE: dict[tuple[str, int, int], list[str]] = {}
_SOURCE_COLOR_LOCK = threading.Lock()
_SOURCE_COLOR_CACHE_LIMIT = 16


def clear_source_color_cache() -> None:
    with _SOURCE_COLOR_LOCK:
        _SOURCE_COLOR_CACHE.clear()


def _cached_source_colors(wallpaper: Path) -> list[str]:
    try:
        resolved = wallpaper.resolve()
        stat = resolved.stat()
        key = (str(resolved), stat.st_mtime_ns, stat.st_size)
    except OSError:
        resolved = wallpaper
        key = (str(wallpaper), 0, 0)
    with _SOURCE_COLOR_LOCK:
        cached = _SOURCE_COLOR_CACHE.get(key)
    if cached is not None:
        return list(cached)
    clusters = extract.extract_clusters(str(resolved))
    colors = source_colors_from_clusters(clusters, 5)
    with _SOURCE_COLOR_LOCK:
        if len(_SOURCE_COLOR_CACHE) >= _SOURCE_COLOR_CACHE_LIMIT:
            _SOURCE_COLOR_CACHE.pop(next(iter(_SOURCE_COLOR_CACHE)))
        _SOURCE_COLOR_CACHE[key] = list(colors)
    return colors


def detect_system_mode() -> str:
    """Read the desktop's light/dark preference."""
    scheme = gsettings.get_string(INTERFACE_SCHEMA, "color-scheme", "default")
    return "dark" if "dark" in scheme.lower() else "light"


def resolve_mode(config: Config) -> str:
    if config.mode in ("light", "dark"):
        return config.mode
    return detect_system_mode()


def uri_to_path(value: str) -> Path | None:
    if not value:
        return None
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme == "file":
        return Path(urllib.parse.unquote(parsed.path))
    if parsed.scheme in ("http", "https"):
        return None
    return Path(os.path.expanduser(value))


def _resolve_wallpaper_file(path: Path) -> Path | None:
    if not path.is_file():
        return None
    if path.suffix.lower() == ".xml":
        # GNOME's desktop-base animated/large wallpaper descriptors point at
        # one or more real image files.
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        import re

        for name in re.findall(r"<filename>([^<]+)</filename>", text):
            candidate = Path(name.strip())
            if not candidate.is_absolute():
                candidate = path.parent / candidate
            if candidate.is_file():
                return candidate
        return None
    return path


def gnome_wallpaper(mode: str) -> Path | None:
    """Return GNOME's configured wallpaper for *mode*, if it exists."""
    keys = ["picture-uri-dark", "picture-uri"] if mode == "dark" else ["picture-uri"]
    for key in keys:
        path = uri_to_path(gsettings.get_string(BACKGROUND_SCHEMA, key, ""))
        resolved = _resolve_wallpaper_file(path) if path is not None else None
        if resolved is not None:
            return resolved
    fallback = Path.home() / ".config" / "background"
    if fallback.is_file():
        return fallback
    return None


@dataclass
class ApplyResult:
    mode: str
    palette: Palette | None
    reports: list[BackendReport] = field(default_factory=list)
    dry_run: bool = False
    timestamp: str = ""
    warnings: list[str] = field(default_factory=list)
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error and all(report.ok for report in self.reports)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "mode": self.mode,
            "dry_run": self.dry_run,
            "timestamp": self.timestamp,
            "error": self.error,
            "warnings": list(self.warnings),
            "palette": self.palette.to_dict() if self.palette else None,
            "backends": [report.to_dict() for report in self.reports],
        }


class Engine:
    def __init__(self, log: Callable[[str], None] | None = None) -> None:
        self.log = log or (lambda message: None)

    # -- palette generation -------------------------------------------------
    def build_palette(
        self,
        config: Config,
        mode: str,
        *,
        seed: str | None = None,
        scheme: str | None = None,
        source_index: int | None = None,
        wallpaper: Path | None = None,
        warnings: list[str] | None = None,
    ) -> Palette:
        """Create a palette without touching any desktop setting."""
        warnings = warnings if warnings is not None else []
        scheme = scheme or config.scheme
        seed = seed if seed is not None else config.seed
        seed = seed.strip().lower() if seed and seed.strip().lower() != "auto" else "auto"
        if scheme == "smart" and seed != "auto":
            scheme = resolve_smart_scheme(seed)
        index = config.source_index if source_index is None else source_index
        index = max(0, int(index))

        # Built-in OKLCH engine.
        if seed != "auto":
            return build_builtin_palette(seed, scheme, [seed], 0, contrast=config.contrast)

        wallpaper_path = wallpaper or self._wallpaper_for(config, mode)
        if wallpaper_path is None:
            raise PaletteError("No wallpaper found; choose a custom seed color instead")
        try:
            source_list = _cached_source_colors(wallpaper_path)
        except extract.ExtractionError as error:
            raise PaletteError(str(error)) from error
        chosen_index = min(index, max(0, len(source_list) - 1)) if source_list else 0
        seed_hex = source_list[chosen_index] if source_list else "#6750a4"
        if scheme == "smart":
            scheme = resolve_smart_scheme(seed_hex)
        return build_builtin_palette(
            seed_hex, scheme, source_list, chosen_index, contrast=config.contrast
        )

    def source_colors(self, config: Config, mode: str | None = None) -> list[str]:
        """List candidate wallpaper colors."""
        mode = mode or resolve_mode(config)
        wallpaper = self._wallpaper_for(config, mode)
        if wallpaper is None:
            return []
        try:
            return _cached_source_colors(wallpaper)
        except extract.ExtractionError:
            return []

    # -- applying -----------------------------------------------------------
    def wallpaper_for(self, config: Config, mode: str | None = None) -> Path | None:
        return self._wallpaper_for(config, mode or resolve_mode(config))

    def _wallpaper_for(self, config: Config, mode: str) -> Path | None:
        if config.wallpaper:
            candidate = Path(config.wallpaper).expanduser()
            if candidate.is_file():
                return candidate
        return gnome_wallpaper(mode)

    def _apply_mode_setting(self, config: Config, mode: str, state: State) -> None:
        """For explicit light/dark modes keep GNOME's color-scheme in sync."""
        key = "color-scheme"
        if not gsettings.has_key(INTERFACE_SCHEMA, key):
            return
        if config.mode == "auto":
            # In auto mode Monet follows the system's light/dark preference.
            # If an explicit light/dark apply previously saved the original
            # color-scheme, restore it once when switching back to auto and
            # consume it so subsequent auto applies never override the
            # system setting (which would force dark after the user picks
            # light, e.g. Ptyxis showing the wrong variant).
            if key in state.data["original"]:
                original = state.data["original"].pop(key)
                if isinstance(original, str) and original:
                    gsettings.set_string(INTERFACE_SCHEMA, key, original)
                state.save()
            return
        target = "prefer-dark" if mode == "dark" else "default"
        current = gsettings.get_string(INTERFACE_SCHEMA, key, "default")
        state.remember_original(key, current)
        if current != target:
            gsettings.set_string(INTERFACE_SCHEMA, key, target)

    def apply(
        self,
        *,
        config: Config | None = None,
        dry_run: bool = False,
        palette: Palette | None = None,
        mode: str | None = None,
        save: bool = False,
    ) -> ApplyResult:
        config = config or load_config()
        state = State()
        timestamp = _dt.datetime.now().isoformat(timespec="seconds")

        if palette is None:
            mode = mode or resolve_mode(config)
            warnings: list[str] = []
            try:
                palette = self.build_palette(config, mode, warnings=warnings)
            except PaletteError as error:
                return ApplyResult(
                    mode=mode or detect_system_mode(),
                    palette=None,
                    dry_run=dry_run,
                    timestamp=timestamp,
                    error=str(error),
                )
        else:
            mode = mode or resolve_mode(config)
            warnings = []

        if save and not dry_run:
            # The on-disk config is watched by the daemon; keep the derived
            # last_* fields empty so saving can never trigger re-apply loops.
            disk_config = Config(
                **{**config.to_dict(), "last_seed": "", "last_mode": ""}
            )
            save_config(disk_config)

        if not dry_run:
            self._apply_mode_setting(config, mode, state)

        wallpaper_path = self._wallpaper_for(config, mode)
        context = ApplyContext(
            palette=palette,
            mode=mode,
            config=config,
            state=state,
            dry_run=dry_run,
            wallpaper=wallpaper_path,
        )
        reports: list[BackendReport] = []
        for backend in BACKENDS:
            try:
                reports.append(backend.apply(context))
            except Exception as error:  # noqa: BLE001 - one failing backend must not stop the rest
                reports.append(
                    BackendReport(backend.key, backend.title, "error", f"{type(error).__name__}: {error}")
                )

        result = ApplyResult(
            mode=mode,
            palette=palette,
            reports=reports,
            dry_run=dry_run,
            timestamp=timestamp,
            warnings=warnings,
        )
        if not dry_run:
            last: dict[str, Any] = {
                "timestamp": timestamp,
                "mode": mode,
                "scheme": palette.scheme,
                "scheme_label": palette.scheme_label,
                "seed": palette.seed,
                "engine": palette.engine,
                "source_index": palette.source_index,
                "source_colors": list(palette.source_colors),
                "ok": result.ok,
                "warnings": list(warnings),
                "backends": [report.to_dict() for report in reports],
            }
            state.data["last"] = last
            state.save()
            config.last_seed = palette.seed
            config.last_mode = mode
        return result

    # -- reset --------------------------------------------------------------
    def reset(self, *, dry_run: bool = False) -> ApplyResult:
        state = State()
        config = load_config()
        timestamp = _dt.datetime.now().isoformat(timespec="seconds")
        if not dry_run and config.auto_apply:
            # Reset must win over the running daemon: it re-applies whenever
            # it notices our dconf restores (icon theme, fonts) or the
            # config.json rewrite, which used to silently undo the reset.
            # Turn automatic re-theming off first so every change the daemon
            # saw during the reset is ignored; the CLI and GUI say so.
            config.auto_apply = False
            save_config(config)
        reports: list[BackendReport] = []
        for backend in reversed(BACKENDS):
            try:
                reports.append(backend.reset(state, dry_run=dry_run))
            except Exception as error:  # noqa: BLE001
                reports.append(
                    BackendReport(backend.key, backend.title, "error", f"{type(error).__name__}: {error}")
                )

        if not dry_run:
            # Restore color-scheme changed for explicit light/dark mode.
            original = state.data["original"].pop("color-scheme", None)
            if isinstance(original, str) and original and gsettings.has_key(INTERFACE_SCHEMA, "color-scheme"):
                gsettings.set_string(INTERFACE_SCHEMA, "color-scheme", original)
            state.restore_files()
            state.data["original"] = {}
            state.data["last"] = {
                "timestamp": timestamp,
                "mode": resolve_mode(config),
                "seed": "",
                "engine": None,
                "scheme": None,
                "ok": all(report.ok for report in reports),
                "reset": True,
            }
            state.save()
            # Do not rewrite config.json here: the daemon watches it for
            # preference changes and would immediately re-apply the theme.

        return ApplyResult(
            mode=resolve_mode(config),
            palette=None,
            reports=reports,
            dry_run=dry_run,
            timestamp=timestamp,
        )

    # -- status -------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        config = load_config()
        state = State()
        wallpaper = self.wallpaper_for(config)
        return {
            "version": VERSION,
            "config": config.to_dict(),
            "system": {
                "color_scheme": gsettings.get_string(INTERFACE_SCHEMA, "color-scheme", "default"),
                "accent_color": gsettings.get_string(INTERFACE_SCHEMA, "accent-color", ""),
                "gtk_theme": gsettings.get_string(INTERFACE_SCHEMA, "gtk-theme", ""),
                "mode": detect_system_mode(),
            },
            "wallpaper": {
                "current": str(wallpaper) if wallpaper else None,
                "light": str(gnome_wallpaper("light")) if gnome_wallpaper("light") else None,
                "dark": str(gnome_wallpaper("dark")) if gnome_wallpaper("dark") else None,
            },
            "active": state.data.get("last", {}),
            "backends": [
                {
                    "key": backend.key,
                    "title": backend.title,
                    "available": backend.available()[0],
                    "detail": backend.available()[1],
                }
                for backend in BACKENDS
            ],
        }


__all__ = [
    "ApplyResult",
    "Engine",
    "clear_source_color_cache",
    "detect_system_mode",
    "gnome_wallpaper",
    "resolve_mode",
    "uri_to_path",
]
