#!/usr/bin/env bash
# Monet GNOME uninstaller — stops the background service, optionally resets
# the desktop to its original look (including the generated GNOME Shell user
# theme and Monet's Shell extension, optional GDM login theme and User Themes
# settings), and removes installed application files.
set -euo pipefail

APP_ID="io.github.monetgnome.Monet"
DO_RESET="auto"   # auto | yes | no
ASSUME_YES=0
PURGE=0

usage() {
    cat <<'EOF'
Usage: ./uninstall.sh [options]

Stops the Monet background service and removes the installed app, launcher,
icon, desktop entry, AppStream metadata and systemd unit.

Options:
  --reset         Reset the desktop look (remove Monet CSS, the generated
                  GNOME Shell theme and Monet's Shell extension, optional GDM
                  login theme/helper, restore GNOME accent/theme/color-scheme,
                  User Themes name/extension lists and Qt env) before removing
                  files.
  --no-reset      Leave the current theme in place (CSS blocks, Shell theme and backups stay).
  --yes, -y       Don't ask questions; combined with the default it resets.
  --purge         Also delete Monet's config, state and backups.
                  (~/.config/monet-gnome, ~/.local/state/monet-gnome, ~/.cache/monet-gnome)
  -h, --help      Show this help.

Without --reset/--no-reset you are asked whether to restore your original look.
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --reset) DO_RESET="yes" ;;
        --no-reset) DO_RESET="no" ;;
        --yes|-y) ASSUME_YES=1 ;;
        --purge) PURGE=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "error: unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
    shift
done

SOURCE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
INSTALL_DIR="$DATA_HOME/monet-gnome"
BIN_DIR="$HOME/.local/bin"

UNIT_FILE="$CONFIG_HOME/systemd/user/monet-gnome.service"
LOCK_UNIT="monet-gnome.service"

# 1. Stop the background daemon first so it cannot re-apply while we reset.
if command -v systemctl >/dev/null 2>&1; then
    systemctl --user disable --now "$LOCK_UNIT" >/dev/null 2>&1 || true
fi

# 2. Offer to restore the original look.
if [ "$DO_RESET" = "auto" ]; then
    if [ "$ASSUME_YES" -eq 1 ]; then
        DO_RESET="yes"
    elif [ -t 0 ]; then
        read -r -p "Restore your original desktop look and remove Monet theming? [Y/n] " answer || answer=""
        case "$answer" in
            n|N|no|NO|No) DO_RESET="no" ;;
            *) DO_RESET="yes" ;;
        esac
    else
        echo "Non-interactive shell: skipping theme reset (pass --reset to reset, or --no-reset to silence this)."
        DO_RESET="no"
    fi
fi

run_monet() {
    if [ -x "$BIN_DIR/monet-gnome" ]; then
        MONET_GNOME_HOME="$INSTALL_DIR" "$BIN_DIR/monet-gnome" "$@"
    elif [ -x "$SOURCE_DIR/bin/monet-gnome" ]; then
        MONET_GNOME_HOME="$SOURCE_DIR" "$SOURCE_DIR/bin/monet-gnome" "$@"
    else
        return 127
    fi
}

RESET_OK=1
if [ "$DO_RESET" = "yes" ]; then
    echo "Restoring the original desktop look…"
    if ! run_monet reset; then
        RESET_OK=0
        echo "warning: Monet could not complete the reset." >&2
        echo "         Monet CSS blocks or settings may remain; reinstall and run 'monet-gnome reset' if needed." >&2
    fi
fi

# 3. Remove the systemd unit.
rm -f "$UNIT_FILE"
if command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload >/dev/null 2>&1 || true
fi

# 4. Remove installed application files.
rm -rf "$INSTALL_DIR"
rm -f "$BIN_DIR/monet-gnome"
rm -f "$DATA_HOME/applications/$APP_ID.desktop"
rm -f "$DATA_HOME/icons/hicolor/scalable/apps/$APP_ID.svg"
rm -f "$DATA_HOME/metainfo/$APP_ID.metainfo.xml"

if command -v update-desktop-database >/dev/null 2>&1 && [ -d "$DATA_HOME/applications" ]; then
    update-desktop-database "$DATA_HOME/applications" >/dev/null 2>&1 || true
fi

# 4b. Remove the root-owned GDM login-screen helper and its polkit policy
# installed by ./install.sh (or on demand via pkexec).  These live outside
# $HOME, so they are only removed when they actually exist.
GDM_HELPER="/usr/local/libexec/monet-gnome-gdm-helper"
GDM_POLICY="/usr/share/polkit-1/actions/io.github.monetgnome.Monet.gdm-helper.policy"
if [ -e "$GDM_HELPER" ] || [ -e "$GDM_POLICY" ]; then
    if command -v sudo >/dev/null 2>&1; then
        if sudo rm -f "$GDM_HELPER" "$GDM_POLICY"; then
            echo "Removed the root-owned GDM helper and polkit policy."
        else
            echo "warning: could not remove the GDM helper/policy:" >&2
            echo "         sudo rm -f $GDM_HELPER $GDM_POLICY" >&2
        fi
    else
        echo "warning: sudo not found; remove the GDM helper/policy manually:" >&2
        echo "         sudo rm -f $GDM_HELPER $GDM_POLICY" >&2
    fi
fi

# 5. Optional purge of settings, state and backups.
if [ "$PURGE" -eq 1 ]; then
    rm -rf "$CONFIG_HOME/monet-gnome" "$STATE_HOME/monet-gnome" "$CACHE_HOME/monet-gnome"
    echo "Removed Monet settings, state and backups (--purge)."
elif [ "$RESET_OK" -eq 1 ] && [ "$DO_RESET" = "yes" ]; then
    echo "Kept saved settings (and empty state) in:"
    echo "  $CONFIG_HOME/monet-gnome"
    echo "  $STATE_HOME/monet-gnome"
    echo "Run ./uninstall.sh --purge to delete them too."
fi

echo
if [ "$RESET_OK" -eq 1 ] && [ "$DO_RESET" = "yes" ]; then
    echo "Monet GNOME was uninstalled and your original look was restored."
else
    echo "Monet GNOME was uninstalled."
    if [ "$DO_RESET" = "no" ] && [ "$PURGE" -eq 0 ]; then
        echo "Monet's CSS blocks, generated GNOME Shell theme, optional GDM login theme and GSettings"
        echo "may still be active until you reinstall and run 'monet-gnome reset', or remove the"
        echo "monet-gnome blocks/theme manually."
    elif [ "$DO_RESET" = "no" ]; then
        echo "Monet's CSS blocks, generated GNOME Shell theme, optional GDM login theme and GSettings"
        echo "may still be active; its state directory was purged, so reinstall to reset cleanly."
    fi
fi
echo "You can close and reopen running apps to pick up any restored GTK/Qt settings."
