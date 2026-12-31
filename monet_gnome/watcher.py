"""Background watcher that re-themes when the wallpaper or dark mode changes."""

from __future__ import annotations

import datetime as _dt
import signal
import sys
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from . import folder_icons, gsettings, paths
from .config import load_config
from .engine import BACKGROUND_SCHEMA, INTERFACE_SCHEMA, ApplyLockError, Engine, resolve_mode

DEBOUNCE_MS = 1200
# A system light/dark toggle is a single unambiguous event, so react quickly
# instead of waiting out the full coalescing window.
MODE_DEBOUNCE_MS = 250
# Retry delay when another process holds the apply lock.
LOCK_RETRY_MS = 1000
LOG_FILE = paths.STATE_DIR / "monet-gnome.log"
_MAX_LOG_BYTES = 512 * 1024


def log(message: str, *, echo: bool = True) -> None:
    stamp = _dt.datetime.now().isoformat(timespec="seconds")
    line = f"{stamp} {message}"
    if echo:
        print(line, file=sys.stderr, flush=True)
    try:
        paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > _MAX_LOG_BYTES:
            LOG_FILE.write_text("", encoding="utf-8")
        with LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


def _describe(result: Any) -> str:
    if result.skipped:
        return "skipped: " + ("; ".join(result.warnings) if result.warnings else "stale apply")
    if not result.ok:
        if result.error:
            return f"failed: {result.error}"
        bad = [f"{report.key}={report.status} ({report.detail})" for report in result.reports if not report.ok]
        return "failed: " + "; ".join(bad)
    palette = result.palette
    if palette is None:
        return "reset"
    return (
        f"applied {palette.scheme_label} / {result.mode} from {palette.seed} "
        f"[{palette.engine}]"
    )


def apply_now(reason: str = "manual") -> Any:
    config = load_config()
    engine = Engine(log=lambda message: log(message, echo=False))
    automatic = reason != "manual"
    # Never block the daemon's main loop on another process's GDM sync; the
    # watcher reschedules on ApplyLockError instead.
    result = engine.apply(
        config=config, coalesce=automatic, lock_timeout=0 if automatic else None
    )
    log(f"{reason}: {_describe(result)}")
    for warning in result.warnings:
        log(f"{reason}: warning: {warning}", echo=False)
    for report in result.reports:
        if report.warnings or report.status == "error":
            log(f"  {report.key}: {report.status} {report.detail} {'; '.join(report.warnings)}", echo=False)
    return result


class Watcher:
    """Observe GSettings, the config file and the active wallpaper file."""

    def __init__(self, *, log_changes: bool = True) -> None:
        self._log_changes = log_changes
        self._loop = GLib.MainLoop()
        self._settings: list[Gio.Settings] = []
        self._monitors: list[Gio.FileMonitor] = []
        self._wallpaper_monitor: Gio.FileMonitor | None = None
        self._wallpaper_path: Path | None = None
        self._timeout_id: int | None = None
        self._pending_reason = ""
        self._config_snapshot: dict[str, Any] | None = None
        self._lock_wait_logged = False

    # -- monitors -----------------------------------------------------------
    def _watch_setting(self, schema: str, key: str, callback: Any) -> None:
        source = Gio.SettingsSchemaSource.get_default()
        if source is None:
            return
        schema_obj = source.lookup(schema, True)
        if schema_obj is None or key not in schema_obj.list_keys():
            return
        try:
            settings = Gio.Settings.new(schema)
            settings.connect(f"changed::{key}", callback)
            self._settings.append(settings)
        except (GLib.Error, TypeError):
            pass

    def _monitor_file(self, path: Path, callback: Any) -> Gio.FileMonitor | None:
        try:
            monitor = Gio.File.new_for_path(str(path)).monitor_file(
                Gio.FileMonitorFlags.WATCH_MOVES, None
            )
            monitor.connect("changed", callback)
            self._monitors.append(monitor)
            return monitor
        except GLib.Error:
            return None

    def _monitor_directory(self, path: Path, callback: Any) -> Gio.FileMonitor | None:
        try:
            monitor = Gio.File.new_for_path(str(path)).monitor_directory(
                Gio.FileMonitorFlags.WATCH_MOVES, None
            )
            monitor.connect("changed", callback)
            self._monitors.append(monitor)
            return monitor
        except GLib.Error:
            return None

    def _on_color_scheme(self, *_args: Any) -> None:
        config = load_config()
        if config.mode != "auto":
            return
        self._schedule("system light/dark mode changed", delay_ms=MODE_DEBOUNCE_MS)

    def _on_interface_changed(self, key: str | None = None) -> None:
        # Font/icon choices feed the GDM greeter profile; re-apply so the
        # login screen keeps following the user's desktop settings.  Our
        # own icon-theme switch is not a user change — ignore its echo so
        # the accent-folders backend cannot race itself via the watcher.
        if key == "icon-theme" and load_config().accent_folders:
            if (
                gsettings.get_string(INTERFACE_SCHEMA, "icon-theme", "")
                == folder_icons.THEME_NAME
            ):
                return
        self._schedule("desktop font/icon settings changed")

    def _on_wallpaper_uri(self, *_args: Any) -> None:
        config = load_config()
        if config.seed != "auto":
            return
        self._schedule("wallpaper setting changed")

    def _on_config_changed(self, _monitor: Any, file: Any, other: Any, event: Any) -> None:
        if event not in (
            Gio.FileMonitorEvent.CHANGES_DONE_HINT,
            Gio.FileMonitorEvent.CREATED,
            Gio.FileMonitorEvent.MOVED_IN,
            Gio.FileMonitorEvent.CHANGED,
            Gio.FileMonitorEvent.RENAMED,
            Gio.FileMonitorEvent.MOVED,
        ):
            return
        names = []
        for candidate in (file, other):
            try:
                candidate_path = candidate.get_path() if candidate is not None else None
            except Exception:  # noqa: BLE001
                candidate_path = None
            if candidate_path:
                names.append(Path(candidate_path).name)
        if "config.json" in names:
            # A mode-only save (the GUI's Auto/Light/Dark buttons) is a single
            # click that should reach the desktop quickly; other preferences
            # keep the longer coalescing window. Compare against the snapshot
            # of the last accepted configuration so duplicate file-monitor
            # events for the same save keep the short delay.
            current = load_config().to_dict()
            previous = self._config_snapshot
            mode_only = (
                previous is not None
                and current.get("mode") != previous.get("mode")
                and all(
                    value == previous.get(key)
                    for key, value in current.items()
                    if key != "mode"
                )
            )
            delay = MODE_DEBOUNCE_MS if mode_only else DEBOUNCE_MS
            self._schedule("configuration changed", delay_ms=delay)

    def _on_wallpaper_changed(self, _monitor: Any, _file: Any, _other: Any, event: Any) -> None:
        if event in (
            Gio.FileMonitorEvent.CHANGES_DONE_HINT,
            Gio.FileMonitorEvent.CHANGED,
            Gio.FileMonitorEvent.MOVED_IN,
            Gio.FileMonitorEvent.RENAMED,
            Gio.FileMonitorEvent.MOVED,
        ):
            config = load_config()
            if config.seed == "auto":
                self._schedule("wallpaper file changed")

    def _refresh_wallpaper_monitor(self) -> None:
        config = load_config()
        path = Engine().wallpaper_for(config, resolve_mode(config))
        if path == self._wallpaper_path and self._wallpaper_monitor is not None:
            return
        if self._wallpaper_monitor is not None:
            try:
                self._wallpaper_monitor.cancel()
            except GLib.Error:
                pass
            try:
                self._monitors.remove(self._wallpaper_monitor)
            except ValueError:
                pass
            self._wallpaper_monitor = None
        self._wallpaper_path = path
        if path is not None:
            self._wallpaper_monitor = self._monitor_file(path, self._on_wallpaper_changed)

    # -- debounce -----------------------------------------------------------
    def _schedule(self, reason: str, *, delay_ms: int = DEBOUNCE_MS) -> None:
        self._pending_reason = reason
        self._lock_wait_logged = False
        if self._log_changes:
            log(f"change detected: {reason}", echo=False)
        if self._timeout_id is not None:
            GLib.source_remove(self._timeout_id)
        self._timeout_id = GLib.timeout_add(delay_ms, self._run_pending)

    def _run_pending(self) -> bool:
        self._timeout_id = None
        reason = self._pending_reason or "change"
        config = load_config()
        self._config_snapshot = config.to_dict()
        if not config.auto_apply:
            if self._log_changes:
                log(f"{reason}: automatic re-theming is disabled", echo=False)
            return GLib.SOURCE_REMOVE
        try:
            apply_now(reason)
        except ApplyLockError:
            # One line per wait, not one per 1 s retry (a polkit prompt can
            # hold the lock for minutes).
            if self._log_changes and not self._lock_wait_logged:
                log(f"{reason}: waiting for another apply to finish", echo=False)
                self._lock_wait_logged = True
            self._timeout_id = GLib.timeout_add(LOCK_RETRY_MS, self._run_pending)
            return GLib.SOURCE_REMOVE
        except Exception as error:  # noqa: BLE001 - daemon must survive bad wallpapers
            self._lock_wait_logged = False
            log(f"{reason}: unexpected error {type(error).__name__}: {error}")
        self._lock_wait_logged = False
        self._refresh_wallpaper_monitor()
        return GLib.SOURCE_REMOVE

    # -- lifecycle ----------------------------------------------------------
    def _quit(self, *_args: Any) -> bool:
        self._loop.quit()
        return GLib.SOURCE_REMOVE

    def start(self, *, apply_on_start: bool = True) -> int:
        self._watch_setting(INTERFACE_SCHEMA, "color-scheme", self._on_color_scheme)
        for key in (
            "font-name",
            "monospace-font-name",
            "document-font-name",
            "icon-theme",
            "cursor-theme",
        ):
            self._watch_setting(
                INTERFACE_SCHEMA,
                key,
                lambda *_args, _key=key: self._on_interface_changed(_key),
            )
        self._watch_setting(BACKGROUND_SCHEMA, "picture-uri", self._on_wallpaper_uri)
        self._watch_setting(BACKGROUND_SCHEMA, "picture-uri-dark", self._on_wallpaper_uri)
        paths.ensure_directories()
        # Watch the directory so atomic replacements of config.json are seen.
        self._monitor_directory(paths.CONFIG_DIR, self._on_config_changed)

        config = load_config()
        self._config_snapshot = config.to_dict()
        if apply_on_start and config.auto_apply:
            # Run startup apply asynchronously (after main loop starts) so the
            # daemon becomes responsive immediately and doesn't block login/app
            # launches with a ~4s theme apply.
            GLib.idle_add(self._run_startup_apply, priority=GLib.PRIORITY_LOW)
        self._refresh_wallpaper_monitor()

        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, self._quit)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self._quit)
        if self._log_changes:
            log(
                f"watching for wallpaper and dark-mode changes "
                f"(auto mode: {config.mode}, auto apply: {config.auto_apply})",
                echo=False,
            )
        self._loop.run()
        return 0

    def _run_startup_apply(self) -> bool:
        try:
            apply_now("startup")
        except ApplyLockError:
            self._pending_reason = "startup"
            if self._log_changes and not self._lock_wait_logged:
                log("startup: waiting for another apply to finish", echo=False)
                self._lock_wait_logged = True
            self._timeout_id = GLib.timeout_add(LOCK_RETRY_MS, self._run_pending)
        except Exception as error:  # noqa: BLE001
            log(f"startup apply failed: {error}")
        return GLib.SOURCE_REMOVE


def run_daemon(*, once: bool = False) -> int:
    paths.ensure_directories()
    if once:
        result = apply_now("manual")
        return 0 if result.ok else 1
    return Watcher().start()


if __name__ == "__main__":
    raise SystemExit(run_daemon())
