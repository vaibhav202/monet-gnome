"""Per-user GNOME Shell extension that loads Monet's generated stylesheet.

The standard *User Themes* extension only declares the ``user`` session mode,
so GNOME Shell disables it while the lock screen is up and falls back to the
default Adwaita stylesheet.  Monet's own tiny extension declares both ``user``
and ``unlock-dialog``, loads ``themes/monet-gnome/gnome-shell/gnome-shell.css``,
and reloads it whenever the engine rewrites the file.

It also stays in sync when *User Themes* is enabled or disabled (for example
during a lock/unlock transition), because that extension clears the Shell
stylesheet when it is disabled.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from . import paths

EXTENSION_UUID = "monet-gnome-shell@monetgnome.local"
EXTENSION_NAME = "Monet GNOME Shell Theme"
SHELL_VERSIONS = ["45", "46", "47", "48", "49", "50", "51"]
# ExtensionState.ENABLED in GNOME 45, renamed ACTIVE in 46.
_STATE_ACTIVE = 1

EXTENSION_JS = """\
// Managed by Monet GNOME. Do not edit.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const USER_THEME_UUID = 'user-theme@gnome-shell-extensions.gcampax.github.com';
const STYLESHEET = GLib.build_filenamev([
    GLib.get_user_data_dir(),
    'themes',
    'monet-gnome',
    'gnome-shell',
    'gnome-shell.css',
]);

export default class MonetShellTheme extends Extension {
    enable() {
        this._file = Gio.File.new_for_path(STYLESHEET);
        this._applied = false;
        this._monitor = null;
        this._monitorId = 0;
        this._monitorPath = null;
        this._monitorNames = null;
        this._extensionStateId = 0;
        this._reapplyId = 0;

        this._ensureMonitor();

        this._sync();

        if (Main.extensionManager) {
            this._extensionStateId = Main.extensionManager.connect(
                'extension-state-changed', (_manager, extension) => {
                    if (extension?.uuid === USER_THEME_UUID)
                        this._queueReapply();
                });
        }
    }

    // The stylesheet's directory may not exist yet (fresh session before the
    // first apply, or right after a reset).  Watch the themes directory in
    // that case and upgrade the watch once the theme tree appears; without
    // this a running extension would never notice later applies, and because
    // it still reports active the User Themes fallback is skipped, leaving
    // the Shell on stale colors until the next login.
    _ensureMonitor() {
        const directory = this._file ? this._file.get_parent() : null;
        if (directory && directory.query_exists(null)) {
            if (this._monitorPath === directory.get_path())
                return;
            this._startMonitor(directory, ['gnome-shell.css']);
            return;
        }
        const themes = directory ? directory.get_parent()?.get_parent() : null;
        if (themes && themes.query_exists(null)) {
            if (this._monitorPath === themes.get_path())
                return;
            this._startMonitor(themes, ['monet-gnome']);
            return;
        }
        this._clearMonitor();
    }

    _startMonitor(directory, names) {
        this._clearMonitor();
        try {
            this._monitor = directory.monitor_directory(
                Gio.FileMonitorFlags.WATCH_MOVES, null);
        } catch (e) {
            this._monitor = null;
            return;
        }
        this._monitorPath = directory.get_path();
        this._monitorNames = names;
        this._monitorId = this._monitor.connect(
            'changed', (_monitor, file, otherFile) => {
                const names = [
                    file?.get_basename?.(),
                    otherFile?.get_basename?.(),
                ];
                if (names.some(name => name && this._monitorNames?.includes(name)))
                    this._queueReapply();
            });
    }

    _clearMonitor() {
        if (this._monitorId) {
            this._monitor.disconnect(this._monitorId);
            this._monitorId = 0;
        }
        this._monitor?.cancel();
        this._monitor = null;
        this._monitorPath = null;
        this._monitorNames = null;
    }

    _sync() {
        this._ensureMonitor();
        if (this._file && this._file.query_exists(null)) {
            Main.setThemeStylesheet(STYLESHEET);
            Main.loadTheme();
            this._applied = true;
            return;
        }
        if (!this._applied)
            return;
        this._applied = false;

        const current = Main.getThemeStylesheet?.();
        const currentPath = current ? current.get_path?.() : null;
        if (!current || currentPath === STYLESHEET) {
            Main.setThemeStylesheet(null);
            Main.loadTheme();
        }
    }

    _queueReapply() {
        if (this._reapplyId)
            return;
        this._reapplyId = GLib.idle_add(GLib.PRIORITY_DEFAULT, () => {
            this._reapplyId = 0;
            this._sync();
            return GLib.SOURCE_REMOVE;
        });
    }

    disable() {
        this._clearMonitor();

        if (this._extensionStateId) {
            Main.extensionManager?.disconnect(this._extensionStateId);
            this._extensionStateId = 0;
        }
        if (this._reapplyId) {
            GLib.source_remove(this._reapplyId);
            this._reapplyId = 0;
        }
        this._file = null;

        if (!this._applied)
            return;
        this._applied = false;

        const current = Main.getThemeStylesheet?.();
        const currentPath = current ? current.get_path?.() : null;
        if (!current || currentPath === STYLESHEET) {
            Main.setThemeStylesheet(null);
            Main.loadTheme();
        }
    }
}
"""


def extension_dir() -> Path:
    return paths.DATA_HOME / "gnome-shell" / "extensions" / EXTENSION_UUID


def metadata() -> dict[str, Any]:
    return {
        "uuid": EXTENSION_UUID,
        "name": EXTENSION_NAME,
        "description": "Loads the Monet GNOME stylesheet on the desktop and lock screen.",
        "shell-version": list(SHELL_VERSIONS),
        "session-modes": ["user", "unlock-dialog"],
        "version": 1,
    }


def extension_js() -> str:
    return EXTENSION_JS


def is_running() -> bool:
    """Whether the live GNOME Shell has this extension loaded and active.

    ``enabled-extensions`` is not enough: a newly installed extension is listed
    there at once but only loaded after the next login.  Any failure to ask the
    Shell counts as not running, which keeps the User Themes fallback.
    """
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return False
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib

        reply = Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
            "org.gnome.Shell",
            "/org/gnome/Shell",
            "org.gnome.Shell.Extensions",
            "GetExtensionInfo",
            GLib.Variant("(s)", (EXTENSION_UUID,)),
            GLib.VariantType.new("(a{sv})"),
            Gio.DBusCallFlags.NO_AUTO_START,
            2000,
            None,
        )
        (info,) = reply.unpack()
    except Exception:  # noqa: BLE001 - no Shell, no bus or no gi
        return False
    return info.get("state") == _STATE_ACTIVE


def files() -> dict[Path, str]:
    directory = extension_dir()
    return {
        directory / "metadata.json": json.dumps(metadata(), indent=2) + "\n",
        directory / "extension.js": extension_js(),
    }


__all__ = [
    "EXTENSION_NAME",
    "EXTENSION_UUID",
    "SHELL_VERSIONS",
    "extension_dir",
    "extension_js",
    "files",
    "is_running",
    "metadata",
]
