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
        # Window-control buttons stay flat (no square button background
        # behind the circled icon in plain GTK4 apps).
        self.assertIn("windowcontrols > button", css)
        self.assertIn("headerbar.default-decoration windowcontrols > button", css)
        self.assertIn("@define-color window_bg_color", css)
        self.assertIn("@define-color popover_bg_color", css)
        self.assertIn("@define-color sidebar_bg_color", css)
        self.assertIn("@define-color success_color", css)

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
                switch_block = css[css.index("switch:checked {"):]
                self.assertNotIn("color: #ffffff;", switch_block)
                self.assertNotIn("background-color: #ffffff;", switch_block)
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
