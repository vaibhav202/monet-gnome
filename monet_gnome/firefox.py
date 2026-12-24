"""Firefox theming from Monet's canonical ThemeDocument.

Pywalfox is the preferred backend when it is set up (extension installed in a
profile plus its native-messaging host): Monet writes a wal-format
``colors.json`` for the current mode and runs ``pywalfox dark|light`` and
``pywalfox update`` so the extension re-themes through Firefox's official
Theme API.  Without Pywalfox, Firefox loads user CSS from each profile's
``chrome`` directory once
``toolkit.legacyUserProfileCustomizations.stylesheets`` is enabled in
``user.js``; Monet writes two generated stylesheets per profile (browser
chrome and the native new-tab/home page), prepends marked ``@import`` blocks to
``userChrome.css`` and ``userContent.css``, and appends a marked ``user_pref``
block to ``user.js``.

The stylesheets define private ``--monet-*`` tokens in light/dark ``:root``
blocks and map Firefox's modern design tokens onto them, so the whole toolbox,
tabs, panels, menus, sidebar, URL bar, status panel and new-tab page follow
the palette.  User-origin ``!important`` declarations beat Firefox's
author-origin rules, which is what makes the mapping reliable; where Firefox
redeclares tokens on individual elements (popups, the sidebar, the search
handoff component) the tokens are redeclared on those elements directly.
Firefox does not expose a stable theme API, so this stays best-effort.
"""

from __future__ import annotations

import configparser
import json
import os
import shutil
import subprocess
from pathlib import Path

from . import paths
from .state import State
from .theme_document import TERMINAL_ANSI_TOKENS, ModeTheme, ThemeDocument
from .util import atomic_write, read_text

CHROME_STYLESHEET = "monet-theme.css"
NEWTAB_STYLESHEET = "monet-newtab.css"
CSS_START = "/* >>> Monet GNOME >>> */"
CSS_END = "/* <<< Monet GNOME <<< */"
JS_START = "// >>> Monet GNOME >>>"
JS_END = "// <<< Monet GNOME <<<"
STATE_MARKER_PREFIX = "firefox.marker:"
PREF_LINE = (
    'user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);'
)
PYWALFOX_EXTENSION_ID = "pywalfox@frewacom.org"


def _home() -> Path:
    return Path.home()


def profile_bases() -> list[Path]:
    home = _home()
    return [
        paths.CONFIG_HOME / "mozilla" / "firefox",
        home / ".mozilla" / "firefox",
        home / ".var" / "app" / "org.mozilla.firefox" / ".mozilla" / "firefox",
        home / "snap" / "firefox" / "common" / ".mozilla" / "firefox",
    ]


def profiles() -> list[Path]:
    """Discover Firefox profile directories from native/Flatpak/Snap roots."""
    found: list[Path] = []
    seen: set[str] = set()
    for base in profile_bases():
        ini = base / "profiles.ini"
        text = read_text(ini) if ini.is_file() else None
        if not text:
            continue
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            parser.read_string(text)
        except configparser.Error:
            continue
        for section in parser.sections():
            if not (section.startswith("Profile") or section.startswith("Install")):
                continue
            for option in ("Path", "Default"):
                value = parser.get(section, option, fallback="").strip()
                if not value:
                    continue
                candidate = Path(value).expanduser()
                if not candidate.is_absolute():
                    candidate = base / candidate
                key = str(candidate)
                if candidate.is_dir() and key not in seen:
                    seen.add(key)
                    found.append(candidate)
    return found


def available() -> tuple[bool, str]:
    binaries = [
        shutil.which("firefox"),
        shutil.which("firefox-esr"),
    ]
    if any(binaries) or any(base.is_dir() for base in profile_bases()):
        return True, "Native Firefox userChrome/userContent CSS and new-tab theming"
    return False, "Firefox is not installed"


def wal_colors_path() -> Path:
    """The wal cache file the Pywalfox native host reads."""
    return paths.CACHE_HOME / "wal" / "colors.json"


def has_state(state: State) -> bool:
    if str(wal_colors_path()) in state.data.get("files", {}):
        return True
    if any(
        Path(key).name in (CHROME_STYLESHEET, NEWTAB_STYLESHEET)
        for key in state.data.get("files", {})
    ):
        return True
    return any(
        key.startswith(STATE_MARKER_PREFIX)
        for key in state.data.get("original", {})
    )


# ---------------------------------------------------------------------------
# Stylesheet rendering


def _decls(variables: dict[str, str], indent: str = "  ") -> str:
    return "\n".join(
        f"{indent}{name}: {value} !important;" for name, value in variables.items()
    )


def _rule(
    selector: str, declarations: dict[str, str], indent: str = ""
) -> list[str]:
    body = _decls(declarations, f"{indent}  ")
    return [f"{indent}{selector} {{", body, f"{indent}}}"]


def _on_surface_layer(percent: int) -> str:
    return f"color-mix(in srgb, var(--monet-on-surface) {percent}%, transparent)"


def _outline_layer(percent: int) -> str:
    return f"color-mix(in srgb, var(--monet-outline-variant) {percent}%, transparent)"


def _monet_tokens(theme: ModeTheme, *, dark: bool) -> dict[str, str]:
    ui = theme.ui
    tokens = {
        f"--monet-{name.replace('_', '-')}": value.lower()
        for name, value in ui.items()
    }
    if dark:
        tokens["--monet-active-tab"] = ui["surface_high"].lower()
        tokens["--monet-field"] = ui["surface_container"].lower()
        tokens["--monet-field-focus"] = ui["surface_high"].lower()
    else:
        tokens["--monet-active-tab"] = ui["surface_lowest"].lower()
        tokens["--monet-field"] = ui["surface_lowest"].lower()
        tokens["--monet-field-focus"] = ui["surface_lowest"].lower()
    return tokens


def _button_tokens() -> dict[str, str]:
    """Map Firefox's generated button token matrix onto palette roles."""
    surface = "var(--monet-surface)"
    surface_low = "var(--monet-surface-low)"
    surface_container = "var(--monet-surface-container)"
    surface_high = "var(--monet-surface-high)"
    surface_highest = "var(--monet-surface-highest)"
    accent = "var(--monet-accent)"
    accent_container = "var(--monet-accent-container)"
    error = "var(--monet-error)"
    on_surface = "var(--monet-on-surface)"
    on_accent = "var(--monet-on-accent)"
    on_error = "var(--monet-on-error)"
    disabled_bg = f"color-mix(in srgb, {on_surface} 10%, {surface})"
    disabled_text = f"color-mix(in srgb, {on_surface} 40%, transparent)"

    kinds = ("", "-primary", "-destructive", "-ghost", "-menu", "-muted", "-toolbar")
    states = ("", "-hover", "-active", "-selected", "-disabled")
    background = {
        "": {
            "": surface_container,
            "-hover": surface_high,
            "-active": surface_highest,
            "-selected": accent_container,
            "-disabled": disabled_bg,
        },
        "-primary": {
            "": accent,
            "-hover": accent,
            "-active": accent,
            "-selected": accent,
            "-disabled": disabled_bg,
        },
        "-destructive": {
            "": error,
            "-hover": error,
            "-active": error,
            "-selected": error,
            "-disabled": disabled_bg,
        },
        "-ghost": {
            "": _on_surface_layer(8),
            "-hover": _on_surface_layer(12),
            "-active": _on_surface_layer(16),
            "-selected": _on_surface_layer(16),
            "-disabled": "transparent",
        },
        "-menu": {
            "": "transparent",
            "-hover": _on_surface_layer(10),
            "-active": _on_surface_layer(14),
            "-selected": f"color-mix(in srgb, {accent} 15%, transparent)",
            "-disabled": "transparent",
        },
        "-muted": {
            "": _on_surface_layer(10),
            "-hover": _on_surface_layer(14),
            "-active": _on_surface_layer(18),
            "-selected": _on_surface_layer(18),
            "-disabled": "transparent",
        },
        "-toolbar": {
            "": "transparent",
            "-hover": _on_surface_layer(8),
            "-active": _on_surface_layer(12),
            "-selected": _on_surface_layer(12),
            "-disabled": "transparent",
        },
    }
    text = {
        "": on_surface,
        "-primary": on_accent,
        "-destructive": on_error,
        "-ghost": on_surface,
        "-menu": on_surface,
        "-muted": on_surface,
        "-toolbar": on_surface,
    }
    # Firefox's foundation button borders are transparent in every state;
    # a solid border here boxes every button on screen.
    border = {
        "": {state: "transparent" for state in states},
        "-primary": {state: "transparent" for state in states},
        "-destructive": {state: "transparent" for state in states},
        "-ghost": {state: "transparent" for state in states},
        "-menu": {state: "transparent" for state in states},
        "-muted": {state: "transparent" for state in states},
        "-toolbar": {state: "transparent" for state in states},
    }
    tokens: dict[str, str] = {}
    for kind in kinds:
        for state in states:
            tokens[f"--button-background-color{kind}{state}"] = background[kind][state]
            tokens[f"--button-text-color{kind}{state}"] = (
                disabled_text if state == "-disabled" else text[kind]
            )
            tokens[f"--button-border-color{kind}{state}"] = border[kind][state]
    tokens.update(
        {
            "--button-icon-fill": on_surface,
            "--button-icon-stroke": on_surface,
            "--button-badge-background-color": accent,
            "--button-attention-dot-color": accent,
        }
    )
    return tokens


def _token_map() -> dict[str, str]:
    """Map Firefox's modern design tokens onto the ``--monet-*`` tokens.

    The mapping is mode-agnostic: every value references ``--monet-*``
    variables, which the light/dark ``:root`` blocks define per scheme.
    """
    surface_low = "var(--monet-surface-low)"
    surface = "var(--monet-surface)"
    surface_container = "var(--monet-surface-container)"
    on_surface = "var(--monet-on-surface)"
    on_surface_variant = "var(--monet-on-surface-variant)"
    outline = "var(--monet-outline)"
    outline_variant = "var(--monet-outline-variant)"
    accent = "var(--monet-accent)"
    accent_container = "var(--monet-accent-container)"
    on_accent = "var(--monet-on-accent)"
    on_accent_container = "var(--monet-on-accent-container)"
    error = "var(--monet-error)"
    error_container = "var(--monet-error-container)"
    scrim = "var(--monet-scrim)"
    card_box_shadow = f"0 1px 4px color-mix(in srgb, {scrim} 20%, transparent)"

    tokens: dict[str, str] = {
        # Legacy lightweight-theme tokens still used by older selectors.
        "--lwt-accent-color": surface_low,
        "--lwt-text-color": on_surface,
        "--toolbar-bgcolor": surface_low,
        "--toolbar-color": on_surface,
        "--lwt-tab-text": on_surface,
        "--tab-loading-fill": accent,
        "--tab-selected-bgcolor": "var(--monet-active-tab)",
        "--tab-selected-textcolor": on_surface,
        "--tab-selected-outline-color": accent,
        "--arrowpanel-background": surface_container,
        "--arrowpanel-color": on_surface,
        "--arrowpanel-border-color": outline_variant,
        "--panel-background": surface_container,
        "--panel-color": on_surface,
        "--panel-separator-color": _outline_layer(60),
        "--toolbarseparator-color": outline_variant,
        "--tabs-border-color": outline_variant,
        # Toolbox, toolbars and the content separator.
        "--toolbox-background-color": surface_low,
        "--toolbox-background-color-inactive": "var(--monet-surface-dim)",
        "--toolbox-background-image": "none",
        "--toolbox-text-color": on_surface,
        "--toolbox-text-color-current": on_surface,
        "--toolbox-text-color-inactive": on_surface_variant,
        "--toolbar-background-color": surface_low,
        "--toolbar-text-color": on_surface,
        "--chrome-content-separator-color": outline_variant,
        "--tabpanel-background-color": surface,
        "--content-area-shadow": card_box_shadow,
        "--tabs-navbar-separator-color": outline_variant,
        "--tabs-navbar-separator-style": "solid",
        # Toolbar buttons.
        "--toolbarbutton-background-color": "transparent",
        "--toolbarbutton-background-color-hover": _on_surface_layer(8),
        "--toolbarbutton-background-color-active": _on_surface_layer(14),
        "--toolbarbutton-background-color-disabled": "transparent",
        "--toolbarbutton-icon-fill": on_surface,
        "--toolbarbutton-icon-fill-hover": on_surface,
        "--toolbarbutton-icon-fill-active": on_surface,
        "--toolbarbutton-icon-fill-disabled": _on_surface_layer(40),
        "--toolbarbutton-icon-fill-attention": accent,
        "--toolbarbutton-icon-fill-attention-text": on_accent,
        "--toolbarbutton-icon-fill-attention-text-light": on_accent,
        "--toolbarbutton-icon-fill-attention-text-dark": on_accent,
        # Foundation defaults are transparent; solid values outline the icon
        # stack on hover/active/open, boxing every toolbar button.
        "--toolbarbutton-outline-color": "transparent",
        "--toolbarbutton-outline-color-hover": "transparent",
        "--toolbarbutton-outline-color-active": "transparent",
        "--toolbarbutton-outline-color-selected": "transparent",
        "--toolbarbutton-outline-color-disabled": "transparent",
        # Toolbar text fields (URL bar and search bar).
        "--toolbar-field-background-color": "var(--monet-field)",
        "--toolbar-field-background-color-focus": "var(--monet-field-focus)",
        "--toolbar-field-color": on_surface,
        "--toolbar-field-color-focus": on_surface,
        "--toolbar-field-text-color": on_surface,
        "--toolbar-field-text-color-focus": on_surface,
        "--toolbar-field-border-color": outline_variant,
        # Tabs.
        "--tab-background-color": "transparent",
        "--tab-background-color-hover": _on_surface_layer(8),
        "--tab-background-color-selected": "var(--monet-active-tab)",
        "--tab-border-color": "transparent",
        "--tab-border-color-hover": "transparent",
        "--tab-border-color-selected": "transparent",
        "--tab-border-color-accent": accent,
        "--tab-border-color-selected-leading": accent,
        "--tab-border-color-selected-trailing": accent,
        "--tab-box-shadow-selected": "none",
        "--tab-text-color": on_surface_variant,
        "--tab-text-color-hover": on_surface,
        "--tab-text-color-selected": on_surface,
        "--tab-attention-dot-color": accent,
        "--tab-icon-fill-loading": accent,
        "--tab-close-button-border-color": "transparent",
        "--tab-close-button-border-color-hover": _on_surface_layer(10),
        "--tab-close-button-border-color-active": _on_surface_layer(14),
        # URL bar and its results view.
        "--urlbar-background-color": "var(--monet-field)",
        "--urlbar-background-color-focus": "var(--monet-field-focus)",
        "--urlbar-box-background-color": "var(--monet-field)",
        "--urlbar-box-background-color-hover": _on_surface_layer(10),
        "--urlbar-box-background-color-active": _on_surface_layer(14),
        "--urlbar-box-background-color-focus": "var(--monet-field-focus)",
        "--urlbar-box-text-color": on_surface,
        "--urlbar-box-text-color-hover": on_surface,
        "--urlbar-box-text-color-active": on_surface,
        "--urlbar-box-text-color-focus": on_surface,
        "--urlbarview-background-color-hover": _on_surface_layer(8),
        "--urlbarview-background-color-selected": accent_container,
        "--urlbarview-text-color-hover": on_surface,
        "--urlbarview-text-color-selected": on_accent_container,
        "--urlbarview-text-color-secondary": on_surface_variant,
        "--urlbarview-text-color-action": accent,
        "--urlbarview-separator-color": outline_variant,
        "--urlbarview-action-button-background-color": _on_surface_layer(8),
        "--urlbarview-action-button-background-color-hover": _on_surface_layer(12),
        "--urlbarview-result-button-hover-background-color": _on_surface_layer(10),
        # Panels, popups and dialogs.
        "--panel-background-color": surface_container,
        "--panel-text-color": on_surface,
        "--panel-border-color": outline_variant,
        "--panel-footer-background-color": _on_surface_layer(6),
        "--panel-footer-text-color": on_surface,
        "--panel-box-shadow": (
            "0 0 var(--panel-box-shadow-margin) "
            f"color-mix(in srgb, {scrim} 30%, transparent)"
        ),
        "--popup-background-color": surface_container,
        "--popup-border-color": outline_variant,
        "--dialog-background-color": surface_container,
        "--dialog-border-color": outline_variant,
        "--info-bar-border-color": outline_variant,
        # Cards and tables.
        "--card-background-color": surface_low,
        "--card-border-color": outline_variant,
        "--card-box-shadow": card_box_shadow,
        "--card-focus-outline": f"2px solid {accent}",
        "--card-header-background-color": surface_container,
        "--card-header-background-color-hover": "var(--monet-surface-high)",
        "--card-header-background-color-active": "var(--monet-surface-highest)",
        "--card-header-text-color": on_surface,
        "--card-header-text-color-hover": on_surface,
        "--card-header-text-color-active": on_surface,
        "--card-header-border-color": outline_variant,
        "--card-header-border-color-hover": outline,
        "--card-header-border-color-active": outline,
        "--table-background-color": surface_low,
        "--table-border-color": outline_variant,
        "--table-header-background-color": surface_container,
        "--table-header-text-color": on_surface,
        "--table-row-background-color": surface_low,
        "--table-row-background-color-alternate": (
            f"color-mix(in srgb, {on_surface} 4%, {surface_low})"
        ),
        # Sidebar.
        "--sidebar-background-color": surface_low,
        "--sidebar-text-color": on_surface,
        "--sidebar-border-color": outline_variant,
        # Text, background, border, accent, icon, link and input tokens.
        "--text-color": on_surface,
        "--text-color-deemphasized": on_surface_variant,
        "--text-color-disabled": _on_surface_layer(40),
        "--text-color-error": error,
        "--text-color-list-item-hover": on_surface,
        "--text-color-accent-primary-selected": on_accent,
        "--background-color-canvas": "var(--monet-background)",
        "--background-color-box": surface_low,
        "--background-color-box-info": "var(--monet-secondary-container)",
        "--background-color-critical": error_container,
        "--background-color-information": "var(--monet-tertiary-container)",
        "--background-color-success": "var(--monet-success-container)",
        "--background-color-warning": "var(--monet-warning-container)",
        "--background-color-list-item-hover": _on_surface_layer(8),
        "--background-color-overlay": f"color-mix(in srgb, {scrim} 50%, transparent)",
        "--border-color": outline_variant,
        "--border-color-deemphasized": _outline_layer(50),
        "--border-color-error": error,
        "--border-color-interactive": outline,
        "--border-color-interactive-hover": on_surface_variant,
        "--border-color-interactive-active": on_surface,
        "--border-color-interactive-disabled": _on_surface_layer(25),
        "--border-color-selected": accent,
        "--color-accent-primary": accent,
        "--color-accent-primary-hover": accent,
        "--color-accent-primary-active": accent,
        "--color-accent-primary-selected": accent_container,
        "--color-accent-attention": accent,
        "--focus-outline-color": accent,
        "--icon-color": on_surface,
        "--icon-color-critical": error,
        "--icon-color-information": accent,
        "--icon-color-success": "var(--monet-success)",
        "--icon-color-warning": "var(--monet-warning)",
        "--icon-color-accent-primary-desaturated": on_surface_variant,
        "--link-color": "var(--monet-link)",
        "--link-color-hover": "var(--monet-link)",
        "--link-color-active": "var(--monet-link)",
        "--link-color-visited": "var(--monet-link)",
        "--input-background-color": "var(--monet-surface-highest)",
        "--input-background-color-disabled": (
            f"color-mix(in srgb, {on_surface} 12%, {surface})"
        ),
        "--input-border-color": outline,
        "--input-border-color-disabled": _on_surface_layer(25),
        "--input-text-color": on_surface,
        "--input-text-color-disabled": _on_surface_layer(40),
    }
    tokens.update(_button_tokens())
    return tokens


def _chrome_rules() -> list[list[str]]:
    return [
        _rule(
            "#navigator-toolbox",
            {
                "background-color": "var(--monet-surface-low)",
                "background-image": "none",
                "color": "var(--monet-on-surface)",
                "border-bottom-color": "var(--monet-outline-variant)",
            },
        ),
        _rule(
            "#nav-bar, #PersonalToolbar, #TabsToolbar, "
            ".browser-toolbar:not(.browser-titlebar)",
            {
                "background-color": "var(--monet-surface-low)",
                "color": "var(--monet-on-surface)",
            },
        ),
        # Only the active tab is filled; inactive tabs stay transparent.
        _rule(
            ".tabbrowser-tab:is([selected], [multiselected]) .tab-background",
            {
                "background-color": "var(--monet-active-tab)",
                "background-image": "none",
            },
        ),
        _rule(
            ".tabbrowser-tab:not([selected]):not([multiselected]):not(:hover) "
            ".tab-background",
            {
                "background-color": "transparent",
                "background-image": "none",
            },
        ),
        _rule(".tabbrowser-tab .tab-content", {"color-scheme": "light dark"}),
        # Content area.  Private windows keep their built-in backdrop.
        _rule(
            ":root:not([privatebrowsingmode]) #browser, "
            ":root:not([privatebrowsingmode]) .browserContainer, "
            ":root:not([privatebrowsingmode]) #tabbrowser-tabpanels",
            {"background-color": "var(--monet-surface)"},
        ),
        _rule(
            "#statuspanel-label",
            {
                "background-color": "var(--monet-surface-container)",
                "color": "var(--monet-on-surface)",
                "border-color": "var(--monet-outline-variant)",
            },
        ),
        # URL bar and search bar fields; the open results view shares the
        # focused field color so the dropdown reads as one surface.
        _rule(
            ".urlbar-background, #searchbar, .searchbar-textbox",
            {
                "background-color": "var(--monet-field)",
                "color": "var(--monet-on-surface)",
                "border-color": "var(--monet-outline-variant)",
            },
        ),
        _rule(
            "#urlbar:focus-within .urlbar-background, "
            "#urlbar[focused] .urlbar-background, "
            "#urlbar[open] .urlbar-background, "
            ".urlbarView-background",
            {
                "background-color": "var(--monet-field-focus)",
                "border-color": "var(--monet-accent)",
            },
        ),
        _rule(
            "#PopupSearchAutoComplete",
            {
                "--panel-background-color": "var(--monet-field)",
                "--panel-border-color": "var(--monet-outline-variant)",
            },
        ),
        _rule(
            "#PopupAutoComplete richlistitem[selected], "
            "#PopupAutoComplete richlistitem:hover",
            {
                "background-color": (
                    "color-mix(in srgb, var(--monet-accent) 15%, transparent)"
                ),
                "color": "var(--monet-on-surface)",
            },
        ),
        # Popups redeclare panel tokens on themselves, so redeclare them on
        # the popup elements rather than only on :root.
        _rule(
            "menupopup, panel",
            {
                "--panel-background-color": "var(--monet-surface-container)",
                "--panel-text-color": "var(--monet-on-surface)",
                "--panel-border-color": "var(--monet-outline-variant)",
                "--panel-separator-color": _outline_layer(60),
                "--panel-footer-background-color": _on_surface_layer(6),
                "--popup-background-color": "var(--monet-surface-container)",
                "--popup-border-color": "var(--monet-outline-variant)",
                "color-scheme": "light dark",
            },
        ),
        # Paint only ::part(content): a background on the menupopup element
        # itself shows through square behind the part's rounded corners.
        _rule(
            "menupopup::part(content), panel::part(content)",
            {
                "background-color": "var(--monet-surface-container)",
                "color": "var(--monet-on-surface)",
                "border-color": "var(--monet-outline-variant)",
                "box-shadow": (
                    "0 0 4px color-mix(in srgb, var(--monet-scrim) 30%, "
                    "transparent)"
                ),
            },
        ),
        _rule(
            "menu:not([disabled]), menuitem:not([disabled])",
            {"color": "var(--monet-on-surface)"},
        ),
        # GTK-style hover rows: accent track with on-accent text.
        _rule(
            "menu[_moz-menuactive]:not([disabled]), "
            "menuitem[_moz-menuactive]:not([disabled])",
            {
                "background-color": "var(--monet-accent)",
                "color": "var(--monet-on-accent)",
            },
        ),
        _rule(
            "#sidebar-box, #sidebar-container, #sidebar-main, #sidebar, "
            "#sidebar-header",
            {
                "background-color": "var(--monet-surface-low)",
                "color": "var(--monet-on-surface)",
                "border-color": "var(--monet-outline-variant)",
                "--sidebar-background-color": "var(--monet-surface-low)",
                "--sidebar-text-color": "var(--monet-on-surface)",
                "--sidebar-border-color": "var(--monet-outline-variant)",
            },
        ),
    ]


def _newtab_token_map() -> dict[str, str]:
    return {
        "--newtab-background-color": "var(--monet-background)",
        "--newtab-background-color-secondary": "var(--monet-surface-container)",
        "--newtab-background-card": "var(--monet-surface-low)",
        "--newtab-layout-panel-background": "var(--monet-surface-container)",
        "--newtab-text-primary-color": "var(--monet-on-surface)",
        "--newtab-text-secondary-color": "var(--monet-on-surface-variant)",
        "--newtab-text-secondary-text": "var(--monet-on-surface-variant)",
        "--newtab-contextual-text-primary-color": "var(--monet-on-surface)",
        "--newtab-contextual-text-secondary-color": (
            "var(--monet-on-surface-variant)"
        ),
        "--newtab-text-topic-label-color": "var(--monet-tertiary)",
        "--newtab-icon-primary-color": "var(--monet-on-surface)",
        "--newtab-icon-secondary-color": "var(--monet-on-surface-variant)",
        "--newtab-wordmark-color": "var(--monet-on-surface)",
        "--newtab-element-hover-color": _on_surface_layer(8),
        "--newtab-element-active-color": _on_surface_layer(14),
        "--newtab-button-active-background": _on_surface_layer(14),
        "--newtab-element-secondary-color": "var(--monet-secondary-container)",
        "--newtab-element-secondary-hover-color": (
            "color-mix(in srgb, var(--monet-secondary) 25%, "
            "var(--monet-secondary-container))"
        ),
        "--newtab-element-secondary-active-color": (
            "color-mix(in srgb, var(--monet-secondary) 40%, "
            "var(--monet-secondary-container))"
        ),
        "--newtab-primary-action-background": "var(--monet-accent)",
        "--newtab-primary-action-background-dimmed": (
            "color-mix(in srgb, var(--monet-accent) 25%, transparent)"
        ),
        "--newtab-primary-action-text-color": "var(--monet-on-accent)",
        "--newtab-primary-element-text-color": "var(--monet-on-accent)",
        "--newtab-primary-element-hover-background-color": "var(--monet-accent)",
        "--newtab-primary-element-active-background-color": "var(--monet-accent)",
        "--newtab-border-color": "var(--monet-outline-variant)",
        "--newtab-card-background-color": "var(--monet-surface-low)",
        "--newtab-card-hover-background-color": "var(--monet-surface-high)",
        "--newtab-search-border-color": "var(--monet-outline-variant)",
        "--newtab-search-background-color": "var(--monet-field)",
        "--newtab-search-text-color": "var(--monet-on-surface)",
        "--newtab-search-icon-color": "var(--monet-on-surface-variant)",
        "--newtab-search-dropdown-color": "var(--monet-surface-low)",
        "--newtab-search-dropdown-header-color": "var(--monet-surface-container)",
        "--newtab-inner-box-shadow-color": (
            "color-mix(in srgb, var(--monet-shadow) 40%, transparent)"
        ),
    }


def _newtab_rules() -> list[list[str]]:
    return [
        # Flat palette background; Firefox's gradient/wallpaper layers stay off.
        _rule(
            "body",
            {
                "background-color": "var(--monet-background)",
                "background-image": "none",
                "color": "var(--monet-on-surface)",
            },
            indent="  ",
        ),
        # The search handoff component declares its tokens on the element, so
        # redeclare them on the host as well as painting it directly.
        _rule(
            ".search-wrapper content-search-handoff-ui",
            {
                "background-color": "var(--monet-field)",
                "color": "var(--monet-on-surface)",
                "border-color": "var(--monet-outline-variant)",
                "--content-search-handoff-ui-background-color": "var(--monet-field)",
                "--content-search-handoff-ui-color": "var(--monet-on-surface)",
                "--content-search-handoff-ui-fill": (
                    "var(--monet-on-surface-variant)"
                ),
                "--content-search-handoff-ui-caret-color": (
                    "var(--monet-on-surface)"
                ),
                "--content-search-handoff-ui-fakefocus-border-color": (
                    "var(--monet-accent)"
                ),
                "--content-search-handoff-ui-fakefocus-box-shadow-inner": (
                    "color-mix(in srgb, var(--monet-accent) 25%, transparent)"
                ),
                "--content-search-handoff-ui-fakefocus-box-shadow-outer": (
                    "transparent"
                ),
            },
            indent="  ",
        ),
        _rule(
            ".search-wrapper input",
            {
                "color": "var(--monet-on-surface)",
                "caret-color": "var(--monet-accent)",
            },
            indent="  ",
        ),
        _rule(
            ".search-inner-wrapper moz-urlbar",
            {
                "--urlbar-background-color": "var(--monet-field)",
                "--urlbar-background-color-focus": "var(--monet-field-focus)",
            },
            indent="  ",
        ),
        _rule(
            ".top-site-outer .tile",
            {
                "background-color": "var(--monet-surface-low)",
                "border-color": "var(--monet-outline-variant)",
            },
            indent="  ",
        ),
        _rule(
            ".context-menu",
            {
                "background-color": "var(--monet-surface-container)",
                "color": "var(--monet-on-surface)",
            },
            indent="  ",
        ),
        _rule(
            ".customize-menu",
            {
                "background-color": "var(--monet-surface-container)",
                "color": "var(--monet-on-surface)",
            },
            indent="  ",
        ),
        _rule(
            ".prefs-button button, .personalize-button",
            {"color": "var(--monet-on-surface)"},
            indent="  ",
        ),
        _rule(
            "moz-card",
            {
                "background-color": "var(--monet-surface-low)",
                "color": "var(--monet-on-surface)",
                "border-color": "var(--monet-outline-variant)",
                "--card-background-color": "var(--monet-surface-low)",
                "--card-border-color": "var(--monet-outline-variant)",
            },
            indent="  ",
        ),
    ]


def _root_decls(
    theme: ModeTheme,
    *,
    dark: bool,
    indent: str,
    extra: dict[str, str] | None = None,
) -> str:
    variables = _monet_tokens(theme, dark=dark)
    variables.update(_token_map())
    if extra:
        variables.update(extra)
    variables["color-scheme"] = "dark" if dark else "light"
    return _decls(variables, indent)


def render_user_chrome(document: ThemeDocument) -> str:
    light = _root_decls(document.light, dark=False, indent="  ")
    dark = _root_decls(document.dark, dark=True, indent="    ")
    lines = [
        "/* Generated by Monet GNOME. Firefox browser chrome colors (best-effort). */",
        "/* User-origin !important rules win over Firefox's author styles. */",
        ":root {",
        light,
        "}",
        "",
        "@media (prefers-color-scheme: dark) {",
        "  :root {",
        dark,
        "  }",
        "}",
        "",
    ]
    for rule in _chrome_rules():
        lines.extend(rule)
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def render_user_content(document: ThemeDocument) -> str:
    light = _root_decls(
        document.light, dark=False, indent="  ", extra=_newtab_token_map()
    )
    dark = _root_decls(
        document.dark, dark=True, indent="    ", extra=_newtab_token_map()
    )
    dark_attr = _root_decls(
        document.dark, dark=True, indent="  ", extra=_newtab_token_map()
    )
    lines = [
        "/* Generated by Monet GNOME. Firefox new-tab and home page colors (best-effort). */",
        '@-moz-document url-prefix("about:newtab"), url-prefix("about:home") {',
        "  :root {",
        light,
        "  }",
        "",
        "  @media (prefers-color-scheme: dark) {",
        "    :root {",
        dark,
        "    }",
        "  }",
        "",
        "  :root[lwt-newtab-brighttext] {",
        dark_attr,
        "  }",
        "",
    ]
    for rule in _newtab_rules():
        lines.extend(rule)
        lines.append("")
    lines.append("}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Pywalfox backend


def render_wal_colors(document: ThemeDocument, mode: str = "dark") -> str:
    """wal-format ``colors.json`` payload for the Pywalfox native host.

    The host hands the extension the ``colors`` dict values in file order,
    and the extension's dark/light templates read disjoint index sets from
    the same list (dark: background = color0, accent = color10, secondary
    accent = color13, text = color15; light: text = color0, accent =
    color3, secondary accent = color5, background derived from color7).
    Both palettes are therefore written into one file — color0 is the dark
    background, which doubles as dark text for the light template — so the
    theme resolves correctly whichever template the extension applies,
    including its time-based Auto mode. Remaining indices keep the dark
    terminal-ANSI layout. ``special`` follows the current system mode.
    """
    light, dark = document.light, document.dark
    lui, dui = light.ui, dark.ui
    colors = {
        f"color{index}": dark.terminal[token].lower()
        for index, token in enumerate(TERMINAL_ANSI_TOKENS)
    }
    colors["color0"] = dui["background"].lower()
    colors["color3"] = lui["accent"].lower()
    colors["color5"] = lui["tertiary"].lower()
    colors["color7"] = lui["surface"].lower()
    colors["color10"] = dui["accent"].lower()
    colors["color13"] = dui["tertiary"].lower()
    colors["color15"] = dui["on_surface"].lower()
    current = document.mode(mode)
    payload = {
        "wallpaper": "",
        "alpha": "100",
        "special": {
            "background": current.ui["background"].lower(),
            "foreground": current.ui["foreground"].lower(),
            "cursor": current.terminal["cursor"].lower(),
        },
        "colors": colors,
    }
    return json.dumps(payload, indent=2) + "\n"


def _manifest_paths() -> tuple[Path, ...]:
    home = _home()
    return (
        home / ".mozilla" / "native-messaging-hosts" / "pywalfox.json",
        paths.CONFIG_HOME / "mozilla" / "native-messaging-hosts" / "pywalfox.json",
        Path("/usr/lib/mozilla/native-messaging-hosts/pywalfox.json"),
    )


def _extension_installed(profile: Path) -> bool:
    ext_dir = profile / "extensions"
    if (ext_dir / f"{PYWALFOX_EXTENSION_ID}.xpi").is_file():
        return True
    if (ext_dir / PYWALFOX_EXTENSION_ID).is_dir():
        return True
    return PYWALFOX_EXTENSION_ID in (read_text(profile / "extensions.json") or "")


def _run(command: list[str], timeout: int = 20) -> bool:
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _pywalfox_cli(found: list[Path], *, install: bool) -> str | None:
    """Return the pywalfox CLI path when the Pywalfox backend is usable.

    Usable means the extension is installed in at least one discovered
    profile and the native-messaging host manifest is registered.  With
    ``install`` the host registration is created via ``pywalfox install``
    (the documented one-time setup step) when the CLI is present.
    """
    cli = shutil.which("pywalfox")
    if not cli:
        # pipx and pip --user put entry points here; a service PATH may
        # not include ~/.local/bin.
        candidate = _home() / ".local" / "bin" / "pywalfox"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            cli = str(candidate)
    if not cli or not any(_extension_installed(profile) for profile in found):
        return None
    if any(path.is_file() for path in _manifest_paths()):
        return cli
    if not install or not found:
        return None
    command = [cli, "install"]
    home = _home()
    known_bases = {
        home / ".mozilla" / "firefox",
        paths.CONFIG_HOME / "mozilla" / "firefox",
    }
    base = found[0].parent
    if base not in known_bases:
        command += ["--profile-path", str(base)]
    if _run(command, timeout=30) and any(
        path.is_file() for path in _manifest_paths()
    ):
        return cli
    return None


def _strip_monet_css(found: list[Path], state: State) -> None:
    """Remove previously applied Monet CSS when switching to Pywalfox."""
    for profile in found:
        chrome_dir = profile / "chrome"
        for name in (CHROME_STYLESHEET, NEWTAB_STYLESHEET):
            path = chrome_dir / name
            if str(path) in state.data.get("files", {}):
                state.restore_file(path)
            elif path.is_file():
                path.unlink()
        for path in (
            chrome_dir / "userChrome.css",
            chrome_dir / "userContent.css",
            profile / "user.js",
        ):
            key = f"{STATE_MARKER_PREFIX}{path}"
            record = state.data["original"].get(key)
            if not isinstance(record, dict):
                continue
            existing = read_text(path)
            if existing is None:
                state.data["original"].pop(key, None)
                continue
            if path.name == "user.js":
                updated, _ = _remove_block(existing, JS_START, JS_END)
            else:
                updated, _ = _remove_block(existing, CSS_START, CSS_END)
            if record.get("created") and not updated.strip():
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
            elif updated != existing:
                atomic_write(path, updated, mode=0o644)
            state.data["original"].pop(key, None)


def _apply_pywalfox(
    document: ThemeDocument,
    state: State,
    found: list[Path],
    cli: str,
    mode: str,
    warnings: list[str],
) -> bool:
    path = wal_colors_path()
    state.backup_file(path)
    atomic_write(path, render_wal_colors(document, mode), mode=0o644)
    if not _run([cli, mode]) or not _run([cli, "update"]):
        warnings.append(
            "Pywalfox did not accept the Monet palette; "
            "falling back to Firefox CSS theming"
        )
        state.restore_file(path)
        return False
    _strip_monet_css(found, state)
    return True


# ---------------------------------------------------------------------------
# Marker blocks


def _block_span(text: str, start: str, end: str) -> tuple[int, int] | None:
    first = text.find(start)
    if first < 0:
        return None
    last = text.find(end, first + len(start))
    if last < 0:
        return None
    return first, last + len(end)


def _remove_block(text: str, start: str, end: str) -> tuple[str, bool]:
    span = _block_span(text, start, end)
    if span is None:
        return text, False
    before = text[: span[0]].strip("\n")
    after = text[span[1] :].strip("\n")
    parts = [part for part in (before, after) if part.strip()]
    result = "\n\n".join(parts)
    return (result + "\n" if result else ""), True


def _upsert_import_block(existing: str, import_line: str) -> str:
    base, _ = _remove_block(existing, CSS_START, CSS_END)
    block = f"{CSS_START}\n{import_line}\n{CSS_END}"
    if base.strip():
        return block + "\n" + base
    return block + "\n"


def _upsert_appended_block(
    existing: str, body: str, start: str, end: str
) -> str:
    base, _ = _remove_block(existing, start, end)
    block = f"{start}\n{body}\n{end}"
    if base.strip():
        return base.rstrip("\n") + "\n\n" + block + "\n"
    return block + "\n"


# ---------------------------------------------------------------------------
# Apply and reset


def apply(
    document: ThemeDocument,
    state: State,
    *,
    mode: str = "dark",
    dry_run: bool = False,
) -> tuple[str, list[str]]:
    warnings: list[str] = []
    found = profiles()
    if not found:
        warnings.append("Launch Firefox once to create a profile, then apply again")
        detail = "Firefox CSS"
        if dry_run:
            detail += " (dry run)"
        return detail, warnings

    pywalfox_cli = _pywalfox_cli(found, install=not dry_run)
    if pywalfox_cli:
        if dry_run:
            return f"Firefox via Pywalfox · {len(found)} profile(s) (dry run)", warnings
        if _apply_pywalfox(document, state, found, pywalfox_cli, mode, warnings):
            state.save()
            return f"Firefox via Pywalfox · {len(found)} profile(s)", warnings
        # Fall through to the CSS backend on failure.

    chrome_css = render_user_chrome(document)
    newtab_css = render_user_content(document)
    for profile in found:
        chrome_dir = profile / "chrome"
        generated = (
            (chrome_dir / CHROME_STYLESHEET, chrome_css),
            (chrome_dir / NEWTAB_STYLESHEET, newtab_css),
        )
        markers = (
            (
                chrome_dir / "userChrome.css",
                '@import url("monet-theme.css");',
                True,
            ),
            (
                chrome_dir / "userContent.css",
                '@import url("monet-newtab.css");',
                True,
            ),
            (profile / "user.js", PREF_LINE, False),
        )
        if dry_run:
            continue
        for path, content in generated:
            state.backup_file(path)
            atomic_write(path, content, mode=0o644)
        for path, body, top in markers:
            created = not path.exists()
            state.remember_original(
                f"{STATE_MARKER_PREFIX}{path}",
                {"created": created},
            )
            existing = read_text(path) or ""
            if top:
                updated = _upsert_import_block(existing, body)
            else:
                updated = _upsert_appended_block(
                    existing, body, JS_START, JS_END
                )
            atomic_write(path, updated, mode=0o644)

    if not dry_run:
        state.save()
    detail = f"Firefox CSS · {len(found)} profile(s)"
    if dry_run:
        detail += " (dry run)"
    return detail, warnings


def reset(state: State, *, dry_run: bool = False) -> tuple[str, list[str]]:
    marker_keys = [
        key
        for key in state.data.get("original", {})
        if key.startswith(STATE_MARKER_PREFIX)
    ]
    css_keys = [
        key
        for key in state.data.get("files", {})
        if Path(key).name in (CHROME_STYLESHEET, NEWTAB_STYLESHEET)
    ]
    wal_path = wal_colors_path()
    wal_tracked = str(wal_path) in state.data.get("files", {})
    if dry_run:
        if marker_keys or css_keys or wal_tracked:
            return "Would restore Firefox profiles and remove the Monet CSS", []
        return "Would remove the Monet Firefox CSS", []

    restored = 0
    for state_key in marker_keys:
        path = Path(state_key[len(STATE_MARKER_PREFIX):])
        record = state.data["original"].get(state_key)
        created = bool(record.get("created")) if isinstance(record, dict) else False
        existing = read_text(path)
        if existing is None:
            state.data["original"].pop(state_key, None)
            restored += 1
            continue
        if path.name == "user.js":
            updated, _ = _remove_block(existing, JS_START, JS_END)
        else:
            updated, _ = _remove_block(existing, CSS_START, CSS_END)
        if created and not updated.strip():
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        else:
            atomic_write(path, updated, mode=0o644)
        state.data["original"].pop(state_key, None)
        restored += 1

    state.save()
    for key in css_keys:
        path = Path(key)
        state.restore_file(path)
        try:
            path.parent.rmdir()
        except OSError:
            pass

    if wal_tracked:
        state.restore_file(wal_path)
        cli = shutil.which("pywalfox")
        if cli:
            _run([cli, "update"])

    if restored:
        return "Restored Firefox profiles and removed the Monet CSS", []
    if wal_tracked:
        return "Removed the Monet Pywalfox colors", []
    return "Removed the Monet Firefox CSS", []


__all__ = [
    "CHROME_STYLESHEET",
    "CSS_END",
    "CSS_START",
    "JS_END",
    "JS_START",
    "NEWTAB_STYLESHEET",
    "PREF_LINE",
    "PYWALFOX_EXTENSION_ID",
    "STATE_MARKER_PREFIX",
    "apply",
    "available",
    "has_state",
    "profile_bases",
    "profiles",
    "render_user_chrome",
    "render_user_content",
    "render_wal_colors",
    "reset",
    "wal_colors_path",
]
