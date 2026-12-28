import unittest

from tests.common import reset_environment
from monet_gnome import colors, gtk_css
from monet_gnome.palette import build_builtin_palette


class GtkCssTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_environment()
        self.palette = build_builtin_palette("#a2c630", "tonal-spot")

    def test_gtk4_css_defines_gnome_colors(self) -> None:
        css = gtk_css.render_gtk4_css(self.palette, "dark")
        roles = self.palette.dark
        self.assertIn("@define-color accent_bg_color " + roles["primary"], css)
        # CSS-variable forms too: plain GTK4 stylesheets freeze --accent-*
        # from their built-in blue at parse time (progress bars, links).
        self.assertIn("--accent-bg-color: " + roles["primary"], css)
        self.assertIn("--accent-fg-color: " + roles["on_primary"], css)
        # Adwaita palette scales map onto Monet tonal palettes so no
        # stock hues survive for apps referencing them directly.
        tonal = self.palette.tonal["primary"]
        nearest60 = tonal[min(tonal, key=lambda tone: abs(tone - 60))]
        self.assertIn("@define-color blue_3 " + nearest60, css)
        self.assertNotIn("@define-color blue_3 #3584e4", css)
        error_tonal = self.palette.tonal["error"]
        nearest45 = error_tonal[min(error_tonal, key=lambda tone: abs(tone - 45))]
        self.assertIn("@define-color red_4 " + nearest45, css)
        # Window-control buttons stay flat (no square button background
        # behind the circled icon in plain GTK4 apps).
        self.assertIn("windowcontrols > button", css)
        self.assertIn("headerbar.default-decoration windowcontrols > button", css)
        self.assertIn("@define-color window_bg_color", css)
        self.assertIn("@define-color popover_bg_color", css)
        self.assertIn("@define-color sidebar_bg_color", css)
        self.assertIn("@define-color success_color", css)

    def test_gtk4_root_variables_cover_libadwaita_defaults(self) -> None:
        for mode in ("light", "dark"):
            css = gtk_css.render_gtk4_css(self.palette, mode)
            roles = self.palette.roles(mode)
            root = css[css.index(":root {"):css.index("}", css.index(":root {")) + 1]
            # Literal values only: no unresolved @named-color or var() refs.
            self.assertNotIn("var(--", root)
            self.assertNotIn(": @", root)
            expected = {
                "accent-bg-color": roles["primary"],
                "accent-fg-color": roles["on_primary"],
                "accent-color": roles["primary"],
                "destructive-bg-color": roles["error"],
                "destructive-fg-color": roles["on_error"],
                "destructive-color": roles["error"],
                "success-bg-color": roles["success"],
                "success-fg-color": roles["on_success"],
                "success-color": roles["success"],
                "warning-bg-color": roles["warning"],
                "warning-fg-color": roles["on_warning"],
                "warning-color": roles["warning"],
                "error-bg-color": roles["error"],
                "error-fg-color": roles["on_error"],
                "error-color": roles["error"],
                "window-bg-color": gtk_css._gnome_colors(roles, mode)["window_bg_color"],
                "window-fg-color": roles["on_surface"],
                "view-bg-color": gtk_css._gnome_colors(roles, mode)["view_bg_color"],
                "view-fg-color": roles["on_surface"],
                "headerbar-bg-color": gtk_css._gnome_colors(roles, mode)["headerbar_bg_color"],
                "headerbar-fg-color": roles["on_surface"],
                "sidebar-bg-color": gtk_css._gnome_colors(roles, mode)["sidebar_bg_color"],
                "sidebar-fg-color": roles["on_surface"],
                "secondary-sidebar-bg-color": gtk_css._gnome_colors(roles, mode)["secondary_sidebar_bg_color"],
                "secondary-sidebar-fg-color": roles["on_surface"],
                "card-bg-color": gtk_css._gnome_colors(roles, mode)["card_bg_color"],
                "card-fg-color": roles["on_surface"],
                "dialog-bg-color": gtk_css._gnome_colors(roles, mode)["dialog_bg_color"],
                "dialog-fg-color": roles["on_surface"],
                "popover-bg-color": gtk_css._gnome_colors(roles, mode)["popover_bg_color"],
                "popover-fg-color": roles["on_surface"],
                "thumbnail-bg-color": gtk_css._gnome_colors(roles, mode)["thumbnail_bg_color"],
                "thumbnail-fg-color": roles["on_surface_variant"],
                "shade-color": gtk_css._gnome_colors(roles, mode)["shade_color"],
                "scrollbar-outline-color": gtk_css._gnome_colors(roles, mode)["scrollbar_outline_color"],
                "active-toggle-bg-color": (
                    roles["surface_variant"]
                    if mode == "dark"
                    else roles["surface_container_lowest"]
                ),
                "active-toggle-fg-color": roles["on_surface"],
                "overview-bg-color": roles["surface_container"],
                "overview-fg-color": roles["on_surface"],
            }
            for name, value in expected.items():
                self.assertIn(f"  --{name}: {value};", root, f"{mode} --{name}")
            # Adwaita palette scale + accent swatch CSS variables exist too.
            tonal = self.palette.tonal["primary"]
            nearest90 = tonal[min(tonal, key=lambda tone: abs(tone - 90))]
            self.assertIn(f"  --blue-1: {nearest90};", root)
            self.assertIn(f"  --accent-blue: {roles['primary']};", root)
            for swatch in (
                "blue", "teal", "green", "yellow", "orange",
                "red", "pink", "purple", "slate",
            ):
                self.assertIn(f"  --accent-{swatch}: ", root)
            for scale in ("blue", "green", "yellow", "orange", "red", "purple", "brown", "light", "dark"):
                for step in range(1, 6):
                    self.assertIn(f"  --{scale}-{step}: ", root)
            # Leave opacities, radii and the standalone oklab transform alone.
            for untouched in (
                "--standalone-color-oklab",
                "--border-opacity",
                "--dim-opacity",
                "--disabled-opacity",
                "--window-radius",
            ):
                self.assertNotIn(untouched, root)

    def test_gtk4_osd_and_toggle_group_appearance_preserved(self) -> None:
        css = gtk_css.render_gtk4_css(self.palette, "light")
        self.assertGreater(
            css.index("--accent-bg-color: rgb(255 255 255 / 75%);"),
            css.index("  --overview-fg-color:"),
        )
        self.assertIn("--accent-fg-color: rgb(0 0 0 / 75%);", css)
        self.assertIn("--standalone-color-oklab: max(l, 0.85) a b;", css)
        self.assertIn("--active-toggle-bg-color: white;", css)
        self.assertIn("--active-toggle-fg-color: rgb(0 0 0 / 80%);", css)
        self.assertIn("--accent-bg-color: rgb(0 0 0 / 75%);", css)
        self.assertIn("--accent-fg-color: white;", css)
        self.assertIn("--standalone-color-oklab: min(l, 0.5) a b;", css)
        self.assertIn("dialog-host > dialog.osd:not(progressbar):not(button):not(menubutton):not(splitbutton) sheet", css)
        self.assertIn("toggle-group.osd:not(.flat) > toggle:checked", css)

    def test_gtk4_literal_surfaces_follow_palette_roles(self) -> None:
        for mode in ("light", "dark"):
            css = gtk_css.render_gtk4_css(self.palette, mode)
            roles = self.palette.roles(mode)
            # File chooser's neutral selection accent uses outline, not #959595.
            self.assertIn(f"--accent-bg-color: {roles['outline']};", css)
            self.assertNotIn("#959595", css)
            # Toast, banner and adaptive-preview bezel/bars stay palette-driven.
            if mode == "light":
                self.assertIn(
                    f"toast {{\n  background-color: {roles['inverse_surface']};\n  color: {roles['inverse_on_surface']};\n}}",
                    css,
                )
                self.assertIn(
                    f"adaptive-preview .device-view:not(.highlight) {{\n  background: {roles['inverse_surface']};\n  color: {roles['inverse_on_surface']};\n}}",
                    css,
                )
                bar = roles["surface"]
            else:
                self.assertIn(
                    f"toast {{\n  background-color: {roles['surface_container_highest']};\n  color: {roles['on_surface']};\n}}",
                    css,
                )
                self.assertIn(
                    f"adaptive-preview .device-view:not(.highlight) {{\n  background: {roles['surface_container_low']};\n  color: {roles['on_surface']};\n}}",
                    css,
                )
                bar = roles["surface_container_lowest"]
            self.assertIn(
                f"adaptive-preview .device-view:not(.highlight) .screen-view .shell-top-bar,\n"
                f"adaptive-preview .device-view:not(.highlight) .screen-view .shell-bottom-bar {{\n"
                f"  background: {bar};\n}}",
                css,
            )
            self.assertIn(f"banner {{\n  --banner-color: {roles['outline']};\n}}", css)
            for literal in ("#101011", "#505053", "#7d7d83"):
                self.assertNotIn(literal, css)
            # Highlighted devices keep the theme's accent highlight rule.
            self.assertNotIn(".adaptive-preview .device-view {", css)

    def test_gtk4_root_palette_contrast_pairs(self) -> None:
        for seed in ("#3e5f91", "#a2c630", "#ff5500"):
            palette = build_builtin_palette(seed, "tonal-spot")
            for mode in ("light", "dark"):
                css = gtk_css.render_gtk4_css(palette, mode)
                roles = palette.roles(mode)
                window_bg = gtk_css._gnome_colors(roles, mode)["window_bg_color"]
                for role, var in (
                    ("primary", "accent"),
                    ("success", "success"),
                    ("warning", "warning"),
                    ("error", "error"),
                ):
                    color = roles[role]
                    self.assertIn(f"--{var}-color: {color};", css)
                    self.assertGreaterEqual(
                        colors.contrast_ratio(color, window_bg),
                        4.5,
                        f"{seed} {mode} {role} on window",
                    )
                for fg, bg in (
                    ("on_primary", "primary"),
                    ("on_error", "error"),
                    ("on_success", "success"),
                    ("on_warning", "warning"),
                    ("on_surface", "surface"),
                    ("on_surface_variant", "surface_container_high"),
                ):
                    self.assertGreaterEqual(
                        colors.contrast_ratio(roles[fg], roles[bg]),
                        4.5,
                        f"{seed} {mode} {fg}/{bg}",
                    )
                if mode == "light":
                    toast_fg, toast_bg = "inverse_on_surface", "inverse_surface"
                    bezel_fg, bezel_bg = "inverse_on_surface", "inverse_surface"
                else:
                    toast_fg, toast_bg = "on_surface", "surface_container_highest"
                    bezel_fg, bezel_bg = "on_surface", "surface_container_low"
                for fg, bg in ((toast_fg, toast_bg), (bezel_fg, bezel_bg)):
                    self.assertGreaterEqual(
                        colors.contrast_ratio(roles[fg], roles[bg]),
                        4.5,
                        f"{seed} {mode} {fg}/{bg}",
                    )

    def test_gtk4_sidebars_use_subtle_adaptive_borders(self) -> None:
        dark = gtk_css.render_gtk4_css(self.palette, "dark")
        light = gtk_css.render_gtk4_css(self.palette, "light")
        self.assertIn("@define-color sidebar_border_color rgba(0, 0, 6, 0.36);", dark)
        self.assertIn("@define-color secondary_sidebar_border_color rgba(0, 0, 6, 0.36);", dark)
        self.assertIn("@define-color headerbar_border_color rgba(0, 0, 6, 0.36);", dark)
        self.assertIn("@define-color sidebar_border_color rgba(0, 0, 6, 0.07);", light)
        self.assertIn("@define-color secondary_sidebar_border_color rgba(0, 0, 6, 0.07);", light)
        self.assertIn("@define-color headerbar_border_color rgba(0, 0, 6, 0.12);", light)
        for mode, css in (("dark", dark), ("light", light)):
            roles = self.palette.roles(mode)
            self.assertNotIn(f"@define-color sidebar_border_color {roles['outline_variant']};", css)
            self.assertNotIn(f"@define-color headerbar_border_color {roles['outline_variant']};", css)

    def test_dark_views_stay_close_to_window_background(self) -> None:
        dark = gtk_css.render_gtk4_css(self.palette, "dark")
        light = gtk_css.render_gtk4_css(self.palette, "light")
        roles_dark = self.palette.dark
        roles_light = self.palette.light
        self.assertIn(
            f"@define-color view_bg_color {roles_dark['surface_container_low']};", dark
        )
        self.assertIn(
            f"@define-color window_bg_color {roles_dark['surface_container_low']};", dark
        )
        self.assertNotIn(
            f"@define-color view_bg_color {roles_dark['surface']};", dark
        )
        self.assertIn(
            f"@define-color view_bg_color {roles_light['surface_container_lowest']};", light
        )

    def test_checked_switches_use_accent_track_and_on_accent_knob(self) -> None:
        for mode in ("dark", "light"):
            roles = self.palette.roles(mode)
            for css in (
                gtk_css.render_gtk4_css(self.palette, mode),
                gtk_css.render_gtk3_css(self.palette, mode, modern=False),
                gtk_css.render_gtk3_css(self.palette, mode, modern=True),
            ):
                self.assertIn(
                    "switch:checked {\n"
                    "  background-color: @accent_bg_color;\n"
                    "  color: @accent_fg_color;\n"
                    "}",
                    css,
                )
                self.assertIn(
                    "switch:checked > slider {\n"
                    "  background-color: @accent_fg_color;\n"
                    "  background-image: none;\n"
                    "}",
                    css,
                )
                # No literal-white knob/track in the switch rules (the
                # --accent-fg-color variable legitimately resolves to
                # white when on_primary is white).
                slider_rule = (
                    "switch:checked > slider {\n"
                    "  background-color: @accent_fg_color;\n"
                    "  background-image: none;\n"
                    "}"
                )
                switch_block = css[
                    css.index("switch:checked {") : css.index(slider_rule) + len(slider_rule)
                ]
                self.assertNotIn("#ffffff", switch_block)
            # M3 pairing: the on-accent indicator stays readable on the accent.
            self.assertGreaterEqual(
                colors.contrast_ratio(roles["on_primary"], roles["primary"]), 4.5
            )
        self.assertFalse(hasattr(gtk_css, "_switch_track_color"))
        # In dark mode the light accent gets a dark indicator, not a white knob.
        dark_roles = self.palette.dark
        self.assertLess(
            colors.relative_luminance(dark_roles["on_primary"]),
            colors.relative_luminance(dark_roles["primary"]),
        )

    def test_gtk4_css_only_active_tabs_are_filled(self) -> None:
        css = gtk_css.render_gtk4_css(self.palette, "dark")
        for selector in (
            "viewswitcher button.toggle",
            "viewswitcherbar button.toggle",
            "inline-view-switcher > toggle-group > toggle",
            "stackswitcher > button",
            "notebook > header > tabs > tab",
            "tabbar tabbox:not(.single-tab) tab",
        ):
            self.assertIn(selector, css)
        # Like stock Adwaita, inactive tabs have no background at rest...
        self.assertIn("background-color: transparent;", css)
        self.assertNotIn("alpha(currentColor, 0.10)", css)
        self.assertNotIn("alpha(currentColor, 0.15)", css)
        # ...hovering an inactive tab gets only a faint wash...
        self.assertIn("background-color: alpha(currentColor, 0.05);", css)
        # ...and only the active/checked tab is filled, with the accent tint.
        self.assertIn("background-color: alpha(@accent_bg_color, 0.28);", css)
        self.assertIn("background-color: alpha(@accent_bg_color, 0.34);", css)
        self.assertIn("viewswitcher button.toggle:hover", css)
        self.assertIn("viewswitcher button.toggle:checked", css)
        self.assertIn("viewswitcherbar button.toggle:checked", css)
        self.assertIn(
            "inline-view-switcher > toggle-group {\n  background-color: transparent;",
            css,
        )
        self.assertIn("inline-view-switcher > toggle-group > toggle:hover", css)
        self.assertIn("inline-view-switcher > toggle-group > toggle:checked", css)
        self.assertIn("inline-view-switcher > toggle-group > toggle:active", css)
        self.assertIn("inline-view-switcher > toggle-group > toggle:checked:hover", css)
        # Standalone AdwToggleGroup controls (e.g. GNOME Settings) keep stock CSS.
        self.assertNotIn("\ntoggle-group > toggle", css)

    def test_gtk3_css_has_legacy_names_and_optional_tweaks(self) -> None:
        modern = gtk_css.render_gtk3_css(self.palette, "light", modern=True)
        self.assertIn("@define-color theme_bg_color", modern)
        self.assertIn("@define-color theme_selected_bg_color " + self.palette.light["primary"], modern)
        self.assertIn("@define-color sidebar_border_color rgba(0, 0, 6, 0.07);", modern)
        self.assertIn("@define-color headerbar_border_color rgba(0, 0, 6, 0.12);", modern)
        self.assertIn("headerbar, .titlebar", modern)
        self.assertIn("@define-color accent_bg_color", modern)
        # The generic button radius must not turn titlebar buttons into squares.
        self.assertIn("button.titlebutton:not(.appmenu)", modern)
        self.assertIn("border-radius: 9999px;", modern)
        self.assertLess(modern.index("button {\n"), modern.index("button.titlebutton:not(.appmenu) {"))
        # Linked button groups (stack switcher tabs, path bars) stay joined:
        # only their outer corners are rounded.
        self.assertIn(".linked:not(.vertical) > button:dir(ltr):not(:first-child)", modern)
        self.assertIn(".linked:not(.vertical) > button:dir(ltr):not(:last-child)", modern)
        self.assertIn(".linked.vertical > button:not(:first-child)", modern)
        # Window-manager gradient stops and hardcoded-Adwaita overrides.
        self.assertIn("@define-color wm_bg_b", modern)
        self.assertIn("headerbar button {", modern)
        self.assertIn("check:checked, radio:checked", modern)
        self.assertIn("*:link {", modern)
        self.assertIn("scrollbar slider {", modern)
        linked_at = modern.index(".linked:not(.vertical) > button:dir(ltr):not(:first-child)")
        self.assertLess(modern.index("button.titlebutton:not(.appmenu) {"), linked_at)
        # Inactive header-bar tabs are transparent, like stock themes;
        # only the checked tab keeps a filled background.
        self.assertIn(
            "headerbar stackswitcher > button:not(:checked):not(:active)", modern
        )
        self.assertIn("background-color: transparent;", modern)
        plain = gtk_css.render_gtk3_css(self.palette, "light", modern=False)
        self.assertNotIn("stackswitcher > button:not(:checked)", plain)
        self.assertNotIn("headerbar, .titlebar", plain)
        self.assertNotIn("button.titlebutton", plain)
        self.assertNotIn(".linked:not(.vertical)", plain)
        self.assertIn("@define-color theme_bg_color", plain)

    def test_gtk3_action_buttons_use_solid_accent_and_error_pairs(self) -> None:
        for mode in ("light", "dark"):
            css = gtk_css.render_gtk3_css(self.palette, mode, modern=True)
            self.assertIn(
                "button.suggested-action {\n"
                "  background-color: @accent_bg_color;\n"
                "  background-image: none;\n"
                "  color: @accent_fg_color;",
                css,
            )
            self.assertIn(
                "button.suggested-action:hover {\n"
                "  background-color: mix(@accent_bg_color, @accent_fg_color, 0.08);\n"
                "  color: @accent_fg_color;\n"
                "}",
                css,
            )
            self.assertIn(
                "button.suggested-action:active,\n"
                "button.suggested-action:checked {\n"
                "  background-color: mix(@accent_bg_color, @accent_fg_color, 0.12);\n"
                "  color: @accent_fg_color;\n"
                "}",
                css,
            )
            self.assertIn(
                "button.destructive-action {\n"
                "  background-color: @destructive_bg_color;\n"
                "  background-image: none;\n"
                "  color: @destructive_fg_color;",
                css,
            )
            self.assertIn(
                "button.destructive-action:hover {\n"
                "  background-color: mix(@destructive_bg_color, @destructive_fg_color, 0.08);\n"
                "  color: @destructive_fg_color;\n"
                "}",
                css,
            )
            self.assertIn(
                "button.destructive-action:disabled,\n"
                "button.destructive-action:disabled:hover,",
                css,
            )
            self.assertIn(
                "  background-color: @insensitive_bg_color;\n"
                "  background-image: none;\n"
                "  color: @insensitive_fg_color;",
                css,
            )
            # Flat action buttons keep transparent rests and tinted states.
            self.assertIn(
                "button.suggested-action.flat {\n"
                "  background-color: transparent;\n"
                "  background-image: none;\n"
                "  color: @accent_bg_color;",
                css,
            )
            self.assertIn(
                "button.suggested-action.flat:hover {\n"
                "  background-color: @card_bg_color;\n"
                "  color: @accent_bg_color;\n"
                "}",
                css,
            )
            self.assertIn(
                "button.destructive-action.flat {\n"
                "  background-color: transparent;\n"
                "  background-image: none;\n"
                "  color: @destructive_color;",
                css,
            )
            # Selection-mode header bars keep a neutral suggested button.
            self.assertIn(
                "headerbar.selection-mode button.suggested-action {\n"
                "  background-color: @window_bg_color;\n"
                "  background-image: none;\n"
                "  color: @window_fg_color;",
                css,
            )
            # Close title buttons get a pressed state as well as hover.
            self.assertIn(
                "button.titlebutton.close:hover,\n"
                "button.titlebutton.close:active {\n"
                "  background-color: alpha(@theme_fg_color, 0.14);\n"
                "}",
                css,
            )
            self.assertIn(
                "button.titlebutton.close:hover:active {\n"
                "  background-color: alpha(@theme_fg_color, 0.18);\n"
                "}",
                css,
            )

    def test_gtk3_surface_tweaks_are_palette_derived(self) -> None:
        for mode in ("light", "dark"):
            roles = self.palette.roles(mode)
            css = gtk_css.render_gtk3_css(self.palette, mode, modern=True)
            # GNOME Disks storage bar categories use Monet role pairs.
            for cls, bg_role in (
                ("app", "tertiary_container"),
                ("files", "primary_container"),
                ("photo", "success_container"),
                ("video", "error_container"),
                ("swap", "error"),
                ("ext4", "success"),
                ("fat16", "warning"),
                ("btrfs", "primary"),
                ("xfs", "secondary_container"),
                ("luks", "secondary"),
                ("unused", "surface_variant"),
            ):
                self.assertIn(
                    f".storage-bar .{cls} {{\n  background-color: {roles[bg_role]};\n}}",
                    css,
                )
            self.assertIn(
                f".storage-bar .disk-bar {{\n  background-color: {roles['surface_variant']};\n}}",
                css,
            )
            self.assertIn(
                f".storage-bar .fill-block {{\n  background-color: {roles['surface_container_high']};",
                css,
            )
            self.assertIn(f".storage-bar .empty-block {{\n  background-color: {roles['surface_container']};", css)
            # Terminal surfaces follow the mode with readable text in the
            # backdrop state too (light backdrop cannot keep light text).
            if mode == "light":
                self.assertIn(
                    f".terminal, .terminal text {{\n  background-color: {roles['inverse_surface']};\n  color: {roles['inverse_on_surface']};",
                    css,
                )
                self.assertIn(
                    f".terminal:backdrop, .terminal text:backdrop {{\n  background-color: {roles['on_surface_variant']};\n  color: {roles['inverse_on_surface']};",
                    css,
                )
            else:
                self.assertIn(
                    f".terminal, .terminal text {{\n  background-color: {roles['surface_container_lowest']};\n  color: {roles['on_surface']};",
                    css,
                )
                self.assertIn(
                    f".terminal:backdrop, .terminal text:backdrop {{\n  background-color: {roles['surface_container_low']};\n  color: {roles['on_surface']};",
                    css,
                )
            self.assertIn(
                "scale.temperature trough {\n"
                "  background-image: linear-gradient(to right, alpha(@accent_bg_color, 0.4), @borders, @warning_bg_color);\n"
                "}",
                css,
            )
            for stock in ("#3d3846", "#5e5c64", "#c0bfbc", "#f9f06b", "#cdab8f", "#dc8add", "#a51d2d"):
                self.assertNotIn(stock, css)

    def test_gtk3_palette_contrast_pairs(self) -> None:
        def mix(first: str, second: str, factor: float) -> str:
            r1, g1, b1 = colors.hex_to_rgb01(first)
            r2, g2, b2 = colors.hex_to_rgb01(second)
            return colors.rgb01_to_hex(
                r1 * (1 - factor) + r2 * factor,
                g1 * (1 - factor) + g2 * factor,
                b1 * (1 - factor) + b2 * factor,
            )

        pairs = (
            ("on_primary", "primary"),
            ("on_error", "error"),
            ("on_success", "success"),
            ("on_warning", "warning"),
            ("on_tertiary", "tertiary"),
            ("on_secondary", "secondary"),
            ("on_primary_container", "primary_container"),
            ("on_secondary_container", "secondary_container"),
            ("on_tertiary_container", "tertiary_container"),
            ("on_success_container", "success_container"),
            ("on_warning_container", "warning_container"),
            ("on_error_container", "error_container"),
            ("on_surface_variant", "surface_variant"),
        )
        for seed in ("#3e5f91", "#a2c630", "#ff5500", "#00ffff", "#2fc154"):
            for scheme in ("tonal-spot", "vibrant", "content"):
                palette = build_builtin_palette(seed, scheme)
                for mode in ("light", "dark"):
                    roles = palette.roles(mode)
                    mapping = gtk_css._gnome_colors(roles, mode, palette.tonal)
                    for fg_role, bg_role in pairs:
                        self.assertGreaterEqual(
                            colors.contrast_ratio(roles[fg_role], roles[bg_role]),
                            4.5,
                            f"{seed} {scheme} {mode} {fg_role}/{bg_role}",
                        )
                    # Action hover/active overlays mix 8%/12% on-color into
                    # the solid background and must stay readable.
                    for fg_role, bg_role in (("on_primary", "primary"), ("on_error", "error")):
                        for factor in (0.08, 0.12):
                            self.assertGreaterEqual(
                                colors.contrast_ratio(
                                    roles[fg_role],
                                    mix(roles[bg_role], roles[fg_role], factor),
                                ),
                                4.5,
                                f"{seed} {scheme} {mode} {bg_role} mix {factor}",
                            )
                    # Flat suggested/destructive text sits on card and
                    # thumbnail surfaces for hover/active states.
                    for fg_role in ("primary", "error"):
                        for bg_name in ("card_bg_color", "thumbnail_bg_color"):
                            self.assertGreaterEqual(
                                colors.contrast_ratio(roles[fg_role], mapping[bg_name]),
                                4.5,
                                f"{seed} {scheme} {mode} {fg_role}/{bg_name}",
                            )
                    # Disabled actions mix insensitive fg/bg.
                    self.assertGreaterEqual(
                        colors.contrast_ratio(
                            roles["on_surface_variant"], roles["surface_container_high"]
                        ),
                        4.5,
                        f"{seed} {scheme} {mode} disabled",
                    )
                    # Terminal foreground/background pairs, normal and
                    # backdrop, both modes.
                    if mode == "light":
                        terminal_pairs = (
                            ("inverse_on_surface", "inverse_surface"),
                            ("inverse_on_surface", "on_surface_variant"),
                        )
                    else:
                        terminal_pairs = (
                            ("on_surface", "surface_container_lowest"),
                            ("on_surface", "surface_container_low"),
                        )
                    for fg_role, bg_role in terminal_pairs:
                        self.assertGreaterEqual(
                            colors.contrast_ratio(roles[fg_role], roles[bg_role]),
                            4.5,
                            f"{seed} {scheme} {mode} terminal {fg_role}/{bg_role}",
                        )

    def test_upsert_preserves_user_css_and_never_duplicates(self) -> None:
        path = gtk_css.GTK4_CSS
        original = "/* user styles */\nwindow { color: red; }\n"
        path.parent.mkdir(parents=True, exist_ok=True)
        gtk_css.atomic_write(path, original)

        gtk_css.upsert_css_block(path, "@define-color foo #111111;\n")
        first = path.read_text()
        self.assertTrue(first.startswith("/* user styles */"))
        self.assertEqual(first.count(gtk_css.START_MARKER), 1)

        gtk_css.upsert_css_block(path, "@define-color foo #222222;\n@define-color bar #333333;\n")
        second = path.read_text()
        self.assertEqual(second.count(gtk_css.START_MARKER), 1)
        self.assertEqual(second.count(gtk_css.END_MARKER), 1)
        self.assertIn("#222222", second)
        self.assertNotIn("#111111", second)
        self.assertTrue(second.startswith(original.strip()))

        gtk_css.remove_css_block(path)
        self.assertEqual(path.read_text(), original)

    def test_remove_block_deletes_file_when_only_markers_exist(self) -> None:
        path = gtk_css.GTK3_CSS
        gtk_css.upsert_css_block(path, "@define-color foo #111111;\n")
        self.assertTrue(path.exists())
        gtk_css.remove_css_block(path)
        self.assertFalse(path.exists())
        # Removing from a missing file is a no-op.
        gtk_css.remove_css_block(path)

    def test_targets_are_separate(self) -> None:
        gtk4 = gtk_css.gtk4_targets()
        gtk3 = gtk_css.gtk3_targets()
        self.assertEqual(len(set(gtk4 + gtk3)), 4)
        self.assertNotEqual(gtk4, gtk3)
        self.assertTrue(all("gtk-4.0" in str(path) for path in gtk4))
        self.assertTrue(all("gtk-3.0" in str(path) for path in gtk3))


if __name__ == "__main__":
    unittest.main()
