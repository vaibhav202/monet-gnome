"""Pluggable theming backends.

Every backend receives an :class:`ApplyContext` and knows how to apply and
undo its own part of the theme.  Adding a new toolkit only means adding a
class here and listing it in :data:`BACKENDS`.
"""

from __future__ import annotations

import ctypes.util
import glob
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import apps, colors, firefox, folder_icons, gdm_helper, gsettings, gtk_css, kde_scheme, paths, ptyxis, shell_extension, shell_theme, text_editor, vscode, zed
from .config import Config
from .palette import Palette
from .state import State
from .theme_document import ThemeDocument
from .util import atomic_write, run, strip_ansi

GTK_SCHEMA = "org.gnome.desktop.interface"
QT_ENV_FILE = paths.CONFIG_HOME / "environment.d" / "90-monet-gnome.conf"
QT_PLATFORM_KEYS = ("QT_QPA_PLATFORMTHEME", "QT_STYLE_OVERRIDE")
FLATPAK_FILESYSTEMS = (
    "xdg-config/gtk-3.0",
    "xdg-config/gtk-4.0",
    "xdg-config/kdeglobals",
    "xdg-data/color-schemes",
)
FLATPAK_ENV = {"QT_QPA_PLATFORMTHEME": "gtk3"}


@dataclass
class ApplyContext:
    palette: Palette
    mode: str
    config: Config
    state: State
    dry_run: bool = False
    wallpaper: Path | None = None
    is_automatic: bool = False


@dataclass
class BackendReport:
    key: str
    title: str
    status: str  # applied | skipped | unavailable | error
    detail: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status in ("applied", "skipped", "unavailable")

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "status": self.status,
            "detail": self.detail,
            "warnings": list(self.warnings),
        }


class Backend:
    key = ""
    title = ""

    def available(self) -> tuple[bool, str]:
        return True, ""

    def apply(self, context: ApplyContext) -> BackendReport:
        raise NotImplementedError

    def reset(self, state: State, dry_run: bool = False) -> BackendReport:
        return BackendReport(self.key, self.title, "skipped", "Nothing to undo")


# ---------------------------------------------------------------------------
# GTK 4 / libadwaita


class Gtk4Backend(Backend):
    key = "gtk4"
    title = "GTK4 / libadwaita"

    def available(self) -> tuple[bool, str]:
        return True, "User CSS color layer (gtk.css / gtk-dark.css)"

    def apply(self, context: ApplyContext) -> BackendReport:
        if not context.config.apply_gtk4:
            had_css = any(gtk_css.has_css_block(path) for path in gtk_css.gtk4_targets())
            if not had_css:
                return BackendReport(self.key, self.title, "skipped", "Disabled in settings")
            if not context.dry_run:
                for path in gtk_css.gtk4_targets():
                    gtk_css.remove_css_block(path)
            detail = "Disabled in settings · CSS layer removed" if not context.dry_run else "Disabled in settings · would remove CSS layer"
            return BackendReport(self.key, self.title, "skipped", detail)
        body = gtk_css.render_gtk4_css(context.palette, context.mode)
        warnings: list[str] = []
        refresh_detail = ""
        if not context.dry_run:
            changed = any(
                body.strip() not in (path.read_text(encoding="utf-8", errors="ignore") if path.exists() else "")
                for path in gtk_css.gtk4_targets()
            )
            for path in gtk_css.gtk4_targets():
                gtk_css.upsert_css_block(path, body)
            if changed:
                refresh_detail, refresh_warnings = apps.refresh_resident_apps()
                warnings.extend(refresh_warnings)
                running = apps.running_flatpak_apps()
                if running:
                    warnings.append(
                        "Restart running Flatpak apps to load the new theme: "
                        + ", ".join(running)
                    )
        suffix = " (dry run)" if context.dry_run else ""
        if refresh_detail:
            suffix += f" · {refresh_detail}"
        return BackendReport(
            self.key,
            self.title,
            "applied",
            f"{context.palette.scheme} · {context.mode} · {len(context.palette.tonal.get('primary', {}))} tones{suffix}",
            warnings,
        )

    def reset(self, state: State, dry_run: bool = False) -> BackendReport:
        suffix = ""
        warnings: list[str] = []
        if not dry_run:
            had_css = any(gtk_css.has_css_block(path) for path in gtk_css.gtk4_targets())
            for path in gtk_css.gtk4_targets():
                gtk_css.remove_css_block(path)
            if had_css:
                refresh_detail, warnings = apps.refresh_resident_apps()
                running = apps.running_flatpak_apps()
                if running:
                    warnings.append(
                        "Restart running Flatpak apps to load the restored look: "
                        + ", ".join(running)
                    )
                if refresh_detail:
                    suffix = f" · {refresh_detail}"
        return BackendReport(
            self.key, self.title, "applied", f"Removed Monet CSS layer{suffix}", warnings
        )


# ---------------------------------------------------------------------------
# GTK 3


def _theme_directories() -> list[Path]:
    directories: list[Path] = []
    home = Path.home()
    candidates = [
        home / ".themes",
        paths.DATA_HOME / "themes",
        Path("/usr/share/themes"),
        Path("/usr/local/share/themes"),
    ]
    for entry in os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":"):
        if entry:
            candidates.append(Path(entry) / "themes")
    for candidate in candidates:
        if candidate not in directories:
            directories.append(candidate)
    return directories


def _theme_exists(name: str) -> bool:
    if not name:
        return False
    for root in _theme_directories():
        theme = root / name
        if (theme / "gtk-3.0" / "gtk.css").is_file() or (theme / "index.theme").is_file():
            return True
    return False


ADW_GTK3_THEMES = ("adw-gtk3", "adw-gtk3-dark")


def _bundled_gtk3_theme_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "themes"


def _bundled_gtk3_available(name: str) -> bool:
    return (_bundled_gtk3_theme_dir() / name / "gtk-3.0" / "gtk.css").is_file()


def _install_bundled_gtk3_themes() -> None:
    """Install the vendored adw-gtk3 base themes into the user's theme dir.

    Stock Adwaita's GTK3 widgets are too crude for Monet's modern layer
    (oversized switches, square corners), so the practical base is the
    upstream adw-gtk3 theme, bundled under ``data/themes`` (LGPL-2.1, see
    ``data/themes/LICENSE-adw-gtk3``).  Only the per-user
    ``<data>/themes/adw-gtk3*`` copies are managed; a system-wide adw-gtk3
    install is left untouched and simply also matches ``_theme_exists``.
    """
    source_root = _bundled_gtk3_theme_dir()
    for name in ADW_GTK3_THEMES:
        source = source_root / name
        if not (source / "gtk-3.0" / "gtk.css").is_file():
            continue
        target = paths.DATA_HOME / "themes" / name
        shutil.copytree(source, target, dirs_exist_ok=True)


def choose_gtk3_theme(current: str, mode: str) -> str:
    """Pick the GTK3 theme Monet should layer onto.

    The Adwaita family (stock Adwaita or adw-gtk3) canonicalizes to the
    bundled adw-gtk3 base for the mode — stock Adwaita's GTK3 widgets are
    too crude for Monet's modern layer, and the bundle means no separate
    theme install is needed.  Without the bundle it falls back to stock
    Adwaita.  Any other theme family the user picked keeps its own
    light/dark pairing.
    """
    current = current or "Adwaita"
    lower = current.lower()
    if lower in ("adwaita", "adwaita-dark", "adw-gtk3", "adw-gtk3-dark"):
        if mode == "dark":
            if _theme_exists("adw-gtk3-dark") or _bundled_gtk3_available("adw-gtk3-dark"):
                return "adw-gtk3-dark"
            return "Adwaita-dark" if _theme_exists("Adwaita-dark") else current
        if _theme_exists("adw-gtk3") or _bundled_gtk3_available("adw-gtk3"):
            return "adw-gtk3"
        return "Adwaita" if _theme_exists("Adwaita") else current
    if mode == "dark":
        if lower.endswith("-dark"):
            return current if _theme_exists(current) else "Adwaita-dark"
        for candidate in (f"{current}-dark", f"{current}-Dark", "Adwaita-dark"):
            if _theme_exists(candidate):
                return candidate
        return current if _theme_exists(current) else "Adwaita-dark"
    if lower.endswith("-dark"):
        base = current[: -len("-dark")]
        if _theme_exists(base):
            return base
    if _theme_exists(current):
        return current
    return "Adwaita" if _theme_exists("Adwaita") else current


class Gtk3Backend(Backend):
    key = "gtk3"
    title = "GTK3"

    def available(self) -> tuple[bool, str]:
        library = ctypes.util.find_library("gtk-3")
        if not library:
            return False, "GTK3 library not found"
        current = gsettings.get_string(GTK_SCHEMA, "gtk-theme", "Adwaita")
        return True, f"Color layer + modern tweaks on {current}"

    def apply(self, context: ApplyContext) -> BackendReport:
        if not context.config.apply_gtk3:
            had_css = any(gtk_css.has_css_block(path) for path in gtk_css.gtk3_targets())
            original = context.state.original("gtk-theme")
            if not had_css and original is None:
                return BackendReport(self.key, self.title, "skipped", "Disabled in settings")
            if not context.dry_run:
                for path in gtk_css.gtk3_targets():
                    gtk_css.remove_css_block(path)
                if original and gsettings.has_key(GTK_SCHEMA, "gtk-theme"):
                    gsettings.set_string(GTK_SCHEMA, "gtk-theme", str(original))
                context.state.data["original"].pop("gtk-theme", None)
                context.state.save()
            detail = (
                "Disabled in settings · CSS layer and theme restored"
                if not context.dry_run
                else "Disabled in settings · would remove CSS layer and restore theme"
            )
            return BackendReport(self.key, self.title, "skipped", detail)

        body = gtk_css.render_gtk3_css(
            context.palette, context.mode, modern=context.config.modern_gtk3
        )
        current = gsettings.get_string(GTK_SCHEMA, "gtk-theme", "Adwaita")
        chosen = choose_gtk3_theme(current, context.mode)

        if not context.dry_run:
            _install_bundled_gtk3_themes()
            for path in gtk_css.gtk3_targets():
                gtk_css.upsert_css_block(path, body)
            context.state.remember_original("gtk-theme", current)
            if chosen != current and gsettings.has_key(GTK_SCHEMA, "gtk-theme"):
                gsettings.set_string(GTK_SCHEMA, "gtk-theme", chosen)

        tweaks = " + modern tweaks" if context.config.modern_gtk3 else ""
        suffix = " (dry run)" if context.dry_run else ""
        return BackendReport(
            self.key,
            self.title,
            "applied",
            f"{chosen} · {context.mode}{tweaks}{suffix}",
        )

    def reset(self, state: State, dry_run: bool = False) -> BackendReport:
        if not dry_run:
            for path in gtk_css.gtk3_targets():
                gtk_css.remove_css_block(path)
            original = state.data["original"].pop("gtk-theme", None)
            if original and gsettings.has_key(GTK_SCHEMA, "gtk-theme"):
                gsettings.set_string(GTK_SCHEMA, "gtk-theme", str(original))
            state.save()
        return BackendReport(self.key, self.title, "applied", "Removed Monet CSS layer")


# ---------------------------------------------------------------------------
# App theming: Ptyxis


class PtyxisBackend(Backend):
    key = "ptyxis"
    title = "Ptyxis terminal"

    def available(self) -> tuple[bool, str]:
        return ptyxis.available()

    def apply(self, context: ApplyContext) -> BackendReport:
        if not context.config.apply_ptyxis:
            if not ptyxis.has_state(context.state):
                return BackendReport(self.key, self.title, "skipped", "Disabled in settings")
            detail, warnings = ptyxis.reset(context.state, dry_run=context.dry_run)
            return BackendReport(
                self.key,
                self.title,
                "skipped",
                f"Disabled in settings · {detail}",
                warnings,
            )
        available, unavailable_detail = self.available()
        if not available:
            return BackendReport(self.key, self.title, "unavailable", unavailable_detail)
        document = ThemeDocument.from_palette(context.palette)
        detail, warnings = ptyxis.apply(
            document, context.state, dry_run=context.dry_run
        )
        return BackendReport(self.key, self.title, "applied", detail, warnings)

    def reset(self, state: State, dry_run: bool = False) -> BackendReport:
        detail, warnings = ptyxis.reset(state, dry_run=dry_run)
        return BackendReport(self.key, self.title, "applied", detail, warnings)


# ---------------------------------------------------------------------------
# App theming: Zed


class ZedBackend(Backend):
    key = "zed"
    title = "Zed editor"

    def available(self) -> tuple[bool, str]:
        return zed.available()

    def apply(self, context: ApplyContext) -> BackendReport:
        if not context.config.apply_zed:
            if not zed.has_state(context.state):
                return BackendReport(self.key, self.title, "skipped", "Disabled in settings")
            detail, warnings = zed.reset(context.state, dry_run=context.dry_run)
            return BackendReport(
                self.key,
                self.title,
                "skipped",
                f"Disabled in settings · {detail}",
                warnings,
            )
        available, unavailable_detail = self.available()
        if not available:
            return BackendReport(self.key, self.title, "unavailable", unavailable_detail)
        document = ThemeDocument.from_palette(context.palette)
        detail, warnings = zed.apply(document, context.state, dry_run=context.dry_run)
        return BackendReport(self.key, self.title, "applied", detail, warnings)

    def reset(self, state: State, dry_run: bool = False) -> BackendReport:
        detail, warnings = zed.reset(state, dry_run=dry_run)
        return BackendReport(self.key, self.title, "applied", detail, warnings)


# ---------------------------------------------------------------------------
# App theming: VS Code


class VSCodeBackend(Backend):
    key = "vscode"
    title = "VS Code"

    def available(self) -> tuple[bool, str]:
        return vscode.available()

    def apply(self, context: ApplyContext) -> BackendReport:
        if not context.config.apply_vscode:
            if not vscode.has_state(context.state):
                return BackendReport(self.key, self.title, "skipped", "Disabled in settings")
            detail, warnings = vscode.reset(context.state, dry_run=context.dry_run)
            return BackendReport(
                self.key,
                self.title,
                "skipped",
                f"Disabled in settings · {detail}",
                warnings,
            )
        available, unavailable_detail = self.available()
        if not available:
            return BackendReport(self.key, self.title, "unavailable", unavailable_detail)
        document = ThemeDocument.from_palette(context.palette)
        detail, warnings = vscode.apply(
            document, context.state, mode=context.mode, dry_run=context.dry_run
        )
        return BackendReport(self.key, self.title, "applied", detail, warnings)

    def reset(self, state: State, dry_run: bool = False) -> BackendReport:
        detail, warnings = vscode.reset(state, dry_run=dry_run)
        return BackendReport(self.key, self.title, "applied", detail, warnings)


# ---------------------------------------------------------------------------
# App theming: Firefox


class FirefoxBackend(Backend):
    key = "firefox"
    title = "Firefox"

    def available(self) -> tuple[bool, str]:
        return firefox.available()

    def apply(self, context: ApplyContext) -> BackendReport:
        if not context.config.apply_firefox:
            if not firefox.has_state(context.state):
                return BackendReport(self.key, self.title, "skipped", "Disabled in settings")
            detail, warnings = firefox.reset(context.state, dry_run=context.dry_run)
            return BackendReport(
                self.key,
                self.title,
                "skipped",
                f"Disabled in settings · {detail}",
                warnings,
            )
        available, unavailable_detail = self.available()
        if not available:
            return BackendReport(self.key, self.title, "unavailable", unavailable_detail)
        document = ThemeDocument.from_palette(context.palette)
        detail, warnings = firefox.apply(
            document, context.state, mode=context.mode, dry_run=context.dry_run
        )
        return BackendReport(self.key, self.title, "applied", detail, warnings)

    def reset(self, state: State, dry_run: bool = False) -> BackendReport:
        detail, warnings = firefox.reset(state, dry_run=dry_run)
        return BackendReport(self.key, self.title, "applied", detail, warnings)


# ---------------------------------------------------------------------------
# App theming: GNOME Text Editor


class TextEditorBackend(Backend):
    key = "text-editor"
    title = "Text Editor"

    def available(self) -> tuple[bool, str]:
        return text_editor.available()

    def apply(self, context: ApplyContext) -> BackendReport:
        if not context.config.apply_text_editor:
            if not text_editor.has_state(context.state):
                return BackendReport(self.key, self.title, "skipped", "Disabled in settings")
            detail, warnings = text_editor.reset(context.state, dry_run=context.dry_run)
            return BackendReport(
                self.key,
                self.title,
                "skipped",
                f"Disabled in settings · {detail}",
                warnings,
            )
        available, unavailable_detail = self.available()
        if not available:
            return BackendReport(self.key, self.title, "unavailable", unavailable_detail)
        document = ThemeDocument.from_palette(context.palette)
        detail, warnings = text_editor.apply(
            document, context.state, mode=context.mode, dry_run=context.dry_run
        )
        return BackendReport(self.key, self.title, "applied", detail, warnings)

    def reset(self, state: State, dry_run: bool = False) -> BackendReport:
        detail, warnings = text_editor.reset(state, dry_run=dry_run)
        return BackendReport(self.key, self.title, "applied", detail, warnings)


# ---------------------------------------------------------------------------
# Qt


_QT_PLUGIN_ROOTS = (
    "/usr/lib/*/qt6/plugins",
    "/usr/lib/qt6/plugins",
    "/usr/lib64/qt6/plugins",
    "/usr/lib/*/qt5/plugins",
    "/usr/lib/qt5/plugins",
    "/usr/lib64/qt5/plugins",
)


def _qt_plugins(subdirectory: str, filename: str) -> list[str]:
    found: list[str] = []
    for root in _QT_PLUGIN_ROOTS:
        pattern = f"{root}/{subdirectory}/{filename}"
        for match in glob.glob(pattern):
            if match not in found:
                found.append(match)
    return found


def qt_plugin_info() -> dict[str, Any]:
    platform = _qt_plugins("platformthemes", "libqgtk3.so")
    adwaita = _qt_plugins("styles", "adwaita.so")
    versions: list[str] = []
    for path in platform + adwaita:
        if "/qt6/" in path and "Qt6" not in versions:
            versions.append("Qt6")
        if "/qt5/" in path and "Qt5" not in versions:
            versions.append("Qt5")
    return {
        "platform_plugins": platform,
        "adwaita_plugins": adwaita,
        "versions": versions,
    }


def _user_manager_environment() -> dict[str, str] | None:
    if shutil.which("systemctl") is None:
        return None
    try:
        result = run(["systemctl", "--user", "show-environment"], timeout=8)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    environment: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            environment[key] = value
    return environment


def _update_user_manager_environment(changes: dict[str, str | None]) -> tuple[bool, str]:
    if shutil.which("systemctl") is None:
        return False, "systemctl is not available; log out and back in to apply Qt settings"
    to_set = [f"{key}={value}" for key, value in changes.items() if value is not None]
    to_unset = [key for key, value in changes.items() if value is None]
    try:
        if to_set:
            result = run(["systemctl", "--user", "set-environment", *to_set], timeout=8)
            if result.returncode != 0:
                return False, strip_ansi(result.stderr).strip() or "set-environment failed"
        if to_unset:
            result = run(["systemctl", "--user", "unset-environment", *to_unset], timeout=8)
            if result.returncode != 0:
                return False, strip_ansi(result.stderr).strip() or "unset-environment failed"
    except (OSError, subprocess.SubprocessError) as error:
        return False, str(error)
    # Apps activated over D-Bus in the current session read the activation
    # environment rather than the user manager's; push fresh values there
    # too when the helper is available (best-effort, like the manager).
    activation = shutil.which("dbus-update-activation-environment")
    if activation and to_set:
        try:
            run([activation, *to_set], timeout=8)
        except (OSError, subprocess.SubprocessError):
            pass
    return True, ""


class QtBackend(Backend):
    key = "qt"
    title = "Qt apps"

    def available(self) -> tuple[bool, str]:
        info = qt_plugin_info()
        if not info["platform_plugins"]:
            return (
                False,
                "Needs qt6-gtk-platformtheme or qt5-gtk-platformtheme",
            )
        versions = "/".join(info["versions"]) or "Qt"
        if info["adwaita_plugins"]:
            detail = f"{versions} GTK platform theme + Adwaita widget style"
        else:
            detail = (
                f"{versions} GTK platform theme (colors, fonts, dialogs); "
                "install adwaita-qt6 for Adwaita widgets"
            )
        return True, detail

    def apply(self, context: ApplyContext) -> BackendReport:
        if not context.config.apply_qt:
            had_overrides = (
                bool(context.state.data.get("qt"))
                or any(
                    str(path) in context.state.data.get("files", {})
                    for path in (
                        QT_ENV_FILE,
                        kde_scheme.scheme_path(),
                        kde_scheme.kdeglobals_path(),
                    )
                )
            )
            if not had_overrides:
                info = qt_plugin_info()
                if not info["platform_plugins"]:
                    return BackendReport(
                        self.key,
                        self.title,
                        "unavailable",
                        "Install qt6-gtk-platformtheme or qt5-gtk-platformtheme",
                    )
                return BackendReport(self.key, self.title, "skipped", "Disabled in settings")
            warnings = self._cleanup(context.state, context.dry_run)
            detail = (
                "Disabled in settings · environment overrides removed"
                if not context.dry_run
                else "Disabled in settings · would remove environment overrides"
            )
            return BackendReport(self.key, self.title, "skipped", detail, warnings)
        info = qt_plugin_info()
        if not info["platform_plugins"]:
            return BackendReport(
                self.key,
                self.title,
                "unavailable",
                "Install qt6-gtk-platformtheme or qt5-gtk-platformtheme",
            )

        environment = {"QT_QPA_PLATFORMTHEME": "gtk3"}
        if info["adwaita_plugins"]:
            environment["QT_STYLE_OVERRIDE"] = (
                "Adwaita-Dark" if context.mode == "dark" else "Adwaita"
            )

        content = "# Generated by Monet GNOME\n" + "\n".join(
            f"{key}={value}" for key, value in environment.items()
        ) + "\n"

        warnings: list[str] = []
        if not context.dry_run:
            context.state.backup_file(QT_ENV_FILE)
            atomic_write(QT_ENV_FILE, content, mode=0o644)
            kde_scheme.apply(
                ThemeDocument.from_palette(context.palette),
                context.mode,
                context.state,
            )

            current = _user_manager_environment()
            qt_state = context.state.data.setdefault("qt", {})
            for key in environment:
                if key not in qt_state:
                    qt_state[key] = {
                        "original": current.get(key) if current is not None else None
                    }
            context.state.save()

            ok, message = _update_user_manager_environment(dict(environment))
            if not ok:
                warnings.append(message)

        style = " + Adwaita widgets" if info["adwaita_plugins"] else ""
        suffix = " (dry run)" if context.dry_run else ""
        return BackendReport(
            self.key,
            self.title,
            "applied",
            f"GTK platform theme + KDE color scheme{style}{suffix}",
            warnings,
        )

    def _cleanup(self, state: State, dry_run: bool) -> list[str]:
        if dry_run:
            return []
        warnings: list[str] = []
        state.restore_file(QT_ENV_FILE)
        state.restore_file(kde_scheme.scheme_path())
        state.restore_file(kde_scheme.kdeglobals_path())
        qt_state = state.data.get("qt", {})
        if isinstance(qt_state, dict) and qt_state:
            changes: dict[str, str | None] = {}
            for key, record in qt_state.items():
                if key not in QT_PLATFORM_KEYS:
                    continue
                original = record.get("original") if isinstance(record, dict) else None
                changes[key] = None if original is None else str(original)
            if changes:
                ok, message = _update_user_manager_environment(changes)
                if not ok:
                    warnings.append(message)
            state.data["qt"] = {}
            state.save()
        return warnings

    def reset(self, state: State, dry_run: bool = False) -> BackendReport:
        warnings = self._cleanup(state, dry_run)
        return BackendReport(
            self.key,
            self.title,
            "applied",
            "Removed environment overrides and KDE color scheme",
            warnings,
        )


# ---------------------------------------------------------------------------
# Flatpak


def _flatpak_installed() -> bool:
    return shutil.which("flatpak") is not None


def _flatpak_overrides() -> dict[str, Any] | None:
    if not _flatpak_installed():
        return None
    try:
        result = run(["flatpak", "override", "--user", "--show"], timeout=12)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None

    filesystems: list[str] = []
    environment: dict[str, str] = {}
    section = ""
    for raw_line in result.stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].lower()
            continue
        if section == "context" and line.startswith("filesystems="):
            values = line.split("=", 1)[1]
            filesystems.extend(value for value in values.split(";") if value)
        elif section == "environment" and "=" in line:
            key, value = line.split("=", 1)
            environment[key] = value
    return {"filesystems": filesystems, "env": environment}


def _flatpak_has_filesystem(filesystems: list[str], wanted: str) -> bool:
    return any(wanted in entry for entry in filesystems)


class FlatpakBackend(Backend):
    key = "flatpak"
    title = "Flatpak apps"

    def available(self) -> tuple[bool, str]:
        if not _flatpak_installed():
            return False, "Flatpak is not installed"
        return True, "Shares GTK config and Qt platform env with sandboxed apps"

    def apply(self, context: ApplyContext) -> BackendReport:
        if not context.config.apply_flatpak:
            if not context.state.data.get("flatpak"):
                return BackendReport(self.key, self.title, "skipped", "Disabled in settings")
            report = self.reset(context.state, context.dry_run)
            detail = (
                "Disabled in settings · overrides removed"
                if not context.dry_run
                else "Disabled in settings · would remove overrides"
            )
            return BackendReport(self.key, self.title, "skipped", detail, report.warnings)
        if not _flatpak_installed():
            return BackendReport(self.key, self.title, "unavailable", "Flatpak is not installed")

        warnings: list[str] = []
        if not context.dry_run:
            before = _flatpak_overrides()
            if before is None:
                return BackendReport(
                    self.key, self.title, "error", "Could not read Flatpak user overrides"
                )
            if not context.state.data.get("flatpak"):
                context.state.data["flatpak"] = before
                context.state.save()

            arguments = ["flatpak", "override", "--user"]
            for filesystem in FLATPAK_FILESYSTEMS:
                arguments.append(f"--filesystem={filesystem}:ro")
            for key, value in FLATPAK_ENV.items():
                arguments.append(f"--env={key}={value}")
            try:
                result = run(arguments, timeout=30)
            except (OSError, subprocess.SubprocessError) as error:
                return BackendReport(self.key, self.title, "error", str(error))
            if result.returncode != 0:
                message = strip_ansi(result.stderr).strip() or "flatpak override failed"
                return BackendReport(self.key, self.title, "error", message.splitlines()[-1])
            if not _flatpak_installed():
                warnings.append("Flatpak disappeared while applying overrides")

        suffix = " (dry run)" if context.dry_run else ""
        return BackendReport(
            self.key,
            self.title,
            "applied",
            f"GTK + KDE config, QT_QPA_PLATFORMTHEME=gtk3{suffix}",
            warnings,
        )

    def reset(self, state: State, dry_run: bool = False) -> BackendReport:
        if not _flatpak_installed():
            return BackendReport(self.key, self.title, "skipped", "Flatpak is not installed")
        original = state.data.get("flatpak")
        if not isinstance(original, dict) or not original:
            return BackendReport(self.key, self.title, "skipped", "No Flatpak overrides recorded")
        if dry_run:
            return BackendReport(self.key, self.title, "applied", "Would remove Flatpak overrides (dry run)")

        original_filesystems = [str(item) for item in original.get("filesystems", [])]
        original_environment = original.get("env", {})
        if not isinstance(original_environment, dict):
            original_environment = {}

        arguments = ["flatpak", "override", "--user"]
        for filesystem in FLATPAK_FILESYSTEMS:
            if not _flatpak_has_filesystem(original_filesystems, filesystem):
                arguments.append(f"--nofilesystem={filesystem}")
        for key, value in FLATPAK_ENV.items():
            old_value = original_environment.get(key)
            if old_value is None:
                arguments.append(f"--unset-env={key}")
            elif old_value != value:
                arguments.append(f"--env={key}={old_value}")

        if len(arguments) > 3:
            try:
                result = run(arguments, timeout=30)
            except (OSError, subprocess.SubprocessError) as error:
                return BackendReport(self.key, self.title, "error", str(error))
            if result.returncode != 0:
                message = strip_ansi(result.stderr).strip() or "flatpak override failed"
                return BackendReport(self.key, self.title, "error", message.splitlines()[-1])

        state.data["flatpak"] = {}
        state.save()
        return BackendReport(self.key, self.title, "applied", "Removed Flatpak overrides")


# ---------------------------------------------------------------------------
# GNOME Shell (Monet's per-user extension + optional User Themes bridge)


SHELL_SCHEMA = "org.gnome.shell"
USER_THEME_SCHEMA = "org.gnome.shell.extensions.user-theme"
USER_THEME_EXTENSION = "user-theme@gnome-shell-extensions.gcampax.github.com"
SHELL_THEME_NAME_KEY = "shell-theme-name"
SHELL_ENABLED_KEY = "shell-enabled-extensions"
SHELL_DISABLED_KEY = "shell-disabled-extensions"
SHELL_LOGIN_WARNING = (
    "Log out and back in once to activate Monet's GNOME Shell extension "
    "(needed for lock-screen theming)"
)


def user_theme_schema_dirs() -> list[Path]:
    directories: list[Path] = []
    home_data = paths.DATA_HOME
    candidates = [home_data / "gnome-shell" / "extensions" / USER_THEME_EXTENSION / "schemas"]
    default_home_data = Path.home() / ".local" / "share"
    if default_home_data != home_data:
        candidates.append(
            default_home_data / "gnome-shell" / "extensions" / USER_THEME_EXTENSION / "schemas"
        )
    data_dirs = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    for entry in data_dirs:
        if entry:
            candidates.append(
                Path(entry) / "gnome-shell" / "extensions" / USER_THEME_EXTENSION / "schemas"
            )
    for candidate in candidates:
        if candidate not in directories:
            directories.append(candidate)
    return directories


def user_theme_schema_dir() -> Path | None:
    for directory in user_theme_schema_dirs():
        if directory.is_dir() and gsettings.has_schema(USER_THEME_SCHEMA, directory):
            return directory
    return None


def locate_user_theme_schema() -> tuple[bool, Path | None]:
    """Return (available, schema_dir).

    ``schema_dir`` is ``None`` when the schema lives in the default GSettings
    schema source (some distributions install it system-wide).
    """
    directory = user_theme_schema_dir()
    if directory is not None:
        return True, directory
    if gsettings.has_schema(USER_THEME_SCHEMA):
        return True, None
    return False, None


def _shell_settings_present(state: State) -> bool:
    original = state.data.get("original", {})
    files = state.data.get("files", {})
    if any(
        key in original for key in (SHELL_THEME_NAME_KEY, SHELL_ENABLED_KEY, SHELL_DISABLED_KEY)
    ):
        return True
    if str(shell_theme.css_path()) in files:
        return True
    return any(str(path) in files for path in shell_extension.files())


class ShellBackend(Backend):
    key = "shell"
    title = "GNOME Shell"

    def available(self) -> tuple[bool, str]:
        template_ok, template_detail = shell_theme.available()
        if not template_ok:
            return False, template_detail
        return True, "Recolors the panel, overview, OSDs, desktop and lock screen"

    def _ensure_extension_enabled(self, state: State, *, schema_ok: bool) -> list[str]:
        warnings: list[str] = []
        if gsettings.get_boolean(SHELL_SCHEMA, "disable-user-extensions", False):
            warnings.append("User extensions are disabled in GNOME Shell; enable them to see the theme")
        targets = [(shell_extension.EXTENSION_UUID, "Monet GNOME Shell")]
        if schema_ok:
            # Optional bridge: while the user session is still running the old
            # Shell process, User Themes can reload the stylesheet immediately.
            # Monet's own extension takes over after the next login.
            targets.append((USER_THEME_EXTENSION, "User Themes"))
        for extension_uuid, label in targets:
            if gsettings.has_key(SHELL_SCHEMA, "enabled-extensions"):
                enabled = gsettings.get_strv(SHELL_SCHEMA, "enabled-extensions", [])
                if extension_uuid not in enabled:
                    state.remember_original(SHELL_ENABLED_KEY, list(enabled))
                    if not gsettings.set_strv(
                        SHELL_SCHEMA, "enabled-extensions", [*enabled, extension_uuid]
                    ):
                        warnings.append(f"Could not enable the {label} extension")
            if gsettings.has_key(SHELL_SCHEMA, "disabled-extensions"):
                disabled = gsettings.get_strv(SHELL_SCHEMA, "disabled-extensions", [])
                if extension_uuid in disabled:
                    state.remember_original(SHELL_DISABLED_KEY, list(disabled))
                    if not gsettings.set_strv(
                        SHELL_SCHEMA,
                        "disabled-extensions",
                        [item for item in disabled if item != extension_uuid],
                    ):
                        warnings.append(f"Could not remove {label} from disabled extensions")
        return warnings

    def _install_extension(self, state: State) -> bool:
        changed = False
        for path, content in shell_extension.files().items():
            state.backup_file(path)
            try:
                existing = path.read_text(encoding="utf-8")
            except OSError:
                existing = None
            if existing == content:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(path, content, mode=0o644)
            changed = True
        return changed

    def _restore_settings(self, state: State) -> None:
        original = state.data.get("original", {})
        schema_ok, schema_dir = locate_user_theme_schema()

        if SHELL_THEME_NAME_KEY in original:
            value = original.pop(SHELL_THEME_NAME_KEY)
            if schema_ok and value is not None:
                gsettings.set_string(
                    USER_THEME_SCHEMA, "name", str(value), schema_dir=schema_dir
                )

        if SHELL_DISABLED_KEY in original:
            value = original.pop(SHELL_DISABLED_KEY)
            if isinstance(value, list) and gsettings.has_key(SHELL_SCHEMA, "disabled-extensions"):
                gsettings.set_strv(
                    SHELL_SCHEMA, "disabled-extensions", [str(item) for item in value]
                )

        if SHELL_ENABLED_KEY in original:
            value = original.pop(SHELL_ENABLED_KEY)
            if isinstance(value, list) and gsettings.has_key(SHELL_SCHEMA, "enabled-extensions"):
                gsettings.set_strv(
                    SHELL_SCHEMA, "enabled-extensions", [str(item) for item in value]
                )

    def _apply_settings(self, state: State, schema_dir: Path | None) -> bool:
        current = gsettings.get_string(USER_THEME_SCHEMA, "name", "", schema_dir)
        state.remember_original(SHELL_THEME_NAME_KEY, current)
        if current == shell_theme.SHELL_THEME_NAME:
            # The User Themes extension only reloads on a `name` change, and
            # blanking forces GNOME Shell to drop and rebuild its whole
            # stylesheet — which briefly closes app folders and can hang the
            # session.  Monet re-applies right after every system light/dark
            # switch, so only pay that cost while Monet's own extension is
            # not loaded yet (it watches the CSS file and reloads by itself);
            # before the first login, User Themes is the only live bridge.
            if shell_extension.is_running():
                return True
            gsettings.set_string(USER_THEME_SCHEMA, "name", "", schema_dir=schema_dir)
        return gsettings.set_string(
            USER_THEME_SCHEMA,
            "name",
            shell_theme.SHELL_THEME_NAME,
            schema_dir=schema_dir,
        )

    def _cleanup_files(self, state: State) -> None:
        css = shell_theme.css_path()
        if str(css) in state.data.get("files", {}):
            state.restore_file(css)
        for path in shell_extension.files():
            if str(path) in state.data.get("files", {}):
                state.restore_file(path)
        for directory in (
            shell_theme.theme_dir(),
            shell_theme.theme_root(),
            shell_extension.extension_dir(),
        ):
            try:
                directory.rmdir()
            except OSError:
                pass

    def _cleanup(self, state: State, dry_run: bool) -> None:
        if dry_run:
            return
        self._restore_settings(state)
        self._cleanup_files(state)
        state.save()

    def apply(self, context: ApplyContext) -> BackendReport:
        schema_ok, schema_dir = locate_user_theme_schema()
        template_ok, template_detail = shell_theme.available()

        if not context.config.apply_shell:
            had_changes = _shell_settings_present(context.state)
            if not had_changes:
                return BackendReport(self.key, self.title, "skipped", "Disabled in settings")
            self._cleanup(context.state, context.dry_run)
            detail = (
                "Disabled in settings · theme removed and settings restored"
                if not context.dry_run
                else "Disabled in settings · would remove theme and restore settings"
            )
            return BackendReport(self.key, self.title, "skipped", detail)

        if not template_ok:
            detail = template_detail
            if _shell_settings_present(context.state):
                self._cleanup(context.state, context.dry_run)
                detail += (
                    " · would remove previous theme"
                    if context.dry_run
                    else " · previous theme removed"
                )
            return BackendReport(self.key, self.title, "unavailable", detail)

        try:
            stylesheet = shell_theme.render_shell_css(context.palette, context.mode)
        except shell_theme.ShellThemeError as error:
            return BackendReport(self.key, self.title, "error", str(error))

        warnings: list[str] = []
        if not context.dry_run:
            css = shell_theme.css_path()
            context.state.backup_file(css)
            atomic_write(css, stylesheet, mode=0o644)
            try:
                extension_changed = self._install_extension(context.state)
            except OSError as error:
                return BackendReport(
                    self.key,
                    self.title,
                    "error",
                    f"Could not install GNOME Shell extension: {error}",
                    warnings,
                )
            if extension_changed:
                warnings.append(SHELL_LOGIN_WARNING)
            warnings.extend(self._ensure_extension_enabled(context.state, schema_ok=schema_ok))
            if schema_ok and not self._apply_settings(context.state, schema_dir):
                return BackendReport(
                    self.key,
                    self.title,
                    "error",
                    "Could not set org.gnome.shell.extensions.user-theme name",
                    warnings,
                )

        suffix = " (dry run)" if context.dry_run else ""
        return BackendReport(
            self.key,
            self.title,
            "applied",
            f"{shell_theme.SHELL_THEME_NAME} · {context.mode}{suffix}",
            warnings,
        )

    def reset(self, state: State, dry_run: bool = False) -> BackendReport:
        if dry_run:
            return BackendReport(self.key, self.title, "applied", "Would remove Monet Shell theme (dry run)")
        self._cleanup(state, dry_run=False)
        return BackendReport(self.key, self.title, "applied", "Removed Monet Shell theme and restored settings")


# ---------------------------------------------------------------------------
# Accent-colored default folder icons


class AccentFoldersBackend(Backend):
    key = "accent-folders"
    title = "Accent folders"

    def available(self) -> tuple[bool, str]:
        return folder_icons.available()

    def apply(self, context: ApplyContext) -> BackendReport:
        if not context.config.accent_folders:
            if not folder_icons.has_state(context.state):
                return BackendReport(self.key, self.title, "skipped", "Disabled in settings")
            report = self.reset(context.state, dry_run=context.dry_run)
            return BackendReport(
                self.key,
                self.title,
                "skipped",
                f"Disabled in settings · {report.detail}",
                report.warnings,
            )
        available, unavailable_detail = self.available()
        if not available:
            return BackendReport(self.key, self.title, "unavailable", unavailable_detail)
        if context.dry_run:
            return BackendReport(
                self.key, self.title, "applied", "MonetAccentFolders (dry run)"
            )
        document = ThemeDocument.from_palette(context.palette).mode(context.mode)
        accent = document.ui["accent"]
        foreground = document.ui["on_surface"]
        background = document.ui["background"]
        try:
            applied, warnings = folder_icons.apply_theme(
                context.state,
                accent_hex=accent,
                foreground_hex=foreground,
                background_hex=background,
            )
        except OSError:
            # The daemon may be applying concurrently (its watcher echoes
            # settings changes); one retry settles the race.
            applied, warnings = folder_icons.apply_theme(
                context.state,
                accent_hex=accent,
                foreground_hex=foreground,
                background_hex=background,
            )
        context.state.save()
        if not applied:
            return BackendReport(
                self.key,
                self.title,
                "skipped",
                "Only for the default Adwaita icon theme",
                warnings,
            )
        return BackendReport(
            self.key,
            self.title,
            "applied",
            "MonetAccentFolders · accent folders + modern legacy icons",
            warnings,
        )

    def reset(self, state: State, dry_run: bool = False) -> BackendReport:
        if dry_run:
            return BackendReport(
                self.key,
                self.title,
                "applied",
                "Would restore your previous icon theme",
            )
        warnings = folder_icons.remove_theme(state)
        state.save()
        return BackendReport(
            self.key,
            self.title,
            "applied",
            "Restored previous icon theme",
            warnings,
        )


# GDM login screen (system-wide stylesheet + GDM dconf via helper)

GDM_SYNC_TIMEOUT = 60.0
GDM_HELPER_TIMEOUT = 300.0

# Polkit policy for the GDM helper.  pkexec matches an executed program to a
# policy action via the org.freedesktop.policykit.exec.path annotation; when a
# matching action is found pkexec uses that action's own message/icon/defaults
# instead of the generic "Authentication is needed to run `$(cmdline_short)' ..."
# text, so the dialog can show a short, friendly reason with no paths.
POLKIT_ACTIONS_DIR = "/usr/share/polkit-1/actions"
POLKIT_POLICY_FILE = "io.github.monetgnome.Monet.gdm-helper.policy"
POLKIT_ACTION_ID = "io.github.monetgnome.Monet.gdm-helper"


def _gdm_policy_path() -> Path:
    return Path(POLKIT_ACTIONS_DIR) / POLKIT_POLICY_FILE


def _gdm_policy_current() -> bool:
    """True when the friendly polkit policy for the helper is installed.

    polkitd monitors POLKIT_ACTIONS_DIR and reloads automatically, so once the
    policy is installed every pkexec run of the root-owned helper shows the
    short friendly message instead of the generic command-line wording.
    """
    policy_path = _gdm_policy_path()
    try:
        if not policy_path.is_file():
            return False
        shipped = Path(__file__).resolve().parent.parent / "data" / POLKIT_POLICY_FILE
        return policy_path.read_bytes() == shipped.read_bytes()
    except OSError:
        return False


def _gdm_present(root: Path = Path("/")) -> bool:
    """Detect an installed GDM display manager on any distribution.

    The package is ``gdm3`` on Debian/Ubuntu but ``gdm`` on Fedora/RHEL, and
    the binary can live at any of several paths, so detect the binary rather
    than a package name.  GDM configuration layout varies by distribution:
    Debian/Ubuntu provide ``/usr/share/gdm/dconf`` plus
    ``/usr/share/gdm/generate-config``, while Fedora/RHEL use
    ``/etc/gdm/custom.conf`` and the dconf profile at
    ``/usr/share/dconf/profile/gdm``.  Any of these, together with the
    binary, is sufficient to consider GDM present.
    """
    if not any(
        (root / candidate.lstrip("/")).is_file()
        for candidate in ("/usr/sbin/gdm3", "/usr/sbin/gdm", "/usr/bin/gdm")
    ):
        return False
    candidates = [
        "/usr/share/gdm/dconf",
        "/usr/share/gdm/generate-config",
        "/etc/gdm/custom.conf",
        "/usr/share/dconf/profile/gdm",
        "/usr/share/gdm/greeter-dconf-defaults",
    ]
    return any((root / candidate.lstrip("/")).exists() for candidate in candidates)


def _stat_path(path: Path) -> os.stat_result:
    return path.stat()


def _staff_gid() -> int | None:
    """GID of the ``staff`` group, when this system defines it."""
    try:
        import grp

        return grp.getgrnam("staff").gr_gid
    except (ImportError, KeyError):
        return None


def _trusted_helper_path() -> Path | None:
    """The root-owned GDM helper, if it cannot be replaced by this user.

    ``pkexec`` authenticates the administrator, not the program it runs.  If
    the target script lives under the user's home (or any user-writable
    directory), another process running as the user could swap it between
    password approval and execution and run arbitrary code as root.  Only the
    root-owned system helper at ``gdm_helper.HELPER_PATH`` is trusted.

    Debian's /usr/local is root:staff 2775 by default (Policy 9.1.2), so
    ancestors above the helper's own folder may be group-writable when the
    group is root or staff - staff users can already install programs there.
    The helper's own folder and the helper file itself must stay closed to
    group/other writes.
    """
    path = Path(gdm_helper.HELPER_PATH)
    try:
        info = _stat_path(path)
    except OSError:
        return None
    if info.st_uid != 0 or not stat.S_ISREG(info.st_mode) or (info.st_mode & 0o022):
        return None
    own_folder = path.parent
    parent = own_folder
    staff_gid = _staff_gid()
    while True:
        try:
            pinfo = _stat_path(parent)
        except OSError:
            return None
        if pinfo.st_uid != 0 or not stat.S_ISDIR(pinfo.st_mode):
            return None
        # World-writable directories are never trusted, including ancestors.
        if pinfo.st_mode & 0o002:
            return None
        if pinfo.st_mode & 0o020:
            # Group write is only allowed above the helper's own folder and
            # only for the root or staff group.
            allowed_gid = parent != own_folder and (
                pinfo.st_gid == 0
                or (staff_gid is not None and pinfo.st_gid == staff_gid)
            )
            if not allowed_gid:
                return None
        if parent == parent.parent:
            return path
        parent = parent.parent


def _gdm_helper_command() -> list[str] | None:
    if os.geteuid() == 0:
        python = sys.executable or shutil.which("python3") or "/usr/bin/python3"
        return [python, str(Path(gdm_helper.__file__).resolve())]
    pkexec = shutil.which("pkexec")
    if not pkexec:
        return None
    helper = _trusted_helper_path()
    if helper is None:
        return None
    # The helper is root-owned with a Python shebang; let pkexec execute it
    # directly so no user-writable interpreter argument or script is involved.
    return [pkexec, str(helper)]


def _normalize_gdm_result(payload: dict[str, Any]) -> dict[str, Any]:
    warnings = payload.get("warnings")
    if not isinstance(warnings, list):
        warnings = []
    return {
        "ok": bool(payload.get("ok")),
        "error": str(payload.get("error") or ""),
        "warnings": [str(item) for item in warnings if item],
        "auto_sync": bool(payload.get("auto_sync", False)),
    }


def _parse_helper_output(stdout: str) -> dict[str, Any] | None:
    for line in reversed(stdout.splitlines()):
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and "ok" in payload:
            return _normalize_gdm_result(payload)
    return None


def _helper_error(returncode: int, stderr: str) -> str:
    if returncode == 126:
        return "Administrator authentication was cancelled; GDM was not changed"
    if returncode == 127:
        return "Administrator authentication failed or is unavailable"
    lines = [line.strip() for line in strip_ansi(stderr or "").splitlines() if line.strip()]
    if lines:
        return lines[-1]
    return f"GDM helper exited with status {returncode}"


def _gdm_helper_missing() -> bool:
    try:
        _stat_path(Path(gdm_helper.HELPER_PATH))
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


def _gdm_helper_failure() -> dict[str, Any]:
    error = "Administrator authorization via pkexec (polkit) is required to theme GDM"
    if shutil.which("pkexec"):
        shipped = Path(gdm_helper.__file__).resolve()
        error += (
            "; install the root-owned helper and its polkit policy once (e.g. "
            "re-run ./install.sh, or: sudo install -D -m 755 -o root -g root "
            f"{shipped} {gdm_helper.HELPER_PATH}; "
            f"sudo install -D -m 644 {Path(__file__).resolve().parent.parent / 'data' / POLKIT_POLICY_FILE} "
            f"/usr/share/polkit-1/actions/)"
        )
    return {"ok": False, "error": error, "warnings": [], "auto_sync": False}


def _invoke_gdm_helper(command: list[str], timeout: float) -> dict[str, Any]:
    try:
        result = run(command, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:
        return {"ok": False, "error": str(error), "warnings": [], "auto_sync": False}
    payload = _parse_helper_output(result.stdout)
    if payload is not None:
        return payload
    return {
        "ok": False,
        "error": _helper_error(result.returncode, result.stderr),
        "warnings": [],
        "auto_sync": False,
    }


def _run_gdm_helper(
    arguments: list[str], *, timeout: float = GDM_HELPER_TIMEOUT
) -> dict[str, Any]:
    if os.geteuid() == 0:
        command = _gdm_helper_command()
        if command is None:
            return _gdm_helper_failure()
        return _invoke_gdm_helper([*command, *arguments], timeout)

    pkexec = shutil.which("pkexec")
    if not pkexec:
        return _gdm_helper_failure()

    helper = _trusted_helper_path()
    if helper is not None and not _gdm_helper_stale():
        return _invoke_gdm_helper([pkexec, str(helper), *arguments], timeout)
    if helper is None and not _gdm_helper_missing():
        # The path exists but failed the trust checks (for example a
        # user-owned file).  Never run or silently overwrite it.
        return _gdm_helper_failure()

    # The helper is missing or outdated: read the shipped source into memory
    # before any pkexec prompt, then install it root-owned via install(1).
    # pkexec never executes a user-writable script.
    try:
        source = Path(gdm_helper.__file__).read_text(encoding="utf-8")
    except OSError as error:
        return {
            "ok": False,
            "error": f"Could not read the GDM helper source: {error}",
            "warnings": [],
            "auto_sync": False,
        }
    try:
        installed = run(
            [
                pkexec,
                "/usr/bin/install",
                "-D",
                "-o",
                "root",
                "-g",
                "root",
                "-m",
                "755",
                "/dev/stdin",
                gdm_helper.HELPER_PATH,
            ],
            input_text=source,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return {
            "ok": False,
            "error": f"Could not install the root-owned GDM helper: {error}",
            "warnings": [],
            "auto_sync": False,
        }
    if installed.returncode != 0:
        detail = _helper_error(installed.returncode, installed.stderr)
        return {
            "ok": False,
            "error": f"Could not install the root-owned GDM helper: {detail}",
            "warnings": [],
            "auto_sync": False,
        }
    helper = _trusted_helper_path()
    if helper is None:
        return _gdm_helper_failure()
    return _invoke_gdm_helper([pkexec, str(helper), *arguments], timeout)


def _gdm_auto_sync_ready() -> bool:
    spool = Path(gdm_helper.SPOOL_DIR)
    try:
        if not spool.is_dir() or not os.access(spool, os.W_OK):
            return False
    except OSError:
        return False
    if shutil.which("systemctl") is None:
        return False
    try:
        result = run(
            ["systemctl", "is-active", "--quiet", gdm_helper.PATH_UNIT], timeout=5
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def _gdm_wallpaper_for(context: ApplyContext) -> Path | None:
    if context.wallpaper is not None:
        return context.wallpaper
    if context.config.wallpaper:
        candidate = Path(context.config.wallpaper).expanduser()
        if candidate.is_file():
            return candidate
    try:
        from .engine import gnome_wallpaper

        return gnome_wallpaper(context.mode)
    except Exception:  # noqa: BLE001
        return None


def _gdm_wallpaper_suffix(path: Path) -> str | None:
    """Return a supported wallpaper suffix from magic bytes or the extension.

    GNOME's own background fallback (``~/.config/background``) is a real image
    without any file extension, so the type is sniffed from its content when
    the extension does not name a supported format.
    """
    suffix = path.suffix.lower()
    if suffix in gdm_helper.WALLPAPER_SUFFIXES:
        return suffix
    try:
        with path.open("rb") as handle:
            head = handle.read(16)
    except OSError:
        return None
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    return None


def _can_decode_image(path: Path) -> bool:
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf

        pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(path))
        return pixbuf.get_width() >= 2 and pixbuf.get_height() >= 2
    except Exception:  # noqa: BLE001
        return False


def _tinted_wallpaper_bytes(
    path: Path, accent_hex: str, backdrop_hex: str | None = None
) -> bytes | None:
    """Wallpaper blended toward the Monet accent (PNG, max 1920px wide).

    The accent blend alone can leave the greeter backdrop too light (or
    too dark) for its text when the accent is a pale color.  When a
    backdrop (the mode's surface color) is given, the result is blended
    a further 65% toward it, so the login screen follows the surface
    color (the wallpaper survives as a faint tint) and clock/logo/user
    text stays readable in both modes regardless of the wallpaper.
    """
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf, GLib

        pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(path))
        width, height = pixbuf.get_width(), pixbuf.get_height()
        if width > 1920:
            pixbuf = pixbuf.scale_simple(
                1920,
                max(1, round(height * 1920 / width)),
                GdkPixbuf.InterpType.BILINEAR,
            )
            width, height = pixbuf.get_width(), pixbuf.get_height()
        channels = pixbuf.get_n_channels()
        if channels < 3 or width < 2 or height < 2:
            return None
        accent_r, accent_g, accent_b = colors.hex_to_rgb(accent_hex)
        if backdrop_hex:
            backdrop = colors.hex_to_rgb(backdrop_hex)
            tables = [
                bytes(
                    round(0.28 * accent + 0.07 * value + 0.65 * back)
                    for value in range(256)
                )
                for accent, back in zip((accent_r, accent_g, accent_b), backdrop)
            ]
        else:
            tables = [
                bytes(round(0.8 * accent + 0.2 * value) for value in range(256))
                for accent in (accent_r, accent_g, accent_b)
            ]
        rowstride = pixbuf.get_rowstride()
        pixels = bytearray(pixbuf.get_pixels())
        row_length = width * channels
        for y in range(height):
            base = y * rowstride
            for channel in range(3):
                segment = pixels[base + channel : base + row_length : channels]
                pixels[base + channel : base + row_length : channels] = (
                    segment.translate(tables[channel])
                )
        tinted = GdkPixbuf.Pixbuf.new_from_bytes(
            GLib.Bytes.new(bytes(pixels)),
            GdkPixbuf.Colorspace.RGB,
            channels == 4,
            8,
            width,
            height,
            rowstride,
        )
        ok, data = tinted.save_to_bufferv("png", [])
        if not ok:
            return None
        raw = data.get_data() if hasattr(data, "get_data") else data
        return bytes(raw) if isinstance(raw, (bytes, bytearray)) else None
    except Exception:  # noqa: BLE001 - tinting is best-effort
        return None


def _icon_theme_archive(theme_dir: Path) -> bytes | None:
    """Tarball of an installed Monet icon theme for the GDM helper.

    The greeter cannot see the per-user icon directory, so the root helper
    installs this copy system-wide whenever Monet's theme is the selected
    icon theme.  Built from the already-installed theme so the greeter
    matches the session exactly.
    """
    if not (theme_dir / folder_icons.INDEX_NAME).is_file():
        return None
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path in sorted(theme_dir.rglob("*")):
            if path.is_file() and not path.is_symlink():
                archive.add(path, arcname=str(path.relative_to(theme_dir)))
    data = buffer.getvalue()
    if len(data) > gdm_helper.MAX_ICON_ARCHIVE_BYTES:
        return None
    return data


def _stage_gdm_apply(
    css: str,
    mode: str,
    wallpaper_path: Path | None,
    request_id: str,
    accent: str | None = None,
    backdrop: str | None = None,
    with_folder_icons: bool = False,
    variant_css: dict[str, str] | None = None,
    variant_tints: dict[str, tuple[str, str]] | None = None,
) -> tuple[Path, dict[str, Any], list[str]]:
    warnings: list[str] = []
    staging = Path(tempfile.mkdtemp(prefix="monet-gnome-gdm-"))
    os.chmod(staging, 0o700)
    css_name = "gnome-shell.css"
    (staging / css_name).write_text(css, encoding="utf-8")
    os.chmod(staging / css_name, 0o600)

    wallpaper_name: str | None = None
    if wallpaper_path is not None:
        tinted = (
            _tinted_wallpaper_bytes(wallpaper_path, accent, backdrop)
            if accent
            else None
        )
        if tinted is not None and len(tinted) <= gdm_helper.MAX_WALLPAPER_BYTES:
            wallpaper_name = "wallpaper.png"
            (staging / wallpaper_name).write_bytes(tinted)
            os.chmod(staging / wallpaper_name, 0o600)
        else:
            if accent and _can_decode_image(wallpaper_path):
                warnings.append(
                    "GDM background tint failed; using the wallpaper untinted"
                )
            suffix = _gdm_wallpaper_suffix(wallpaper_path)
            if suffix is not None:
                try:
                    info = wallpaper_path.stat()
                    if not wallpaper_path.is_file():
                        raise OSError("not a regular file")
                    if info.st_size > gdm_helper.MAX_WALLPAPER_BYTES:
                        raise ValueError("wallpaper is too large")
                    data = wallpaper_path.read_bytes()
                    if len(data) > gdm_helper.MAX_WALLPAPER_BYTES:
                        raise ValueError("wallpaper is too large")
                    wallpaper_name = f"wallpaper{suffix}"
                    (staging / wallpaper_name).write_bytes(data)
                    os.chmod(staging / wallpaper_name, 0o600)
                except (OSError, ValueError) as error:
                    warnings.append(f"GDM background was not changed: {error}")
            else:
                warnings.append(
                    "GDM background was not changed: this wallpaper format is not "
                    "supported (use PNG, JPEG, WebP or GIF)"
                )

    # Both-mode variants let the greeter QS dark-style toggle switch the
    # Monet theme live (helper installs them; the GDM extension picks by
    # the greeter's color-scheme setting).
    variant_files: dict[str, tuple[str | None, str | None]] = {}
    for vmode in ("light", "dark"):
        if not variant_css or vmode not in variant_css:
            continue
        vcss_name = f"gnome-shell-{vmode}.css"
        (staging / vcss_name).write_text(variant_css[vmode], encoding="utf-8")
        os.chmod(staging / vcss_name, 0o600)
        vwall_name: str | None = None
        if wallpaper_path is not None and variant_tints and vmode in variant_tints:
            vacc, vback = variant_tints[vmode]
            vtinted = _tinted_wallpaper_bytes(wallpaper_path, vacc, vback)
            if vtinted is not None and len(vtinted) <= gdm_helper.MAX_WALLPAPER_BYTES:
                vwall_name = f"wallpaper-{vmode}.png"
                (staging / vwall_name).write_bytes(vtinted)
                os.chmod(staging / vwall_name, 0o600)
            else:
                suffix = _gdm_wallpaper_suffix(wallpaper_path)
                if suffix is not None:
                    try:
                        data = wallpaper_path.read_bytes()
                    except OSError:
                        data = b""
                    if data and len(data) <= gdm_helper.MAX_WALLPAPER_BYTES:
                        vwall_name = f"wallpaper-{vmode}{suffix}"
                        (staging / vwall_name).write_bytes(data)
                        os.chmod(staging / vwall_name, 0o600)
        variant_files[vmode] = (vcss_name, vwall_name)

    interface: dict[str, str] = {}
    for key in gdm_helper.INTERFACE_KEYS:
        if key == "color-scheme":
            continue
        value = gsettings.get_string("org.gnome.desktop.interface", key, "")
        if value:
            interface[key] = value
    # The greeter's extension picks the light/dark stylesheet from its own
    # color-scheme setting.  Seed it from the applied mode so the first paint
    # already matches (the QS dark-style toggle still overrides it in the
    # greeter's own user dconf without touching the desktop session).
    interface["color-scheme"] = "prefer-dark" if mode == "dark" else "default"

    icon_name: str | None = None
    icon_theme: str | None = None
    if with_folder_icons and interface.get("icon-theme") == folder_icons.THEME_NAME:
        archive = _icon_theme_archive(folder_icons.theme_dir())
        if archive is not None:
            icon_name = gdm_helper.ICON_ARCHIVE
            icon_theme = folder_icons.THEME_NAME
            (staging / icon_name).write_bytes(archive)
            os.chmod(staging / icon_name, 0o600)
        else:
            warnings.append(
                "Accent folder theme could not be packaged for the login screen"
            )

    request = {
        "action": "apply",
        "id": request_id,
        "mode": mode,
        "css": css_name,
        "wallpaper": wallpaper_name,
        "css_light": variant_files.get("light", (None, None))[0],
        "css_dark": variant_files.get("dark", (None, None))[0],
        "wallpaper_light": variant_files.get("light", (None, None))[1],
        "wallpaper_dark": variant_files.get("dark", (None, None))[1],
        "icons": icon_name,
        "icon_theme": icon_theme,
        "interface": interface,
    }
    # The request id is a content hash, not random: the GUI apply and the
    # background daemon often apply the same theme concurrently (the
    # daemon's watcher reacts to the icon-theme change mid-apply), and
    # identical content must confirm every waiter instead of the first
    # spool write being superseded by the second with a different id.
    digest = hashlib.sha256()
    digest.update(css.encode("utf-8"))
    digest.update(mode.encode("utf-8"))
    digest.update(json.dumps(interface, sort_keys=True).encode("utf-8"))
    staged_variants = [
        name for pair in variant_files.values() for name in pair if name
    ]
    for staged_name in (wallpaper_name, icon_name, *staged_variants):
        if staged_name:
            digest.update(staged_name.encode("utf-8"))
            digest.update((staging / staged_name).read_bytes())
    request["id"] = digest.hexdigest()[:12]

    (staging / gdm_helper.REQUEST_FILE).write_text(
        json.dumps(request, sort_keys=True) + "\n", encoding="utf-8"
    )
    os.chmod(staging / gdm_helper.REQUEST_FILE, 0o600)
    return staging, request, warnings


def _write_spool_apply(staging: Path, request: dict[str, Any]) -> None:
    spool = Path(gdm_helper.SPOOL_DIR)
    names: list[str] = [request["css"]]
    if request.get("wallpaper"):
        names.append(request["wallpaper"])
    for key in ("css_light", "css_dark", "wallpaper_light", "wallpaper_dark"):
        if request.get(key):
            names.append(request[key])
    if request.get("icons"):
        names.append(request["icons"])
    for name in names:
        atomic_write(spool / name, (staging / name).read_bytes(), mode=0o600)
    # The request file is written last so the path unit sees a complete update.
    atomic_write(
        spool / gdm_helper.REQUEST_FILE,
        json.dumps(request, sort_keys=True) + "\n",
        mode=0o600,
    )


def _write_spool_remove(request_id: str) -> None:
    spool = Path(gdm_helper.SPOOL_DIR)
    request = {"action": "remove", "id": request_id}
    atomic_write(
        spool / gdm_helper.REQUEST_FILE,
        json.dumps(request, sort_keys=True) + "\n",
        mode=0o600,
    )


def _wait_for_gdm_status(
    request_id: str, *, timeout: float | None = None
) -> dict[str, Any]:
    if timeout is None:
        timeout = GDM_SYNC_TIMEOUT
    status_path = Path(gdm_helper.STATUS_FILE)
    deadline = time.monotonic() + timeout
    while True:
        try:
            text = status_path.read_text(encoding="utf-8")
        except OSError:
            text = ""
        if text:
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                payload = None
            if (
                isinstance(payload, dict)
                and str(payload.get("id") or "") == request_id
            ):
                return _normalize_gdm_result(payload)
        if time.monotonic() >= deadline:
            return {
                "ok": False,
                "error": "Timed out waiting for the GDM sync service to confirm the update",
                "warnings": [],
                "auto_sync": False,
            }
        time.sleep(0.1)


def _gdm_helper_stale() -> bool:
    """True when the installed root helper predates this Monet version.

    The spool path runs the installed helper verbatim, so a stale helper
    would silently ignore newer request fields; route through pkexec
    once instead, which reinstalls the current helper.
    """
    try:
        installed = Path(gdm_helper.HELPER_PATH).read_bytes()
        current = Path(gdm_helper.__file__).read_bytes()
    except OSError:
        return True
    return installed != current


def _remove_gdm_theme() -> dict[str, Any]:
    if _gdm_auto_sync_ready() and not _gdm_helper_stale():
        request_id = uuid.uuid4().hex[:12]
        try:
            _write_spool_remove(request_id)
        except OSError:
            pass
        else:
            return _wait_for_gdm_status(request_id)
    return _run_gdm_helper(["remove"])


class GdmBackend(Backend):
    key = "gdm"
    title = "GDM login screen"

    def available(self) -> tuple[bool, str]:
        if not _gdm_present():
            return False, "GDM is not installed"
        template_ok, detail = shell_theme.available()
        if not template_ok:
            return False, detail
        record = State().data.get("gdm")
        installed = isinstance(record, dict) and record.get("installed")
        if not installed and os.geteuid() != 0:
            if shutil.which("pkexec") is None and not _gdm_auto_sync_ready():
                return False, "Needs polkit's pkexec to authorize installing the GDM helper"
        if installed:
            if record.get("auto_sync"):
                return True, "Installed for GDM · updates sync automatically"
            return True, "Installed for GDM · changes ask for administrator approval"
        return (
            True,
            "Optional · themes the login screen and background (administrator approval on helper install/update)",
        )

    def apply(self, context: ApplyContext) -> BackendReport:
        record = context.state.data.get("gdm")
        if not context.config.apply_gdm:
            if not isinstance(record, dict) or not record:
                return BackendReport(self.key, self.title, "skipped", "Disabled in settings")
            if context.dry_run:
                return BackendReport(
                    self.key,
                    self.title,
                    "skipped",
                    "Disabled in settings · would remove GDM login-screen theme",
                )
            result = _remove_gdm_theme()
            warnings = list(result.get("warnings") or [])
            if not result.get("ok"):
                return BackendReport(
                    self.key,
                    self.title,
                    "error",
                    f"Could not remove GDM theme: {result.get('error') or 'unknown error'}",
                    warnings,
                )
            context.state.data["gdm"] = {}
            context.state.save()
            return BackendReport(
                self.key,
                self.title,
                "skipped",
                "Disabled in settings · GDM theme removed",
                warnings,
            )

        available, detail = self.available()
        if not available:
            return BackendReport(self.key, self.title, "unavailable", detail)
        # Automatic (daemon) applies must not surprise the user with a
        # polkit password prompt.  When the root-owned helper is missing,
        # untrusted or outdated, theming GDM would require installing or
        # replacing it via pkexec; skip GDM for this automatic apply and
        # leave the login screen to an explicit Apply/CLI command instead.
        if context.is_automatic:
            if _trusted_helper_path() is None or _gdm_helper_stale():
                return BackendReport(
                    self.key,
                    self.title,
                    "skipped",
                    "GDM helper not installed or outdated · automatic apply skipped the login screen",
                )
            if not _gdm_auto_sync_ready():
                return BackendReport(
                    self.key,
                    self.title,
                    "skipped",
                    "GDM auto-sync not set up · automatic apply skipped the login screen",
                )
        try:
            stylesheet = shell_theme.render_shell_css(context.palette, context.mode)
        except shell_theme.ShellThemeError as error:
            return BackendReport(self.key, self.title, "error", str(error))

        wallpaper = _gdm_wallpaper_for(context)
        dry_suffix = " (dry run)" if context.dry_run else ""
        if context.dry_run:
            supported = wallpaper is not None and (
                _gdm_wallpaper_suffix(wallpaper) is not None
                or _can_decode_image(wallpaper)
            )
            background = "login background synced" if supported else "login background unchanged"
            return BackendReport(
                self.key,
                self.title,
                "applied",
                f"{shell_theme.SHELL_THEME_NAME} · {context.mode} · {background}{dry_suffix}",
            )

        request_id = uuid.uuid4().hex[:12]
        document = ThemeDocument.from_palette(context.palette)
        mode_ui = document.mode(context.mode).ui
        backdrop = mode_ui["surface_dim"] if context.mode == "dark" else mode_ui["surface"]
        # Both mode variants ship with the greeter so its QS dark-style
        # toggle can switch the Monet theme live.
        variant_css: dict[str, str] = {}
        variant_tints: dict[str, tuple[str, str]] = {}
        for vmode in ("light", "dark"):
            vui = document.mode(vmode).ui
            variant_css[vmode] = (
                stylesheet
                if vmode == context.mode
                else shell_theme.render_shell_css(context.palette, vmode)
            )
            variant_tints[vmode] = (
                vui["accent"],
                vui["surface_dim"] if vmode == "dark" else vui["surface"],
            )
        staging, request, warnings = _stage_gdm_apply(
            stylesheet,
            context.mode,
            wallpaper,
            request_id,
            accent=mode_ui["accent"],
            backdrop=backdrop,
            with_folder_icons=context.config.accent_folders,
            variant_css=variant_css,
            variant_tints=variant_tints,
        )
        # Staging replaces the random id with a content hash (see there);
        # wait for the confirmation under that id.
        request_id = request["id"]
        try:
            if _gdm_auto_sync_ready() and not _gdm_helper_stale():
                try:
                    _write_spool_apply(staging, request)
                except OSError as error:
                    return BackendReport(
                        self.key,
                        self.title,
                        "error",
                        f"Could not queue GDM update: {error}",
                        warnings,
                    )
                result = _wait_for_gdm_status(request_id)
                if result.get("ok"):
                    result["auto_sync"] = True
            else:
                result = _run_gdm_helper(
                    [
                        "apply",
                        "--staging",
                        str(staging),
                        "--uid",
                        str(os.getuid()),
                        "--gid",
                        str(os.getgid()),
                    ]
                )
        finally:
            shutil.rmtree(staging, ignore_errors=True)

        warnings.extend(result.get("warnings") or [])
        if not result.get("ok"):
            return BackendReport(
                self.key,
                self.title,
                "error",
                f"Could not theme GDM: {result.get('error') or 'unknown error'}",
                warnings,
            )
        context.state.data["gdm"] = {
            "installed": True,
            "auto_sync": bool(result.get("auto_sync", False)),
            "mode": context.mode,
            "wallpaper": request.get("wallpaper") or "",
        }
        context.state.save()
        background = (
            "login background synced"
            if request.get("wallpaper")
            else "login background unchanged"
        )
        icons = " · accent folders synced" if request.get("icons") else ""
        return BackendReport(
            self.key,
            self.title,
            "applied",
            f"{shell_theme.SHELL_THEME_NAME} · {context.mode} · {background}{icons}",
            warnings,
        )

    def reset(self, state: State, dry_run: bool = False) -> BackendReport:
        record = state.data.get("gdm")
        if not isinstance(record, dict) or not record:
            return BackendReport(self.key, self.title, "skipped", "No GDM theme recorded")
        if dry_run:
            return BackendReport(
                self.key, self.title, "applied", "Would remove Monet GDM theme (dry run)"
            )
        result = _remove_gdm_theme()
        warnings = list(result.get("warnings") or [])
        if not result.get("ok"):
            return BackendReport(
                self.key,
                self.title,
                "error",
                f"Could not remove GDM theme: {result.get('error') or 'unknown error'}",
                warnings,
            )
        state.data["gdm"] = {}
        state.save()
        return BackendReport(
            self.key, self.title, "applied", "Removed Monet GDM theme", warnings
        )


# ---------------------------------------------------------------------------
# GNOME accent color (also drives GNOME Shell's accent)


class AccentBackend(Backend):
    key = "accent"
    title = "GNOME accent"

    def available(self) -> tuple[bool, str]:
        if not gsettings.has_key(GTK_SCHEMA, "accent-color"):
            return False, "Requires GNOME 47 or newer"
        return True, "Sets the native GNOME accent (also used by GNOME Shell)"

    def apply(self, context: ApplyContext) -> BackendReport:
        if not context.config.sync_accent:
            if "accent-color" not in context.state.data["original"]:
                return BackendReport(self.key, self.title, "skipped", "Disabled in settings")
            if not context.dry_run:
                original = context.state.data["original"].pop("accent-color", None)
                if original and gsettings.has_key(GTK_SCHEMA, "accent-color"):
                    gsettings.set_string(GTK_SCHEMA, "accent-color", str(original))
                context.state.save()
            detail = (
                "Disabled in settings · accent restored"
                if not context.dry_run
                else "Disabled in settings · would restore accent"
            )
            return BackendReport(self.key, self.title, "skipped", detail)
        if not gsettings.has_key(GTK_SCHEMA, "accent-color"):
            return BackendReport(self.key, self.title, "unavailable", "Requires GNOME 47 or newer")

        accent = colors.nearest_accent(context.palette.seed)
        if not context.dry_run:
            current = gsettings.get_string(GTK_SCHEMA, "accent-color", "")
            context.state.remember_original("accent-color", current)
            gsettings.set_string(GTK_SCHEMA, "accent-color", accent)
        suffix = " (dry run)" if context.dry_run else ""
        return BackendReport(
            self.key,
            self.title,
            "applied",
            f"{accent} · nearest to {context.palette.seed}{suffix}",
        )

    def reset(self, state: State, dry_run: bool = False) -> BackendReport:
        if not dry_run:
            original = state.data["original"].pop("accent-color", None)
            if original and gsettings.has_key(GTK_SCHEMA, "accent-color"):
                gsettings.set_string(GTK_SCHEMA, "accent-color", str(original))
            state.save()
        return BackendReport(self.key, self.title, "applied", "Restored GNOME accent")


BACKENDS: tuple[Backend, ...] = (
    Gtk4Backend(),
    Gtk3Backend(),
    PtyxisBackend(),
    ZedBackend(),
    VSCodeBackend(),
    FirefoxBackend(),
    TextEditorBackend(),
    QtBackend(),
    FlatpakBackend(),
    ShellBackend(),
    AccentFoldersBackend(),
    GdmBackend(),
    AccentBackend(),
)
