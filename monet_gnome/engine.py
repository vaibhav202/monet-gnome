"""Theme engine: resolves settings, builds palettes and runs backends."""

from __future__ import annotations

import datetime as _dt
import fcntl
import os
import threading
import time
import urllib.parse
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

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

# The GUI, CLI and background daemon all call Engine.apply/reset.  GDM sync
# uses one shared status file keyed by content hash, so two overlapping applies
# overwrite each other's status and wait out GDM_SYNC_TIMEOUT (60 s).  An
# advisory flock serializes them across processes.
APPLY_LOCK_TIMEOUT = 330.0  # above GDM_HELPER_TIMEOUT (includes polkit prompt)


class ApplyLockError(RuntimeError):
    """Another Monet apply or reset is still in progress."""


@contextmanager
def _apply_lock(timeout: float | None = None) -> Iterator[None]:
    # Resolve the default at call time so tests (and callers) can patch it.
    if timeout is None:
        timeout = APPLY_LOCK_TIMEOUT
    paths.ensure_directories()
    lock_path = paths.STATE_DIR / "apply.lock"
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if timeout <= 0 or time.monotonic() >= deadline:
                    raise ApplyLockError(
                        "another Monet apply is still running"
                    ) from None
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
    finally:
        os.close(descriptor)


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
    skipped: bool = False

    @property
    def ok(self) -> bool:
        return not self.error and all(report.ok for report in self.reports)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "mode": self.mode,
            "dry_run": self.dry_run,
            "skipped": self.skipped,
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

    def _apply_mode_setting(self, config: Config, mode: str, state: State, explicit: bool = True) -> bool:
        """For explicit light/dark modes keep GNOME's color-scheme in sync.

        Returns True when auto mode restored a previously remembered
        color-scheme (so the caller can re-resolve the active mode).

        When ``explicit=False`` (daemon auto-apply), never restore an old
        original color-scheme; only follow the system setting.
        """
        key = "color-scheme"
        if not gsettings.has_key(INTERFACE_SCHEMA, key):
            return False
        if config.mode == "auto":
            # In auto mode Monet follows the system's light/dark preference.
            # Only restore a previously remembered color-scheme when the user
            # explicitly switched to "auto" in the GUI (explicit=True).  Daemon
            # auto-applies (explicit=False) must not restore old originals,
            # otherwise a quick-settings toggle would immediately flip back.
            if explicit and key in state.data["original"]:
                original = state.data["original"].pop(key)
                if isinstance(original, str) and original:
                    gsettings.set_string(INTERFACE_SCHEMA, key, original)
                    state.save()
                    return True
            return False
        target = "prefer-dark" if mode == "dark" else "default"
        current = gsettings.get_string(INTERFACE_SCHEMA, key, "default")
        state.remember_original(key, current)
        if current != target:
            gsettings.set_string(INTERFACE_SCHEMA, key, target)
        return False

    def apply(
        self,
        *,
        config: Config | None = None,
        dry_run: bool = False,
        palette: Palette | None = None,
        mode: str | None = None,
        save: bool = False,
        coalesce: bool = False,
        lock_timeout: float | None = None,
    ) -> ApplyResult:
        # For automatic (daemon) applies, remember the mode that triggered this
        # request before waiting on the cross-process lock.
        requested_mode: str | None = None
        if coalesce and not dry_run:
            config = config or load_config()
            if config.mode == "auto":
                requested_mode = resolve_mode(config)

        with _apply_lock(lock_timeout):
            config = config or load_config()
            if coalesce:
                # Reload inside the lock: auto_apply may have been turned off
                # (e.g. by Reset) while this apply was waiting for another one.
                config = load_config()
                if not config.auto_apply and not dry_run:
                    return ApplyResult(
                        mode=resolve_mode(config),
                        palette=None,
                        dry_run=dry_run,
                        timestamp=_dt.datetime.now().isoformat(timespec="seconds"),
                        warnings=["automatic re-theming is disabled"],
                        skipped=True,
                    )
            state = State()
            timestamp = _dt.datetime.now().isoformat(timespec="seconds")

            if config.mode == "auto" and not dry_run:
                # Re-read the system light/dark preference *after* acquiring
                # the lock: rapid quick-settings toggles can change it while
                # this apply waits behind another one's GDM sync.
                latest_mode = resolve_mode(config)
                if (
                    coalesce
                    and requested_mode is not None
                    and latest_mode != requested_mode
                ):
                    return ApplyResult(
                        mode=latest_mode,
                        palette=None,
                        dry_run=dry_run,
                        timestamp=timestamp,
                        warnings=["skipped stale system mode change"],
                        skipped=True,
                    )
                if mode is None or mode != latest_mode:
                    mode = latest_mode
                    # A palette resolved before the lock may come from the
                    # old mode's wallpaper; rebuild it for the latest mode.
                    if palette is not None and config.seed == "auto":
                        palette = None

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
                restored = self._apply_mode_setting(config, mode, state, explicit=not coalesce)
                if restored and config.mode == "auto":
                    # The restore just flipped the system light/dark preference;
                    # the mode resolved before that is now stale (e.g. light while
                    # the restored scheme is prefer-dark).  Re-resolve so this
                    # apply themes for the mode the user actually ends up with.
                    new_mode = resolve_mode(config)
                    if new_mode != mode:
                        mode = new_mode
                        if palette is not None and config.seed == "auto":
                            try:
                                palette = self.build_palette(
                                    config,
                                    mode,
                                    wallpaper=self._wallpaper_for(config, mode),
                                    warnings=warnings,
                                )
                            except PaletteError:
                                pass  # keep the previous palette rather than fail

            wallpaper_path = self._wallpaper_for(config, mode)
            context = ApplyContext(
                palette=palette,
                mode=mode,
                config=config,
                state=state,
                dry_run=dry_run,
                wallpaper=wallpaper_path,
                is_automatic=coalesce,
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
        with _apply_lock():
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
