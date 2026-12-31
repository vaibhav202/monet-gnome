"""Graphical control center for Monet GNOME, built with GTK4 and libadwaita."""

from __future__ import annotations

import copy
import sys
from pathlib import Path
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import backends, colors, paths
from .config import Config, load_config, save_config
from .engine import Engine, resolve_mode
from .palette import SCHEMES, SCHEME_KEYS, Palette
from .paths import APP_ID, VERSION
from .preview import (
    APP_CSS,
    render_preview_css,
    render_source_css,
    render_swatch_css,
    swatch_entries,
)
from .state import State

SCHEME_DESCRIPTIONS = {
    "tonal-spot": "Balanced and calm",
    "vibrant": "Bright and lively",
    "expressive": "Playful and bold",
    "content": "True to your wallpaper",
    "fidelity": "Closest to your wallpaper",
    "rainbow": "Every hue, evenly spread",
    "fruit-salad": "Bold contrasting colors",
    "monochrome": "Black and white only",
    "neutral": "Soft and muted",
    "smart": "Best match for your wallpaper",
}

SWITCH_CONFIG = (
    (
        "apply_gtk4",
        "gtk4",
        "GTK4 apps",
        "Theme colors for GTK4 and libadwaita apps",
    ),
    (
        "apply_gtk3",
        "gtk3",
        "GTK3 apps",
        "Theme colors for GTK3 apps",
    ),
    (
        "modern_gtk3",
        "gtk3",
        "Modern GTK3 look",
        "Rounded buttons and cleaner dialogs",
    ),
    (
        "apply_qt",
        "qt",
        "Qt apps",
        "Make Qt apps follow your GTK theme",
    ),
    (
        "apply_flatpak",
        "flatpak",
        "Flatpak apps",
        "Share the theme with Flatpak apps",
    ),
    (
        "apply_ptyxis",
        "ptyxis",
        "Ptyxis terminal",
        "Theme the Ptyxis terminal",
    ),
    (
        "apply_zed",
        "zed",
        "Zed editor",
        "Theme the Zed editor",
    ),
    (
        "apply_vscode",
        "vscode",
        "VS Code",
        "Theme VS Code",
    ),
    (
        "apply_firefox",
        "firefox",
        "Firefox",
        "Theme Firefox",
    ),
    (
        "apply_text_editor",
        "text-editor",
        "Text Editor",
        "Theme the GNOME Text Editor",
    ),
    (
        "apply_shell",
        "shell",
        "GNOME Shell",
        "Panel, overview and lock screen colors",
    ),
    (
        "apply_gdm",
        "gdm",
        "Login screen",
        "Also theme the login screen (administrator approval on helper install/update)",
    ),
    (
        "sync_accent",
        "accent",
        "GNOME accent",
        "Match the system accent to your theme",
    ),
    (
        "auto_apply",
        "",
        "Automatic updates",
        "Re-theme when your wallpaper or light/dark mode changes",
    ),
)

# Which top-tab page each switch lives on in the control center.
_SWITCH_CATEGORIES = {
    "apply_gtk4": "system",
    "apply_gtk3": "system",
    "modern_gtk3": "system",
    "apply_qt": "apps",
    "apply_flatpak": "apps",
    "apply_ptyxis": "apps",
    "apply_zed": "apps",
    "apply_vscode": "apps",
    "apply_firefox": "apps",
    "apply_text_editor": "apps",
    "apply_shell": "system",
    "apply_gdm": "system",
    "sync_accent": "system",
    "auto_apply": "system",
}

# ---------------------------------------------------------------------------
# Worker functions (run off the main thread)


def _build_preview_worker(
    config: Config, mode: str, wallpaper: Any
) -> tuple[Palette, list[str]]:
    warnings: list[str] = []
    palette = Engine().build_palette(
        config, mode, wallpaper=wallpaper, warnings=warnings
    )
    return palette, warnings


def _apply_worker(
    engine: Engine,
    config: Config,
    mode: str,
    wallpaper: Any,
    palette: Palette | None,
    warnings: list[str],
) -> tuple[Palette, list[str], Any]:
    """Build the palette (when needed) and apply it. Runs off the main thread."""
    if palette is None:
        palette = engine.build_palette(
            config, mode, wallpaper=wallpaper, warnings=warnings
        )
    # _on_apply already saved the config before queueing this worker; passing
    # save=False prevents a delayed Apply from overwriting newer settings.
    result = engine.apply(config=config, palette=palette, mode=mode, save=False)
    # The engine may re-resolve the mode after restoring color-scheme and
    # rebuild an auto-seeded palette; report what was actually applied.
    return result.palette or palette, warnings, result


def _reset_worker(engine: Engine) -> Any:
    """Restore the original look. Runs off the main thread."""
    return engine.reset()


def _rgba_from_hex(value: str) -> Gdk.RGBA:
    rgba = Gdk.RGBA()
    try:
        rgba.parse(value if value.startswith("#") or value.startswith("rgb") else f"#{value}")
    except Exception:  # noqa: BLE001
        rgba.parse("#6750a4")
    return rgba


def _hex_from_rgba(rgba: Gdk.RGBA) -> str:
    return colors.rgb01_to_hex(rgba.red, rgba.green, rgba.blue)


# ---------------------------------------------------------------------------
# Window


class MonetWindow(Adw.ApplicationWindow):
    def __init__(self, application: Adw.Application) -> None:
        super().__init__(application=application)
        self.set_title("Monet")
        self.set_default_size(800, 900)
        self.set_size_request(420, 520)

        self.config: Config = load_config()
        self.engine = Engine()

        self._closed = False
        self._updating = True
        self._rgba_guard = False
        self._apply_in_flight = False
        self._reset_in_flight = False
        self._saved_sensitivity: dict[Gtk.Widget, bool] = {}
        self._apply_token = 0
        self._preview_timeout: int | None = None
        self._preview_token = 0
        self._preview_signature: tuple[Any, ...] | None = None
        self._preview_ready = False
        self.preview_palette: Palette | None = None
        self._preview_warnings: list[str] = []
        self.preview_mode: str = resolve_mode(self.config)
        self.source_colors: list[str] = []
        self._source_buttons: list[Gtk.Button] = []
        self._status_rows: list[Gtk.Widget] = []
        self._switch_rows: dict[str, Adw.SwitchRow] = {}
        self._mode_buttons: dict[str, Gtk.ToggleButton] = {}
        self._tile_widgets: dict[str, Gtk.Box] = {}
        self._tile_badges: dict[str, Gtk.Label] = {}
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="monet-preview")

        display = Gdk.Display.get_default()
        self._static_provider = Gtk.CssProvider()
        self._static_provider.load_from_data(APP_CSS.encode("utf-8"))
        self._preview_provider = Gtk.CssProvider()
        self._source_provider = Gtk.CssProvider()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(display, self._static_provider, 600)
            Gtk.StyleContext.add_provider_for_display(display, self._preview_provider, 610)
            Gtk.StyleContext.add_provider_for_display(display, self._source_provider, 615)

        self._build_actions()
        self._build_ui()
        self._hydrate()
        self._updating = False
        self._refresh_status_rows()
        self._update_row_subtitles()
        self.connect("close-request", self._on_close)
        self._refresh_preview(immediate=True)

    # -- actions ------------------------------------------------------------
    def _build_actions(self) -> None:
        handlers = {
            "apply": self._on_apply,
            "refresh": self._on_refresh_action,
            "reset": self._on_reset_action,
            "about": self._on_about_action,
        }
        for name, handler in handlers.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", handler)
            self.add_action(action)

    def _on_refresh_action(self, *_args: Any) -> None:
        self._refresh_preview(immediate=True)
        self._toast("Re-reading wallpaper colors…")

    def _on_reset_action(self, *_args: Any) -> None:
        self._confirm_reset()

    def _on_about_action(self, *_args: Any) -> None:
        self._show_about()

    # -- UI construction ----------------------------------------------------
    def _build_ui(self) -> None:
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()

        # Created here and placed in the preview card heading (see
        # _build_preview_card) so the header stays clean and the action sits
        # next to what it applies.
        self.apply_button = Gtk.Button(label="Apply")
        self.apply_button.add_css_class("suggested-action")
        self.apply_button.set_tooltip_text("Apply theme (Ctrl+Enter)")
        self.apply_button.set_valign(Gtk.Align.CENTER)
        self.apply_button.connect("clicked", self._on_apply)

        menu = Gio.Menu()
        menu.append("Reload Wallpaper Colors", "win.refresh")
        menu.append("Reset to Original Look", "win.reset")
        menu.append("About Monet", "win.about")
        menu_button = Gtk.MenuButton()
        menu_button.set_icon_name("open-menu-symbolic")
        menu_button.set_tooltip_text("Main menu")
        menu_button.set_menu_model(menu)
        header.pack_end(menu_button)
        # Top tab bar: page switcher centered in the header bar, per the
        # GNOME HIG view-switcher pattern.
        footer = Gtk.Label(
            label="Edits are saved as you go. Press Apply (Ctrl+Enter) to theme your desktop.",
            wrap=True,
            justify=Gtk.Justification.CENTER,
        )
        footer.add_css_class("monet-preview-hint")

        self.stack = Adw.ViewStack()
        pages = (
            (
                "appearance",
                "Appearance",
                "preferences-system-symbolic",
                [
                    self._build_preview_card(),
                    self._build_appearance_group(),
                    footer,
                ],
            ),
            (
                "apps",
                "Apps",
                "view-grid-symbolic",
                [self._build_backends_group("apps")],
            ),
            (
                "system",
                "System",
                "computer-symbolic",
                [self._build_backends_group("system")],
            ),
            (
                "status",
                "Status",
                "dialog-information-symbolic",
                [self._build_status_group(), self._build_reset_group()],
            ),
        )
        for name, title, icon, widgets in pages:
            page = self._build_page(widgets)
            self.stack.add_titled(page, name, title)
            self.stack.get_page(page).set_icon_name(icon)

        switcher = Adw.ViewSwitcher()
        switcher.set_stack(self.stack)
        switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)
        toolbar.add_top_bar(header)
        toolbar.set_content(self.stack)

        switcher_bar = Adw.ViewSwitcherBar()
        switcher_bar.set_stack(self.stack)
        switcher_bar.set_reveal(False)
        toolbar.add_bottom_bar(switcher_bar)

        # Keep the top switcher only while its four labels fit comfortably;
        # below this width the bottom switcher bar avoids ellipsizing them.
        condition = Adw.BreakpointCondition.parse("max-width: 720sp")
        breakpoint = Adw.Breakpoint.new(condition)

        def _apply_breakpoint(_breakpoint: Adw.Breakpoint) -> None:
            switcher_bar.set_reveal(True)
            header.set_title_widget(None)

        def _unapply_breakpoint(_breakpoint: Adw.Breakpoint) -> None:
            switcher_bar.set_reveal(False)
            header.set_title_widget(switcher)

        breakpoint.connect("apply", _apply_breakpoint)
        breakpoint.connect("unapply", _unapply_breakpoint)
        self.add_breakpoint(breakpoint)

        self.toast_overlay = Adw.ToastOverlay()
        self.toast_overlay.set_child(toolbar)
        self.set_content(self.toast_overlay)

    def _build_page(self, widgets: list[Gtk.Widget]) -> Gtk.ScrolledWindow:
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        scroller.set_hexpand(True)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(680)
        clamp.set_tightening_threshold(560)
        clamp.set_margin_top(18)
        clamp.set_margin_bottom(28)
        clamp.set_margin_start(14)
        clamp.set_margin_end(14)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        for widget in widgets:
            content.append(widget)

        clamp.set_child(content)
        scroller.set_child(clamp)
        return scroller

    def _build_preview_card(self) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        card.add_css_class("monet-preview-card")

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        self.preview_title = Gtk.Label(label="Preparing preview…", xalign=0)
        self.preview_title.add_css_class("monet-preview-title")
        self.preview_title.set_ellipsize(Pango.EllipsizeMode.END)
        self.preview_subtitle = Gtk.Label(label="Loading your colors…", xalign=0)
        self.preview_subtitle.add_css_class("monet-preview-subtitle")
        self.preview_subtitle.set_wrap(True)
        self.preview_subtitle.set_xalign(0)
        titles.append(self.preview_title)
        titles.append(self.preview_subtitle)
        header.append(titles)

        self.preview_spinner = Gtk.Spinner()
        self.preview_spinner.set_valign(Gtk.Align.CENTER)
        self.preview_spinner.set_size_request(20, 20)
        header.append(self.preview_spinner)
        header.append(self.apply_button)
        card.append(header)

        tiles = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, homogeneous=True)
        for mode, label in (("light", "Light"), ("dark", "Dark")):
            tiles.append(self._build_tile(mode, label))
        card.append(tiles)

        self.swatch_grid = Gtk.Grid()
        self.swatch_grid.set_column_homogeneous(True)
        self.swatch_grid.set_row_spacing(2)
        self.swatch_grid.set_column_spacing(4)
        swatches = Gtk.Expander(label="Color codes")
        swatches.set_expanded(False)
        swatches.set_child(self.swatch_grid)
        card.append(swatches)

        self.warning_label = Gtk.Label(xalign=0)
        self.warning_label.add_css_class("monet-preview-error")
        self.warning_label.set_wrap(True)
        self.warning_label.set_visible(False)
        card.append(self.warning_label)
        return card

    def _mini_preview(self, mode: str) -> Gtk.Widget:
        # Content only, no window framing: heading, card and buttons are
        # what actually carries the palette.
        prefix = f"mp-{mode}"
        window = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        window.add_css_class(f"{prefix}-canvas")

        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, hexpand=True)
        main.add_css_class(f"{prefix}-main")
        heading = Gtk.Label(label="Appearance", xalign=0)
        heading.add_css_class(f"{prefix}-heading")
        main.append(heading)
        subtext = Gtk.Label(label="Colors from your wallpaper", xalign=0)
        subtext.add_css_class(f"{prefix}-subtext")
        subtext.set_ellipsize(Pango.EllipsizeMode.END)
        main.append(subtext)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        card.add_css_class(f"{prefix}-card")
        card_title = Gtk.Label(label="Theme colors", xalign=0)
        card_title.add_css_class(f"{prefix}-card-title")
        card.append(card_title)
        line_one = Gtk.Box()
        line_one.add_css_class(f"{prefix}-card-line")
        line_one.set_size_request(-1, 4)
        card.append(line_one)
        line_two = Gtk.Box()
        line_two.add_css_class(f"{prefix}-card-line")
        line_two.set_halign(Gtk.Align.START)
        line_two.set_size_request(84, 4)
        card.append(line_two)
        main.append(card)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        primary = Gtk.Label(label="Apply")
        primary.add_css_class(f"{prefix}-primary-button")
        buttons.append(primary)
        tonal = Gtk.Label(label="Details")
        tonal.add_css_class(f"{prefix}-tonal-button")
        buttons.append(tonal)
        spacer = Gtk.Box(hexpand=True)
        buttons.append(spacer)
        icon_button = Gtk.Box(valign=Gtk.Align.CENTER)
        icon_button.add_css_class(f"{prefix}-icon-button")
        icon_button.set_size_request(20, 20)
        buttons.append(icon_button)
        main.append(buttons)

        window.append(main)
        return window

    def _build_tile(self, mode: str, label: str) -> Gtk.Widget:
        tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True)
        tile.add_css_class("monet-tile")
        tile.add_css_class(f"monet-tile-{mode}")

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        caption = Gtk.Label(label=label, xalign=0, hexpand=True)
        caption.add_css_class("monet-tile-caption")
        header.append(caption)
        badge = Gtk.Label(label="Active")
        badge.add_css_class("monet-badge")
        badge.add_css_class(f"monet-badge-{mode}")
        badge.set_visible(False)
        header.append(badge)
        tile.append(header)
        tile.append(self._mini_preview(mode))

        self._tile_widgets[mode] = tile
        self._tile_badges[mode] = badge
        return tile

    def _build_appearance_group(self) -> Gtk.Widget:
        group = Adw.PreferencesGroup()
        group.set_title("Appearance")

        # Mode -----------------------------------------------------------------
        self.mode_row = Adw.ActionRow()
        self.mode_row.set_title("Mode")
        self.mode_row.set_subtitle("Follow your system light/dark setting")
        mode_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        mode_box.add_css_class("linked")
        mode_box.set_valign(Gtk.Align.CENTER)
        first: Gtk.ToggleButton | None = None
        for key, label, tip in (
            ("auto", "Auto", "Follow system light/dark"),
            ("light", "Light", "Always light"),
            ("dark", "Dark", "Always dark"),
        ):
            button = Gtk.ToggleButton(label=label)
            button.set_tooltip_text(tip)
            if first is None:
                first = button
            else:
                button.set_group(first)
            button.connect("toggled", self._on_mode_toggled, key)
            mode_box.append(button)
            self._mode_buttons[key] = button
        self.mode_row.add_suffix(mode_box)
        group.add(self.mode_row)

        # Scheme ---------------------------------------------------------------
        self.scheme_row = Adw.ComboRow()
        self.scheme_row.set_title("Scheme")
        self.scheme_row.set_model(Gtk.StringList.new([label for _key, label in SCHEMES]))
        self.scheme_row.connect("notify::selected", self._on_scheme_changed)
        group.add(self.scheme_row)

        # Seed -----------------------------------------------------------------
        self.seed_row = Adw.ActionRow()
        self.seed_row.set_title("Seed color")
        self.seed_row.set_subtitle("From wallpaper")
        seed_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        seed_box.set_valign(Gtk.Align.CENTER)

        dialog = Gtk.ColorDialog()
        dialog.set_title("Pick a color")
        dialog.set_with_alpha(False)
        dialog.set_modal(True)
        self.seed_button = Gtk.ColorDialogButton.new(dialog)
        self.seed_button.set_tooltip_text("Pick a color")
        self.seed_button.set_rgba(_rgba_from_hex("#6750a4"))
        self.seed_button.connect("notify::rgba", self._on_seed_rgba_changed)
        seed_box.append(self.seed_button)

        self.use_wallpaper_button = Gtk.Button(label="Use wallpaper")
        self.use_wallpaper_button.set_tooltip_text("Use your wallpaper's colors")
        self.use_wallpaper_button.connect("clicked", self._on_use_wallpaper)
        seed_box.append(self.use_wallpaper_button)
        self.seed_row.add_suffix(seed_box)
        group.add(self.seed_row)

        # Source color -----------------------------------------------------------
        self.source_row = Adw.ActionRow()
        self.source_row.set_title("Wallpaper color")
        self.source_row.set_subtitle("Which wallpaper color to use")
        self.source_row.set_visible(False)
        self.source_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.source_box.set_valign(Gtk.Align.CENTER)
        self.source_row.add_suffix(self.source_box)
        group.add(self.source_row)

        # Contrast -------------------------------------------------------------
        self.contrast_row = Adw.SpinRow.new(
            Gtk.Adjustment(value=0.0, lower=-1.0, upper=1.0, step_increment=0.05, page_increment=0.1, page_size=0.0),
            0.05,
            2,
        )
        self.contrast_row.set_title("Extra contrast")
        self.contrast_row.set_subtitle("How much to increase contrast")
        self.contrast_row.connect("notify::value", self._on_contrast_changed)
        group.add(self.contrast_row)

        # Default icons: accent folders + modern legacy action icons --------
        self.accent_folders_row = Adw.SwitchRow()
        self.accent_folders_row.set_title("Accent-colored folders")
        self.accent_folders_row.set_subtitle(
            "Folders in your accent color + modern legacy icons"
        )
        self.accent_folders_row.connect(
            "notify::active", self._on_accent_folders_changed
        )
        group.add(self.accent_folders_row)
        return group

    def _build_backends_group(self, category: str) -> Gtk.Widget:
        group = Adw.PreferencesGroup()
        if category == "apps":
            group.set_title("Applications")
            group.set_description("Theme your other apps too")
        else:
            group.set_title("Desktop")
            group.set_description("Parts of GNOME to theme")

        availability = {}
        for backend in backends.BACKENDS:
            availability[backend.key] = backend.available()

        for key, backend_key, title, subtitle in SWITCH_CONFIG:
            if _SWITCH_CATEGORIES.get(key, "system") != category:
                continue
            row = Adw.SwitchRow()
            row.set_title(title)
            available = True
            if backend_key:
                available, detail = availability.get(backend_key, (True, ""))
                if not available:
                    subtitle = detail
                elif backend_key == "qt" and "adwaita-qt" not in detail:
                    subtitle = subtitle + ". Tip: install adwaita-qt6 for matching widgets"
            row.set_subtitle(subtitle)
            if not available:
                row.set_sensitive(False)
            row.connect("notify::active", self._on_switch_changed, key)
            self._switch_rows[key] = row
            group.add(row)
        return group

    def _build_status_group(self) -> Gtk.Widget:
        self.status_group = Adw.PreferencesGroup()
        self.status_group.set_title("Status")
        self.status_group.set_description("Results from the last apply")
        return self.status_group

    def _build_reset_group(self) -> Gtk.Widget:
        group = Adw.PreferencesGroup()
        group.set_title("Original look")
        row = Adw.ActionRow()
        row.set_title("Reset Monet GNOME")
        row.set_subtitle(
            "Undo all Monet changes and restore your original settings"
        )
        button = Gtk.Button(label="Reset…")
        button.add_css_class("destructive-action")
        button.set_valign(Gtk.Align.CENTER)
        button.connect("clicked", self._on_reset_action)
        row.add_suffix(button)
        row.set_activatable_widget(button)
        group.add(row)
        return group

    # -- hydration ----------------------------------------------------------
    def _hydrate(self) -> None:
        config = self.config
        self._mode_buttons[config.mode].set_active(True)
        if config.scheme in SCHEME_KEYS:
            self.scheme_row.set_selected(SCHEME_KEYS.index(config.scheme))
        self.contrast_row.set_value(float(config.contrast))
        self.accent_folders_row.set_active(bool(config.accent_folders))

        if config.seed != "auto":
            self.seed_button.set_rgba(_rgba_from_hex(config.seed))
            self.use_wallpaper_button.set_sensitive(True)
        else:
            self.use_wallpaper_button.set_sensitive(False)

        for key, row in self._switch_rows.items():
            row.set_active(bool(getattr(config, key)))

    # -- small helpers ------------------------------------------------------
    @staticmethod
    def _signature_of(config: Config, wallpaper: Any = None) -> tuple[Any, ...]:
        # Mode is deliberately absent: one palette already contains both the
        # light and dark roles, so switching mode reuses it. Only an automatic
        # seed depends on the wallpaper, and GNOME may use a different image
        # for dark mode, so that identity is part of the key only then.
        if config.seed != "auto":
            return (
                config.scheme,
                config.seed,
                round(float(config.contrast), 3),
            )
        if wallpaper is None:
            wallpaper_key: tuple[Any, ...] = (None,)
        else:
            try:
                resolved = Path(wallpaper).resolve()
                stat = resolved.stat()
                wallpaper_key = (str(resolved), stat.st_mtime_ns, stat.st_size)
            except OSError:
                wallpaper_key = (str(wallpaper),)
        return (
            config.scheme,
            config.seed,
            int(config.source_index),
            round(float(config.contrast), 3),
            config.wallpaper,
            wallpaper_key,
        )

    def _toast(self, message: str, timeout: int = 3) -> None:
        toast = Adw.Toast.new(message)
        toast.set_timeout(timeout)
        self.toast_overlay.add_toast(toast)

    def _set_busy(self) -> None:
        # Applying and resetting run on the preview executor, never on the
        # main thread; a busy apply also blocks a concurrent reset (and vice
        # versa) so their config/state writes cannot interleave.
        busy = self._apply_in_flight or self._reset_in_flight
        self.apply_button.set_sensitive(not busy)
        self.apply_button.set_label("Applying…" if self._apply_in_flight else "Apply")

    def _set_settings_sensitive(self, sensitive: bool) -> None:
        """Disable settings controls during Reset (restoring exact sensitivity).

        Reset sets ``auto_apply=False`` on disk immediately, but reloading
        ``self.config`` only happens when the reset finishes.  Until then, any
        settings save would write the stale in-memory ``auto_apply=True`` back
        and let the daemon undo the Reset.
        """
        if not sensitive:
            widgets: list[Gtk.Widget] = [
                *self._mode_buttons.values(),
                self.scheme_row,
                self.seed_button,
                self.use_wallpaper_button,
                self.contrast_row,
                self.accent_folders_row,
                *self._switch_rows.values(),
                *self._source_buttons,
            ]
            self._saved_sensitivity = {
                widget: widget.get_sensitive() for widget in widgets
            }
            for widget in widgets:
                widget.set_sensitive(False)
            return
        for widget, was_sensitive in self._saved_sensitivity.items():
            widget.set_sensitive(was_sensitive)
        self._saved_sensitivity.clear()

    def _softer_engine_label(self, palette: Palette) -> str:
        return "built-in OKLCH engine"

    def _mode_text(self, mode: str) -> str:
        name = "Dark" if mode == "dark" else "Light"
        if self.config.mode == "auto":
            return f"Auto ({name})"
        return name

    # -- config changes -----------------------------------------------------
    def _commit_config(self, *, refresh_preview: bool = True, preview_now: bool = False) -> None:
        if self._reset_in_flight:
            return
        self.config.validate()
        save_config(self.config)
        self._update_row_subtitles()
        if refresh_preview:
            self._refresh_preview(immediate=preview_now)

    def _update_row_subtitles(self) -> None:
        config = self.config
        if config.seed == "auto":
            if self.preview_palette is not None and self._preview_ready:
                palette = self.preview_palette
                self.seed_row.set_subtitle(f"From wallpaper · {palette.seed}")
            else:
                self.seed_row.set_subtitle("From wallpaper")
            self.use_wallpaper_button.set_sensitive(False)
        else:
            self.seed_row.set_subtitle(f"Custom · {config.seed}")
            self.use_wallpaper_button.set_sensitive(True)

        self.scheme_row.set_subtitle(SCHEME_DESCRIPTIONS.get(config.scheme, ""))

        self.contrast_row.set_sensitive(True)
        self.contrast_row.set_subtitle("How much to increase contrast")

    def _on_mode_toggled(self, button: Gtk.ToggleButton, key: str) -> None:
        if not button.get_active():
            # During a group change GTK deactivates the old button before
            # activating the new one. Restore only if the group is still
            # empty on the next main-loop iteration (e.g. the user clicked
            # the already-selected button).
            if not self._updating and not any(
                item.get_active() for item in self._mode_buttons.values()
            ):
                GLib.idle_add(self._restore_mode_selection)
            return
        if self._updating or self._reset_in_flight:
            return
        if self.config.mode == key:
            return
        self.config.mode = key
        self._commit_config(preview_now=True)

    def _restore_mode_selection(self) -> bool:
        if self._closed:
            return GLib.SOURCE_REMOVE
        if any(item.get_active() for item in self._mode_buttons.values()):
            return GLib.SOURCE_REMOVE
        target = self.config.mode if self.config.mode in self._mode_buttons else "auto"
        self._updating = True
        try:
            self._mode_buttons[target].set_active(True)
        finally:
            self._updating = False
        return GLib.SOURCE_REMOVE

    def _on_scheme_changed(self, row: Adw.ComboRow, _pspec: Any) -> None:
        if self._updating or self._reset_in_flight:
            return
        index = row.get_selected()
        if index >= len(SCHEME_KEYS):
            return
        scheme = SCHEME_KEYS[index]
        if self.config.scheme == scheme:
            return
        self.config.scheme = scheme
        self._commit_config()

    def _on_accent_folders_changed(self, row: Adw.SwitchRow, _pspec: Any) -> None:
        if self._updating or self._reset_in_flight:
            return
        value = bool(row.get_active())
        if value == bool(self.config.accent_folders):
            return
        self.config.accent_folders = value
        self._commit_config()

    def _on_contrast_changed(self, row: Adw.SpinRow, _pspec: Any) -> None:
        if self._updating or self._reset_in_flight:
            return
        value = round(float(row.get_value()), 2)
        if abs(value - float(self.config.contrast)) < 1e-6:
            return
        self.config.contrast = value
        self._commit_config()

    def _on_seed_rgba_changed(self, button: Gtk.ColorDialogButton, _pspec: Any) -> None:
        if self._updating or self._rgba_guard or self._reset_in_flight:
            return
        value = _hex_from_rgba(button.get_rgba())
        if self.config.seed == value:
            return
        self.config.seed = value
        self._commit_config(preview_now=True)

    def _on_use_wallpaper(self, *_args: Any) -> None:
        if self._reset_in_flight or self.config.seed == "auto":
            return
        self.config.seed = "auto"
        self._commit_config(preview_now=True)

    def _on_switch_changed(self, row: Adw.SwitchRow, _pspec: Any, key: str) -> None:
        if self._updating or self._reset_in_flight:
            return
        value = bool(row.get_active())
        if getattr(self.config, key) == value:
            return
        setattr(self.config, key, value)
        self.config.validate()
        save_config(self.config)
        self._update_row_subtitles()

    def _on_source_clicked(self, _button: Gtk.Button, index: int) -> None:
        if self._reset_in_flight or self.config.seed != "auto" or index == self.config.source_index:
            return
        self.config.source_index = index
        self._commit_config()

    # -- preview ------------------------------------------------------------
    def _refresh_preview(self, *, immediate: bool = False) -> None:
        if self._closed:
            return
        if self._preview_timeout is not None:
            GLib.source_remove(self._preview_timeout)
            self._preview_timeout = None
        if immediate:
            self._preview_timeout = GLib.idle_add(self._kick_preview)
        else:
            self._preview_timeout = GLib.timeout_add(180, self._kick_preview)

    def _kick_preview(self) -> bool:
        self._preview_timeout = None
        self._start_preview()
        return GLib.SOURCE_REMOVE

    def _start_preview(self) -> None:
        if self._closed:
            return
        config = copy.copy(self.config)
        config.validate()
        try:
            mode = resolve_mode(config)
            wallpaper = self.engine.wallpaper_for(config, mode)
        except Exception:  # noqa: BLE001
            mode, wallpaper = "light", None
        signature = self._signature_of(config, wallpaper)
        if (
            self._preview_ready
            and self.preview_palette is not None
            and self._preview_signature == signature
        ):
            # The palette already holds both light and dark roles; only the
            # displayed mode changed, so present it without re-extracting.
            self._preview_token += 1
            self.preview_spinner.stop()
            self.preview_spinner.set_visible(False)
            self.preview_mode = mode
            self._present_preview(self.preview_palette, mode, self._preview_warnings)
            return
        self._preview_token += 1
        token = self._preview_token
        self._preview_ready = False
        self.warning_label.set_visible(False)
        self.preview_spinner.set_visible(True)
        self.preview_spinner.start()
        try:
            future = self._executor.submit(_build_preview_worker, config, mode, wallpaper)
        except RuntimeError:
            return
        future.add_done_callback(
            lambda result, tok=token, sig=signature, resolved=mode: GLib.idle_add(
                self._preview_done, tok, sig, resolved, result
            )
        )

    def _preview_done(
        self, token: int, signature: tuple[Any, ...], mode: str, future: Future[Any]
    ) -> bool:
        if self._closed or token != self._preview_token:
            return GLib.SOURCE_REMOVE
        self.preview_spinner.stop()
        self.preview_spinner.set_visible(False)
        try:
            palette, warnings = future.result()
        except Exception as error:  # noqa: BLE001
            message = str(error) or type(error).__name__
            self.preview_subtitle.set_label("Preview unavailable")
            self.warning_label.set_label(f"Could not build a preview: {message}")
            self.warning_label.set_visible(True)
            return GLib.SOURCE_REMOVE

        self._preview_signature = signature
        self._preview_ready = True
        self.preview_palette = palette
        self._preview_warnings = list(warnings)
        self.preview_mode = mode
        self._present_preview(palette, mode, warnings)
        return GLib.SOURCE_REMOVE

    def _present_preview(self, palette: Palette, mode: str, warnings: list[str]) -> None:
        entries = swatch_entries(palette.roles(mode))
        self.source_colors = list(palette.source_colors)
        index = min(max(0, self.config.source_index), max(0, len(self.source_colors) - 1))

        css = render_preview_css(palette) + render_swatch_css(entries)
        self._preview_provider.load_from_data(css.encode("utf-8"))
        source_css = render_source_css(self.source_colors, index)
        self._source_provider.load_from_data(source_css.encode("utf-8"))

        self.preview_title.set_label(palette.scheme_label)
        self.preview_subtitle.set_label(
            f"{self._mode_text(mode)} · seed {palette.seed} · {self._softer_engine_label(palette)}"
        )

        for tile_mode, tile in self._tile_widgets.items():
            active = tile_mode == mode
            if active:
                tile.add_css_class("monet-tile-active")
            else:
                tile.remove_css_class("monet-tile-active")
            badge = self._tile_badges[tile_mode]
            badge.set_visible(active)
            badge.set_label("System" if self.config.mode == "auto" else "Active")

        self._rebuild_swatches(entries)
        self._rebuild_source_buttons()

        if self.config.seed == "auto":
            self._rgba_guard = True
            try:
                self.seed_button.set_rgba(_rgba_from_hex(palette.seed))
            finally:
                self._rgba_guard = False

        if warnings:
            self.warning_label.set_label("Note: " + "; ".join(warnings))
            self.warning_label.set_visible(True)
        else:
            self.warning_label.set_visible(False)
        self._update_row_subtitles()

    def _rebuild_swatches(self, entries: list[tuple[str, str, str]]) -> None:
        while (child := self.swatch_grid.get_first_child()) is not None:
            self.swatch_grid.remove(child)
        for index, (label, _role, value) in enumerate(entries):
            button = Gtk.Button()
            button.add_css_class("flat")
            button.add_css_class("monet-swatch-cell")
            button.set_tooltip_text(f"{label} · {value} — click to copy")
            button.set_hexpand(True)

            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            box.set_halign(Gtk.Align.CENTER)
            dot = Gtk.Box()
            dot.add_css_class("monet-swatch-dot")
            dot.add_css_class(f"monet-swatch-{index}")
            dot.set_halign(Gtk.Align.CENTER)
            box.append(dot)

            name_label = Gtk.Label(label=label)
            name_label.add_css_class("monet-swatch-label")
            name_label.set_max_width_chars(12)
            name_label.set_ellipsize(Pango.EllipsizeMode.END)
            box.append(name_label)

            hex_label = Gtk.Label(label=value)
            hex_label.add_css_class("monet-swatch-hex")
            box.append(hex_label)

            button.set_child(box)
            button.connect("clicked", self._on_swatch_clicked, value, label)
            self.swatch_grid.attach(button, index % 4, index // 4, 1, 1)

    def _on_swatch_clicked(self, _button: Gtk.Button, value: str, label: str) -> None:
        display = Gdk.Display.get_default()
        if display is not None:
            display.get_clipboard().set(value)
            self._toast(f"Copied {label} {value}")

    def _rebuild_source_buttons(self) -> None:
        for child in list(self._source_buttons):
            self.source_box.remove(child)
        self._source_buttons = []
        show = self.config.seed == "auto" and len(self.source_colors) > 1
        self.source_row.set_visible(show)
        if not show:
            return
        selected_index = min(max(0, self.config.source_index), len(self.source_colors) - 1)
        for index, value in enumerate(self.source_colors[:6]):
            button = Gtk.Button()
            button.add_css_class("monet-source")
            button.add_css_class(f"monet-src-{index}")
            if index == selected_index:
                button.add_css_class("selected")
            button.set_valign(Gtk.Align.CENTER)
            button.set_tooltip_text(f"Wallpaper color {index + 1} · {value}")
            if index == selected_index:
                check = Gtk.Image.new_from_icon_name("object-select-symbolic")
                check.set_pixel_size(14)
                button.set_child(check)
            button.connect("clicked", self._on_source_clicked, index)
            self.source_box.append(button)
            self._source_buttons.append(button)

    # -- apply / reset ------------------------------------------------------
    def _on_apply(self, *_args: Any) -> None:
        if self._closed or self._apply_in_flight or self._reset_in_flight:
            return
        if self.apply_button.get_sensitive() is False:
            return
        config = copy.copy(self.config)
        config.validate()
        save_config(config)

        palette: Palette | None = None
        warnings: list[str] = []
        try:
            mode = resolve_mode(config)
            wallpaper = self.engine.wallpaper_for(config, mode)
        except Exception as error:  # noqa: BLE001
            message = str(error) or type(error).__name__
            self.warning_label.set_label(f"Could not build a palette: {message}")
            self.warning_label.set_visible(True)
            self._toast(f"Could not apply: {message}", timeout=5)
            return
        config_snapshot = config.to_dict()
        signature = self._signature_of(config, wallpaper)
        if self._preview_ready and self.preview_palette is not None and self._preview_signature == signature:
            palette = self.preview_palette
            warnings = list(self._preview_warnings)

        # Palette building and Engine.apply both run on the executor: in a
        # real session either one can block for a long while (wallpaper
        # extraction, resident-app refresh, the GDM status wait), which used
        # to freeze the whole app until GNOME offered to force-close it.
        self._apply_in_flight = True
        self._apply_token += 1
        token = self._apply_token
        self._set_busy()
        self.warning_label.set_visible(False)
        try:
            future = self._executor.submit(
                _apply_worker, self.engine, config, mode, wallpaper, palette, warnings
            )
        except RuntimeError:
            self._apply_in_flight = False
            self._set_busy()
            return
        future.add_done_callback(
            lambda result, tok=token, snap=config_snapshot, resolved=mode: GLib.idle_add(
                self._apply_done, tok, snap, resolved, result
            )
        )

    def _apply_done(
        self, token: int, config_snapshot: dict[str, Any], mode: str, future: Future[Any]
    ) -> bool:
        if self._closed or token != self._apply_token:
            self._apply_in_flight = False
            return GLib.SOURCE_REMOVE
        self._apply_in_flight = False
        self._set_busy()
        try:
            palette, warnings, result = future.result()
        except Exception as error:  # noqa: BLE001
            message = str(error) or type(error).__name__
            self.warning_label.set_label(f"Apply failed: {message}")
            self.warning_label.set_visible(True)
            self._toast(f"Apply failed: {message}", timeout=5)
            return GLib.SOURCE_REMOVE

        if result.error:
            self.warning_label.set_label(f"Apply failed: {result.error}")
            self.warning_label.set_visible(True)
            self._toast(f"Apply failed: {result.error}", timeout=5)
            self._refresh_status_rows()
            return GLib.SOURCE_REMOVE

        if self.config.to_dict() != config_snapshot:
            # The user changed settings while Apply was in flight; keep their
            # newer choices and rebuild the preview from them instead of
            # presenting a palette from the older settings.
            self._refresh_preview(immediate=True)
        elif palette is not None:
            self._preview_signature = self._signature_of(
                self.config, self.engine.wallpaper_for(self.config, mode)
            )
            self._preview_ready = True
            self.preview_palette = palette
            self._preview_warnings = list(warnings)
            self.preview_mode = mode
            self._present_preview(palette, mode, warnings)

        self._refresh_status_rows(reports=result.reports)
        if result.ok:
            self._toast(f"Applied {palette.scheme_label if palette else 'theme'} · {mode}")
            for report in result.reports:
                icon_warning = next(
                    (w for w in (report.warnings or []) if "Login-screen icons" in w),
                    None,
                )
                if icon_warning:
                    self._toast(icon_warning, timeout=6)
                    break
        else:
            errors = [report for report in result.reports if not report.ok]
            first = errors[0] if errors else None
            self._toast(
                f"Applied with problems: {first.title} — {first.detail}" if first else "Applied with problems",
                timeout=5,
            )
        return GLib.SOURCE_REMOVE

    def _confirm_reset(self) -> None:
        dialog = Adw.AlertDialog()
        dialog.set_heading("Reset Monet GNOME?")
        dialog.set_body(
            "Undo all Monet changes and restore your original settings? "
            "Your saved preferences are kept."
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("reset", "Reset")
        dialog.set_response_appearance("reset", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_reset_response)
        dialog.present(self)

    def _on_reset_response(self, _dialog: Adw.AlertDialog, response: str) -> None:
        if response != "reset":
            return
        if self._closed or self._apply_in_flight or self._reset_in_flight:
            return
        self._reset_in_flight = True
        self._set_busy()
        self._set_settings_sensitive(False)
        try:
            future = self._executor.submit(_reset_worker, self.engine)
        except RuntimeError:
            self._reset_in_flight = False
            self._set_busy()
            self._set_settings_sensitive(True)
            return
        future.add_done_callback(
            lambda result: GLib.idle_add(self._reset_done, result)
        )

    def _reset_done(self, future: Future[Any]) -> bool:
        if self._closed:
            self._reset_in_flight = False
            return GLib.SOURCE_REMOVE
        self._reset_in_flight = False
        self._set_busy()
        self._set_settings_sensitive(True)
        try:
            result = future.result()
        except Exception as error:  # noqa: BLE001
            self._toast(f"Reset failed: {error}", timeout=5)
            return GLib.SOURCE_REMOVE
        # Reset turns automatic re-theming off (so the daemon cannot undo the
        # reset); reflect that in the switches without re-saving config.
        self._updating = True
        try:
            self.config = load_config()
            self._hydrate()
        finally:
            self._updating = False
        self._refresh_status_rows()
        problems = [report for report in result.reports if report.status == "error"]
        if problems:
            self._toast(f"Reset finished with problems: {problems[0].title}", timeout=5)
        elif not self.config.auto_apply:
            self._toast("Original look restored · automatic updates are off", timeout=5)
        else:
            self._toast("Original look restored")
        return GLib.SOURCE_REMOVE

    # -- status rows --------------------------------------------------------
    def _refresh_status_rows(self, reports: list[backends.BackendReport] | None = None) -> None:
        for row in self._status_rows:
            self.status_group.remove(row)
        self._status_rows = []

        active = State().data.get("last", {})
        if not isinstance(active, dict):
            active = {}
        report_map = {report.key: report for report in (reports or [])}
        last_map: dict[str, dict[str, Any]] = {}
        if not active.get("reset"):
            for item in active.get("backends", []) or []:
                if isinstance(item, dict) and item.get("key"):
                    last_map[str(item["key"])] = item

        for backend in backends.BACKENDS:
            available, detail = backend.available()
            status = "idle"
            text = detail
            warnings: list[str] = []
            if backend.key in report_map:
                report = report_map[backend.key]
                status = report.status
                text = report.detail or detail
                warnings = list(report.warnings)
            elif not available:
                status = "unavailable"
                text = detail
            elif backend.key in last_map:
                record = last_map[backend.key]
                status = str(record.get("status", "skipped"))
                text = str(record.get("detail") or detail)
                warnings = [str(w) for w in record.get("warnings", []) or []]

            icon_name, icon_class = {
                "applied": ("object-select-symbolic", "success"),
                "error": ("dialog-warning-symbolic", "error"),
                "unavailable": ("image-missing-symbolic", "dim-label"),
                "skipped": ("emblem-system-symbolic", "dim-label"),
                "idle": ("emblem-system-symbolic", "dim-label"),
            }.get(status, ("emblem-system-symbolic", "dim-label"))
            status_text = {
                "applied": "Applied",
                "error": "Error",
                "unavailable": "Unavailable",
                "skipped": "Skipped",
                "idle": "Not applied",
            }.get(status, status)

            row = Adw.ActionRow()
            row.set_title(backend.title)
            subtitle = text
            if warnings:
                subtitle = f"{text} · {'; '.join(warnings)}"
            row.set_subtitle(subtitle)
            row.set_subtitle_lines(3)
            icon = Gtk.Image.new_from_icon_name(icon_name)
            icon.add_css_class(icon_class)
            row.add_prefix(icon)
            label = Gtk.Label(label=status_text)
            label.add_css_class(icon_class)
            label.set_valign(Gtk.Align.CENTER)
            row.add_suffix(label)
            self.status_group.add(row)
            self._status_rows.append(row)

    # -- dialogs ------------------------------------------------------------
    def _show_about(self) -> None:
        about = Adw.AboutDialog()
        about.set_application_name("Monet")
        about.set_application_icon(APP_ID)
        about.set_developer_name("Monet GNOME contributors")
        about.set_version(VERSION)
        about.set_comments(
            "Theme your whole desktop from your wallpaper — apps, "
            "GNOME Shell and the login screen."
        )
        about.set_license_type(Gtk.License.MIT_X11)
        about.set_copyright("© 2026 Monet GNOME contributors")
        about.set_developers(["Monet GNOME contributors"])
        about.add_acknowledgement_section(
            "Powered by",
            ["GTK, libadwaita and GNOME"],
        )
        about.present(self)

    # -- lifecycle ----------------------------------------------------------
    def _on_close(self, *_args: Any) -> bool:
        self._closed = True
        if self._preview_timeout is not None:
            try:
                GLib.source_remove(self._preview_timeout)
            except Exception:  # noqa: BLE001
                pass
            self._preview_timeout = None
        self._executor.shutdown(wait=False, cancel_futures=True)
        return False


# ---------------------------------------------------------------------------
# Application


class MonetApplication(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.window: MonetWindow | None = None

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        display = Gdk.Display.get_default()
        icon_root = paths.project_root() / "data" / "icons"
        if display is not None and icon_root.is_dir():
            theme = Gtk.IconTheme.get_for_display(display)
            theme.add_search_path(str(icon_root))
        self.set_accels_for_action("win.apply", ["<Control>Return"])
        self.set_accels_for_action("win.refresh", ["F5"])

    def do_activate(self) -> None:
        if self.window is None:
            self.window = MonetWindow(self)
        self.window.present()


def main(argv: list[str] | None = None) -> int:
    GLib.set_prgname("monet-gnome")
    GLib.set_application_name("Monet")
    app = MonetApplication()
    return int(app.run(argv if argv is not None else sys.argv))


if __name__ == "__main__":
    raise SystemExit(main())
