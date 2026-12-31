"""Refresh long-lived desktop apps that cache GTK CSS at startup.

GTK does not watch ``~/.config/gtk-*/gtk.css`` for changes, so a running app
keeps the theme it loaded when its process started.  Most GNOME apps exit when
their last window closes, but some stay resident in the background and reopen
new windows with the old CSS: Nautilus keeps an idle process after its last
window closes, and GNOME Software auto-starts as a ``--gapplication-service``
for update notifications and serves every window from that one process.
Gently quitting the resident process when the theme changes makes the next
window pick up the new colors.  If a window is currently open, a tiny
background watcher waits until the last window closes and then quits the
idle process, without interrupting the user.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from xml.etree import ElementTree

from . import paths
from .util import run

_REFRESH_TIMEOUT = 6 * 60 * 60

PORTAL_BUS_NAME = "org.freedesktop.impl.portal.desktop.gnome"
PORTAL_SERVICE = "xdg-desktop-portal-gnome.service"
PORTAL_IDLE_PATHS = (
    "/org/freedesktop/portal/desktop/request",
    "/org/freedesktop/portal/desktop/session",
)

# Upper bound on how long refreshing resident apps may delay an apply.  A slow
# or hung resident app used to stretch a single apply to tens of seconds —
# the Shell theme is written last, so a stalled GTK4 refresh left the shell
# in the old colors while the app appeared frozen.  The deadline keeps the
# whole apply bounded; a missed refresh only costs one stale app window.
REFRESH_DEADLINE_SECONDS = 4.0


@dataclass(frozen=True)
class _ResidentApp:
    key: str
    label: str
    bus_name: str
    window_path: str
    executable_name: str


RESIDENT_APPS = (
    _ResidentApp(
        key="nautilus",
        label="Nautilus",
        bus_name="org.gnome.Nautilus",
        window_path="/org/gnome/Nautilus/window",
        executable_name="nautilus",
    ),
    _ResidentApp(
        key="software",
        label="GNOME Software",
        bus_name="org.gnome.Software",
        window_path="/org/gnome/Software/window",
        executable_name="gnome-software",
    ),
)

_DEFERRED_WATCHER = r"""
import fcntl, json, re, subprocess, sys, time

lock_path, bus_name, timeout, command_json, *paths = sys.argv[1:]
command = json.loads(command_json)
lock = open(lock_path, "w")
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit(0)

try:
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
except Exception:
    sys.exit(0)

def _bus():
    return Gio.bus_get_sync(Gio.BusType.SESSION, None)

def _owner():
    try:
        result = _bus().call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "NameHasOwner",
            GLib.Variant("(s)", (bus_name,)),
            GLib.VariantType.new("(b)"),
            Gio.DBusCallFlags.NO_AUTO_START,
            500,
            None,
        )
        return bool(result.unpack()[0])
    except Exception:
        return False

def _has_children(path):
    try:
        result = _bus().call_sync(
            bus_name,
            path,
            "org.freedesktop.DBus.Introspectable",
            "Introspect",
            None,
            GLib.VariantType.new("(s)"),
            Gio.DBusCallFlags.NO_AUTO_START,
            500,
            None,
        )
        xml = result.unpack()[0]
    except GLib.Error as error:
        message = error.message or ""
        if "No such object" in message or "Unknown object" in message:
            return False
        return None
    except Exception:
        return None
    return bool(re.search(r"<node\s+name=", xml))

deadline = time.monotonic() + float(timeout)
while time.monotonic() < deadline:
    if not _owner():
        sys.exit(0)
    states = [_has_children(path) for path in paths]
    if all(state is False for state in states):
        try:
            subprocess.run(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
                check=False,
            )
        except Exception:
            pass
        sys.exit(0)
    time.sleep(1.0)
"""


def _session_bus_has_owner(name: str) -> bool:
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return False
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
    except Exception:  # noqa: BLE001 - headless/minimal environments
        return False
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        result = bus.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "NameHasOwner",
            GLib.Variant("(s)", (name,)),
            GLib.VariantType.new("(b)"),
            Gio.DBusCallFlags.NO_AUTO_START,
            750,
            None,
        )
        return bool(result.unpack()[0])
    except Exception:  # noqa: BLE001
        return False


def _window_children_from_xml(xml: str) -> int:
    try:
        root = ElementTree.fromstring(xml)
        return sum(
            1
            for child in root
            if child.tag.rsplit("}", 1)[-1] == "node" and child.get("name")
        )
    except ElementTree.ParseError:
        return len(re.findall(r"<node\s+name=", xml))


def _children_at_path(bus_name: str, path: str) -> int | None:
    """Return the number of child objects at *path*, or None if unclear."""
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return None
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
    except Exception:  # noqa: BLE001
        return None
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        result = bus.call_sync(
            bus_name,
            path,
            "org.freedesktop.DBus.Introspectable",
            "Introspect",
            None,
            GLib.VariantType.new("(s)"),
            Gio.DBusCallFlags.NO_AUTO_START,
            750,
            None,
        )
        xml = result.unpack()[0]
        return _window_children_from_xml(xml)
    except GLib.Error as error:
        message = error.message or ""
        if "No such object" in message or "Unknown object" in message:
            return 0
        return None
    except Exception:  # noqa: BLE001
        return None


def _window_count(app: _ResidentApp) -> int | None:
    """Return the number of window objects exported by *app*, or None."""
    return _children_at_path(app.bus_name, app.window_path)


def _portal_child_count() -> int | None:
    """Count active portal request/session objects, or None if unclear."""
    total = 0
    for path in PORTAL_IDLE_PATHS:
        count = _children_at_path(PORTAL_BUS_NAME, path)
        if count is None:
            return None
        total += count
    return total


def _quit_app(
    app: _ResidentApp, executable: str, deadline: float | None = None
) -> tuple[bool, str]:
    """Quit a resident app and return (exited, error_detail)."""
    remaining = None if deadline is None else deadline - time.monotonic()
    if remaining is not None and remaining <= 0:
        return False, "refresh timed out"
    try:
        timeout = 8.0 if remaining is None else max(0.5, min(8.0, remaining))
        result = run([executable, "--quit"], timeout=timeout)
    except Exception as error:  # noqa: BLE001
        return False, str(error)
    # "<app> --quit" can return a non-zero GApplication status even though it
    # quit successfully, so confirm via the session bus name disappearing.
    wait = 1.5 if remaining is None else max(0.0, min(1.5, remaining))
    for _ in range(int(wait / 0.1)):
        if not _session_bus_has_owner(app.bus_name):
            return True, ""
        time.sleep(0.1)
    lines = [
        line.strip()
        for line in (result.stderr or result.stdout or "").splitlines()
        if line.strip() and "Tracker3.Miner.Files" not in line
    ]
    return False, lines[-1] if lines else "refresh timed out"


def _spawn_watcher(
    lock_name: str,
    bus_name: str,
    watched_paths: list[str],
    command: list[str],
) -> bool:
    """Run *command* once every D-Bus object path is clear of children."""
    try:
        paths.ensure_directories()
        lock_path = paths.STATE_DIR / lock_name
        subprocess.Popen(
            [
                sys.executable or "/usr/bin/python3",
                "-c",
                _DEFERRED_WATCHER,
                str(lock_path),
                bus_name,
                str(_REFRESH_TIMEOUT),
                json.dumps(command),
                *watched_paths,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        return True
    except Exception:  # noqa: BLE001
        return False


def _spawn_deferred_watcher(app: _ResidentApp, executable: str) -> bool:
    """Watch for the app's windows closing, then quit the idle process."""
    return _spawn_watcher(
        f"{app.key}-refresh.lock",
        app.bus_name,
        [app.window_path],
        [executable, "--quit"],
    )


def _refresh_app(
    app: _ResidentApp, deadline: float | None = None
) -> tuple[str, list[str]]:
    """Refresh one resident app; returns (detail, warnings). Never raises."""
    if not _session_bus_has_owner(app.bus_name):
        return "", []
    executable = shutil.which(app.executable_name)
    if not executable:
        return "", []
    if deadline is not None and time.monotonic() >= deadline:
        return "", [f"Could not refresh resident {app.label}: timed out"]
    windows = _window_count(app)
    if windows == 0:
        exited, error = _quit_app(app, executable, deadline)
        if exited:
            return f"{app.label} will reload on next open", []
        return "", [
            f"Could not refresh resident {app.label}" + (f": {error}" if error else "")
        ]
    # A window is open (or we could not tell): leave it untouched and quit
    # the resident process once the last window closes.
    if _spawn_deferred_watcher(app, executable):
        return f"{app.label} will reload when its last window closes", []
    return "", [
        f"{app.label} is open; close its window and reopen it to load the new colors"
    ]


def _refresh_portal(deadline: float | None = None) -> tuple[str, list[str]]:
    """Restart xdg-desktop-portal-gnome when idle so its dialogs reload CSS.

    Never restarts while a request/session object exists (an open file
    chooser or screen share) and never restarts when that state cannot be
    determined.  Never raises.
    """
    if deadline is not None and time.monotonic() >= deadline:
        return "", ["Could not refresh portal dialogs: timed out"]
    if not _session_bus_has_owner(PORTAL_BUS_NAME):
        return "", []
    children = _portal_child_count()
    if children is None:
        # Cannot tell whether a picker or screen share is active; leave it.
        return "", []
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return "", []
    command = [systemctl, "--user", "try-restart", PORTAL_SERVICE]
    if children > 0:
        if _spawn_watcher(
            "portal-refresh.lock",
            PORTAL_BUS_NAME,
            list(PORTAL_IDLE_PATHS),
            command,
        ):
            return "Portal dialogs will reload when idle", []
        return "", [
            "Portal dialogs are open; close them and reopen to load the new colors"
        ]
    try:
        timeout = (
            5.0
            if deadline is None
            else max(0.5, min(5.0, deadline - time.monotonic()))
        )
        result = run(command, timeout=timeout)
    except Exception as error:  # noqa: BLE001
        return "", [f"Could not refresh portal dialogs: {error}"]
    if result.returncode != 0:
        lines = [
            line.strip()
            for line in (result.stderr or result.stdout or "").splitlines()
            if line.strip()
        ]
        detail = lines[-1] if lines else f"systemctl exited with {result.returncode}"
        return "", [f"Could not refresh portal dialogs: {detail}"]
    return "Portal dialogs will reload on next open", []


def refresh_resident_apps() -> tuple[str, list[str]]:
    """Quit resident apps that would otherwise keep stale CSS.

    Returns a human-readable detail suffix and any warnings.  Never raises:
    failing to refresh apps must not fail applying the theme.  The whole
    refresh is bounded by ``REFRESH_DEADLINE_SECONDS`` so a slow resident app
    cannot stall an apply (and with it the Shell theme, which is written
    after the GTK backends).
    """
    details: list[str] = []
    warnings: list[str] = []
    deadline = time.monotonic() + REFRESH_DEADLINE_SECONDS
    for app in RESIDENT_APPS:
        if time.monotonic() >= deadline:
            warnings.append(f"Could not refresh resident {app.label}: timed out")
            continue
        try:
            detail, app_warnings = _refresh_app(app, deadline)
        except Exception as error:  # noqa: BLE001
            detail, app_warnings = "", [f"Could not refresh resident {app.label}: {error}"]
        if detail:
            details.append(detail)
        warnings.extend(app_warnings)
    if time.monotonic() >= deadline:
        warnings.append("Could not refresh portal dialogs: timed out")
    else:
        try:
            detail, portal_warnings = _refresh_portal(deadline)
        except Exception as error:  # noqa: BLE001
            detail, portal_warnings = "", [f"Could not refresh portal dialogs: {error}"]
        if detail:
            details.append(detail)
        warnings.extend(portal_warnings)
    return "; ".join(details), warnings


def running_flatpak_apps() -> list[str]:
    """List Flatpak application IDs that currently have a running sandbox."""
    executable = shutil.which("flatpak")
    if not executable:
        return []
    try:
        result = run([executable, "ps", "--columns=application"], timeout=6)
    except Exception:  # noqa: BLE001
        return []
    if result.returncode != 0:
        return []
    applications: list[str] = []
    for raw_line in result.stdout.splitlines():
        application = raw_line.strip()
        if not application or application.upper() == "APPLICATION":
            continue
        if application not in applications:
            applications.append(application)
    return applications
