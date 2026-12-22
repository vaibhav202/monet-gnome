"""Firefox theming from Monet's canonical ThemeDocument.

Firefox loads user CSS from each profile's ``chrome`` directory once
``toolkit.legacyUserProfileCustomizations.stylesheets`` is enabled in
``user.js``.  Monet writes two generated stylesheets per profile (browser
chrome and the native new-tab/home page), prepends marked ``@import`` blocks to
``userChrome.css`` and ``userContent.css``, and appends a marked ``user_pref``
block to ``user.js``.  These internal CSS variables are best-effort because
Firefox does not expose a stable theme API.
"""

from __future__ import annotations

import configparser
import shutil
from pathlib import Path

from . import paths
from .state import State
from .theme_document import ModeTheme, ThemeDocument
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


def has_state(state: State) -> bool:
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


def _alpha(value: str, alpha: str) -> str:
    return f"#{value.lstrip('#').lower()}{alpha.lower()}"


def _variables(variables: dict[str, str], indent: str = "    ") -> str:
    return "\n".join(f"{indent}{name}: {value};" for name, value in variables.items())


def _chrome_variables(theme: ModeTheme) -> dict[str, str]:
    ui = theme.ui
    return {
        "--lwt-accent-color": ui["surface"],
        "--lwt-text-color": ui["on_surface"],
        "--toolbar-bgcolor": ui["surface_low"],
        "--toolbar-color": ui["on_surface"],
        "--toolbar-border-color": ui["outline_variant"],
        "--toolbar-field-background-color": ui["surface_container"],
        "--toolbar-field-color": ui["on_surface"],
        "--toolbar-field-border-color": ui["outline_variant"],
        "--toolbar-field-focus-background-color": ui["surface_container"],
        "--toolbar-field-focus-color": ui["on_surface"],
        "--toolbar-field-focus-border-color": ui["accent"],
        "--tab-selected-bgcolor": ui["surface"],
        "--tab-selected-textcolor": ui["on_surface"],
        "--tab-selected-outline-color": ui["accent"],
        "--lwt-tab-text": ui["on_surface"],
        "--tab-background": ui["surface_low"],
        "--tab-hover-background-color": ui["surface_container"],
        "--tab-loading-fill": ui["accent"],
        "--arrowpanel-background": ui["surface_container"],
        "--arrowpanel-color": ui["on_surface"],
        "--arrowpanel-border-color": ui["outline_variant"],
        "--panel-background": ui["surface_container"],
        "--panel-color": ui["on_surface"],
        "--panel-border-color": ui["outline_variant"],
        "--panel-separator-color": ui["outline_variant"],
        "--sidebar-background-color": ui["surface_low"],
        "--sidebar-text-color": ui["on_surface"],
        "--sidebar-border-color": ui["outline_variant"],
        "--urlbar-box-bgcolor": _alpha(ui["accent"], "26"),
        "--urlbar-box-hover-bgcolor": _alpha(ui["accent"], "33"),
        "--urlbar-box-focus-bgcolor": _alpha(ui["accent"], "40"),
        "--urlbarView-highlight-background": ui["surface_high"],
        "--urlbarView-highlight-color": ui["on_surface"],
        "--urlbarView-hover-background": ui["surface_container"],
        "--urlbarView-row-inner-selected-background": ui["surface_high"],
        "--urlbarView-row-inner-selected-color": ui["on_surface"],
        "--tabpanel-background-color": ui["surface_low"],
        "--toolbarbutton-hover-background": _alpha(ui["on_surface"], "14"),
        "--toolbarbutton-active-background": _alpha(ui["on_surface"], "24"),
        "--chrome-content-separator-color": ui["outline_variant"],
        "--toolbar-separator-color": ui["outline_variant"],
        "--tabs-border-color": ui["outline_variant"],
        "--newtab-background-color": ui["surface_low"],
        "--newtab-text-primary-color": ui["on_surface"],
        "--tab-border-radius": "8px",
    }


def render_user_chrome(document: ThemeDocument) -> str:
    light = _variables(_chrome_variables(document.light))
    dark = _variables(_chrome_variables(document.dark), "      ")
    lines = [
        "/* Generated by Monet GNOME. Firefox browser chrome colors (best-effort). */",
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
        "#navigator-toolbox {",
        "  background-color: var(--lwt-accent-color) !important;",
        "  color: var(--lwt-text-color) !important;",
        "  border-color: var(--toolbar-border-color) !important;",
        "}",
        "#nav-bar {",
        "  background-color: var(--toolbar-bgcolor) !important;",
        "  color: var(--toolbar-color) !important;",
        "  box-shadow: none !important;",
        "}",
        "#PersonalToolbar {",
        "  background-color: var(--toolbar-bgcolor) !important;",
        "  color: var(--toolbar-color) !important;",
        "}",
        ".tabbrowser-tab[selected] .tab-background {",
        "  background-color: var(--tab-selected-bgcolor) !important;",
        "}",
        ".tabbrowser-tab:not([selected]) .tab-background {",
        "  background-color: transparent !important;",
        "}",
        ".tabbrowser-tab:hover > .tab-stack > .tab-background:not([selected]) {",
        "  background-color: var(--tab-hover-background-color) !important;",
        "}",
        "#urlbar-background, #searchbar {",
        "  background-color: var(--toolbar-field-background-color) !important;",
        "  color: var(--toolbar-field-color) !important;",
        "  border-color: var(--toolbar-field-border-color) !important;",
        "}",
        "#urlbar:focus-within > #urlbar-background {",
        "  border-color: var(--toolbar-field-focus-border-color) !important;",
        "}",
        "#sidebar-box, #sidebar-main, #sidebar-header {",
        "  background-color: var(--sidebar-background-color) !important;",
        "  color: var(--sidebar-text-color) !important;",
        "}",
        "menupopup, panel {",
        "  --panel-background: var(--arrowpanel-background);",
        "  --panel-color: var(--arrowpanel-color);",
        "  --panel-border-color: var(--arrowpanel-border-color);",
        "}",
    ]
    return "\n".join(lines) + "\n"


def _newtab_variables(theme: ModeTheme) -> dict[str, str]:
    ui = theme.ui
    return {
        "--newtab-background-color": ui["background"],
        "--newtab-background-color-secondary": ui["surface_container"],
        "--newtab-text-primary-color": ui["on_surface"],
        "--newtab-text-secondary-color": ui["on_surface_variant"],
        "--newtab-primary-action-background": ui["accent"],
        "--newtab-primary-element-text-color": ui["on_accent"],
        "--newtab-element-hover-color": ui["surface_high"],
        "--newtab-element-active-color": ui["surface_highest"],
        "--newtab-element-secondary-color": ui["secondary_container"],
        "--newtab-element-secondary-hover-color": ui["secondary"],
        "--newtab-border-color": ui["outline_variant"],
        "--newtab-wordmark-color": ui["on_surface"],
        "--newtab-card-background-color": ui["surface_container"],
        "--newtab-card-hover-background-color": ui["surface_high"],
        "--newtab-card-border-color": ui["outline_variant"],
        "--newtab-search-border-color": ui["outline_variant"],
        "--newtab-search-dropdown-color": ui["surface_container"],
        "--newtab-search-dropdown-header-color": ui["surface_low"],
        "--newtab-search-icon-color": ui["on_surface_variant"],
        "--newtab-search-text-color": ui["on_surface"],
        "--newtab-search-background-color": ui["surface_container"],
        "--newtab-inner-box-shadow-color": _alpha(ui["shadow"], "66"),
    }


def render_user_content(document: ThemeDocument) -> str:
    light = _variables(_newtab_variables(document.light))
    dark = _variables(_newtab_variables(document.dark), "      ")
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
        "  body, .outer-wrapper, main {",
        "    background-color: var(--newtab-background-color) !important;",
        "    color: var(--newtab-text-primary-color) !important;",
        "  }",
        "  .search-handoff-button, .search-wrapper input {",
        "    background-color: var(--newtab-search-background-color) !important;",
        "    color: var(--newtab-search-text-color) !important;",
        "    border-color: var(--newtab-search-border-color) !important;",
        "  }",
        "  .top-site-outer .tile {",
        "    background-color: var(--newtab-card-background-color) !important;",
        "    border-color: var(--newtab-card-border-color) !important;",
        "  }",
        "}",
    ]
    return "\n".join(lines) + "\n"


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
    document: ThemeDocument, state: State, *, dry_run: bool = False
) -> tuple[str, list[str]]:
    warnings: list[str] = []
    found = profiles()
    if not found:
        warnings.append("Launch Firefox once to create a profile, then apply again")
        detail = "Firefox CSS"
        if dry_run:
            detail += " (dry run)"
        return detail, warnings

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
    if dry_run:
        if marker_keys or css_keys:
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

    if restored:
        return "Restored Firefox profiles and removed the Monet CSS", []
    return "Removed the Monet Firefox CSS", []


__all__ = [
    "CHROME_STYLESHEET",
    "CSS_END",
    "CSS_START",
    "JS_END",
    "JS_START",
    "NEWTAB_STYLESHEET",
    "PREF_LINE",
    "STATE_MARKER_PREFIX",
    "apply",
    "available",
    "has_state",
    "profile_bases",
    "profiles",
    "render_user_chrome",
    "render_user_content",
    "reset",
]
