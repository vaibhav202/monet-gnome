"""Shared test environment: isolated XDG dirs, memory GSettings, test wallpapers."""

from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Paths in monet_gnome are bound at import time from the XDG environment, so
# importing tests.common after any monet_gnome module leaves those constants
# pointing at the REAL home.  reset_environment() would then delete real user
# data (Firefox profiles, Nautilus bookmarks, editor settings).  Fail loudly.
_already_loaded = sorted(
    name for name in sys.modules if name == "monet_gnome" or name.startswith("monet_gnome.")
)
if _already_loaded:
    raise RuntimeError(
        "tests.common must be imported BEFORE any monet_gnome module; "
        f"already loaded: {', '.join(_already_loaded)}. "
        "Otherwise test environment isolation would target the real home."
    )

TEST_ROOT = Path(tempfile.mkdtemp(prefix="monet-gnome-tests-"))
atexit.register(lambda: shutil.rmtree(TEST_ROOT, ignore_errors=True))
HOME_DIR = TEST_ROOT / "home"
HOME_DIR.mkdir(mode=0o700, exist_ok=True)

# These must be set before monet_gnome.paths is imported anywhere.
os.environ["HOME"] = str(HOME_DIR)
os.environ["XDG_CONFIG_HOME"] = str(TEST_ROOT / "config")
os.environ["XDG_DATA_HOME"] = str(TEST_ROOT / "data")
os.environ["XDG_STATE_HOME"] = str(TEST_ROOT / "state")
os.environ["XDG_CACHE_HOME"] = str(TEST_ROOT / "cache")
os.environ["GSETTINGS_BACKEND"] = "memory"
os.environ["NO_COLOR"] = "1"

import gi  # noqa: E402

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gio, GLib  # noqa: E402

from monet_gnome import backends, engine, gsettings, paths, shell_extension, shell_theme  # noqa: E402

WALLPAPER = TEST_ROOT / "wallpaper.png"
WALLPAPER_ALT = TEST_ROOT / "wallpaper-alt.png"

SHELL_SCHEMA_DIR = (
    paths.DATA_HOME
    / "gnome-shell"
    / "extensions"
    / backends.USER_THEME_EXTENSION
    / "schemas"
)

_USER_THEME_SCHEMA_XML = """<?xml version="1.0" encoding="UTF-8"?>
<schemalist>
  <schema id="org.gnome.shell.extensions.user-theme"
          path="/org/gnome/shell/extensions/user-theme/">
    <key name="name" type="s">
      <default>''</default>
      <summary>User theme name</summary>
      <description>Name of the GNOME Shell user theme.</description>
    </key>
  </schema>
</schemalist>
"""


def _install_user_theme_schema() -> bool:
    compiler = shutil.which("glib-compile-schemas")
    if compiler is None:
        return False
    SHELL_SCHEMA_DIR.mkdir(parents=True, exist_ok=True)
    xml = SHELL_SCHEMA_DIR / f"{backends.USER_THEME_SCHEMA}.gschema.xml"
    xml.write_text(_USER_THEME_SCHEMA_XML, encoding="utf-8")
    result = subprocess.run(
        [compiler, "--strict", str(SHELL_SCHEMA_DIR)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"could not compile fixture schema: {result.stderr.strip()}")
    return True


SHELL_SCHEMA_READY = _install_user_theme_schema()


def _write_wallpaper(
    path: Path, bands: list[tuple[int, int, int]], width: int = 96, height: int = 64
) -> None:
    data = bytearray(width * height * 3)
    band_width = width / len(bands)
    for y in range(height):
        for x in range(width):
            index = min(len(bands) - 1, int(x / band_width))
            red, green, blue = bands[index]
            # Subtle vertical gradient so the image is not flat.
            factor = 0.82 + 0.30 * (y / max(1, height - 1))
            offset = (y * width + x) * 3
            data[offset] = max(0, min(255, int(red * factor)))
            data[offset + 1] = max(0, min(255, int(green * factor)))
            data[offset + 2] = max(0, min(255, int(blue * factor)))
    pixbuf = GdkPixbuf.Pixbuf.new_from_bytes(
        GLib.Bytes.new(bytes(data)),
        GdkPixbuf.Colorspace.RGB,
        False,
        8,
        width,
        height,
        width * 3,
    )
    pixbuf.savev(str(path), "png", [], [])


# Public alias: individual tests compose their own band layouts.
write_wallpaper = _write_wallpaper


def _build_assets() -> None:
    _write_wallpaper(WALLPAPER, [(64, 158, 47), (47, 111, 208), (224, 122, 42)])
    _write_wallpaper(WALLPAPER_ALT, [(186, 40, 120), (40, 186, 180), (220, 190, 40)])


_build_assets()


def _has_key(settings: Gio.Settings, key: str) -> bool:
    schema = settings.props.settings_schema
    return schema is not None and schema.has_key(key)


def _interface_set(key: str, value: str) -> None:
    if not gsettings.has_schema("org.gnome.desktop.interface"):
        return
    settings = Gio.Settings.new("org.gnome.desktop.interface")
    if _has_key(settings, key):
        settings.set_string(key, value)
    Gio.Settings.sync()


def _background_set(key: str, value: str) -> None:
    if not gsettings.has_schema("org.gnome.desktop.background"):
        return
    settings = Gio.Settings.new("org.gnome.desktop.background")
    if _has_key(settings, key):
        settings.set_string(key, value)
    Gio.Settings.sync()


def reset_environment() -> None:
    """Fresh config/state/cache dirs and deterministic desktop settings."""
    # Defense in depth: never delete anything outside the isolated test root.
    for path in (paths.CONFIG_HOME, paths.DATA_HOME, paths.STATE_HOME, paths.CACHE_HOME, HOME_DIR):
        if path != TEST_ROOT and TEST_ROOT not in path.parents:
            raise RuntimeError(
                f"refusing to reset non-isolated path {path}; "
                f"expected everything under {TEST_ROOT}"
            )
    for directory in (paths.CONFIG_DIR, paths.STATE_DIR, paths.CACHE_DIR):
        shutil.rmtree(directory, ignore_errors=True)
    # Files Monet writes live directly under CONFIG_HOME as well.
    for name in (
        "gtk-3.0",
        "gtk-4.0",
        "environment.d",
        "zed",
        "Code",
        "Code - Insiders",
        "Code - OSS",
        "VSCodium",
        "mozilla",
    ):
        shutil.rmtree(paths.CONFIG_HOME / name, ignore_errors=True)
    try:
        (paths.CONFIG_HOME / "kdeglobals").unlink()
    except FileNotFoundError:
        pass
    # Home-relative app files (extensions, Firefox profiles, Flatpak/Snap data).
    shutil.rmtree(HOME_DIR, ignore_errors=True)
    HOME_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Generated GNOME Shell user themes and Monet's extension live under DATA_HOME.
    shutil.rmtree(shell_theme.theme_root(), ignore_errors=True)
    shutil.rmtree(shell_extension.extension_dir(), ignore_errors=True)
    # App themes generated under the user's XDG data directory.
    shutil.rmtree(paths.DATA_HOME / "org.gnome.Ptyxis", ignore_errors=True)
    shutil.rmtree(paths.DATA_HOME / "color-schemes", ignore_errors=True)
    paths.ensure_directories()

    # Deterministic app fixtures so backend tests do not depend on host apps:
    # Zed config dir, a VS Code config dir, and one native Firefox profile.
    (paths.CONFIG_HOME / "zed").mkdir(parents=True, exist_ok=True)
    (paths.CONFIG_HOME / "Code" / "User").mkdir(parents=True, exist_ok=True)
    firefox_base = HOME_DIR / ".mozilla" / "firefox"
    firefox_profile = firefox_base / "test.default"
    firefox_profile.mkdir(parents=True, exist_ok=True)
    (firefox_base / "profiles.ini").write_text(
        "[Profile0]\n"
        "Name=default\n"
        "IsRelative=1\n"
        "Path=test.default\n"
        "Default=1\n"
        "\n"
        "[Install4F96D1932A9F858E]\n"
        "Default=test.default\n"
        "Locked=1\n",
        encoding="utf-8",
    )
    # Clear cached GSettings wrappers and stylesheet caches.
    engine.clear_source_color_cache()
    gsettings.clear_cache()
    shell_theme.clear_cache()

    _interface_set("color-scheme", "default")
    _interface_set("gtk-theme", "Adwaita")
    _interface_set("icon-theme", "Adwaita")
    _interface_set("accent-color", "blue")
    _background_set("picture-uri", WALLPAPER.as_uri())
    _background_set("picture-uri-dark", WALLPAPER.as_uri())

    if gsettings.has_key(backends.SHELL_SCHEMA, "enabled-extensions"):
        gsettings.set_strv(backends.SHELL_SCHEMA, "enabled-extensions", [])
    if gsettings.has_key(backends.SHELL_SCHEMA, "disabled-extensions"):
        gsettings.set_strv(backends.SHELL_SCHEMA, "disabled-extensions", [])
    if gsettings.has_key(backends.SHELL_SCHEMA, "disable-user-extensions"):
        settings = gsettings._settings(backends.SHELL_SCHEMA)
        if settings is not None:
            settings.set_boolean("disable-user-extensions", False)
            gsettings.sync()
    if SHELL_SCHEMA_READY:
        gsettings.set_string(
            backends.USER_THEME_SCHEMA,
            "name",
            "",
            schema_dir=SHELL_SCHEMA_DIR,
        )
    # App-theming profiles are stored in GSettings; start each test with none.
    if gsettings.has_schema("org.gnome.Ptyxis"):
        if gsettings.has_key("org.gnome.Ptyxis", "profile-uuids"):
            gsettings.set_strv("org.gnome.Ptyxis", "profile-uuids", [])
        if gsettings.has_key("org.gnome.Ptyxis", "default-profile-uuid"):
            gsettings.set_string("org.gnome.Ptyxis", "default-profile-uuid", "")
        gsettings.sync()


def patch_user_systemd(testcase) -> tuple[object, object]:
    """Avoid touching the real systemd user environment or desktop apps from tests."""
    from unittest import mock

    from monet_gnome import apps

    environment_patch = mock.patch.object(backends, "_user_manager_environment", return_value={})
    update_patch = mock.patch.object(
        backends, "_update_user_manager_environment", return_value=(True, "")
    )
    apps_patch = mock.patch.object(apps, "refresh_resident_apps", return_value=("", []))
    env_mock = environment_patch.start()
    update_mock = update_patch.start()
    apps_patch.start()
    testcase.addCleanup(environment_patch.stop)
    testcase.addCleanup(update_patch.stop)
    testcase.addCleanup(apps_patch.stop)
    return env_mock, update_mock
