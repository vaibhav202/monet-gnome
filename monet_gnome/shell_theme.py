"""Generate a GNOME Shell user theme from the system stylesheet.

GNOME Shell's default theme is shipped as a compiled GResource containing
``gnome-shell-dark.css`` and ``gnome-shell-light.css``.  Rather than copying or
redistributing that stylesheet, Monet reads the version installed on the
machine and recolors its literal colors and accent tokens into the active
Material palette.  The result is written as an ordinary user theme that
Monet's per-user Shell extension loads on the desktop and lock screen.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
from . import colors, gsettings, paths
from .palette import Palette

SHELL_THEME_NAME = "monet-gnome"
SHELL_GRESOURCE_ENTRIES = {
    "dark": "/org/gnome/shell/theme/gnome-shell-dark.css",
    "light": "/org/gnome/shell/theme/gnome-shell-light.css",
    "high-contrast": "/org/gnome/shell/theme/gnome-shell-high-contrast.css",
}
_SYSTEM_GRESOURCE_CANDIDATES = (
    Path("/usr/share/gnome-shell/gnome-shell-theme.gresource"),
    Path("/usr/lib/gnome-shell/gnome-shell-theme.gresource"),
    Path("/usr/local/share/gnome-shell/gnome-shell-theme.gresource"),
)

_HEX_TOKEN_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
_HEX_FULL_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_RGB_RE = re.compile(
    r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})(?:\s*,\s*([0-9.]+))?\s*\)"
)
_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)

# Stock GNOME Shell dials insensitive foregrounds down to 40-50% opacity,
# which lands near 2.4-3.9:1 contrast once mapped onto Monet's tonal
# surfaces.  Keep a readable floor while still reading as disabled.
_DISABLED_FG_ALPHA_FLOOR = 0.65
_DISABLED_MAX_TRANSPARENTIZE = 1.0 - _DISABLED_FG_ALPHA_FLOOR

WARNING_HEXES = frozenset({"#cd9309", "#e5a50a"})
RED_HEXES = frozenset(
    {
        "#c01c28",
        "#d61f2d",
        "#e02a37",
        "#e13340",
        "#a11722",
        "#e01b24",
        "#aa1923",
        "#981620",
        "#8f151e",
    }
)
ORANGE_HEXES = frozenset(
    {
        "#ff7800",
        "#ff861a",
        "#ff902e",
        "#ff9638",
        "#e66100",
        "#cd5600",
        "#b84e00",
        "#ae4900",
    }
)

# CSS section comments in GNOME Shell's generated stylesheet.
_KNOWN_SECTIONS = frozenset(
    {
        "Global Values",
        "Common Stylings",
        "General Typography",
        "OSD Elements",
        "System Elements",
        "Lockscreen Elements",
        "WIDGETS",
        "Entries",
        "Buttons",
        "Check Boxes",
        "Switches",
        "Slider",
        "Scrollbars",
        "Popovers/Menus",
        "Date/Time Menu",
        "Message List",
        "Media Controls",
        "Notifications & Message Tray",
        "Modal Dialogs",
        "End Session Dialog",
        "Message Dialog",
        "Run Dialog",
        "Password or Authentication Dialog",
        "Polkit Dialog",
        "Audio selection dialog",
        "Welcome dialog",
        "Access portal dialog",
        "OSD",
        "Pad OSD",
        "App Switcher",
        "Workspace Switcher",
        "Top Bar",
        "Activities Ripple",
        "OVERVIEW",
        "Window Picker",
        "Search",
        "Dash",
        "App Grid",
        "App Icons",
        "Workspace pager",
        "Workspace animation",
        "Tiled window previews",
        "On-screen Keyboard",
        "Looking Glass",
    }
)

# Sections that are rendered over dark system surfaces even in the light
# variant (OSDs, app switcher, lock screen, keyboard, Looking Glass).
_DARK_SECTIONS = frozenset(
    {
        "OSD Elements",
        "System Elements",
        "Lockscreen Elements",
        "OSD",
        "Pad OSD",
        "App Switcher",
        "Workspace Switcher",
        "On-screen Keyboard",
        "Looking Glass",
    }
)

# Overview sections follow the active mode: dark in dark mode, light in
# light mode (their stock light-template colors map through light roles).
_OVERVIEW_SECTIONS = frozenset(
    {
        "OVERVIEW",
        "Window Picker",
        "Search",
        "Dash",
        "App Grid",
        "App Icons",
        "Workspace pager",
        "Workspace animation",
        "Tiled window previews",
    }
)

# Selectors that always sit on a dark surface in both modes, including
# parts of the Top Bar and the trailing login/lock-screen block.  The
# overview panel itself ("#panel:overview") stays dark in light mode too,
# matching stock Shell.
_ALWAYS_DARK_SELECTOR_TOKENS = (
    ".unlock-dialog",
    ".unlock-screen",
    "#lockdialoggroup",
    ".screen-shield-background",
    ".unlock-dialog-",
    ".ripple-pointer-location",
    ".pie-timer",
    ".magnifier-zoom-region",
    ".select-area-rubberband",
    ".switcher-",
    ".workspace-switcher",
    ".ws-switcher-",
    ".osd-",
    "#keyboard",
    ".keyboard-",
    ".word-suggestions",
    "#lookingglass",
    ".lg-",
    "#panel.unlock-screen",
)

# Overview selectors follow the active mode (dark context only in dark mode).
_OVERVIEW_SELECTOR_TOKENS = (
    "#panel:overview",
    "#panel.login-screen",
    ".login-screen",
    ".login-dialog",
    ".login-dialog-",
    ".login-dialog-button",
    ".login-dialog-user-list",
    ".login-dialog-not-listed",
    ".login-dialog-auth",
    ".conflicting-session-dialog",
    ".user-widget",
    "#overviewgroup",
    ".overview-tile",
    ".grid-search-result",
    ".app-folder",
    ".app-grid-running-dot",
    ".search-",
    "#searchentry",
    ".list-search-result",
    "#searchresults",
    ".quick-toggle",
    ".quick-settings",
    "#dash",
    ".dash-",
    ".workspace-thumbnail",
    ".page-indicator",
    ".system-action-icon",
    ".page-navigation-",
    ".screenshot-ui-",
)

_DARK_SELECTOR_TOKENS = _ALWAYS_DARK_SELECTOR_TOKENS + _OVERVIEW_SELECTOR_TOKENS

# CSS color keywords used by the Shell stylesheet (they are not hex literals).
_KEYWORD_HEXES = {
    "white": "#ffffff",
    "whitesmoke": "#f5f5f5",
    "black": "#000000",
    "gray": "#808080",
    "grey": "#808080",
    "silver": "#c0c0c0",
}

# Normal (light) elements that live in otherwise always-dark overview sections.
_OVERVIEW_LIGHT_SELECTORS = (".user-icon",)


class ShellThemeError(RuntimeError):
    """Raised when the system Shell stylesheet cannot be read."""


def theme_root() -> Path:
    return paths.DATA_HOME / "themes" / SHELL_THEME_NAME


def theme_dir() -> Path:
    return theme_root() / "gnome-shell"


def css_path() -> Path:
    return theme_dir() / "gnome-shell.css"


def _gresource_candidates() -> list[Path]:
    candidates: list[Path] = []
    override = os.environ.get("MONET_SHELL_GRESOURCE")
    if override:
        candidates.append(Path(override).expanduser())
    candidates.extend(_SYSTEM_GRESOURCE_CANDIDATES)
    return candidates


def _css_dir() -> Path | None:
    value = os.environ.get("MONET_SHELL_CSS_DIR")
    if value:
        return Path(value).expanduser()
    return None


_RESOURCE_CACHE: dict[str, object] = {}
_CSS_CACHE: dict[tuple[str, int, int, str], str] = {}
_AVAILABILITY_CACHE: tuple[bool, str] | None = None


def _load_resource(path: Path):
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
    except Exception as error:  # noqa: BLE001
        raise ShellThemeError(f"PyGObject Gio is unavailable: {error}") from error

    key = str(path)
    if key in _RESOURCE_CACHE:
        return _RESOURCE_CACHE[key]
    try:
        resource = Gio.Resource.load(str(path))
        Gio.resources_register(resource)
    except Exception as error:  # noqa: BLE001
        raise ShellThemeError(f"could not load {path}: {error}") from error
    _RESOURCE_CACHE[key] = resource
    return resource


def _read_resource_css(path: Path, entry: str) -> str:
    resource = _load_resource(path)
    try:
        from gi.repository import Gio

        data = Gio.resources_lookup_data(entry, Gio.ResourceLookupFlags.NONE)
        raw = data.get_data()
    except Exception as error:  # noqa: BLE001
        raise ShellThemeError(f"{entry} not found in {path}: {error}") from error
    return raw.decode("utf-8", errors="replace")


def _css_filename(mode: str) -> str:
    return "gnome-shell-dark.css" if mode == "dark" else "gnome-shell-light.css"


def _cached_css(candidate: Path, mode: str) -> str:
    stat = candidate.stat()
    cache_key = (str(candidate), stat.st_mtime_ns, stat.st_size, mode)
    if cache_key not in _CSS_CACHE:
        _CSS_CACHE[cache_key] = candidate.read_text(encoding="utf-8")
    return _CSS_CACHE[cache_key]


def _active_theme_css(mode: str) -> Path | None:
    """Stylesheet of the currently selected system theme, if any.

    Distributions such as Ubuntu ship a customized Shell theme (Yaru)
    whose stylesheets carry distro-specific widgets (dock/panel) that the
    vanilla GResource lacks; prefer it as the recoloring template so
    those survive.  Monet's own generated theme is never used as input.
    """
    name = gsettings.get_string("org.gnome.shell.extensions.user-theme", "name", "")
    if not name or name == SHELL_THEME_NAME:
        return None
    filename = _css_filename(mode)
    directories = (
        paths.DATA_HOME / "themes" / name / "gnome-shell",
        Path("/usr/local/share/themes") / name / "gnome-shell",
        Path("/usr/share/themes") / name / "gnome-shell",
        Path("/usr/share/gnome-shell/theme") / name,
    )
    for directory in directories:
        for candidate_name in dict.fromkeys((filename, "gnome-shell.css")):
            candidate = directory / candidate_name
            if candidate.is_file():
                return candidate
    return None


def default_css(mode: str) -> str:
    """Return the unmodified system stylesheet for *mode*."""
    mode = "dark" if mode == "dark" else "light"
    filename = _css_filename(mode)
    directory = _css_dir()
    if directory is not None:
        candidate = directory / filename
        try:
            stat = candidate.stat()
        except OSError as error:
            raise ShellThemeError(f"missing Shell stylesheet fixture {candidate}") from error
        cache_key = (str(candidate), stat.st_mtime_ns, stat.st_size, mode)
        if cache_key not in _CSS_CACHE:
            try:
                _CSS_CACHE[cache_key] = candidate.read_text(encoding="utf-8")
            except OSError as error:
                raise ShellThemeError(f"could not read {candidate}: {error}") from error
        return _CSS_CACHE[cache_key]

    active = _active_theme_css(mode)
    if active is not None:
        try:
            return _cached_css(active, mode)
        except OSError:
            pass

    entry = SHELL_GRESOURCE_ENTRIES[mode]
    last_error = ""
    for path in _gresource_candidates():
        try:
            stat = path.stat()
        except OSError:
            continue
        cache_key = (str(path), stat.st_mtime_ns, stat.st_size, entry)
        if cache_key in _CSS_CACHE:
            return _CSS_CACHE[cache_key]
        try:
            css = _read_resource_css(path, entry)
        except ShellThemeError as error:
            last_error = str(error)
            continue
        _CSS_CACHE[cache_key] = css
        return css
    if last_error:
        raise ShellThemeError(last_error)
    raise ShellThemeError(
        "GNOME Shell theme resources were not found "
        "(expected /usr/share/gnome-shell/gnome-shell-theme.gresource)"
    )


def available() -> tuple[bool, str]:
    """Check whether the system Shell stylesheet can be read."""
    global _AVAILABILITY_CACHE
    if _AVAILABILITY_CACHE is not None:
        return _AVAILABILITY_CACHE
    try:
        default_css("dark")
        default_css("light")
    except ShellThemeError as error:
        _AVAILABILITY_CACHE = (False, str(error))
    else:
        directory = _css_dir()
        if directory is not None:
            _AVAILABILITY_CACHE = (True, f"Shell stylesheet fixture at {directory}")
        else:
            _AVAILABILITY_CACHE = (True, "System GNOME Shell stylesheet available")
    return _AVAILABILITY_CACHE


def clear_cache() -> None:
    """Forget loaded resources/stylesheets (used by tests)."""
    global _AVAILABILITY_CACHE
    _CSS_CACHE.clear()
    _AVAILABILITY_CACHE = None
    # Registered resources stay valid for the lifetime of the process.


# ---------------------------------------------------------------------------
# CSS recoloring


def _normalize_hex(value: str) -> str:
    value = value.lower()
    digits = value[1:]
    if len(digits) in (3, 4):
        digits = "".join(char * 2 for char in digits)
    if len(digits) == 8:
        digits = digits[:6]
    return f"#{digits}"


def _hex_luminance(value: str) -> float:
    return colors.relative_luminance(_normalize_hex(value))


def _is_hex(value: str) -> bool:
    return bool(_HEX_FULL_RE.match(value.strip()))


@dataclass
class _Context:
    palette: Palette
    mode: str
    dark_context: bool
    selector: str

    @property
    def roles(self) -> dict[str, str]:
        if self.mode == "dark" or self.dark_context:
            return self.palette.dark
        return self.palette.light

    @property
    def dark_roles(self) -> dict[str, str]:
        return self.palette.dark

    @property
    def light_roles(self) -> dict[str, str]:
        return self.palette.light


def _map_dark_background(lum: float, roles: dict[str, str]) -> str:
    if lum < 0.020:
        return roles["surface_container_lowest"]
    if lum < 0.032:
        return roles["surface_container_low"]
    if lum < 0.039:
        return roles["surface_container"]
    if lum < 0.081:
        return roles["surface_container_high"]
    return roles["surface_container_highest"]


def _map_light_background(lum: float, roles: dict[str, str], dark_roles: dict[str, str]) -> str:
    if lum < 0.15:
        return _map_dark_background(lum, dark_roles)
    if lum < 0.32:
        return roles["outline"]
    if lum < 0.45:
        return roles["outline_variant"]
    if lum < 0.70:
        return roles["surface_container_highest"]
    if lum < 0.78:
        return roles["surface_container_high"]
    if lum < 0.83:
        return roles["surface_container"]
    if lum < 0.89:
        return roles["surface_container_low"]
    if lum < 0.98:
        return roles["surface"]
    return roles["surface_container_lowest"]


def _map_hex(value: str, hint: str, ctx: _Context) -> str:
    original = _normalize_hex(value)
    roles = ctx.roles
    dark_roles = ctx.dark_roles
    light_roles = ctx.light_roles
    selector = ctx.selector.lower()

    # Semantic status colors map to Material warning/error roles.
    if original in WARNING_HEXES:
        return roles["warning"]
    if original in RED_HEXES:
        if hint == "fg" and "screen-recording-indicator" in selector:
            return roles["on_error"]
        return roles["error"]
    if original in ORANGE_HEXES:
        if hint == "fg" and "screen-sharing-indicator" in selector:
            return roles["on_warning"]
        return roles["warning"]

    lum = _hex_luminance(original)

    # The overview backdrop follows the active mode's surface instead of
    # the stock near-black scrim (#222226 in both stock variants), which
    # otherwise keeps the light-mode overview dark.
    if "#overviewgroup" in selector and hint == "bg":
        return ctx.roles["surface"]

    # Workspace indicator dots are near-white in both stock variants
    # (for dark panels); on a light overview backdrop they must flip to
    # the mode's on-surface or they vanish.
    if ".workspace-dot" in selector and hint == "bg":
        return ctx.roles["on_surface"]

    # Running-app indicators under dash icons carry the accent, so they
    # stay visible (and on-brand) on both light and dark dash pills.
    if "running-dot" in selector and hint == "bg":
        return ctx.roles["primary"]

    # Screenshot selection resize handles are white in both stock
    # variants (for dark scrims); flip with the mode so they stay
    # visible: dark handles on light, light handles on dark.
    if "screenshot-ui-area-selector-handle" in selector and hint == "bg":
        return ctx.roles["on_surface"]

    # Popover/menu canvases sit one surface step below the cards they
    # host, so stacked notifications (surface_container → high →
    # highest) stay visibly layered above their backdrop in dark mode.
    if ctx.dark_context and hint == "bg" and "popup-menu-content" in selector:
        return ctx.roles["surface_container_low"]

    # Stacked notifications echo the top card: each layer sits one
    # surface-container step below the previous one (never darker than
    # the popover backdrop), mirroring stock Adwaita's subtle stacked
    # cards instead of collapsing into one tone or jumping to near-black.
    if ":second-in-stack" in selector and hint == "bg":
        return ctx.roles[
            "surface_container_high" if ctx.dark_context else "surface_container_low"
        ]
    if ":lower-in-stack" in selector:
        if hint == "bg":
            return ctx.roles["surface_container"]
        if hint == "border":
            # Stock light stack draws a hairline just below its fill;
            # use the next container step for the same subtlety.
            return ctx.roles[
                "outline_variant" if ctx.dark_context else "surface_container_high"
            ]

    # Screenshot/window close buttons: accent-tinted circle with a
    # contrasting glyph, instead of the stock neutral dark gray (whose
    # rgba background also escaped the light-mode flip, leaving a dark
    # glyph on a dark circle).
    if ".screenshot-ui-close-button" in selector or ".window-close" in selector:
        if hint == "bg":
            return ctx.roles["primary_container"]
        if hint == "fg":
            return ctx.roles["on_primary_container"]

    # Filled indicators that deliberately use light text on a colored fill.
    if hint == "fg" and lum >= 0.5:
        if "screen-recording-indicator" in selector:
            return roles["on_error"]
        if "screen-sharing-indicator" in selector:
            return roles["on_warning"]

    # The checked screenshot pill is a light pill on the dark screenshot UI.
    if "screenshot-ui-shot-cast-button" in selector and ":checked" in selector:
        if hint == "bg" and lum >= 0.5:
            return roles["on_surface"]
        if hint == "fg" and lum < 0.2:
            return roles["surface"]

    _lightness, chroma, _hue = colors.hex_to_oklch(original)
    if chroma >= 0.04:
        # Preserve unknown chromatic colors (there should be none in the core
        # stylesheet after the semantic sets above).
        return original

    if hint == "border":
        if lum >= 0.9:
            return roles["on_surface"]
        return roles["outline_variant"]

    if ctx.dark_context:
        if hint in ("fg", "mix_fg"):
            if hint == "mix_fg" or lum >= 0.55:
                return roles["on_surface"]
            return roles["on_surface_variant"]
        if hint == "bg":
            if lum >= 0.9:
                return roles["on_surface"]
            if lum >= 0.3:
                return roles["on_surface_variant"]
            if lum >= 0.12:
                return roles["outline"]
            return _map_dark_background(lum, roles)
        return roles["on_surface"]

    # Normal light context.
    if hint == "bg":
        # Overview/login surfaces follow the mode fully: even very dark
        # template colors (dash pill, search field, folder tiles — dark
        # in both stock variants) map to light surfaces instead of
        # delegating to the dark palette.
        if any(token in selector for token in _OVERVIEW_SELECTOR_TOKENS):
            return _map_light_background(lum, light_roles, light_roles)
        return _map_light_background(lum, light_roles, dark_roles)
    if hint == "mix_fg":
        return dark_roles["on_surface"] if lum >= 0.5 else light_roles["on_surface"]
    # Overview content sits on the mode surface in light mode (the
    # backdrop is light now), so white template text must become dark:
    # the generic lum>=0.5 rule below would keep it near-white.
    if hint == "fg" and lum >= 0.5 and any(
        token in selector for token in _OVERVIEW_SELECTOR_TOKENS
    ):
        return light_roles["on_surface"]
    if lum < 0.07:
        return light_roles["on_surface"]
    if lum < 0.5:
        return light_roles["on_surface_variant"]
    return dark_roles["on_surface"]


def _find_matching(value: str, start: int) -> int:
    depth = 0
    for index in range(start, len(value)):
        char = value[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index
    return -1


def _split_args(value: str) -> list[str]:
    args: list[str] = []
    depth = 0
    last = 0
    for index, char in enumerate(value):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "," and depth == 0:
            args.append(value[last:index])
            last = index + 1
    args.append(value[last:])
    return args


def _percentage(value: str) -> float | None:
    match = re.match(r"\s*(-?\d+(?:\.\d+)?)%\s*$", value)
    if not match:
        return None
    return float(match.group(1))


def _rewrite_mix(args: list[str], ctx: _Context) -> str:
    """Rewrite an ``st-mix(tint, base, factor)`` call.

    St's mix follows SCSS semantics where the first argument is the tint and
    the second is the base color.  In always-dark contexts the light theme's
    light-grey bases need to become dark surface containers instead of mapping
    to ``on_surface``.
    """
    if (
        ctx.mode == "dark"
        and ctx.dark_context
        and len(args) >= 3
        and args[0].strip() == "-st-accent-color"
        and _is_hex(args[1])
        and _normalize_hex(args[1].strip()) == "#ffffff"
        and (_percentage(args[2]) or 0.0) >= 50.0
    ):
        # The dark Shell scheme defines its accent by mixing the accent color
        # mostly with white.  Material's dark primary is already light-toned,
        # so use it directly instead of mixing it with a light literal.
        return ctx.roles["primary"]

    if len(args) < 2:
         return "st-mix(" + ",".join(
             _rewrite_value(arg, "bg", ctx) for arg in args
         ) + ")"

    tint = args[0]
    base = args[1]
    rest = args[2:]

    tint_value = _rewrite_value(tint, "mix_fg", ctx)

    base_stripped = base.strip()
    if ctx.dark_context and _is_hex(base_stripped):
        base_lum = _hex_luminance(base_stripped)
        if base_lum >= 0.5:
            tint_stripped = tint.strip().lower()
            if tint_stripped in ("#fafafb", "#ffffff") or (
                _is_hex(tint_stripped) and _hex_luminance(tint_stripped) >= 0.9
            ):
                base_value = ctx.roles["surface_container_high"]
            else:
                base_value = ctx.roles["surface_container"]
        else:
            base_value = _rewrite_value(base, "bg", ctx)
    else:
        base_value = _rewrite_value(base, "bg", ctx)

    values = [tint_value, base_value] + [_rewrite_value(arg, "bg", ctx) for arg in rest]
    return "st-mix(" + ",".join(values) + ")"


def _rgb_call(target: str, alpha: str | None) -> str:
    target_red, target_green, target_blue = colors.hex_to_rgb(target)
    if alpha is not None:
        return f"rgba({target_red}, {target_green}, {target_blue}, {alpha})"
    return f"rgb({target_red}, {target_green}, {target_blue})"


def _is_insensitive(ctx: _Context) -> bool:
    return ":insensitive" in ctx.selector.lower()


def _clamp_disabled_alpha(alpha: str | None) -> str | None:
    """Raise an insensitive foreground alpha to the readability floor."""
    if alpha is None:
        return None
    try:
        value = float(alpha)
    except ValueError:
        return alpha
    if value < _DISABLED_FG_ALPHA_FLOOR:
        return f"{_DISABLED_FG_ALPHA_FLOOR:g}"
    return alpha


def _clamp_disabled_transparentize(value: str) -> str:
    """Cap ``st-transparentize`` removal so disabled text keeps its floor."""
    match = re.fullmatch(r"\s*(\d*\.?\d+)\s*(%?)\s*", value)
    if not match:
        return value
    number = float(match.group(1))
    if match.group(2):
        if number > _DISABLED_MAX_TRANSPARENTIZE * 100:
            return f"{_DISABLED_MAX_TRANSPARENTIZE * 100:g}%"
        return value
    if number > _DISABLED_MAX_TRANSPARENTIZE:
        return f"{_DISABLED_MAX_TRANSPARENTIZE:g}"
    return value


def _rewrite_rgb(match: re.Match[str], hint: str, ctx: _Context) -> str | None:
    red, green, blue = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    if max(red, green, blue) > 255:
        return None
    source = f"#{red:02x}{green:02x}{blue:02x}"
    alpha = match.group(4)
    if hint == "fg" and alpha is not None and _is_insensitive(ctx):
        alpha = _clamp_disabled_alpha(alpha)
    if source in WARNING_HEXES | RED_HEXES | ORANGE_HEXES:
        return _rgb_call(_map_hex(source, hint, ctx), alpha)

    # Remaining rgba() literals are neutral overlays (text, borders,
    # state washes, tooltips and shades).  Re-express them through the
    # active palette while keeping the stock alpha so tints and state
    # strengths stay familiar, but no stock neutral leaks through.
    if max(red, green, blue) - min(red, green, blue) > 12:
        return None
    selector = ctx.selector.lower()
    # Close buttons get the accent-container treatment from _map_hex.
    if "screenshot-ui-close-button" in selector or ".window-close" in selector:
        return _rgb_call(_map_hex(source, hint, ctx), alpha)

    lum = _hex_luminance(source)
    roles = ctx.roles
    if not ctx.dark_context:
        if lum < 0.5:
            # Dark chip backgrounds on light overview/login surfaces
            # (dash tooltip and friends) flip to light surfaces like the
            # equivalent hex colors; lighter washes become state layers.
            try:
                opaque_enough = alpha is None or float(alpha) >= 0.6
            except ValueError:
                opaque_enough = False
            if (
                hint == "bg"
                and opaque_enough
                and any(token in selector for token in _OVERVIEW_SELECTOR_TOKENS)
            ):
                target = _map_hex(source, hint, ctx)
            elif lum < 0.10:
                target = roles["on_surface"]
            else:
                target = roles["on_surface_variant"]
        else:
            # White overlays and text in light contexts invert to a dark
            # on-surface wash (visible state layers, readable hints).
            target = roles["on_surface"]
    else:
        if lum >= 0.5:
            target = roles["on_surface"]
        elif lum >= 0.15:
            target = roles["on_surface_variant"]
        else:
            # Dark scrims/shades and chip bases on dark surfaces use the
            # deepest palette surface instead of stock black/grey.
            target = roles["surface_container_lowest"]
    return _rgb_call(target, alpha)


def _rewrite_value(value: str, hint: str, ctx: _Context) -> str:
    out: list[str] = []
    index = 0
    length = len(value)
    while index < length:
        char = value[index]
        if char == "#":
            match = _HEX_TOKEN_RE.match(value, index)
            if match:
                token = match.group(0)
                out.append(_map_hex(token, hint, ctx))
                index = match.end()
                continue
        if value.startswith("-st-accent-fg-color", index):
            out.append(ctx.roles["on_primary"])
            index += len("-st-accent-fg-color")
            continue
        if value.startswith("-st-accent-color", index):
            out.append(ctx.roles["primary"])
            index += len("-st-accent-color")
            continue
        if value.startswith("rgba(", index) or value.startswith("rgb(", index):
            match = _RGB_RE.match(value, index)
            if match:
                replacement = _rewrite_rgb(match, hint, ctx)
                if replacement is not None:
                    out.append(replacement)
                    index = match.end()
                    continue
        if char.isalpha() or char == "-":
            match = re.match(r"[A-Za-z-][A-Za-z0-9-]*", value[index:])
            if match:
                name = match.group(0)
                after = index + len(name)
                keyword_hex = _KEYWORD_HEXES.get(name.lower())
                if keyword_hex is not None:
                    out.append(_map_hex(keyword_hex, hint, ctx))
                    index = after
                    continue
                if (
                    name in ("st-mix", "st-lighten", "st-darken", "st-transparentize")
                    and after < length
                    and value[after] == "("
                ):
                    end = _find_matching(value, after)
                    if end != -1:
                        args = _split_args(value[after + 1 : end])
                        if name == "st-mix":
                            out.append(_rewrite_mix(args, ctx))
                        else:
                            rewritten = [_rewrite_value(args[0], hint, ctx)]
                            rest = list(args[1:])
                            if (
                                name == "st-transparentize"
                                and hint == "fg"
                                and rest
                                and _is_insensitive(ctx)
                            ):
                                rest[0] = _clamp_disabled_transparentize(rest[0])
                            rewritten.extend(rest)
                            out.append(name + "(" + ",".join(rewritten) + ")")
                        index = end + 1
                        continue
                out.append(name)
                index = after
                continue
        out.append(char)
        index += 1
    return "".join(out)


def _property_hint(prop: str) -> str:
    prop = prop.strip().lower()
    if (
        prop in ("background", "background-color", "background-image", "box-shadow")
        or prop.startswith("background")
        or prop in (
            "-arrow-background-color",
            "-pie-background-color",
            "selection-background-color",
            "-barlevel-background-color",
            "-barlevel-active-background-color",
            "-barlevel-overdrive-color",
            "icon-shadow",
            "text-shadow",
        )
    ):
        return "bg"
    if (
        prop in ("border", "border-color", "outline", "outline-color")
        or prop.startswith("border-")
        or prop in (
            "-arrow-border-color",
            "-pie-border-color",
            "-barlevel-overdrive-separator-width",
        )
    ):
        return "border"
    return "fg"


def _rewrite_declarations(text: str, ctx: _Context) -> str:
    parts = text.split(";")
    rewritten: list[str] = []
    for part in parts:
        if ":" not in part:
            rewritten.append(part)
            continue
        prop, raw_value = part.split(":", 1)
        hint = _property_hint(prop)
        rewritten.append(prop + ":" + _rewrite_value(raw_value, hint, ctx))
    return ";".join(rewritten)


def _rewrite_body(body: str, ctx: _Context) -> str:
    out: list[str] = []
    position = 0
    for match in _COMMENT_RE.finditer(body):
        out.append(_rewrite_declarations(body[position : match.start()], ctx))
        out.append(match.group(0))
        position = match.end()
    out.append(_rewrite_declarations(body[position:], ctx))
    return "".join(out)


def _selector_is_dark(selector: str, section: str, mode: str = "dark") -> bool:
    lowered = selector.lower()
    if any(token in lowered for token in _ALWAYS_DARK_SELECTOR_TOKENS):
        return True
    # Overview/login/quick-settings selectors follow the active mode even
    # when they live in nominally dark sections (Lockscreen Elements,
    # System Elements): in light mode their surfaces are light, so the
    # dark palette mapping would leave dark chips with mismatched text.
    if any(token in lowered for token in _OVERVIEW_SELECTOR_TOKENS):
        return mode == "dark" and not _is_overview_light_selector(lowered)
    if section in _DARK_SECTIONS:
        return not _is_overview_light_selector(lowered)
    if mode == "dark" and section in _OVERVIEW_SECTIONS:
        return not _is_overview_light_selector(lowered)
    return False


def _is_overview_light_selector(lowered: str) -> bool:
    stripped = lowered.strip()
    return any(
        stripped.startswith(item) or f"{item} " in stripped
        for item in _OVERVIEW_LIGHT_SELECTORS
    )


def _section_from_comment(comment: str) -> str | None:
    text = comment[2:-2].strip()
    if text in _KNOWN_SECTIONS:
        return text
    return None


def _split_selectors(selector: str) -> list[str]:
    """Split a selector list on top-level commas."""
    parts: list[str] = []
    depth = 0
    quote = ""
    last = 0
    for index, char in enumerate(selector):
        if quote:
            if char == quote and (index == 0 or selector[index - 1] != "\\"):
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth = max(0, depth - 1)
        elif char == "," and depth == 0:
            parts.append(selector[last:index])
            last = index + 1
    parts.append(selector[last:])
    return parts


def _render_rule(
    selector: str, body: str, palette: Palette, mode: str, dark_context: bool
) -> str:
    ctx = _Context(
        palette=palette,
        mode=mode,
        dark_context=mode == "dark" or dark_context,
        selector=" ".join(selector.split()),
    )
    return selector + "{" + _rewrite_body(body, ctx) + "}"


def render_shell_css(palette: Palette, mode: str, template: str | None = None) -> str:
    """Recolor *template* (or the system stylesheet) for *palette* and *mode*."""
    mode = "dark" if mode == "dark" else "light"
    css = template if template is not None else default_css(mode)

    out: list[str] = [
        "/* Generated by Monet GNOME from the system GNOME Shell stylesheet. */\n",
        "/* Do not edit; run `monet-gnome apply` to update or `monet-gnome reset` to restore. */\n",
    ]
    index = 0
    length = len(css)
    section = ""
    while index < length:
        next_comment = css.find("/*", index)
        next_brace = css.find("{", index)
        if next_comment != -1 and (next_brace == -1 or next_comment < next_brace):
            out.append(css[index:next_comment])
            end = css.find("*/", next_comment + 2)
            if end == -1:
                out.append(css[next_comment:])
                break
            end += 2
            comment = css[next_comment:end]
            out.append(comment)
            known = _section_from_comment(comment)
            if known is not None:
                section = known
            index = end
            continue
        if next_brace == -1:
            out.append(css[index:])
            break
        selector = css[index:next_brace]
        body_end = css.find("}", next_brace + 1)
        if body_end == -1:
            out.append(css[index:])
            break
        body = css[next_brace + 1 : body_end]

        # A selector list can combine light widgets with an always-dark one
        # (for example light icon buttons and lock-screen buttons share a
        # rule).  Split those rare groups so each selector gets the palette
        # roles that match its actual surface.
        parts = [part.strip() for part in _split_selectors(selector) if part.strip()]
        if len(parts) > 1 and mode != "dark":
            flags = [_selector_is_dark(part, section, mode) for part in parts]
            if any(flag != flags[0] for flag in flags):
                groups: list[tuple[bool, list[str]]] = []
                positions: dict[bool, int] = {}
                for part, flag in zip(parts, flags):
                    if flag not in positions:
                        positions[flag] = len(groups)
                        groups.append((flag, []))
                    groups[positions[flag]][1].append(part)
                for group_index, (flag, group_parts) in enumerate(groups):
                    if group_index:
                        out.append("\n")
                    group_selector = ",\n".join(group_parts)
                    out.append(_render_rule(group_selector, body, palette, mode, flag))
                index = body_end + 1
                continue

        dark_context = mode == "dark" or _selector_is_dark(selector, section, mode)
        out.append(_render_rule(selector, body, palette, mode, dark_context))
        index = body_end + 1

    if ".message:hover" in css:
        roles = palette.roles(mode)
        # Notification cards: stock hover/active derive from the generic
        # widget base instead of the card surface, leaving hover nearly
        # invisible in dark mode and flat neutral gray in light mode.  Use
        # seed-tinted surface steps one level from the top card instead.
        if mode == "dark":
            hover_bg = roles["surface_variant"]
            active_bg = f"st-mix({roles['on_surface']}, {roles['surface_variant']}, 8%)"
        else:
            hover_bg = roles["surface_container_low"]
            active_bg = roles["surface_container"]
        out.append(
            "\n/* Monet GNOME: notification card hover/active state layers. */\n"
            ".message:hover {\n"
            f"  background-color: {hover_bg};\n"
            "}\n"
            ".message:active,\n"
            ".message:active:hover {\n"
            f"  background-color: {active_bg};\n"
            "}\n"
        )
        if mode == "light":
            # Lock-screen notifications stay on the dark palette.
            dark_roles = palette.dark
            dark_hover = dark_roles["surface_variant"]
            dark_active = (
                f"st-mix({dark_roles['on_surface']}, {dark_roles['surface_variant']}, 8%)"
            )
            out.append(
                ".unlock-dialog .message:hover {\n"
                f"  background-color: {dark_hover};\n"
                "}\n"
                ".unlock-dialog .message:active,\n"
                ".unlock-dialog .message:active:hover {\n"
                f"  background-color: {dark_active};\n"
                "}\n"
            )

    roles = palette.roles(mode)

    if "#dash .dash-item-container" in css:
        out.append(
            "\n/* Monet GNOME: subtle shadow behind dash icons only. */\n"
            "#dash .dash-item-container StIcon {\n"
            f"  icon-shadow: 0 1px 3px {_rgb_call(roles['shadow'], '0.25')};\n"
            "}\n"
        )

    # Material 3 switch indicators: the stock handle is a near-white
    # circle; use a muted knob on the off track and the on-accent knob on
    # the accent track. Track and border styling stays stock.
    out.append(
        "\n/* Monet GNOME: Material 3 toggle-switch indicators. */\n"
        ".toggle-switch .handle {\n"
        f"  background-color: {roles['on_surface_variant']};\n"
        "}\n"
        ".toggle-switch:checked .handle {\n"
        f"  background-color: {roles['on_primary']};\n"
        "}\n"
    )
    return "".join(out)


__all__ = [
    "SHELL_THEME_NAME",
    "ShellThemeError",
    "available",
    "clear_cache",
    "css_path",
    "default_css",
    "render_shell_css",
    "theme_dir",
    "theme_root",
]
