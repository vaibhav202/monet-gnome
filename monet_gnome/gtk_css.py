"""Generate and install GTK3/GTK4 CSS color layers."""

from __future__ import annotations

import re
from pathlib import Path

from . import paths
from .palette import Palette
from .util import atomic_write, read_text

START_MARKER = "/* >>> monet-gnome:start >>> */"
END_MARKER = "/* <<< monet-gnome:end <<< */"
_BLOCK_RE = re.compile(
    re.escape(START_MARKER) + r".*?" + re.escape(END_MARKER) + r"\n?",
    re.DOTALL,
)

GTK4_CSS = paths.CONFIG_HOME / "gtk-4.0" / "gtk.css"
GTK4_DARK_CSS = paths.CONFIG_HOME / "gtk-4.0" / "gtk-dark.css"
GTK3_CSS = paths.CONFIG_HOME / "gtk-3.0" / "gtk.css"
GTK3_DARK_CSS = paths.CONFIG_HOME / "gtk-3.0" / "gtk-dark.css"


def _rgba(red: int, green: int, blue: int, alpha: float) -> str:
    return f"rgba({red}, {green}, {blue}, {alpha:.2f})"


def _gnome_colors(roles: dict[str, str], mode: str) -> dict[str, str]:
    dark = mode == "dark"
    shade = _rgba(0, 0, 0, 0.36 if dark else 0.12)
    darker_shade = _rgba(0, 0, 0, 0.48 if dark else 0.24)
    scrollbar = (
        _rgba(255, 255, 255, 0.14) if dark else _rgba(0, 0, 0, 0.14)
    )
    # Stock Adwaita uses translucent hairlines (dark: 36%, light: 7-12%)
    # rather than opaque palette colors, which keeps pane edges quiet.
    headerbar_border = _rgba(0, 0, 6, 0.36 if dark else 0.12)
    sidebar_border = _rgba(0, 0, 6, 0.36 if dark else 0.07)

    window_bg = roles["surface_container_low"] if dark else roles["surface"]
    # Keep dark view backgrounds in step with window backgrounds: apps like
    # Nautilus paint their whole window with view_bg_color, which otherwise
    # looks much darker than regular libadwaita windows. Light keeps the
    # slightly brighter stock "view" surface.
    view_bg = roles["surface_container_low"] if dark else roles["surface_container_lowest"]
    headerbar_bg = roles["surface_container"]
    sidebar_bg = roles["surface_container_lowest"] if dark else roles["surface_container_low"]
    secondary_sidebar_bg = roles["surface_container_low"] if dark else roles["surface_container"]

    return {
        # Accent and semantic colors
        "accent_color": roles["primary"],
        "accent_bg_color": roles["primary"],
        "accent_fg_color": roles["on_primary"],
        "destructive_color": roles["error"],
        "destructive_bg_color": roles["error"],
        "destructive_fg_color": roles["on_error"],
        "error_color": roles["error"],
        "error_bg_color": roles["error"],
        "error_fg_color": roles["on_error"],
        "success_color": roles["success"],
        "success_bg_color": roles["success"],
        "success_fg_color": roles["on_success"],
        "warning_color": roles["warning"],
        "warning_bg_color": roles["warning"],
        "warning_fg_color": roles["on_warning"],
        # Windows and views
        "window_bg_color": window_bg,
        "window_fg_color": roles["on_surface"],
        "view_bg_color": view_bg,
        "view_fg_color": roles["on_surface"],
        "background": roles["background"],
        "on_background": roles["on_background"],
        # Header bars and sidebars
        "headerbar_bg_color": headerbar_bg,
        "headerbar_fg_color": roles["on_surface"],
        "headerbar_border_color": headerbar_border,
        "headerbar_backdrop_color": window_bg,
        "headerbar_shade_color": shade,
        "headerbar_darker_shade_color": darker_shade,
        "sidebar_bg_color": sidebar_bg,
        "sidebar_fg_color": roles["on_surface"],
        "sidebar_backdrop_color": roles["surface_container_low"] if dark else roles["surface_container"],
        "sidebar_shade_color": shade,
        "sidebar_border_color": sidebar_border,
        "secondary_sidebar_bg_color": secondary_sidebar_bg,
        "secondary_sidebar_fg_color": roles["on_surface"],
        "secondary_sidebar_backdrop_color": (
            roles["surface_container"] if dark else roles["surface_container_high"]
        ),
        "secondary_sidebar_shade_color": shade,
        "secondary_sidebar_border_color": sidebar_border,
        # Cards, dialogs, popovers, thumbnails
        "card_bg_color": roles["surface_container_high"] if dark else roles["surface_container_lowest"],
        "card_fg_color": roles["on_surface"],
        "card_shade_color": shade,
        "dialog_bg_color": roles["surface_container_high"] if dark else roles["surface_container_low"],
        "dialog_fg_color": roles["on_surface"],
        "popover_bg_color": roles["surface_container"] if dark else roles["surface_container_lowest"],
        "popover_fg_color": roles["on_surface"],
        "popover_shade_color": shade,
        "thumbnail_bg_color": roles["surface_container_highest"] if dark else roles["surface_container_high"],
        "thumbnail_fg_color": roles["on_surface_variant"],
        # Misc
        "shade_color": shade,
        "scrollbar_outline_color": scrollbar,
        "panel_bg_color": headerbar_bg,
        "panel_fg_color": roles["on_surface"],
    }


_GTK4_TAB_TWEAKS = """\
/* Tab controls: like stock Adwaita, only the active tab has a background.
   Inactive tabs stay transparent (hovering gets just a faint wash), whether
   the switcher sits in the header bar, in a bottom view-switcher bar, or in
   libadwaita 1.7's inline view switcher. */
viewswitcher button.toggle,
viewswitcherbar button.toggle,
inline-view-switcher > toggle-group > toggle,
stackswitcher > button,
notebook > header > tabs > tab,
tabbar tabbox:not(.single-tab) tab {
  background-color: transparent;
}
/* AdwInlineViewSwitcher nests its toggles in an AdwToggleGroup. Hide the
   group track so inactive tabs are plain; standalone AdwToggleGroup controls
   (for example GNOME Settings' segmented options) keep their stock look. */
inline-view-switcher > toggle-group {
  background-color: transparent;
}
viewswitcher button.toggle:hover,
viewswitcherbar button.toggle:hover,
inline-view-switcher > toggle-group > toggle:hover,
stackswitcher > button:hover,
notebook > header > tabs > tab:hover,
tabbar tabbox:not(.single-tab) tab:hover {
  background-color: alpha(currentColor, 0.05);
}
viewswitcher button.toggle:checked,
viewswitcher button.toggle:active,
viewswitcherbar button.toggle:checked,
viewswitcherbar button.toggle:active,
inline-view-switcher > toggle-group > toggle:checked,
inline-view-switcher > toggle-group > toggle:active,
stackswitcher > button:checked,
stackswitcher > button:active,
notebook > header > tabs > tab:checked,
notebook > header > tabs > tab:active,
tabbar tabbox:not(.single-tab) tab:selected,
tabbar tabbox:not(.single-tab) tab:active {
  background-color: alpha(@accent_bg_color, 0.28);
}
viewswitcher button.toggle:checked:hover,
viewswitcherbar button.toggle:checked:hover,
inline-view-switcher > toggle-group > toggle:checked:hover,
stackswitcher > button:checked:hover,
notebook > header > tabs > tab:checked:hover,
tabbar tabbox:not(.single-tab) tab:selected:hover {
  background-color: alpha(@accent_bg_color, 0.34);
}
"""


_SWITCH_TWEAKS = """\
/* Material 3 switch: checked switches use the accent as track and the
   on-accent foreground for the indicator (knob), so even light accents stay
   readable without darkening the track. */
switch:checked {
  background-color: @accent_bg_color;
  color: @accent_fg_color;
}
switch:checked > slider {
  background-color: @accent_fg_color;
  background-image: none;
}
"""



def render_gtk4_css(palette: Palette, mode: str) -> str:
    roles = palette.roles(mode)
    mapping = _gnome_colors(roles, mode)
    lines = [
        f"/* Monet GNOME · scheme: {palette.scheme} · mode: {mode} · engine: {palette.engine} */",
    ]
    for name, value in mapping.items():
        lines.append(f"@define-color {name} {value};")
    css = "\n".join(lines) + "\n\n" + _GTK4_TAB_TWEAKS
    css += "\n" + _SWITCH_TWEAKS
    return css


_GTK3_MODERN_TWEAKS = """\
/* A compact modern layer that works on stock Adwaita and on adw-gtk3 alike. */
headerbar, .titlebar {
  background-image: none;
  background-color: @headerbar_bg_color;
  color: @headerbar_fg_color;
  box-shadow: none;
  border-bottom: 1px solid @headerbar_border_color;
}
headerbar:backdrop, .titlebar:backdrop {
  background-image: none;
  background-color: @headerbar_backdrop_color;
  box-shadow: none;
}
button {
  background-image: none;
  border-radius: 8px;
  box-shadow: none;
}
button.titlebutton:not(.appmenu) {
  border-radius: 9999px;
}
/* Keep linked controls (stack switchers, path bars, spin buttons) joined:
   only the outer corners stay rounded. */
.linked:not(.vertical) > button:dir(ltr):not(:first-child),
.linked:not(.vertical) > button:dir(rtl):not(:last-child) {
  border-top-left-radius: 0;
  border-bottom-left-radius: 0;
}
.linked:not(.vertical) > button:dir(ltr):not(:last-child),
.linked:not(.vertical) > button:dir(rtl):not(:first-child) {
  border-top-right-radius: 0;
  border-bottom-right-radius: 0;
}
.linked.vertical > button:not(:first-child) {
  border-top-left-radius: 0;
  border-top-right-radius: 0;
}
.linked.vertical > button:not(:last-child) {
  border-bottom-left-radius: 0;
  border-bottom-right-radius: 0;
}
button:hover {
  background-image: none;
}
button:active, button:checked {
  background-image: none;
}
entry, spinbutton, combobox button.combo {
  border-radius: 8px;
  box-shadow: none;
}
menu, .menu, popover, popover.background {
  background-color: @popover_bg_color;
  color: @popover_fg_color;
  border-radius: 12px;
}
menuitem {
  border-radius: 6px;
}
scrollbar slider {
  border-radius: 999px;
  min-width: 6px;
  min-height: 6px;
}
tooltip {
  border-radius: 8px;
}
/* Tab controls: only the active header-bar tab is filled, like stock themes. */
headerbar stackswitcher > button:not(:checked):not(:active),
headerbar .stack-switcher > button:not(:checked):not(:active),
.titlebar:not(headerbar) stackswitcher > button:not(:checked):not(:active),
.titlebar:not(headerbar) .stack-switcher > button:not(:checked):not(:active),
notebook > header > tabs > tab:not(:checked):not(:active) {
  background-color: transparent;
  background-image: none;
  box-shadow: none;
}
notebook > header > tabs > tab {
  border-radius: 8px 8px 0 0;
}
selection {
  background-color: @theme_selected_bg_color;
  color: @theme_selected_fg_color;
}
link {
  color: @accent_bg_color;
}
progressbar progress {
  background-color: @theme_selected_bg_color;
}
"""


def render_gtk3_css(palette: Palette, mode: str, modern: bool = True) -> str:
    roles = palette.roles(mode)
    mapping = _gnome_colors(roles, mode)
    mapping.update(
        {
            "theme_bg_color": mapping["window_bg_color"],
            "theme_base_color": mapping["view_bg_color"],
            "theme_fg_color": mapping["window_fg_color"],
            "theme_text_color": mapping["view_fg_color"],
            "theme_selected_bg_color": mapping["accent_bg_color"],
            "theme_selected_fg_color": mapping["accent_fg_color"],
            "theme_unfocused_bg_color": mapping["window_bg_color"],
            "theme_unfocused_fg_color": mapping["window_fg_color"],
            "theme_unfocused_text_color": mapping["view_fg_color"],
            "theme_unfocused_base_color": mapping["view_bg_color"],
            "theme_unfocused_selected_bg_color": mapping["accent_bg_color"],
            "theme_unfocused_selected_fg_color": mapping["accent_fg_color"],
            "insensitive_bg_color": roles["surface_container_high"],
            "insensitive_fg_color": roles["on_surface_variant"],
            "insensitive_base_color": roles["surface_container"],
            "unfocused_insensitive_color": roles["on_surface_variant"],
            "borders": roles["outline_variant"],
            "unfocused_borders": roles["outline_variant"],
            "content_view_bg": mapping["view_bg_color"],
            "text_view_bg": mapping["view_bg_color"],
        }
    )

    lines = [
        f"/* Monet GNOME GTK3 layer · scheme: {palette.scheme} · mode: {mode} · engine: {palette.engine} */",
    ]
    for name, value in mapping.items():
        lines.append(f"@define-color {name} {value};")
    css = "\n".join(lines) + "\n"
    css += "\n" + _SWITCH_TWEAKS
    if modern:
        css += "\n" + _GTK3_MODERN_TWEAKS
    return css


def wrap_block(body: str) -> str:
    return f"{START_MARKER}\n{body.rstrip()}\n{END_MARKER}\n"


def upsert_css_block(path: Path, body: str) -> None:
    """Insert or replace the Monet block, preserving everything else."""
    existing = read_text(path) or ""
    without_block = _BLOCK_RE.sub("", existing).strip()
    if without_block:
        content = without_block + "\n\n" + wrap_block(body)
    else:
        content = wrap_block(body)
    atomic_write(path, content)


def remove_css_block(path: Path) -> None:
    existing = read_text(path)
    if existing is None or START_MARKER not in existing:
        return
    without_block = _BLOCK_RE.sub("", existing).strip()
    if without_block:
        atomic_write(path, without_block + "\n")
    else:
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def has_css_block(path: Path) -> bool:
    existing = read_text(path)
    return bool(existing and START_MARKER in existing and END_MARKER in existing)


def gtk4_targets() -> tuple[Path, Path]:
    return GTK4_CSS, GTK4_DARK_CSS


def gtk3_targets() -> tuple[Path, Path]:
    return GTK3_CSS, GTK3_DARK_CSS
