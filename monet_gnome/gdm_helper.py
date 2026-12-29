#!/usr/bin/env python3
"""Privileged helper for Monet GNOME's optional GDM login-screen theming.

The user-level app can read the generated GNOME Shell stylesheet and wallpaper
but cannot write to ``/usr/share`` or run GDM's dconf compiler.  This helper is
self-contained (standard library only) so it can be executed directly by root,
by ``pkexec`` during the one-time install, or by the installed
``monet-gnome-gdm.service`` systemd unit for later wallpaper/theme updates.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

THEME_NAME = "monet-gnome"
EXTENSION_UUID = "monet-gnome-gdm@monetgnome.local"
SHELL_VERSIONS = ["45", "46", "47", "48", "49", "50", "51"]
DCONF_MARKER = "Managed by Monet GNOME"

# Absolute paths inside the target root (which defaults to "/").
THEME_DIR = "/usr/share/themes/monet-gnome"
THEME_CSS = "/usr/share/themes/monet-gnome/gnome-shell/gnome-shell.css"
THEME_CSS_LIGHT = "/usr/share/themes/monet-gnome/gnome-shell/gnome-shell-light.css"
THEME_CSS_DARK = "/usr/share/themes/monet-gnome/gnome-shell/gnome-shell-dark.css"
EXTENSION_DIR = f"/usr/share/gnome-shell/extensions/{EXTENSION_UUID}"
DCONF_DIR = "/usr/share/gdm/dconf"
DCONF_FILE = "/usr/share/gdm/dconf/91-monet-gnome"
BACKGROUND_DIR = "/usr/share/backgrounds/monet-gnome"
KNOWN_ICON_THEMES = ("MonetMaterialSymbols", "MonetAccentFolders")
ICON_ARCHIVE = "icon-theme.tar.gz"


def system_icon_dir(theme_name: str) -> str:
    return f"/usr/local/share/icons/{theme_name}"
GENERATE_CONFIG = "/usr/share/gdm/generate-config"
HELPER_PATH = "/usr/local/libexec/monet-gnome-gdm-helper"
SPOOL_DIR = "/var/lib/monet-gnome-gdm"
REQUEST_FILE = "request.json"
STATUS_DIR = "/run/monet-gnome-gdm"
STATUS_FILE = "/run/monet-gnome-gdm/status.json"
SYSTEMD_DIR = "/etc/systemd/system"
PATH_UNIT = "monet-gnome-gdm.path"
SERVICE_UNIT = "monet-gnome-gdm.service"

MAX_CSS_BYTES = 8 * 1024 * 1024
MAX_WALLPAPER_BYTES = 64 * 1024 * 1024
MAX_ICON_ARCHIVE_BYTES = 16 * 1024 * 1024
MAX_ICON_FILES = 2000
MAX_ICON_FILE_BYTES = 1024 * 1024
MAX_ICON_TOTAL_BYTES = 32 * 1024 * 1024
WALLPAPER_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif")

EXTENSION_JS = """\
// Managed by Monet GNOME. Do not edit.
import Gio from 'gi://Gio';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const STYLESHEET = '/usr/share/themes/monet-gnome/gnome-shell/gnome-shell.css';
const LIGHT_STYLESHEET = '/usr/share/themes/monet-gnome/gnome-shell/gnome-shell-light.css';
const DARK_STYLESHEET = '/usr/share/themes/monet-gnome/gnome-shell/gnome-shell-dark.css';
const WATCHED = ['gnome-shell.css', 'gnome-shell-light.css', 'gnome-shell-dark.css'];

export default class MonetGdmTheme extends Extension {
    enable() {
        this._file = Gio.File.new_for_path(STYLESHEET);
        this._applied = false;
        this._schemeId = 0;
        this._settings = null;

        try {
            this._settings = new Gio.Settings({
                schema_id: 'org.gnome.desktop.interface',
            });
            this._schemeId = this._settings.connect(
                'changed::color-scheme', () => this._apply());
        } catch (e) {
            // No interface schema in this greeter: fall back to the
            // single applied stylesheet below.
        }
        this._apply();

        const directory = this._file.get_parent();
        this._monitor = directory.monitor_directory(
            Gio.FileMonitorFlags.WATCH_MOVES, null);
        this._monitorId = this._monitor.connect('changed', (_monitor, file) => {
            const names = [
                file?.get_basename?.(),
            ];
            if (names.some(name => WATCHED.includes(name)))
                this._apply();
        });
    }

    _apply() {
        // Follow the greeter's own light/dark preference (the QS dark
        // style toggle writes the greeter user's dconf, so this never
        // leaks into the desktop session).
        let target = STYLESHEET;
        try {
            const dark = this._settings?.get_string('color-scheme') === 'prefer-dark';
            const preferred = dark ? DARK_STYLESHEET : LIGHT_STYLESHEET;
            if (Gio.File.new_for_path(preferred).query_exists(null))
                target = preferred;
        } catch (e) {
            // Keep the applied-mode stylesheet as fallback.
        }
        if (!Gio.File.new_for_path(target).query_exists(null))
            return;
        Main.setThemeStylesheet(target);
        Main.loadTheme();
        this._applied = true;
    }

    disable() {
        if (this._schemeId) {
            this._settings?.disconnect(this._schemeId);
            this._schemeId = 0;
        }
        this._settings = null;
        if (this._monitorId) {
            this._monitor.disconnect(this._monitorId);
            this._monitorId = 0;
        }
        this._monitor?.cancel();
        this._monitor = null;
        this._file = null;

        if (!this._applied)
            return;
        this._applied = false;
        Main.setThemeStylesheet(null);
        Main.loadTheme();
    }
}
"""

PATH_UNIT_TEXT = """\
[Unit]
Description=Watch for Monet GNOME login-screen theme updates

[Path]
PathChanged=/var/lib/monet-gnome-gdm/request.json
Unit=monet-gnome-gdm.service

[Install]
WantedBy=multi-user.target
"""

SERVICE_UNIT_TEMPLATE = """\
[Unit]
Description=Sync Monet GNOME theme to the GDM login screen
After=local-fs.target

[Service]
Type=oneshot
ExecStart={python} {helper} sync
"""


def _service_unit_text() -> str:
    python = sys.executable or "/usr/bin/python3"
    if not python.startswith(("/bin/", "/usr/")):
        python = "/usr/bin/python3"
    return SERVICE_UNIT_TEMPLATE.format(python=python, helper=HELPER_PATH)


# ---------------------------------------------------------------------------
# Path and validation helpers


def _p(root: Path, absolute: str) -> Path:
    return root / absolute.lstrip("/")


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def _atomic_write(path: Path, data: bytes | str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    descriptor, temporary = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        # chmod the descriptor, never the path: the temporary file lives in a
        # directory the invoking user may own, where a racing process could
        # swap the path for a symlink to a system file (TOCTOU privilege
        # escalation when running as root).
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _read_regular(path: Path, limit: int) -> bytes:
    flags = os.O_RDONLY | os.O_CLOEXEC
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError as error:
        raise ValueError(f"missing file: {path.name}") from error
    except OSError as error:
        raise ValueError(f"cannot read {path.name}: {error.strerror or error}") from error
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"not a regular file: {path.name}")
        if info.st_size > limit:
            raise ValueError(f"file too large: {path.name}")
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = -1
            data = handle.read(limit + 1)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    if len(data) > limit:
        raise ValueError(f"file too large: {path.name}")
    return data


def _clean_name(value: Any, *, what: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 128
        or value in (".", "..")
        or not re.fullmatch(r"[A-Za-z0-9._-]+", value)
    ):
        raise ValueError(f"invalid {what} name")
    return value


INTERFACE_KEYS = (
    "font-name",
    "monospace-font-name",
    "document-font-name",
    "icon-theme",
    "cursor-theme",
    "color-scheme",
)
COLOR_SCHEME_VALUES = ("default", "prefer-dark", "prefer-light")


def _clean_interface_value(value: Any) -> str | None:
    """Validate a user font/icon setting destined for the GDM dconf file."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or len(cleaned) > 160:
        return None
    if "'" in cleaned or any(ord(char) < 32 for char in cleaned):
        return None
    return cleaned


def _clean_interface(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, str] = {}
    for key in INTERFACE_KEYS:
        value = _clean_interface_value(raw.get(key))
        if value is None:
            continue
        if key == "color-scheme" and value not in COLOR_SCHEME_VALUES:
            continue
        cleaned[key] = value
    return cleaned


def _load_request(directory: Path) -> dict[str, Any]:
    raw = _read_regular(directory / REQUEST_FILE, 64 * 1024)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"invalid request.json: {error}") from error
    if not isinstance(data, dict):
        raise ValueError("request.json must contain an object")
    action = data.get("action", "apply")
    if action not in ("apply", "remove"):
        raise ValueError("unknown request action")
    data["action"] = action
    data.setdefault("css", "gnome-shell.css")
    return data


def _validate_css(data: bytes) -> None:
    if b"Generated by Monet GNOME" not in data[:4096]:
        raise ValueError("stylesheet was not generated by Monet GNOME")
    if b"@import" in data:
        raise ValueError("stylesheet imports are not allowed")


def _read_css(directory: Path, request: dict[str, Any]) -> tuple[str, bytes]:
    name = _clean_name(request.get("css", "gnome-shell.css"), what="stylesheet")
    data = _read_regular(directory / name, MAX_CSS_BYTES)
    _validate_css(data)
    return name, data


def _read_variants(
    directory: Path, request: dict[str, Any]
) -> dict[str, tuple[bytes, str | None, bytes | None]]:
    """Read optional per-mode stylesheet/wallpaper variants.

    Returns {mode: (css_bytes, wallpaper_name, wallpaper_bytes)}.  Bad or
    missing variant entries are skipped silently: the primary stylesheet
    remains authoritative, variants only enable live QS switching.
    """
    variants: dict[str, tuple[bytes, str | None, bytes | None]] = {}
    for vmode in ("light", "dark"):
        raw_css = request.get(f"css_{vmode}")
        if not raw_css:
            continue
        try:
            css_name = _clean_name(raw_css, what="stylesheet")
            if css_name != f"gnome-shell-{vmode}.css":
                continue
            css_data = _read_regular(directory / css_name, MAX_CSS_BYTES)
            _validate_css(css_data)
        except ValueError:
            continue
        wall_name: str | None = None
        wall_data: bytes | None = None
        raw_wall = request.get(f"wallpaper_{vmode}")
        if raw_wall:
            try:
                candidate = _clean_name(raw_wall, what="wallpaper")
                if Path(candidate).suffix.lower() in WALLPAPER_SUFFIXES:
                    wall_data = _read_regular(directory / candidate, MAX_WALLPAPER_BYTES)
                    wall_name = candidate
            except ValueError:
                wall_name, wall_data = None, None
        variants[vmode] = (css_data, wall_name, wall_data)
    return variants


def _read_wallpaper(
    directory: Path, request: dict[str, Any]
) -> tuple[str | None, bytes | None]:
    raw_name = request.get("wallpaper")
    if not raw_name:
        return None, None
    name = _clean_name(raw_name, what="wallpaper")
    if Path(name).suffix.lower() not in WALLPAPER_SUFFIXES:
        raise ValueError("unsupported wallpaper type")
    return name, _read_regular(directory / name, MAX_WALLPAPER_BYTES)


def _read_icon_archive(
    directory: Path, request: dict[str, Any]
) -> tuple[str | None, bytes | None]:
    raw_name = request.get("icons")
    if not raw_name:
        return None, None
    name = _clean_name(raw_name, what="icon archive")
    if name != ICON_ARCHIVE:
        raise ValueError("unsupported icon archive name")
    return name, _read_regular(directory / name, MAX_ICON_ARCHIVE_BYTES)


ICON_WARNING = "Login-screen icons were not installed; the default icons will be used"


def _try_read_icon_archive(
    directory: Path, request: dict[str, Any], warnings: list[str]
) -> tuple[str | None, bytes | None]:
    """Read the icon archive, degrading to a warning instead of failing.

    Theming must never stall because icons could not be packaged: the
    greeter simply falls back to the default icon theme.
    """
    try:
        return _read_icon_archive(directory, request)
    except ValueError:
        warnings.append(ICON_WARNING)
        return None, None


def _greeter_css(css: bytes, wallpaper_uri: str | None) -> bytes:
    """Append the login-screen background rule to the system stylesheet.

    In greeter mode GNOME Shell creates no desktop background actors and
    ignores ``org.gnome.desktop.background``; the visible backdrop is the
    ``#lockDialogGroup`` widget painted from the theme stylesheet.  The
    dconf picture URI is kept as well (other greeters and the lock screen
    fallback can still use it), but this rule is what makes the tinted
    wallpaper actually appear on the GDM login screen.  The rule lives
    only in the helper-installed system stylesheet, so the per-user lock
    screen (which loads the user copy) is unaffected.
    """
    if not wallpaper_uri or "'" in wallpaper_uri or '"' in wallpaper_uri:
        return css
    text = css.decode("utf-8", errors="replace")
    if not text.endswith("\n"):
        text += "\n"
    text += (
        "\n/* Monet GNOME login-screen background. */\n"
        "#lockDialogGroup {\n"
        f'  background-image: url("{wallpaper_uri}");\n'
        "  background-size: cover;\n"
        "  background-position: center;\n"
        "}\n"
        ".login-dialog {\n"
        "  background: transparent;\n"
        "}\n"
    )
    return text.encode("utf-8")


def _refresh_icon_cache(theme_dir: Path) -> str:
    executable = shutil.which("gtk-update-icon-cache")
    if not executable:
        return ""
    try:
        result = subprocess.run(
            [executable, "-f", "-t", str(theme_dir)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return "" if result.returncode == 0 else "gtk-update-icon-cache failed"


def _safe_icon_members(archive: tarfile.TarFile) -> list[tarfile.TarInfo]:
    members = archive.getmembers()
    if not members or len(members) > MAX_ICON_FILES:
        raise ValueError("icon archive has an unsupported number of files")
    total = 0
    for member in members:
        name = member.name
        if name.startswith("/") or name.startswith("\\") or ".." in Path(name).parts:
            raise ValueError("icon archive contains an unsafe path")
        if member.issym() or member.islnk() or member.isdev():
            raise ValueError("icon archive contains a link or device entry")
        if member.isfile():
            if member.size > MAX_ICON_FILE_BYTES:
                raise ValueError("icon archive contains an oversized file")
            total += member.size
            if total > MAX_ICON_TOTAL_BYTES:
                raise ValueError("icon archive is too large when unpacked")
        elif not member.isdir():
            raise ValueError("icon archive contains an unsupported entry")
    return members


def _install_system_icons(root: Path, archive_bytes: bytes, theme_name: str) -> None:
    """Install a Monet icon theme where the greeter user can find it.

    The greeter runs as its own user with no access to the login user's
    ``~/.local/share/icons``, so a user-local icon theme named in greeter
    dconf silently falls back to the default.  ``/usr/local/share/icons``
    is on the greeter's default icon search path on every distro.
    """
    if theme_name not in KNOWN_ICON_THEMES:
        raise ValueError("unsupported system icon theme name")
    target = _p(root, system_icon_dir(theme_name))
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as archive:
            members = _safe_icon_members(archive)
            if "index.theme" not in {member.name for member in members if member.isfile()}:
                raise ValueError("icon archive has no index.theme")
            staging = Path(tempfile.mkdtemp(prefix=".monet-icons.", dir=str(parent)))
            try:
                for member in members:
                    destination = staging / member.name
                    if member.isdir():
                        destination.mkdir(parents=True, exist_ok=True)
                        os.chmod(destination, 0o755)
                    else:
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        extracted = archive.extractfile(member)
                        if extracted is None:
                            raise ValueError("icon archive entry cannot be read")
                        _atomic_write(destination, extracted.read(), 0o644)
                if target.is_symlink() or target.is_file():
                    target.unlink()
                elif target.is_dir():
                    shutil.rmtree(target)
                os.replace(staging, target)
                os.chmod(target, 0o755)
            finally:
                shutil.rmtree(staging, ignore_errors=True)
    except (tarfile.TarError, OSError, EOFError, ValueError) as error:
        raise ValueError(f"could not install system icon theme: {error}") from error
    # Only one Monet icon theme can be active; drop stale copies of the other.
    for other in KNOWN_ICON_THEMES:
        if other != theme_name:
            stale = _p(root, system_icon_dir(other))
            if stale.is_symlink() or stale.is_file():
                stale.unlink()
            elif stale.is_dir():
                shutil.rmtree(stale, ignore_errors=True)
    _refresh_icon_cache(target)


def _remove_system_icons(root: Path) -> None:
    for theme_name in KNOWN_ICON_THEMES:
        target = _p(root, system_icon_dir(theme_name))
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.is_dir():
            shutil.rmtree(target, ignore_errors=True)


def _request_icon_theme(request: dict[str, Any]) -> str:
    theme = request.get("icon_theme")
    if theme in KNOWN_ICON_THEMES:
        return str(theme)
    return "MonetAccentFolders"


# ---------------------------------------------------------------------------
# GDM / GNOME Shell assets


def dconf_text(
    wallpaper_uri: str | None, interface: dict[str, str] | None = None
) -> str:
    lines = [
        f"# {DCONF_MARKER}; do not edit.",
        "",
        "[org/gnome/shell]",
        f"enabled-extensions=['{EXTENSION_UUID}']",
        "",
    ]
    if interface:
        lines.append("[org/gnome/desktop/interface]")
        lines.extend(f"{key}='{value}'" for key, value in interface.items())
        lines.append("")
    if wallpaper_uri:
        lines.extend(
            [
                "[org/gnome/desktop/background]",
                f"picture-uri='{wallpaper_uri}'",
                f"picture-uri-dark='{wallpaper_uri}'",
                "picture-options='zoom'",
                "",
            ]
        )
    return "\n".join(lines)


def extension_metadata() -> dict[str, Any]:
    return {
        "uuid": EXTENSION_UUID,
        "name": "Monet GNOME Login Theme",
        "description": "Loads the Monet GNOME stylesheet on the GDM login screen.",
        "shell-version": list(SHELL_VERSIONS),
        "session-modes": ["gdm"],
        "version": 1,
    }


def _install_theme(
    root: Path,
    css: bytes,
    wallpaper_name: str | None,
    wallpaper: bytes | None,
    variants: dict[str, tuple[bytes, str | None, bytes | None]] | None = None,
) -> str | None:
    extension_dir = _p(root, EXTENSION_DIR)
    if extension_dir.is_symlink() or extension_dir.is_file():
        extension_dir.unlink()
    elif extension_dir.exists():
        shutil.rmtree(extension_dir)
    extension_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(extension_dir, 0o755)
    _atomic_write(
        extension_dir / "metadata.json",
        json.dumps(extension_metadata(), indent=2) + "\n",
        0o644,
    )
    _atomic_write(extension_dir / "extension.js", EXTENSION_JS, 0o644)

    background_dir = _p(root, BACKGROUND_DIR)
    wallpaper_uri: str | None = None
    if wallpaper_name and wallpaper is not None:
        if background_dir.is_symlink() or background_dir.is_file():
            background_dir.unlink()
        elif background_dir.exists():
            shutil.rmtree(background_dir)
        background_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(background_dir, 0o755)
        _atomic_write(background_dir / wallpaper_name, wallpaper, 0o644)
        wallpaper_uri = f"file://{BACKGROUND_DIR}/{wallpaper_name}"
    else:
        # Keep the previously copied login background when the current
        # wallpaper format cannot be used for GDM.
        try:
            existing = _p(root, DCONF_FILE).read_text(encoding="utf-8", errors="replace")
        except OSError:
            existing = ""
        prefix = f"file://{BACKGROUND_DIR}/"
        for line in existing.splitlines():
            stripped = line.strip()
            if stripped.startswith("picture-uri=") and "file://" in stripped:
                candidate = stripped.split("=", 1)[1].strip().strip("'\"")
                name = candidate[len(prefix):] if candidate.startswith(prefix) else ""
                if name and "/" not in name:
                    try:
                        safe_name = _clean_name(name, what="wallpaper")
                    except ValueError:
                        continue
                    if (background_dir / safe_name).is_file():
                        wallpaper_uri = candidate
                        break

    # The stylesheet is written last so the greeter background rule can
    # reference the wallpaper that is actually installed.
    css_path = _p(root, THEME_CSS)
    css_path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(css_path, _greeter_css(css, wallpaper_uri), 0o644)

    # Per-mode variants for live greeter switching (QS dark-style toggle).
    if variants:
        background_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(background_dir, 0o755)
        for vmode, (vcss, vwall_name, vwall) in variants.items():
            vuri: str | None = None
            if vwall_name and vwall is not None:
                _atomic_write(background_dir / vwall_name, vwall, 0o644)
                vuri = f"file://{BACKGROUND_DIR}/{vwall_name}"
            target = THEME_CSS_LIGHT if vmode == "light" else THEME_CSS_DARK
            _atomic_write(_p(root, target), _greeter_css(vcss, vuri), 0o644)
    return wallpaper_uri


def _write_dconf(
    root: Path,
    wallpaper_uri: str | None,
    interface: dict[str, str] | None = None,
) -> None:
    # Debian/Ubuntu: GDM reads drop-ins from /usr/share/gdm/dconf/.
    dconf_dir = _p(root, DCONF_DIR)
    try:
        dconf_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        if not dconf_dir.is_dir():
            raise RuntimeError(f"GDM dconf directory not found: {DCONF_DIR}")
    _atomic_write(_p(root, DCONF_FILE), dconf_text(wallpaper_uri, interface), 0o644)

    # Fedora/RHEL: GDM's dconf profile uses system-db:gdm, which reads from
    # /etc/dconf/db/gdm.d/.  Mirror the file there so Fedora's GDM picks it up.
    fedora_dir = _p(root, "/etc/dconf/db/gdm.d")
    try:
        fedora_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    else:
        _atomic_write(
            fedora_dir / "91-monet-gnome", dconf_text(wallpaper_uri, interface), 0o644
        )


def _refresh_gdm_config(root: Path) -> str:
    generate = _p(root, GENERATE_CONFIG)
    if generate.is_file():
        try:
            result = subprocess.run(
                [str(generate)], capture_output=True, text=True, timeout=60, check=False
            )
        except (OSError, subprocess.SubprocessError) as error:
            return f"could not refresh GDM dconf: {error}"
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip().splitlines()
            return "could not refresh GDM dconf" + (f": {detail[-1]}" if detail else "")
        return ""
    # Some distributions package only gdm-runtime-config.
    runtime_config = _p(root, "/usr/libexec/gdm-runtime-config")
    if runtime_config.is_file():
        try:
            result = subprocess.run(
                [str(runtime_config), "dconf-update"],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            return f"could not refresh GDM dconf: {error}"
        if result.returncode == 0:
            return ""
    # Fedora: dconf update compiles the system-db:gdm database from
    # /etc/dconf/db/gdm.d/ where we mirrored the drop-in above.
    if shutil.which("dconf"):
        try:
            result = subprocess.run(
                ["dconf", "update"],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            return f"could not refresh GDM dconf: {error}"
        if result.returncode == 0:
            return ""
    return "GDM dconf refresh tool was not found; reopen the login screen to pick up changes"


# ---------------------------------------------------------------------------
# Systemd path/service sync plumbing


def _systemctl(root: Path, *arguments: str) -> tuple[bool, str]:
    # A non-root target directory is used by tests and offline staging; never
    # touch the live systemd manager in that case.
    if root != Path("/"):
        return True, ""
    executable = shutil.which("systemctl")
    if not executable:
        candidate = _p(root, "/usr/bin/systemctl")
        if candidate.is_file():
            executable = str(candidate)
    if not executable:
        return False, "systemctl not found"
    try:
        result = subprocess.run(
            [executable, *arguments], capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError) as error:
        return False, str(error)
    if result.returncode != 0:
        lines = (result.stderr or result.stdout or "").strip().splitlines()
        return False, lines[-1] if lines else f"systemctl exited with {result.returncode}"
    return True, ""


def _install_service(root: Path) -> tuple[bool, list[str]]:
    warnings: list[str] = []
    units = _p(root, SYSTEMD_DIR)
    _atomic_write(units / PATH_UNIT, PATH_UNIT_TEXT, 0o644)
    _atomic_write(units / SERVICE_UNIT, _service_unit_text(), 0o644)
    helper_source = Path(__file__).resolve()
    try:
        helper_bytes = helper_source.read_bytes()
    except OSError as error:
        warnings.append(f"could not install GDM sync helper: {error}")
        return False, warnings
    _atomic_write(_p(root, HELPER_PATH), helper_bytes, 0o755)

    ok, message = _systemctl(root, "daemon-reload")
    if not ok:
        warnings.append(f"could not reload systemd: {message}")
        return False, warnings
    ok, message = _systemctl(root, "enable", "--now", PATH_UNIT)
    if not ok:
        warnings.append(f"could not enable automatic GDM sync: {message}")
        return False, warnings
    return True, warnings


def _populate_spool(
    root: Path,
    staging: Path,
    request: dict[str, Any],
    uid: int | None,
    gid: int | None,
    names: list[str],
) -> None:
    spool = _p(root, SPOOL_DIR)
    if spool.is_symlink() or spool.is_file():
        spool.unlink()
    elif spool.exists():
        shutil.rmtree(spool)
    spool.mkdir(parents=True, exist_ok=True)
    os.chmod(spool, 0o700)
    files = [*names, REQUEST_FILE]
    for name in files:
        if name == REQUEST_FILE:
            # Written from the (possibly stripped) request dict, not copied,
            # so a failed icon archive never leaves a dangling reference.
            data = (json.dumps(request, sort_keys=True) + "\n").encode("utf-8")
        else:
            data = _read_regular(staging / name, MAX_WALLPAPER_BYTES)
        destination = spool / name
        _atomic_write(destination, data, 0o600)
        if uid is not None:
            os.chown(destination, uid, gid if gid is not None else uid)
    if uid is not None:
        os.chown(spool, uid, gid if gid is not None else uid)


def _write_status(root: Path, payload: dict[str, Any]) -> None:
    directory = _p(root, STATUS_DIR)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        os.chmod(directory, 0o755)
        _atomic_write(
            _p(root, STATUS_FILE),
            json.dumps(payload, sort_keys=True) + "\n",
            0o644,
        )
    except OSError:
        pass


# ---------------------------------------------------------------------------
# High-level operations


def apply_from(
    staging: Path,
    uid: int | None,
    gid: int | None,
    *,
    root: Path = Path("/"),
    install_service: bool = True,
) -> dict[str, Any]:
    staging = Path(staging)
    request = _load_request(staging)
    if request["action"] != "apply":
        raise ValueError("apply expects an apply request")
    request_id = str(request.get("id") or "")
    css_name, css = _read_css(staging, request)
    wallpaper_name, wallpaper = _read_wallpaper(staging, request)
    warnings: list[str] = []
    icon_name, icon_archive = _try_read_icon_archive(staging, request, warnings)

    variants = _read_variants(staging, request)
    wallpaper_uri = _install_theme(root, css, wallpaper_name, wallpaper, variants)
    if icon_archive is not None:
        try:
            _install_system_icons(root, icon_archive, _request_icon_theme(request))
        except ValueError:
            warnings.append(ICON_WARNING)
            icon_name = None
    else:
        _remove_system_icons(root)
    interface = _clean_interface(request.get("interface"))
    if icon_archive is None and interface.get("icon-theme") in KNOWN_ICON_THEMES:
        interface.pop("icon-theme", None)
    _write_dconf(root, wallpaper_uri, interface)
    refresh_warning = _refresh_gdm_config(root)
    if refresh_warning:
        warnings.append(refresh_warning)

    auto_sync = False
    if install_service:
        names = (
            [css_name]
            + ([wallpaper_name] if wallpaper_name else [])
            + ([icon_name] if icon_name else [])
            + [f"gnome-shell-{vmode}.css" for vmode in variants]
            + [
                vwall
                for _vcss, vwall, _vdata in variants.values()
                if vwall
            ]
        )
        request["icons"] = icon_name
        request["icon_theme"] = _request_icon_theme(request) if icon_name else None
        _populate_spool(root, staging, request, uid, gid, names)
        auto_sync, service_warnings = _install_service(root)
        warnings.extend(service_warnings)

    result = {
        "ok": True,
        "error": "",
        "id": request_id,
        "mode": str(request.get("mode") or ""),
        "auto_sync": auto_sync,
        "icons": icon_name or "",
        "warnings": warnings,
    }
    if auto_sync:
        _write_status(root, {**result, "timestamp": _now()})
    return result


def sync_spool(*, root: Path = Path("/")) -> dict[str, Any]:
    spool = _p(root, SPOOL_DIR)
    if not (spool / REQUEST_FILE).exists():
        return {"ok": True, "error": "", "id": "", "warnings": [], "skipped": True}
    try:
        request = _load_request(spool)
    except ValueError as error:
        result = {
            "ok": False,
            "error": str(error),
            "id": "",
            "warnings": [],
            "synced": False,
        }
        _write_status(root, {**result, "timestamp": _now()})
        return result

    if request["action"] == "remove":
        result = remove_all(root=root, from_sync=True)
        result["id"] = str(request.get("id") or "")
        result["synced"] = True
        # remove_all clears the status directory; write the confirmation so the
        # waiting user process can verify that the removal finished.
        _write_status(root, {**result, "timestamp": _now()})
        return result

    request_id = str(request.get("id") or "")
    try:
        _, css = _read_css(spool, request)
        wallpaper_name, wallpaper = _read_wallpaper(spool, request)
        warnings: list[str] = []
        _, icon_archive = _try_read_icon_archive(spool, request, warnings)
        variants = _read_variants(spool, request)
        wallpaper_uri = _install_theme(root, css, wallpaper_name, wallpaper, variants)
        icons_ok = icon_archive is not None
        if icon_archive is not None:
            try:
                _install_system_icons(root, icon_archive, _request_icon_theme(request))
            except ValueError:
                warnings.append(ICON_WARNING)
                icons_ok = False
        else:
            _remove_system_icons(root)
        # Do not rewrite request.json here even when the icon reference went
        # stale: the spool is owned by the invoking user, and a root-side
        # chown/chmod through a path the user controls is a privilege
        # escalation vector (a planted symlink is followed by chown).  The
        # user process rewrites the request on every apply, so the stale
        # reference disappears on the next real sync; syncs only run when
        # request.json itself changes, so nothing loops in the meantime.
        interface = _clean_interface(request.get("interface"))
        if not icons_ok and interface.get("icon-theme") in KNOWN_ICON_THEMES:
            interface.pop("icon-theme", None)
        _write_dconf(root, wallpaper_uri, interface)
        refresh_warning = _refresh_gdm_config(root)
        if refresh_warning:
            warnings.append(refresh_warning)
        result: dict[str, Any] = {
            "ok": True,
            "error": "",
            "id": request_id,
            "mode": str(request.get("mode") or ""),
            "warnings": warnings,
            "synced": True,
        }
    except Exception as error:  # noqa: BLE001 - report failure through status file
        result = {
            "ok": False,
            "error": str(error),
            "id": request_id,
            "warnings": [],
            "synced": False,
        }
    _write_status(root, {**result, "timestamp": _now()})
    return result


def remove_all(*, root: Path = Path("/"), from_sync: bool = False) -> dict[str, Any]:
    warnings: list[str] = []

    ok, message = _systemctl(root, "disable", "--now", PATH_UNIT)
    if not ok and message and message != "systemctl not found":
        warnings.append(f"could not disable GDM sync path unit: {message}")
    if not from_sync:
        ok, message = _systemctl(root, "disable", "--now", SERVICE_UNIT)
        if not ok and message and message != "systemctl not found":
            warnings.append(f"could not disable GDM sync service: {message}")

    dconf = _p(root, DCONF_FILE)
    if dconf.exists():
        try:
            text = dconf.read_text(encoding="utf-8", errors="replace")[:512]
        except OSError:
            text = ""
        if DCONF_MARKER in text:
            dconf.unlink()

    for absolute in (THEME_DIR, EXTENSION_DIR, BACKGROUND_DIR, THEME_CSS_LIGHT, THEME_CSS_DARK):
        path = _p(root, absolute)
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)

    _remove_system_icons(root)

    refresh_warning = _refresh_gdm_config(root)
    if refresh_warning:
        warnings.append(refresh_warning)

    units = _p(root, SYSTEMD_DIR)
    for unit in (PATH_UNIT, SERVICE_UNIT):
        path = units / unit
        if path.is_symlink() or path.is_file():
            path.unlink()

    ok, message = _systemctl(root, "daemon-reload")
    if not ok and message and message != "systemctl not found":
        warnings.append(f"could not reload systemd: {message}")

    for absolute in (SPOOL_DIR, STATUS_DIR):
        path = _p(root, absolute)
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)

    helper = _p(root, HELPER_PATH)
    if helper.is_symlink() or helper.is_file():
        helper.unlink()

    return {"ok": True, "error": "", "warnings": warnings, "removed": True}


# ---------------------------------------------------------------------------
# Command line


def _env_id(name: str) -> int | None:
    value = os.environ.get(name)
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="monet-gnome-gdm-helper")
    subparsers = parser.add_subparsers(dest="command", required=True)
    apply_parser = subparsers.add_parser("apply")
    apply_parser.add_argument("--staging", required=True)
    apply_parser.add_argument("--uid", type=int)
    apply_parser.add_argument("--gid", type=int)
    apply_parser.add_argument("--no-service", action="store_true")
    subparsers.add_parser("sync")
    subparsers.add_parser("remove")
    args = parser.parse_args(argv)

    root = Path(os.environ.get("MONET_GDM_ROOT", "/"))
    try:
        if root == Path("/") and os.geteuid() != 0:
            result = {
                "ok": False,
                "error": "the GDM helper must be run as root (via pkexec or the systemd sync service)",
                "warnings": [],
            }
            print(json.dumps(result, sort_keys=True))
            return 1
        if args.command == "apply":
            pkexec_uid = _env_id("PKEXEC_UID")
            pkexec_gid = _env_id("PKEXEC_GID")
            uid = pkexec_uid if pkexec_uid is not None else args.uid
            gid = pkexec_gid if pkexec_gid is not None else args.gid
            result = apply_from(
                Path(args.staging),
                uid,
                gid,
                root=root,
                install_service=not args.no_service,
            )
        elif args.command == "sync":
            result = sync_spool(root=root)
        else:
            result = remove_all(root=root)
    except Exception as error:  # noqa: BLE001 - always return machine-readable JSON
        result = {"ok": False, "error": str(error), "warnings": []}
    print(json.dumps(result, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
