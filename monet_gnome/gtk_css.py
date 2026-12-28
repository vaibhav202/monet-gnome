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


def _gnome_colors(
    roles: dict[str, str], mode: str, tonal: dict[str, dict[int, str]] | None = None
) -> dict[str, str]:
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

    mapping = {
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

    if tonal:
        # Adwaita palette scales (blue_1..5, green_1..5, ...): apps and
        # theme rules may reference them directly, bypassing the semantic
        # defines above.  Map each scale onto the matching Monet tonal
        # palette so no stock Adwaita hues survive.
        def _tone(palette_name: str, want: int) -> str | None:
            scale = tonal.get(palette_name) or {}
            if not scale:
                return None
            return scale[min(scale, key=lambda tone: abs(tone - want))]

        scales = {
            "blue": "primary",
            "green": "success",
            "yellow": "warning",
            "orange": "warning",
            "red": "error",
            "purple": "tertiary",
            "brown": "tertiary",
        }
        steps = {1: 90, 2: 75, 3: 60, 4: 45, 5: 30}
        for prefix, hue in scales.items():
            for index, want in steps.items():
                value = _tone(hue, want)
                if value:
                    mapping[f"{prefix}_{index}"] = value
        for index, want in {1: 100, 2: 95, 3: 85, 4: 75, 5: 65}.items():
            value = _tone("neutral", want)
            if value:
                mapping[f"light_{index}"] = value
        for index, want in {1: 50, 2: 40, 3: 30, 4: 15, 5: 0}.items():
            value = _tone("neutral", want)
            if value:
                mapping[f"dark_{index}"] = value
    return mapping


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


_WINDOW_CONTROLS_TWEAKS = """\
/* Window-control buttons are flat in libadwaita styling; the circle
   belongs to the icon node only.  Without this, plain GTK4 apps using
   adw-gtk3's port show the generic button background (a rounded square)
   behind the circled icon. */
windowcontrols > button,
headerbar.default-decoration windowcontrols > button {
  background: none;
  box-shadow: none;
}
"""


# libadwaita's OSD/touch-selection/magnifier surfaces (and toggle groups
# inside them) intentionally stay dark and translucent in both modes, with
# their own white-on-black accent/standalone colors.  Those rules declare
# the same custom properties on the OSD node itself; when an OSD widget is
# also the root node, our higher-priority :root above would win, so restore
# libadwaita's declarations here after the palette.
_GTK4_OSD_PRESERVATION = """\
/* Keep libadwaita's translucent dark OSD surfaces and toggle groups. */
.osd popover > arrow,
.osd popover > contents,
popover.touch-selection > arrow,
popover.touch-selection > contents,
popover.magnifier > arrow,
popover.magnifier > contents,
.app-notification,
dialog-host > dialog.osd:not(progressbar):not(button):not(menubutton):not(splitbutton) sheet,
.osd:not(progressbar):not(button):not(menubutton):not(splitbutton):not(inline-view-switcher) {
  --accent-bg-color: rgb(255 255 255 / 75%);
  --accent-fg-color: rgb(0 0 0 / 75%);
  --scrollbar-outline-color: rgb(0 0 0 / 50%);
  --standalone-color-oklab: max(l, 0.85) a b;
  --accent-color: oklab(from var(--accent-bg-color) var(--standalone-color-oklab));
  --destructive-color: oklab(from var(--destructive-bg-color) var(--standalone-color-oklab));
  --success-color: oklab(from var(--success-bg-color) var(--standalone-color-oklab));
  --warning-color: oklab(from var(--warning-bg-color) var(--standalone-color-oklab));
  --error-color: oklab(from var(--error-bg-color) var(--standalone-color-oklab));
}

toggle-group.osd,
.osd toggle-group {
  --active-toggle-bg-color: white;
  --active-toggle-fg-color: rgb(0 0 0 / 80%);
}

toggle-group.osd:not(.flat) > toggle:checked,
.osd toggle-group:not(.flat) > toggle:checked {
  --accent-bg-color: rgb(0 0 0 / 75%);
  --accent-fg-color: white;
  --standalone-color-oklab: min(l, 0.5) a b;
  --accent-color: oklab(from var(--accent-bg-color) var(--standalone-color-oklab));
  --destructive-color: oklab(from var(--destructive-bg-color) var(--standalone-color-oklab));
  --success-color: oklab(from var(--success-bg-color) var(--standalone-color-oklab));
  --warning-color: oklab(from var(--warning-bg-color) var(--standalone-color-oklab));
  --error-color: oklab(from var(--error-bg-color) var(--standalone-color-oklab));
}
"""


def _accent_swatch_colors(roles: dict[str, str]) -> dict[str, str]:
    """Map libadwaita's nine accent swatches onto canonical Monet roles."""
    return {
        "blue": roles["primary"],
        "teal": roles["tertiary"],
        "green": roles["success"],
        "yellow": roles["warning"],
        "orange": roles["warning"],
        "red": roles["error"],
        "pink": roles["error"],
        "purple": roles["tertiary"],
        "slate": roles["secondary"],
    }


def _gtk4_root_variables(
    roles: dict[str, str], mode: str, mapping: dict[str, str]
) -> list[tuple[str, str]]:
    """All libadwaita :root custom properties, resolved to literal values."""
    variables: list[tuple[str, str]] = []
    # Adwaita palette scales (--blue-1 .. --dark-5) from _gnome_colors.
    for name, value in mapping.items():
        if re.fullmatch(
            r"(?:blue|green|yellow|orange|red|purple|brown|light|dark)_\d", name
        ):
            variables.append((name.replace("_", "-"), value))
    for name, value in _accent_swatch_colors(roles).items():
        variables.append((f"accent-{name}", value))

    variables.extend(
        [
            ("accent-bg-color", roles["primary"]),
            ("accent-fg-color", roles["on_primary"]),
            ("destructive-bg-color", roles["error"]),
            ("destructive-fg-color", roles["on_error"]),
            ("success-bg-color", roles["success"]),
            ("success-fg-color", roles["on_success"]),
            ("warning-bg-color", roles["warning"]),
            ("warning-fg-color", roles["on_warning"]),
            ("error-bg-color", roles["error"]),
            ("error-fg-color", roles["on_error"]),
            ("accent-color", roles["primary"]),
            ("destructive-color", roles["error"]),
            ("success-color", roles["success"]),
            ("warning-color", roles["warning"]),
            ("error-color", roles["error"]),
            ("window-bg-color", mapping["window_bg_color"]),
            ("window-fg-color", mapping["window_fg_color"]),
            ("view-bg-color", mapping["view_bg_color"]),
            ("view-fg-color", mapping["view_fg_color"]),
            ("headerbar-bg-color", mapping["headerbar_bg_color"]),
            ("headerbar-fg-color", mapping["headerbar_fg_color"]),
            ("headerbar-border-color", mapping["headerbar_border_color"]),
            ("headerbar-backdrop-color", mapping["headerbar_backdrop_color"]),
            ("headerbar-shade-color", mapping["headerbar_shade_color"]),
            ("headerbar-darker-shade-color", mapping["headerbar_darker_shade_color"]),
            ("sidebar-bg-color", mapping["sidebar_bg_color"]),
            ("sidebar-fg-color", mapping["sidebar_fg_color"]),
            ("sidebar-backdrop-color", mapping["sidebar_backdrop_color"]),
            ("sidebar-border-color", mapping["sidebar_border_color"]),
            ("sidebar-shade-color", mapping["sidebar_shade_color"]),
            ("secondary-sidebar-bg-color", mapping["secondary_sidebar_bg_color"]),
            ("secondary-sidebar-fg-color", mapping["secondary_sidebar_fg_color"]),
            (
                "secondary-sidebar-backdrop-color",
                mapping["secondary_sidebar_backdrop_color"],
            ),
            (
                "secondary-sidebar-border-color",
                mapping["secondary_sidebar_border_color"],
            ),
            (
                "secondary-sidebar-shade-color",
                mapping["secondary_sidebar_shade_color"],
            ),
            ("card-bg-color", mapping["card_bg_color"]),
            ("card-fg-color", mapping["card_fg_color"]),
            ("card-shade-color", mapping["card_shade_color"]),
            ("dialog-bg-color", mapping["dialog_bg_color"]),
            ("dialog-fg-color", mapping["dialog_fg_color"]),
            ("popover-bg-color", mapping["popover_bg_color"]),
            ("popover-fg-color", mapping["popover_fg_color"]),
            ("popover-shade-color", mapping["popover_shade_color"]),
            ("thumbnail-bg-color", mapping["thumbnail_bg_color"]),
            ("thumbnail-fg-color", mapping["thumbnail_fg_color"]),
            ("shade-color", mapping["shade_color"]),
            ("scrollbar-outline-color", mapping["scrollbar_outline_color"]),
        ]
    )
    dark = mode == "dark"
    variables.extend(
        [
            (
                "active-toggle-bg-color",
                roles["surface_variant"]
                if dark
                else roles["surface_container_lowest"],
            ),
            ("active-toggle-fg-color", roles["on_surface"]),
            ("overview-bg-color", roles["surface_container"]),
            ("overview-fg-color", roles["on_surface"]),
        ]
    )
    return variables


def _gtk4_surface_tweaks(roles: dict[str, str], mode: str) -> str:
    """Replace libadwaita's remaining hardcoded surface literals with roles."""
    dark = mode == "dark"
    device_bg = roles["surface_container_low"] if dark else roles["inverse_surface"]
    device_fg = roles["on_surface"] if dark else roles["inverse_on_surface"]
    shell_bar = roles["surface_container_lowest"] if dark else roles["surface"]
    toast_bg = (
        roles["surface_container_highest"] if dark else roles["inverse_surface"]
    )
    toast_fg = roles["on_surface"] if dark else roles["inverse_on_surface"]
    return f"""\
/* libadwaita surface literals (neutral selection, device bezel/shell bars,
   toast and banner color) mapped through the Monet palette. */
filechooser columnview > listview,
filechooser treeview.view > listview,
filechooser window.print:not(.ssd-frame) treeview.dialog-action-box > listview,
window.print:not(.ssd-frame) filechooser treeview.dialog-action-box > listview,
filechooser gridview,
filechooser placesview > stack > scrolledwindow list {{
  --accent-bg-color: {roles["outline"]};
  --accent-color: {roles["outline"]};
}}

adaptive-preview .device-view:not(.highlight) {{
  background: {device_bg};
  color: {device_fg};
}}

adaptive-preview .device-view:not(.highlight) .screen-view .shell-top-bar,
adaptive-preview .device-view:not(.highlight) .screen-view .shell-bottom-bar {{
  background: {shell_bar};
}}

toast {{
  background-color: {toast_bg};
  color: {toast_fg};
}}

banner {{
  --banner-color: {roles["outline"]};
}}
"""


def render_gtk4_css(palette: Palette, mode: str) -> str:
    roles = palette.roles(mode)
    mapping = _gnome_colors(roles, mode, palette.tonal)
    lines = [
        f"/* Monet GNOME · scheme: {palette.scheme} · mode: {mode} · engine: {palette.engine} */",
    ]
    for name, value in mapping.items():
        lines.append(f"@define-color {name} {value};")
    # Stylesheets (libadwaita's own and adw-gtk3's GTK4 port) expose the
    # accent as CSS variables frozen from their built-in default blue at
    # parse time; redefining @accent_bg_color alone does not reach
    # var()-based rules (progress bars, scales, links) in plain GTK4 apps.
    # Emit every libadwaita root variable as a literal so neither the stock
    # light defaults nor the prefer-dark @media block leak through.
    lines.append("")
    lines.append("/* Monet palette as libadwaita root variables (literal values). */")
    lines.append(":root {")
    for name, value in _gtk4_root_variables(roles, mode, mapping):
        lines.append(f"  --{name}: {value};")
    lines.append("}")
    css = "\n".join(lines) + "\n\n" + _GTK4_OSD_PRESERVATION
    css += "\n" + _gtk4_surface_tweaks(roles, mode)
    css += "\n" + _GTK4_TAB_TWEAKS
    css += "\n" + _SWITCH_TWEAKS
    css += "\n" + _WINDOW_CONTROLS_TWEAKS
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
button.circular {
  border-radius: 9999px;
}
button.osd {
  border-radius: 5px;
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
*:link {
  color: @accent_bg_color;
}
progressbar progress {
  background-color: @theme_selected_bg_color;
}
/* Dialogs (About, preferences): flat libadwaita-like surfaces instead of
   stock Adwaita's gray dialog boxes. */
dialog, dialog.background {
  background-color: @theme_bg_color;
  color: @theme_fg_color;
}
dialog .background {
  background-color: @theme_bg_color;
}
/* Header-bar linked groups (About/Credits/License, stack switchers):
   transparent until checked, like a libadwaita switcher. */
headerbar .linked > button:not(:checked) {
  background-color: transparent;
  background-image: none;
  border-color: transparent;
  box-shadow: none;
}
headerbar .linked > button:checked {
  background-color: alpha(@accent_bg_color, 0.28);
}
/* Uniform title buttons and comfortable button padding, as in libadwaita. */
button.titlebutton {
  min-width: 28px;
  min-height: 28px;
  padding: 0;
}
.linked button {
  padding: 5px 10px;
}
switch {
  min-width: 52px;
  min-height: 28px;
  border-radius: 999px;
}
switch > slider {
  min-width: 20px;
  min-height: 20px;
  border-radius: 999px;
}
/* Flat header-bar buttons like libadwaita: no gradient boxes or shadows. */
headerbar button {
  background-color: transparent;
  background-image: none;
  border-color: transparent;
  box-shadow: none;
  text-shadow: none;
  padding: 5px 8px;
}
headerbar button:hover {
  background-color: alpha(@theme_fg_color, 0.08);
}
headerbar button:active, headerbar button:checked {
  background-color: alpha(@theme_fg_color, 0.12);
}
/* Menus/popovers: inset rounded rows, Monet hover/selection, and no
   dashed focus boxes (Adwaita's global rule dashes every outline). */
menu, .menu, .context-menu {
  padding: 6px;
}
menuitem {
  margin: 1px 2px;
}
menu menuitem:hover, .menu menuitem:hover, .context-menu menuitem:hover,
modelbutton.flat:hover, .menuitem.button.flat:hover {
  background-color: alpha(@theme_fg_color, 0.10);
}
modelbutton.flat:selected, .menuitem.button.flat:selected {
  background-color: alpha(@theme_fg_color, 0.14);
}
menuitem:focus, modelbutton:focus {
  outline: none;
  box-shadow: none;
}
popover.background {
  padding: 6px;
}
/* Checked toggles use the Monet accent instead of Adwaita blue. */
check:checked, radio:checked,
.content-view check:checked, .content-view radio:checked {
  background-color: @theme_selected_bg_color;
  background-image: none;
  border-color: @theme_selected_bg_color;
  color: @theme_selected_fg_color;
}
/* Adwaita hardcodes #353535 surfaces; follow the Monet window color. */
.background {
  background-color: @theme_bg_color;
  color: @theme_fg_color;
}
.background:backdrop {
  background-color: @theme_bg_color;
}
textview border {
  background-color: @theme_bg_color;
}
/* Adwaita hardcodes several surfaces (#353535/#313131/#2d2d2d and blue
   #15539e selections); follow the Monet palette instead. */
.view, iconview, .view text, iconview text, textview text {
  background-color: @theme_base_color;
  color: @theme_text_color;
}
.sidebar, stacksidebar.sidebar {
  background-color: shade(@theme_bg_color, 0.92);
}
.sidebar:backdrop, stacksidebar.sidebar:backdrop {
  background-color: shade(@theme_bg_color, 0.92);
}
notebook > stack:not(:only-child), notebook > stack:not(:only-child):backdrop {
  background-color: @theme_bg_color;
}
notebook > header.top > tabs > tab:checked {
  box-shadow: inset 0 -4px @accent_bg_color;
}
notebook > header.bottom > tabs > tab:checked {
  box-shadow: inset 0 4px @accent_bg_color;
}
notebook > header.left > tabs > tab:checked {
  box-shadow: inset -4px 0 @accent_bg_color;
}
notebook > header.right > tabs > tab:checked {
  box-shadow: inset 4px 0 @accent_bg_color;
}
.sidebar row {
  border-radius: 8px;
  margin: 2px 6px;
}
row:selected, .sidebar row:selected, stacksidebar row:selected {
  background-color: alpha(@theme_fg_color, 0.12);
  color: @theme_fg_color;
}
entry selection, textview text selection, .view text selection {
  background-color: @theme_selected_bg_color;
  color: @theme_selected_fg_color;
}
frame > border, .frame {
  border-color: @borders;
}
toolbar, messagedialog .titlebar {
  background-color: @theme_bg_color;
}
/* Dialog header-bar switchers are pills, like libadwaita view switchers,
   not joined segments. */
dialog headerbar .linked > button {
  border-radius: 9999px;
  margin: 3px 2px;
}
dialog headerbar .linked:not(.vertical) > button:dir(ltr):not(:first-child),
dialog headerbar .linked:not(.vertical) > button:dir(rtl):not(:last-child),
dialog headerbar .linked:not(.vertical) > button:dir(ltr):not(:last-child),
dialog headerbar .linked:not(.vertical) > button:dir(rtl):not(:first-child) {
  border-radius: 9999px;
}
/* Close title buttons get the subtle circular background libadwaita uses. */
button.titlebutton.close {
  background-color: alpha(@theme_fg_color, 0.08);
  min-width: 24px;
  min-height: 24px;
}
button.titlebutton.close:hover,
button.titlebutton.close:active {
  background-color: alpha(@theme_fg_color, 0.14);
}
button.titlebutton.close:hover:active {
  background-color: alpha(@theme_fg_color, 0.18);
}
/* Button base/hover/active backgrounds are left to the theme: adw-gtk3
   derives them from @window_fg_color/@window_bg_color (now Monet colors),
   and a user-provider rule would otherwise override flat, OSD, linked and
   suggested/destructive variants wholesale.  Only disabled text gets the
   readable Monet insensitive foreground. */
button:disabled, entry:disabled, label:disabled {
  color: @insensitive_fg_color;
}
.gtkstyle-fallback {
  background-color: @theme_bg_color;
  color: @theme_fg_color;
}
menubar {
  background-color: @theme_bg_color;
}
menubar > menuitem:hover, .menubar > menuitem:hover {
  color: @accent_bg_color;
  box-shadow: inset 0 -3px @accent_bg_color;
}
toolbar {
  background-color: @theme_bg_color;
}
popover.background:backdrop {
  background-color: @popover_bg_color;
}
notebook > header tab:backdrop:checked.reorderable-page {
  background-color: @theme_bg_color;
}
scrollbar slider {
  background-color: alpha(@theme_fg_color, 0.28);
  border: none;
}
scrollbar slider:hover {
  background-color: alpha(@theme_fg_color, 0.40);
}
scrollbar slider:hover:active, scrollbar button:active,
scrollbar button:checked {
  background-color: alpha(@theme_fg_color, 0.55);
}
scale trough {
  background-color: alpha(@theme_fg_color, 0.15);
}
scale highlight {
  background-color: @theme_selected_bg_color;
}
switch {
  background-color: alpha(@theme_fg_color, 0.15);
}
progressbar trough {
  background-color: alpha(@theme_fg_color, 0.12);
}
tooltip {
  background-color: @popover_bg_color;
  color: @popover_fg_color;
}
/* adw-gtk3 hardcodes white text on the tooltip's label; override it so
   light-mode tooltips (now popover surfaces) keep readable dark text. */
tooltip * {
  background-color: transparent;
  color: @popover_fg_color;
  text-shadow: none;
}
.view:selected, iconview:selected, treeview.view:selected,
flowbox flowboxchild:selected, .content-view .tile:selected {
  background-color: alpha(@theme_selected_bg_color, 0.25);
  color: @theme_fg_color;
}
actionbar, actionbar > revealer > box {
  background-color: transparent;
}
actionbar > revealer > box {
  border-top: 1px solid @borders;
}
calendar:selected {
  background-color: @theme_selected_bg_color;
  color: @theme_selected_fg_color;
}
combobox:drop(active) button.combo, button:drop(active) {
  border-color: @accent_bg_color;
  box-shadow: inset 0 0 0 1px @accent_bg_color;
  color: @accent_bg_color;
}
rubberband {
  border-color: @accent_bg_color;
  background-color: alpha(@accent_bg_color, 0.20);
}
stacksidebar row.needs-attention > label,
.stack-switcher > button.needs-attention > label,
.stack-switcher > button.needs-attention > image {
  background-image: -gtk-gradient(radial, center center, 0, center center, 0.5, to(@accent_bg_color), to(transparent)), -gtk-gradient(radial, center center, 0, center center, 0.45, to(rgba(0, 0, 0, 0.834353)), to(transparent));
}
/* Suggested and destructive actions: solid on-accent/on-error pairs so both
   modes stay legible.  adw-gtk3's stock rules blend white into the accent
   and keep white text, which leaves white-on-pale-accent in dark mode; this
   layer has user-provider priority, so these rules replace the theme's rules
   for dialogs, lists, popovers and header bars alike. */
button.suggested-action {
  background-color: @accent_bg_color;
  background-image: none;
  color: @accent_fg_color;
  box-shadow: none;
  text-shadow: none;
  -gtk-icon-shadow: none;
}
button.suggested-action:hover {
  background-color: mix(@accent_bg_color, @accent_fg_color, 0.08);
  color: @accent_fg_color;
}
button.suggested-action:active,
button.suggested-action:checked {
  background-color: mix(@accent_bg_color, @accent_fg_color, 0.12);
  color: @accent_fg_color;
}
button.suggested-action:active:hover,
button.suggested-action:checked:hover {
  background-color: mix(@accent_bg_color, @accent_fg_color, 0.12);
  color: @accent_fg_color;
}
button.suggested-action:disabled,
button.suggested-action:disabled:hover,
button.suggested-action:disabled:active,
button.suggested-action:disabled:checked,
button.suggested-action:disabled:backdrop {
  background-color: @insensitive_bg_color;
  background-image: none;
  color: @insensitive_fg_color;
  box-shadow: none;
  text-shadow: none;
  -gtk-icon-shadow: none;
}
button.suggested-action.flat {
  background-color: transparent;
  background-image: none;
  color: @accent_bg_color;
  box-shadow: none;
  text-shadow: none;
  -gtk-icon-shadow: none;
}
button.suggested-action.flat:hover {
  background-color: @card_bg_color;
  color: @accent_bg_color;
}
button.suggested-action.flat:active,
button.suggested-action.flat:checked {
  background-color: @thumbnail_bg_color;
  color: @accent_bg_color;
}
button.suggested-action.flat:disabled,
button.suggested-action.flat:disabled:hover,
button.suggested-action.flat:disabled:active,
button.suggested-action.flat:disabled:checked {
  background-color: transparent;
  background-image: none;
  color: @insensitive_fg_color;
  box-shadow: none;
  text-shadow: none;
  -gtk-icon-shadow: none;
}
button.destructive-action {
  background-color: @destructive_bg_color;
  background-image: none;
  color: @destructive_fg_color;
  box-shadow: none;
  text-shadow: none;
  -gtk-icon-shadow: none;
}
button.destructive-action:hover {
  background-color: mix(@destructive_bg_color, @destructive_fg_color, 0.08);
  color: @destructive_fg_color;
}
button.destructive-action:active,
button.destructive-action:checked {
  background-color: mix(@destructive_bg_color, @destructive_fg_color, 0.12);
  color: @destructive_fg_color;
}
button.destructive-action:active:hover,
button.destructive-action:checked:hover {
  background-color: mix(@destructive_bg_color, @destructive_fg_color, 0.12);
  color: @destructive_fg_color;
}
button.destructive-action:disabled,
button.destructive-action:disabled:hover,
button.destructive-action:disabled:active,
button.destructive-action:disabled:checked,
button.destructive-action:disabled:backdrop {
  background-color: @insensitive_bg_color;
  background-image: none;
  color: @insensitive_fg_color;
  box-shadow: none;
  text-shadow: none;
  -gtk-icon-shadow: none;
}
button.destructive-action.flat {
  background-color: transparent;
  background-image: none;
  color: @destructive_color;
  box-shadow: none;
  text-shadow: none;
  -gtk-icon-shadow: none;
}
button.destructive-action.flat:hover {
  background-color: @card_bg_color;
  color: @destructive_color;
}
button.destructive-action.flat:active,
button.destructive-action.flat:checked {
  background-color: @thumbnail_bg_color;
  color: @destructive_color;
}
button.destructive-action.flat:disabled,
button.destructive-action.flat:disabled:hover,
button.destructive-action.flat:disabled:active,
button.destructive-action.flat:disabled:checked {
  background-color: transparent;
  background-image: none;
  color: @insensitive_fg_color;
  box-shadow: none;
  text-shadow: none;
  -gtk-icon-shadow: none;
}
/* In selection-mode header bars the bar itself is accent-colored, so the
   suggested button keeps the neutral window surface like stock adw-gtk3. */
.selection-mode .titlebar:not(headerbar) button.suggested-action,
.selection-mode.titlebar:not(headerbar) button.suggested-action,
.selection-mode headerbar button.suggested-action,
headerbar.selection-mode button.suggested-action {
  background-color: @window_bg_color;
  background-image: none;
  color: @window_fg_color;
  border-color: transparent;
}
.selection-mode .titlebar:not(headerbar) button.suggested-action:hover,
.selection-mode.titlebar:not(headerbar) button.suggested-action:hover,
.selection-mode headerbar button.suggested-action:hover,
headerbar.selection-mode button.suggested-action:hover {
  background-color: mix(@window_bg_color, @window_fg_color, 0.08);
  color: @window_fg_color;
}
.selection-mode .titlebar:not(headerbar) button.suggested-action:active,
.selection-mode .titlebar:not(headerbar) button.suggested-action:checked,
.selection-mode.titlebar:not(headerbar) button.suggested-action:active,
.selection-mode.titlebar:not(headerbar) button.suggested-action:checked,
.selection-mode headerbar button.suggested-action:active,
.selection-mode headerbar button.suggested-action:checked,
headerbar.selection-mode button.suggested-action:active,
headerbar.selection-mode button.suggested-action:checked {
  background-color: mix(@window_bg_color, @window_fg_color, 0.12);
  color: @window_fg_color;
}
.selection-mode .titlebar:not(headerbar) button.suggested-action:disabled,
.selection-mode.titlebar:not(headerbar) button.suggested-action:disabled,
.selection-mode headerbar button.suggested-action:disabled,
headerbar.selection-mode button.suggested-action:disabled {
  background-color: @insensitive_bg_color;
  color: @insensitive_fg_color;
}
"""



def _gtk3_surface_tweaks(roles: dict[str, str], mode: str) -> str:
    """Palette-derived storage-bar, terminal and temperature-scale colors."""
    if mode == "dark":
        terminal_bg = roles["surface_container_lowest"]
        terminal_fg = roles["on_surface"]
        terminal_backdrop = roles["surface_container_low"]
        terminal_backdrop_fg = roles["on_surface"]
    else:
        terminal_bg = roles["inverse_surface"]
        terminal_fg = roles["inverse_on_surface"]
        terminal_backdrop = roles["on_surface_variant"]
        terminal_backdrop_fg = roles["inverse_on_surface"]
    # GNOME Disks storage bar categories map to Material role pairs so the
    # icons stay legible against their chips in both light and dark modes.
    storage_categories = (
        ("app", "tertiary_container", "on_tertiary_container"),
        ("audio", "warning_container", "on_warning_container"),
        ("files", "primary_container", "on_primary_container"),
        ("photo", "success_container", "on_success_container"),
        ("video", "error_container", "on_error_container"),
        ("swap", "error", "on_error"),
        ("ext4", "success", "on_success"),
        ("ext3", "tertiary", "on_tertiary"),
        ("ext2", "success_container", "on_success_container"),
        ("fat16", "warning", "on_warning"),
        ("fat32", "warning", "on_warning"),
        ("btrfs", "primary", "on_primary"),
        ("xfs", "secondary_container", "on_secondary_container"),
        ("ntfs", "warning_container", "on_warning_container"),
        ("luks", "secondary", "on_secondary"),
        ("lvm", "tertiary", "on_tertiary"),
        ("none", "primary_container", "on_primary_container"),
        ("unused", "surface_variant", "on_surface_variant"),
    )
    lines = [
        "/* Palette-derived GTK3 surfaces (storage bar, terminal, temperature). */",
        ".storage-bar .disk-bar {",
        f"  background-color: {roles['surface_variant']};",
        "}",
        ".storage-bar .fill-block {",
        f"  background-color: {roles['surface_container_high']};",
        f"  border-color: {roles['outline_variant']};",
        "}",
        ".storage-bar .fill-block image {",
        f"  color: {roles['on_surface_variant']};",
        "}",
        ".storage-bar .empty-block {",
        f"  background-color: {roles['surface_container']};",
        f"  border-color: {roles['outline_variant']};",
        "}",
        ".storage-bar .empty-block image,",
        ".storage-bar .legend image {",
        f"  color: {roles['on_surface_variant']};",
        "}",
    ]
    for key, bg_role, fg_role in storage_categories:
        lines.extend(
            [
                f".storage-bar .{key} {{",
                f"  background-color: {roles[bg_role]};",
                "}",
                f".storage-bar .{key} image {{",
                f"  color: {roles[fg_role]};",
                "}",
            ]
        )
    fs = (
        "ext2", "ext3", "ext4", "fat16", "fat32", "btrfs", "xfs",
        "ntfs", "luks", "lvm", "none", "swap", "unused",
    )
    outline = roles["outline_variant"]
    lines.extend(
        [
            ", ".join(f".storage-bar .{name}" for name in fs) + " {",
            f"  box-shadow: inset 0 -2px {outline}, inset 1px 0 {outline}, inset -1px 0 {outline};",
            "}",
            ".terminal, .terminal text {",
            f"  background-color: {terminal_bg};",
            f"  color: {terminal_fg};",
            "}",
            ".terminal:backdrop, .terminal text:backdrop {",
            f"  background-color: {terminal_backdrop};",
            f"  color: {terminal_backdrop_fg};",
            "}",
            ".terminal selection, .terminal text selection {",
            f"  background-color: {roles['primary']};",
            f"  color: {roles['on_primary']};",
            "}",
            "scale.temperature trough {",
            "  background-image: linear-gradient(to right, alpha(@accent_bg_color, 0.4), @borders, @warning_bg_color);",
            "}",
            "scale.temperature:dir(rtl) trough {",
            "  background-image: linear-gradient(to left, alpha(@accent_bg_color, 0.4), @borders, @warning_bg_color);",
            "}",
        ]
    )
    return "\n".join(lines) + "\n"


def render_gtk3_css(palette: Palette, mode: str, modern: bool = True) -> str:
    roles = palette.roles(mode)
    mapping = _gnome_colors(roles, mode, palette.tonal)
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
            "wm_bg_a": f"shade({mapping['headerbar_bg_color']}, 1.2)",
            "wm_bg_b": mapping["headerbar_bg_color"],
            "wm_title": mapping["headerbar_fg_color"],
            "wm_unfocused_title": mapping["headerbar_fg_color"],
            "wm_highlight": "rgba(0, 0, 0, 0)",
            "wm_borders_edge": f"alpha({mapping['headerbar_fg_color']}, 0.07)",
            "wm_shadow": "alpha(black, 0.35)",
            "wm_border": "alpha(black, 0.18)",
            "wm_button_hover_color_a": f"shade({mapping['headerbar_bg_color']}, 1.3)",
            "wm_button_hover_color_b": mapping["headerbar_bg_color"],
            "wm_button_active_color_a": f"shade({mapping['headerbar_bg_color']}, 0.85)",
            "wm_button_active_color_b": f"shade({mapping['headerbar_bg_color']}, 0.89)",
            "wm_button_active_color_c": f"shade({mapping['headerbar_bg_color']}, 0.9)",
        }
    )

    lines = [
        f"/* Monet GNOME GTK3 layer · scheme: {palette.scheme} · mode: {mode} · engine: {palette.engine} */",
    ]
    for name, value in mapping.items():
        lines.append(f"@define-color {name} {value};")
    css = "\n".join(lines) + "\n"
    css += "\n" + _SWITCH_TWEAKS
    css += "\n" + _gtk3_surface_tweaks(roles, mode)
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
