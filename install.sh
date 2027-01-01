#!/usr/bin/env bash
# Monet GNOME installer — installs the app, its icon/desktop entry and the
# background daemon unit into ~/.local.
# GNOME Shell theming uses the system Shell stylesheet and Monet's own small
# per-user Shell extension (installed at apply time; standard User Themes is an
# optional reload bridge); the optional GDM login-screen helper and polkit
# policy are installed root-owned below with sudo when available.
set -euo pipefail

APP_ID="io.github.monetgnome.Monet"
APP_NAME="Monet"

WITH_SERVICE=1
DO_APPLY=0

# One-line installer support: when this script is piped in via
# `curl -fsSL .../install.sh | bash` there is no checkout around it, so
# fetch the source tarball and run the real installer from there.
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || echo .)"
if [ ! -f "$SCRIPT_DIR/monet_gnome/__init__.py" ]; then
    BOOT_TMP="$(mktemp -d "${TMPDIR:-/tmp}/monet-bootstrap.XXXXXX")"
    echo "Downloading Monet GNOME…"
    DOWNLOADED=1
    if command -v curl >/dev/null 2>&1; then
        if curl -fsSL --retry 2 --connect-timeout 20 -o "$BOOT_TMP/monet.tar.gz" \
            "https://github.com/vaibhav202/monet-gnome/archive/refs/heads/main.tar.gz"; then
            DOWNLOADED=0
        fi
    elif command -v wget >/dev/null 2>&1; then
        if wget -q --timeout=30 -O "$BOOT_TMP/monet.tar.gz" \
            "https://github.com/vaibhav202/monet-gnome/archive/refs/heads/main.tar.gz"; then
            DOWNLOADED=0
        fi
    fi
    if [ "$DOWNLOADED" -ne 0 ] || ! tar -xzf "$BOOT_TMP/monet.tar.gz" -C "$BOOT_TMP"; then
        echo "error: could not download Monet GNOME sources." >&2
        echo "       Clone manually instead: git clone https://github.com/vaibhav202/monet-gnome.git" >&2
        rm -rf "$BOOT_TMP"
        exit 1
    fi
    set +e
    bash "$BOOT_TMP/monet-gnome-main/install.sh" "$@"
    RC=$?
    set -e
    rm -rf "$BOOT_TMP"
    exit "$RC"
fi

usage() {
    cat <<EOF
Usage: ./install.sh [options]

Installs ${APP_NAME} into your home directory:
  python package       ~/.local/share/monet-gnome/
  command              ~/.local/bin/monet-gnome
  desktop entry + icon + AppStream metadata
  systemd user service ~/.config/systemd/user/monet-gnome.service

At apply time Monet themes GTK4/libadwaita, GTK3, Qt and Flatpak apps, syncs the
GNOME accent color, generates a GNOME Shell user theme loaded through Monet's
own per-user Shell extension (desktop and lock screen), and can optionally
theme the GDM login screen (installing or updating its helper asks for administrator approval).

Options:
  --no-service    Install the systemd unit but do not enable/start it now.
  --apply         Generate a palette and apply the theme immediately.
  -h, --help      Show this help.

Environment:
  XDG_DATA_HOME, XDG_CONFIG_HOME   Standard XDG overrides.
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --no-service) WITH_SERVICE=0 ;;
        --apply) DO_APPLY=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "error: unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
    shift
done

SOURCE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

for required in \
    "$SOURCE_DIR/monet_gnome/__init__.py" \
    "$SOURCE_DIR/bin/monet-gnome" \
    "$SOURCE_DIR/data/$APP_ID.desktop" \
    "$SOURCE_DIR/data/$APP_ID.metainfo.xml" \
    "$SOURCE_DIR/data/icons/hicolor/scalable/apps/$APP_ID.svg" \
    "$SOURCE_DIR/data/themes/adw-gtk3/gtk-3.0/gtk.css" \
    "$SOURCE_DIR/data/themes/adw-gtk3-dark/gtk-3.0/gtk.css" \
    "$SOURCE_DIR/data/monet-gnome.service"; do
    if [ ! -f "$required" ]; then
        echo "error: missing project file: $required" >&2
        echo "Run install.sh from a complete Monet checkout." >&2
        exit 1
    fi
done

if ! command -v python3 >/dev/null 2>&1; then
    echo "error: python3 is required but was not found." >&2
    exit 1
fi

if ! python3 - <<'PY'
try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Gtk, Adw
except Exception as error:  # noqa: BLE001
    print(f"error: {error}")
    raise SystemExit(1)
print(
    f"Found Python {'.'.join(map(str, __import__('sys').version_info[:3]))}, "
    f"GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}, "
    f"libadwaita {Adw.get_major_version()}.{Adw.get_minor_version()}.{Adw.get_micro_version()}"
)
PY
then
    cat >&2 <<'EOF'
error: Monet needs Python 3 with PyGObject, GTK 4 and libadwaita.
On Debian/Ubuntu:  sudo apt install python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
On Fedora:         sudo dnf install python3-gobject gtk4 libadwaita
On Arch:           sudo pacman -S python-gobject gtk4 libadwaita
EOF
    exit 1
fi

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
BIN_DIR="$HOME/.local/bin"   # matches ExecStart=%h/.local/bin/monet-gnome in the unit
INSTALL_DIR="$DATA_HOME/monet-gnome"

# ---------------------------------------------------------------------------
# Application files

mkdir -p "$INSTALL_DIR" "$BIN_DIR" \
    "$DATA_HOME/applications" \
    "$DATA_HOME/icons/hicolor/scalable/apps" \
    "$DATA_HOME/metainfo" \
    "$CONFIG_HOME/systemd/user"

rm -rf "$INSTALL_DIR/monet_gnome" "$INSTALL_DIR/data"
cp -R "$SOURCE_DIR/monet_gnome" "$INSTALL_DIR/monet_gnome"
find "$INSTALL_DIR/monet_gnome" -type d -name __pycache__ -prune -exec rm -rf {} +
mkdir -p "$INSTALL_DIR/data"
cp -R "$SOURCE_DIR/data/icons" "$INSTALL_DIR/data/icons"
cp -R "$SOURCE_DIR/data/themes" "$INSTALL_DIR/data/themes"
install -m 644 "$SOURCE_DIR/README.md" "$INSTALL_DIR/README.md"
install -m 644 "$SOURCE_DIR/LICENSE" "$INSTALL_DIR/LICENSE"
install -m 755 "$SOURCE_DIR/uninstall.sh" "$INSTALL_DIR/uninstall.sh"

install -m 755 "$SOURCE_DIR/bin/monet-gnome" "$BIN_DIR/monet-gnome"
install -m 644 "$SOURCE_DIR/data/$APP_ID.desktop" "$DATA_HOME/applications/$APP_ID.desktop"
install -m 644 "$SOURCE_DIR/data/icons/hicolor/scalable/apps/$APP_ID.svg" \
    "$DATA_HOME/icons/hicolor/scalable/apps/$APP_ID.svg"
install -m 644 "$SOURCE_DIR/data/$APP_ID.metainfo.xml" "$DATA_HOME/metainfo/$APP_ID.metainfo.xml"
install -m 644 "$SOURCE_DIR/data/monet-gnome.service" \
    "$CONFIG_HOME/systemd/user/monet-gnome.service"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$DATA_HOME/applications" >/dev/null 2>&1 || true
fi

echo "Installed $APP_NAME into $INSTALL_DIR"

# ---------------------------------------------------------------------------
# Optional GDM login-screen helper (root-owned) + polkit policy
#
# Installed here (with the user's sudo) rather than on demand via pkexec, so
# that the first GDM apply needs a single pkexec authorization showing a short
# friendly reason instead of a command path, and subsequent syncs through the
# installed root service never prompt at all.

GDM_HELPER_SRC="$SOURCE_DIR/monet_gnome/gdm_helper.py"
GDM_POLICY_SRC="$SOURCE_DIR/data/io.github.monetgnome.Monet.gdm-helper.policy"
if [ -f "$GDM_HELPER_SRC" ] && [ -f "$GDM_POLICY_SRC" ]; then
    if command -v sudo >/dev/null 2>&1; then
        if sudo install -D -m 755 -o root -g root "$GDM_HELPER_SRC" /usr/local/libexec/monet-gnome-gdm-helper \
                && sudo install -D -m 644 "$GDM_POLICY_SRC" /usr/share/polkit-1/actions/io.github.monetgnome.Monet.gdm-helper.policy; then
            echo "Installed the root-owned GDM login-screen helper and polkit policy."
        else
            echo "note: could not install the GDM helper/policy; GDM theming will install the helper on demand via pkexec." >&2
        fi
    else
        echo "note: sudo not found; skipping GDM helper installation (GDM theming will install it on demand via pkexec)." >&2
    fi
fi

# Remove artifacts left by older versions that bundled the optional matugen
# engine. Only Monet-owned paths are touched; a system/user matugen is left
# alone.
rm -f "$INSTALL_DIR/bin/matugen"
rmdir "$INSTALL_DIR/bin" 2>/dev/null || true
rm -f "$STATE_HOME/monet-gnome/matugen.toml"
rm -rf "$STATE_HOME/monet-gnome/matugen-xdg" "$CACHE_HOME/monet-gnome/matugen"

# ---------------------------------------------------------------------------
# User Themes extension (optional instant-reload bridge for Shell theming)

USER_THEME_SCHEMA="/usr/share/glib-2.0/schemas/org.gnome.shell.extensions.user-theme.gschema.xml"
USER_THEME_EXT="/usr/share/gnome-shell/extensions/user-theme@gnome-shell-extensions.gcampax.github.com"
if [ -f "$USER_THEME_SCHEMA" ] || [ -d "$USER_THEME_EXT" ]; then
    echo "User Themes extension found; Monet selects its theme automatically on first apply."
else
    echo "note: GNOME Shell 'User Themes' extension not found (optional — Monet's own"
    echo "      extension covers desktop/lock theming; User Themes only reloads instantly)."
    # Package names differ per distro (Fedora ships the extension on its own,
    # Debian/Arch bundle it in gnome-shell-extensions), so only print the
    # command — the installer never runs a package manager through pkexec.
    DISTRO_ID="$(. /etc/os-release 2>/dev/null; echo "${ID:-}")"
    USER_THEME_CMD=""
    case "$DISTRO_ID" in
        fedora|rhel|centos|nobara)
            USER_THEME_CMD="sudo dnf install gnome-shell-extension-user-theme" ;;
        ubuntu|debian|pop|linuxmint|elementary)
            USER_THEME_CMD="sudo apt install gnome-shell-extensions" ;;
        arch|manjaro|endeavouros)
            USER_THEME_CMD="sudo pacman -S gnome-shell-extensions" ;;
    esac
    if [ -z "$USER_THEME_CMD" ]; then
        if command -v dnf >/dev/null 2>&1; then
            USER_THEME_CMD="sudo dnf install gnome-shell-extension-user-theme"
        elif command -v apt-get >/dev/null 2>&1; then
            USER_THEME_CMD="sudo apt install gnome-shell-extensions"
        elif command -v pacman >/dev/null 2>&1; then
            USER_THEME_CMD="sudo pacman -S gnome-shell-extensions"
        fi
    fi
    if [ -n "$USER_THEME_CMD" ]; then
        echo "       Install it with: $USER_THEME_CMD"
    fi
fi

# ---------------------------------------------------------------------------
# Optional immediate apply

APPLY_STATUS=0
if [ "$DO_APPLY" -eq 1 ]; then
    echo
    echo "Applying theme…"
    if MONET_GNOME_HOME="$INSTALL_DIR" "$BIN_DIR/monet-gnome" apply; then
        APPLY_STATUS=1
    else
        echo "warning: apply reported problems (see output above)." >&2
    fi
fi

# ---------------------------------------------------------------------------
# Background service

SERVICE_STATUS=0
if [ "$WITH_SERVICE" -eq 1 ] && command -v systemctl >/dev/null 2>&1; then
    if systemctl --user daemon-reload >/dev/null 2>&1 \
        && systemctl --user enable monet-gnome.service >/dev/null 2>&1 \
        && systemctl --user restart monet-gnome.service >/dev/null 2>&1; then
        echo "Enabled and started the background service (monet-gnome.service)"
        SERVICE_STATUS=1
    else
        echo "note: could not enable/start the systemd user service right now." >&2
        echo "      Run: systemctl --user daemon-reload && systemctl --user enable --now monet-gnome.service" >&2
    fi
else
    echo "note: background service not started."
    echo "      Enable it later with: systemctl --user daemon-reload && systemctl --user enable --now monet-gnome.service"
fi

# ---------------------------------------------------------------------------
# Summary

echo
echo "Next steps:"
echo "  Open the control center:  monet-gnome  (or launch \"Monet\" from the app grid)"
if [ "$APPLY_STATUS" -eq 0 ]; then
    echo "  Apply from the CLI:       monet-gnome apply"
fi
echo "  Check status:             monet-gnome status"
if [ "$SERVICE_STATUS" -eq 1 ]; then
    echo "  The background service is running; it re-themes when your wallpaper or dark mode changes."
fi
echo "  GNOME Shell theming installs Monet's own small Shell extension; log out and back in once after the first apply."
echo "  Optional GDM login-screen theming is a switch in Monet's System tab (installing or updating its helper asks for admin approval)."
echo "  'monet-gnome doctor' shows whether Shell, GDM and all other backends are available."

case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *)
        echo
        echo "Note: $BIN_DIR is not on your PATH. Add it to run 'monet-gnome' directly:"
        echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
        ;;
esac
