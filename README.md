<p align="center">
  <img src="data/icons/hicolor/scalable/apps/io.github.monetgnome.Monet.svg" width="112" alt="Monet logo">
</p>

<h1 align="center">Monet — Material You for GNOME</h1>

<p align="center">
  <strong>Your whole desktop, recolored from your wallpaper.</strong><br>
  One palette for your apps, the Shell, terminal, editor and browser —<br>
  applied in one click, and fully reversible.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/GNOME-45--51-4a86cf?logo=gnome&logoColor=white" alt="GNOME 45–51">
  <img src="https://img.shields.io/badge/License-MIT-green" alt="MIT License">
  <img src="https://img.shields.io/badge/Python-3.10%2B-blue?logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/AI_assisted-project-8a2be2" alt="AI-assisted project">
</p>

<p align="center">
  <img src="screenshots/Monet%20app/light.png" width="320" alt="Monet control center in light mode">
  <img src="screenshots/Monet%20app/dark.png" width="320" alt="Monet control center in dark mode">
</p>

Monet builds a Material You palette from your wallpaper and colors **GTK4/libadwaita, GTK3,
Qt, Flatpak apps, Ptyxis, Zed, VS Code, Firefox, GNOME Text Editor, the GNOME Shell and
optionally the GDM login screen** to match — with a clean libadwaita control center, a
background engine that re-themes automatically, and a one-step reset back to
your original look.

- **Native GTK4 / libadwaita app**, not a patched Mutter or a large Shell
  extension. GNOME Shell theming is delivered as a generated user theme loaded
  by Monet's own tiny per-user Shell extension, which stays active on both the
  desktop and the lock screen. Optional GDM login-screen theming uses a
  separate root-owned extension enabled only in GDM's greeter session.
- **Self-contained GTK3 theming**: Monet bundles the `adw-gtk3` theme
  (LGPL-2.1) as its GTK3 base and layers its own generated colors on top —
  no separate GTK3 theme install needed.
- **Generated GNOME Shell theme**: recolors the Shell stylesheet installed on
  your system at apply time — panel, overview, dash, OSDs, dialogs and lock
  screen — without copying or redistributing GNOME's CSS.
- **Built-in OKLCH engine** by default — no downloads, works offline. The
  optional [matugen](https://github.com/InioX/matugen) engine (pinned
  v4.2.0) can be installed with `--with-matugen` for the complete
  Material scheme family exactly as upstream generates it.

---

## ✨ Highlights

- 🎨 **Wallpaper → palette** — pick a seed color or let Monet extract one from
  your wallpaper; ten Material schemes and a contrast slider tune the result,
  with a live light/dark preview (click any swatch to copy its hex).
- 🖥️ **Whole desktop, one click** — GTK4/libadwaita, GTK3, Qt, Flatpak apps,
  GNOME Shell (panel, overview, lock screen) and even the GDM login screen.
- 🧩 **Your favorite apps** — Ptyxis terminal, Zed, VS Code, GNOME Text Editor
  and Firefox (via Pywalfox when installed) get matching themes from the same
  palette, in each app's native format.
- 🔄 **Always in sync** — an optional background service re-themes automatically
  when you change wallpaper or switch light/dark.
- ↩️ **Fully reversible** — reset removes only Monet's changes and restores your
  original look. Your own CSS and settings are preserved throughout, and
  edits save as you go.
- 🗂️ **Accent-colored folders + modern action icons** — default Adwaita
  folders are tinted with your palette's accent instead of blue, and legacy
  GTK/Qt action names get modern symbolic artwork instead of GNOME Classic
  bitmaps. Third-party icon themes stay untouched.
- 🪶 **Works out of the box** — the built-in color engine needs no
  downloads (matugen is optional via `./install.sh --with-matugen`).

---

## 📸 Screenshots

| Light | Dark |
| --- | --- |
| <img src="screenshots/Shell/desktop-light.png" alt="GNOME desktop with Monet in light mode"> | <img src="screenshots/Shell/desktop-dark.png" alt="GNOME desktop with Monet in dark mode"> |
| <img src="screenshots/Shell/overview-light.png" alt="GNOME overview with Monet in light mode"> | <img src="screenshots/Shell/overview-dark.png" alt="GNOME overview with Monet in dark mode"> |

---

## 📋 Requirements

- Linux with GNOME and a Wayland or X11 session.
- **Python 3.10+** with PyGObject, **GTK 4.10+** and **libadwaita 1.5+**.
  (Developed and tested on GNOME 48 / GTK 4.18 / libadwaita 1.7; the GNOME
  accent backend needs GNOME 47+ and is skipped gracefully on older versions.)
- **GTK3 runtime** for the GTK3 backend (`libgtk-3.so.0`). The `adw-gtk3`
  base theme is bundled with Monet; nothing extra to install.
- **GNOME Shell theming**: the system Shell stylesheet
  (`/usr/share/gnome-shell/gnome-shell-theme.gresource`, shipped with GNOME
  Shell). Monet installs its own tiny per-user Shell extension and enables it
  for the desktop and lock screen; the standard *User Themes* extension
  (`gnome-shell-extensions`) is optional and used only as an immediate-reload
  bridge while an existing session is still running. If the Shell stylesheet
  is missing the Shell backend is reported as unavailable and the rest of
  Monet still works.
- Optional: Qt GTK platform theme (`qt6-gtk-platformtheme` /
  `qt5-gtk-platformtheme`; `adwaita-qt6` for the Adwaita widget style).
- Optional: Flatpak, and a working `systemctl --user` session for the daemon
  and live Qt environment updates.
- Optional app theming: Ptyxis, Zed, VS Code (including Insiders/Code - OSS/
  VSCodium, and Flatpak or Snap installs), Firefox (native, Flatpak or Snap)
  and GNOME Text Editor. Each backend is detected automatically and reported as unavailable
  when the app is not installed; Firefox profiles are found once Firefox has
  created one.
- Optional **GDM login-screen theming**: GDM (`gdm3`), its dconf setup
  (`/usr/share/gdm/dconf`), `pkexec`/polkit for the one-time administrator
  authorization, and systemd for automatic later updates. Without GDM the
  switch is shown disabled and everything else works normally.
- `curl` or `wget`, `tar` and `sha256sum` only when installing the optional
  matugen engine with `--with-matugen`.

Debian / Ubuntu package hints:

```bash
sudo apt install python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 \
  libgtk-3-0t64 qt6-gtk-platformtheme adwaita-qt6 flatpak
```

Fedora / Arch: install the equivalents — `python3-gobject`, `gtk4`,
`libadwaita`, `gtk3`, a Qt GTK platform theme package, `adwaita-qt6`
(optional) and `flatpak` (optional). The *User Themes* package
(`gnome-shell-extensions`) is optional.

---

## 🚀 Installation

One line — downloads Monet and sets everything up under your home directory,
no root needed:

```bash
curl -fsSL https://raw.githubusercontent.com/vaibhav202/monet-gnome/main/install.sh | bash
```

Prefer to look first? Clone and install manually — same result:

```bash
git clone https://github.com/vaibhav202/monet-gnome.git
cd monet-gnome
./install.sh
```

`install.sh` installs everything under your home directory — no root needed:

| What | Where |
| --- | --- |
| Python package | `~/.local/share/monet-gnome/monet_gnome/` |
| Launcher | `~/.local/bin/monet-gnome` |
| Desktop entry | `~/.local/share/applications/io.github.monetgnome.Monet.desktop` |
| App icon | `~/.local/share/icons/hicolor/scalable/apps/io.github.monetgnome.Monet.svg` |
| AppStream metadata | `~/.local/share/metainfo/io.github.monetgnome.Monet.metainfo.xml` |
| matugen 4.2.0 (optional, `--with-matugen`) | `~/.local/share/monet-gnome/bin/matugen` |
| systemd user unit | `~/.config/systemd/user/monet-gnome.service` |

Installer options:

```bash
./install.sh --with-matugen  # also download the optional matugen engine (built-in is default)
./install.sh --no-service    # install the unit but do not enable/start it
./install.sh --apply         # generate and apply the theme immediately
./install.sh --help
```

The installer checks for GTK4/libadwaita and copies the app. With
`--with-matugen` it also downloads the
pinned matugen release
`https://github.com/InioX/matugen/releases/download/v4.2.0/matugen-4.2.0-x86_64.tar.gz`
and verifies its SHA-256 before installing it. If the download fails it warns
and continues with the built-in engine; a checksum mismatch aborts the install.
(On non-x86_64 machines matugen is skipped automatically unless you provide a
`MONET_MATUGEN_URL` / `MONET_MATUGEN_SHA256`.)

Finally it enables and starts `monet-gnome.service` for your user session. The
daemon applies your settings on startup, so the desktop is themed right away
when automatic re-theming is on (the default). If GNOME's *User Themes*
extension is missing, the installer prints the command to install it
(`sudo apt install gnome-shell-extensions`, `sudo dnf install
gnome-shell-extension-user-theme` or `sudo pacman -S gnome-shell-extensions`);
Monet selects its own theme automatically on first apply either way. Check the
service with:

```bash
systemctl --user status monet-gnome.service
```

If `~/.local/bin` is not on your `PATH`, add it (`export
PATH="$HOME/.local/bin:$PATH"`) or run `~/.local/bin/monet-gnome`.

---

## 🖥️ Compatibility

- **Tested on GNOME 48** (GTK 4.18 / libadwaita 1.7). The bundled GNOME Shell
  extension declares support for **GNOME 45–51**.
- **GNOME 51 has only been lightly tested** (Fedora 45 live session and VM), and
  **52 and newer are not tested yet.** App theming uses stable GTK/Qt
  APIs and should keep working, but GNOME Shell and GDM theming may need
  updates when a new Shell release changes its stylesheet or APIs. Run
  `monet-gnome doctor` any time to see what your system supports.
- Needs Python 3.10+ with GTK 4.10+ and libadwaita 1.5+ (see Requirements).

---

## 🎛️ Using Monet

Launch **Monet** from your app grid, or run:

```bash
monet-gnome          # opens the GUI when a display is available
monet-gnome gui
```

The window has a top tab bar with four pages:

1. **Appearance** — live preview at the top (light/dark mini windows rendered
   with the current palette, the active-mode badge, and eight swatches with
   hex values; click a swatch to copy its hex), followed by:
   - **Mode**: Auto (follows GNOME's light/dark preference), Light or Dark.
     Choosing Light/Dark also sets GNOME's `color-scheme`; returning to Auto
     restores the original value.
   - **Scheme**: any of the ten Material schemes, with a short description.
   - **Seed color**: pick a custom color, or press **Use wallpaper** to go back
     to deriving the seed from the wallpaper.
   - **Wallpaper color**: when using the wallpaper seed and several colors
     were extracted, pick which one drives the palette (the selected swatch
     shows a check mark). For matugen, this is its `--source-color-index`.
   - **Color engine**: Built-in (default) or matugen.
   - **Extra contrast**: raise or lower palette contrast (−1 to 1); works with both engines.
   - **Accent-colored folders**: tint default Adwaita folders and modernize
     legacy GTK/Qt action icons.
2. **Apps** — switches for Qt, Flatpak, Ptyxis, Zed, VS Code, Firefox and
   Text Editor.
3. **System** — switches for GTK4/libadwaita, GTK3 and modern GTK3 tweaks,
   GNOME Shell, GDM login screen, GNOME accent sync and automatic
   re-theming. Unavailable backends are shown disabled with the reason and
   the command needed to enable them.
4. **Status** — status of every backend after the last apply, plus the
   **Original look** group with a destructive **Reset…** button that
   restores your original desktop after confirmation.

Preference changes are saved immediately and refresh the preview; press
**Apply** (or `Ctrl+Enter`) to theme the desktop. `F5` or **Reload Wallpaper
Colors** in the menu re-reads the wallpaper. **Reset** removes Monet's CSS,
app themes and generated palettes, Shell theme, Shell extension and optional
GDM login theme, and restores GNOME accent/theme/color-scheme, Ptyxis profile
palettes, Zed and VS Code settings, the Shell extension lists, User Themes
settings and the Qt environment.

---

## ⌨️ Command line

```bash
monet-gnome apply                       # build palette + apply to enabled backends
monet-gnome apply --dry-run             # show what would happen, change nothing
monet-gnome apply --scheme expressive --mode dark
monet-gnome apply --seed '#ff5500' --engine builtin
monet-gnome apply --source-index 1 --contrast 0.3
monet-gnome apply --wallpaper ~/Pictures/wall.jpg
monet-gnome apply --no-apply-qt --no-apply-flatpak
monet-gnome apply --no-apply-vscode --no-apply-firefox
monet-gnome apply --no-apply-shell
monet-gnome apply --apply-gdm       # theme GDM too (asks for admin approval once)
monet-gnome apply --json

monet-gnome preview --scheme rainbow --mode light   # terminal palette preview
monet-gnome preview --seed '#3584e4' --json

monet-gnome set scheme=rainbow mode=auto engine=matugen
monet-gnome set apply_flatpak=true apply_shell=true --apply
monet-gnome set apply_gdm=true --apply   # first time asks for admin authorization
monet-gnome config [--json]

monet-gnome status [--json]             # system, wallpaper, engine, active theme
monet-gnome schemes                     # all schemes with sample primary colors
monet-gnome doctor                      # dependency and environment check
monet-gnome reset [--dry-run]           # undo all Monet changes
monet-gnome daemon                      # run the watcher in the foreground
monet-gnome daemon --once               # apply once and exit
```

`--seed auto` and `--wallpaper auto` return to the defaults. Boolean switches
use `--flag` / `--no-flag` on `apply` and `key=true|false` with `set`.

---

---

## 🔧 For tinkerers

<details>
<summary><strong>How theming works, palette engines, settings &amp; design notes (details)</strong></summary>

## How theming works

### GTK4 and libadwaita

Monet inserts a marked block (`/* >>> monet-gnome:start >>> */` …
`/* <<< monet-gnome:end <<< */`) into `~/.config/gtk-4.0/gtk.css` and
`~/.config/gtk-4.0/gtk-dark.css`. The block defines the GNOME named colors
libadwaita and GTK4 apps use (`accent_bg_color`, `accent_fg_color`,
`window_bg_color`, `view_bg_color`, `headerbar_bg_color`,
`popover_bg_color`, `card_bg_color`, `dialog_bg_color`, `sidebar_bg_color`,
`destructive_bg_color`, `success_color`, `warning_color`, etc.) from the
Material roles and surface containers. Your existing CSS is kept untouched
before the block. On each apply the block is replaced, never duplicated, and
reset removes it (deleting the file only if Monet created it and it has no
other content).

Like stock Adwaita, tab switchers, view switchers (including bottom
view-switcher bars and libadwaita 1.7's inline view switcher), notebooks and
tab bars have a background only on the active tab — tinted with the palette
accent — while inactive tabs stay transparent. Standalone AdwToggleGroup
segmented controls (for example GNOME Settings' compact option switches) keep
their stock group track. Dark view backgrounds stay close to window
backgrounds so apps like Nautilus don't look darker than other libadwaita
windows. Checked switches use the Material 3 pairing: the palette accent as
the track background and the on-accent foreground color as the indicator
(knob), so even light accents stay readable without darkening the track.

Because GTK only reads user CSS when an app starts, Monet asks resident
long-lived processes (Nautilus, GNOME Software's background service) to quit
when the CSS changes, so their next window picks up the new colors. If a
window is open, a small background watcher waits until the last window closes
and then quits the idle process. Other GTK apps exit with their last window
and reload automatically on next launch.

### GTK3 (bundled adw-gtk3 base)

Monet renders its own GTK3 CSS layer and inserts the same marked block into
`~/.config/gtk-3.0/gtk.css` and `~/.config/gtk-3.0/gtk-dark.css`. It defines
both the modern GNOME names and the legacy GTK3 names (`theme_bg_color`,
`theme_fg_color`, `theme_base_color`, `theme_selected_bg_color`, …) so apps
work on the bundled adw-gtk3 base or any theme you already use. With **Modern GTK3
tweaks** enabled it also adds rounded buttons/entries, flat header bars, pill
scrollbars, cleaner popovers and properly joined linked controls (so header bar
tab switchers form one segmented control instead of touching rounded pills).
Checked switches use the same accent track and on-accent indicator as GTK4.

Stock Adwaita's GTK3 widgets are too crude for this layer (oversized
switches, square corners), so Monet bundles upstream
[`adw-gtk3`](https://github.com/lassekongo83/adw-gtk3) v6.5 under
`data/themes/` (LGPL-2.1; see `data/themes/LICENSE-adw-gtk3`) and installs
it per-user on apply. When applying, the Adwaita family (`Adwaita`,
`Adwaita-dark`, `adw-gtk3`, `adw-gtk3-dark`) selects the bundled
`adw-gtk3`/`adw-gtk3-dark` variant for the mode; any other theme family
you picked keeps its own light/dark pairing. The original theme is
recorded and restored on reset or when the GTK3 switch is turned off.

### Default icons (accent folders and legacy actions)

On the default Adwaita icon theme, Monet installs a small per-user icon theme
called `MonetAccentFolders` that inherits your original Adwaita variant:

- Folder glyphs (`folder`, `folder-open`, special-place folders such as
  Desktop/Home/Documents and the raster `folder-bookmarks`) are tinted with
  the palette's accent.
- Modern fallback icons are generated for legacy action names that current
  Adwaita only ships as symbolic artwork. GTK3's built-in stock icons and
  Qt/KDE dialog actions (such as `gtk-ok`, `dialog-cancel`, `document-open`)
  would otherwise fall back to embedded GNOME Classic bitmaps; Monet renders
  Adwaita's symbolic artwork into concrete SVGs in the palette foreground and
  background, preserving semantic colors.

Everything is generated at apply time from the Adwaita files installed on your
system (nothing is redistributed). Third-party icon themes (Papirus, Yaru,
etc.) are left untouched; selecting one removes Monet's theme while keeping
your selection, and Monet's theme returns when Adwaita is active and you apply
again. Reset restores your original icon theme and deletes the generated theme.

### Qt apps

For Qt5/Qt6 apps, Monet sets the standard GTK platform theme:

- writes `QT_QPA_PLATFORMTHEME=gtk3` to
  `~/.config/environment.d/90-monet-gnome.conf` (so login sessions pick it up),
- updates the running user manager with `systemctl --user set-environment`
  and the session's D-Bus activation environment when available, and
- if `adwaita-qt` is installed, also sets `QT_STYLE_OVERRIDE=Adwaita` (or
  `Adwaita-Dark` in dark mode) so Qt widgets use the matching Adwaita widget
  style instead of Fusion.

Qt apps then follow your GTK colors, fonts and native GTK dialogs. Kirigami
and other KDE-framework apps that load a named scheme through
`KColorSchemeManager` would otherwise fall back to Breeze Light/Dark and
ignore the platform theme, so Monet also renders
`~/.local/share/color-schemes/Monet.colors` from the same palette (mode-aware
window, view, button, header, tooltip, selection and complementary color
groups) and selects it with `[UiSettings] ColorScheme=Monet` in
`~/.config/kdeglobals`. Only that key is edited, so other KDE settings and
comments survive. If an app was already running before the environment or
scheme changed, restart it (or log out and back in) once. Monet backs up any
previous environment file, `kdeglobals` and `Monet.colors`; reset restores or
removes them exactly.

### Flatpak apps (optional, off by default)

When enabled, Monet runs `flatpak override --user` to grant sandboxed apps
read-only access to `xdg-config/gtk-3.0`, `xdg-config/gtk-4.0`,
`xdg-config/kdeglobals` and `xdg-data/color-schemes`, and sets
`QT_QPA_PLATFORMTHEME=gtk3` in the Flatpak environment. That exposes the
shared GTK CSS plus the selected KDE color scheme and config, so Kirigami
Flatpaks such as EasyEffects follow Monet's palette instead of falling back to
Breeze. It snapshots your existing Flatpak user overrides first and only
reverses what it added on reset or when the switch is turned off.

Flatpak apps read the shared GTK CSS when their process starts, so a running
Flatpak app keeps its previous palette until it is fully restarted (closing
its last window is not always enough for tray/background apps). Monet lists
running Flatpak apps in its apply warnings so you know which ones to restart.

### App theming: Ptyxis, Zed, VS Code, Firefox and Text Editor

All app backends consume the same canonical light/dark `ThemeDocument` that
drives Monet's GTK, Qt and Shell themes. It contains normalized Material roles
plus semantic UI, ANSI terminal and syntax tokens, and works identically with
matugen and the built-in OKLCH engine. Each integration writes native files
that the app reads at runtime (no per-app Python code generation at launch).

**Ptyxis** — Monet writes `Monet.palette` to
`~/.local/share/org.gnome.Ptyxis/palettes/` with foreground, background,
titlebar, cursor and all 16 ANSI colors for light and dark modes. Every Ptyxis
profile found through `default-profile-uuid` and `profile-uuids` is switched to
the Monet palette; the previous palette id is remembered per profile UUID and
restored on reset or when the switch is turned off. An existing palette file
is backed up first. If Ptyxis has not created a profile yet, the palette is
still written and a warning asks you to launch Ptyxis once and apply again.

**Zed** — Monet generates a complete native theme family at
`~/.config/zed/themes/monet.json` (Monet Light/Monet Dark, all styling keys,
syntax tokens, ANSI and player colors) and selects it in
`~/.config/zed/settings.json` with a system-mode light/dark theme object.
Settings are edited as JSONC, preserving comments, trailing commas and unknown
keys. Invalid or non-object settings are left untouched with a warning. Reset
restores only the `theme` key (keeping any later edits) and removes or
restores the generated theme file.

**VS Code** — Monet writes a theme-only user extension under the detected
extensions directory (for example
`~/.vscode/extensions/vaibhav202.monet-theme-1.0.0/`) containing
`package.json`, `themes/monet-dark.json` and `themes/monet-light.json`. Each
theme maps Material UI roles, ANSI terminal colors and TextMate syntax tokens
to VS Code's native color theme format. In `settings.json`, Monet selects
`Monet Dark` or `Monet Light` for the active mode and disables automatic color
scheme detection, preserving JSONC comments, trailing commas and unrelated
settings. Native, Flatpak, Snap, Insiders, Code - OSS and VSCodium installs are
detected. Invalid settings are left untouched with a warning; reset restores
the two keys, keeps later user edits, and removes or restores the generated
extension files.

**Firefox** — Firefox profiles are discovered from `profiles.ini` under the
profile roots Firefox actually uses today: `~/.config/mozilla/firefox` (current
Firefox releases), `~/.mozilla/firefox` (legacy), plus the Flatpak and Snap
data roots. When [Pywalfox](https://github.com/frewacom/pywalfox) is set up —
its extension installed in a profile and its native-messaging host
registered, a one-time `pipx install pywalfox` followed by `pywalfox install`
— Monet prefers it: it writes both palettes to `~/.cache/wal/colors.json` in
wal format (placing Monet's accents at the color indices Pywalfox's dark and
light templates each read, so Pywalfox's time-based Auto mode — which follows
its own clock window, not the system mode — also resolves correctly) and runs
`pywalfox dark|light` plus `pywalfox update` to follow the system mode, so
Firefox is themed through the official Theme API and any previously applied
Monet CSS is removed. Otherwise Monet generates
`chrome/monet-theme.css` (browser chrome and toolbar variables) and
`chrome/monet-newtab.css` (native `about:newtab` and `about:home` variables),
prepends a marked `@import` block to `userChrome.css` and `userContent.css`
(where `@import` rules must appear first), and appends a marked
`user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);`
block to `user.js`. Both light and dark palettes are included and switch via
`prefers-color-scheme`. Existing user CSS/prefs are preserved; reset removes
the marked blocks, deletes files Monet created, removes generated stylesheets
or restores prior backups, and restores the previous profile state. If no
profile exists, apply warns you to launch Firefox once first. Firefox's internal
chrome/new-tab CSS variable names are best-effort and can change between
releases; restart Firefox after applying.

**Text Editor** — Monet generates light and dark GtkSourceView 5 style schemes
(`monet-light.xml`, `monet-dark.xml`) in
`~/.local/share/gtksourceview-5/styles/` and selects the active mode's scheme
through `org.gnome.TextEditor style-scheme`. Reset removes Monet's scheme files
and restores your previous scheme.

### GNOME Shell

Monet generates a complete GNOME Shell stylesheet at
`~/.local/share/themes/monet-gnome/gnome-shell/gnome-shell.css`. Each apply
reads the Shell stylesheet installed on your system (`gnome-shell-dark.css`
or `gnome-shell-light.css` from `gnome-shell-theme.gresource`) and recolors
its hex colors, CSS color keywords and accent tokens from the active Material
palette. It does not copy or redistribute GNOME's CSS; the output is
regenerated from your installed GNOME Shell version on every apply. Overview,
lock screen, OSD, app switcher, on-screen keyboard and Looking Glass sections
stay on the dark palette so their light text remains readable, while the
regular Shell widgets follow the active light/dark mode.

To activate the theme, Monet installs its own tiny extension
(`~/.local/share/gnome-shell/extensions/monet-gnome-shell@monetgnome.local/`)
and:

- writes the stylesheet under the standard user theme directory,
- declares `session-modes: ["user", "unlock-dialog"]`, so the lock screen keeps
  the Monet stylesheet instead of falling back to default Adwaita,
- watches the generated stylesheet and calls `Main.setThemeStylesheet()` /
  `Main.loadTheme()` whenever the engine rewrites it,
- re-applies Monet's stylesheet if the optional *User Themes* extension
  changes state and clears the Shell theme,
- enables Monet's extension in `org.gnome.shell enabled-extensions`, removes
  it from `disabled-extensions`, and remembers the original lists.

Monet also keeps the standard **User Themes** extension enabled and set to
`monet-gnome` when its schema is installed, as an optional bridge so an
already-running session picks up the theme immediately. If *User Themes* is
not installed, nothing is missing: Monet's own extension takes over on the
next login. If `org.gnome.shell disable-user-extensions` is set, Monet warns
that the theme will not be visible until user extensions are re-enabled.

GNOME Shell only scans extension directories at startup, so the first apply
(and any apply that updates the extension's files) warns you to **log out and
back in once**. After that, stylesheet updates reload live without a logout.
Turning the Shell switch off or resetting removes the generated theme and
Monet's extension files and restores your original extension lists and
User Themes name.

### GDM login screen (optional, off by default)

GDM runs as its own system user and cannot read your home directory, so its
theme needs a small system-wide helper. Enabling **GDM login screen** (or
`--apply-gdm`) asks for administrator authorization once through `pkexec` and
installs:

- `/usr/share/themes/monet-gnome/gnome-shell/gnome-shell.css` — the same
  generated Shell stylesheet, reusing the system Shell theme assets,
- a root-owned GNOME Shell extension in
  `/usr/share/gnome-shell/extensions/monet-gnome-gdm@monetgnome.local` with
  `session-modes: ["gdm"]`, which loads that stylesheet and reloads it when
  the file changes,
- `/usr/share/gdm/dconf/91-monet-gnome`, enabling that extension for the GDM
  greeter and pointing `picture-uri` / `picture-uri-dark` at a root-readable
  copy of your wallpaper in `/usr/share/backgrounds/monet-gnome/`,
- `/usr/local/libexec/monet-gnome-gdm-helper` and the
  `monet-gnome-gdm.path` + `monet-gnome-gdm.service` systemd units.

It then runs GDM's own `generate-config` / dconf update step. Later applies
(including automatic wallpaper or dark-mode changes) are queued through a
user-writable spool in `/var/lib/monet-gnome-gdm/`; the systemd path unit
picks them up and syncs the login screen without asking for a password again.
The greeter also follows your desktop's font and icon settings (font,
monospace/document fonts, icon and cursor themes from
`org.gnome.desktop.interface`, synced when they change). Your wallpaper is
copied for the login background blended 80% toward the Monet accent; PNG,
JPEG, WebP and GIF wallpapers are copied for the login background (the
type is detected from the file content, so GNOME's extensionless
`~/.config/background` works too); other formats still theme the login screen
but leave its background unchanged. If administrator authorization is
cancelled, GDM is left untouched and the status shows the error; all other
backends still apply.

Turning the switch off or resetting removes the system theme, extension,
dconf file, background copy, helper and systemd units, and refreshes GDM's
compiled dconf configuration. If the helper is installed, removal also runs
through the automatic sync path without re-prompting.

### GNOME accent color

Monet maps the palette seed to the nearest native GNOME accent preset (blue,
teal, green, yellow, orange, red, pink, purple, slate) and sets
`org.gnome.desktop.interface accent-color`. GNOME Shell, Quick Settings and
apps that use the system accent follow it. The original accent is restored on
reset or when accent sync is disabled.

### Wallpaper and dark mode

The background engine (`monet-gnome daemon`, run by
`monet-gnome.service`) watches:

- `org.gnome.desktop.background picture-uri` and `picture-uri-dark`,
- `org.gnome.desktop.interface color-scheme` (acted on only in Auto mode),
- the active wallpaper file itself (so replacing the image triggers a refresh),
- `~/.config/monet-gnome/` for saved preference changes.

Changes are debounced (1.2 s) and then re-applied if **Automatic re-theming**
is enabled. Logs go to `~/.local/state/monet-gnome/monet-gnome.log`. If the
configured wallpaper URI points at a GNOME XML wallpaper descriptor, Monet
resolves its first existing `<filename>` image.

---

## Palette engines

| Engine | When it runs | Notes |
| --- | --- | --- |
| `builtin` (default) | always the built-in OKLCH generator | Zero external dependencies; all ten schemes and extra contrast |
| `matugen` (optional) | always matugen | Installed only with `./install.sh --with-matugen`; errors clearly if missing or fails |

Both engines produce light and dark schemes covering the Material roles
(primary/secondary/tertiary families, containers, surfaces and surface
containers, outline, error, inverse and fixed roles) plus semantic success and
warning colors, and both honor the **Extra contrast** setting. Configs saved by
older releases with the removed `auto` engine migrate to `builtin`.

- **matugen v4.2.0** is the optional engine and implements all ten schemes,
  the full Material scheme family, `--source-color-index` extraction and
  `--contrast` tuning. Monet looks for it in `$MONET_MATUGEN`,
  `~/.local/share/monet-gnome/bin/matugen`, `~/.local/bin/matugen`,
  `./bin/matugen`, `/usr/local/bin/matugen`, `/usr/bin/matugen` and
  `/bin/matugen`. It runs with an isolated config at
  `~/.local/state/monet-gnome/matugen.toml` and its own cache directory.
- **Built-in OKLCH engine** generates all ten schemes from OKLab/OKLCH color
  math and extracts wallpaper colors with GdkPixbuf + k-means clustering. It
  is always available and is the default engine.

### Schemes

| Key | Name | Character |
| --- | --- | --- |
| `tonal-spot` | Tonal spot | Calm, balanced Material default |
| `vibrant` | Vibrant | Higher chroma, livelier accents |
| `expressive` | Expressive | Playful shifted hues, vivid accents |
| `content` | Content | Keeps more of the wallpaper's character |
| `fidelity` | Fidelity | Closest match to the wallpaper colors |
| `rainbow` | Rainbow | Spreads the seed hue across the spectrum |
| `fruit-salad` | Fruit salad | Bold, contrasting combinations |
| `monochrome` | Monochrome | Grayscale surfaces and accents |
| `neutral` | Neutral | Muted, almost gray tones |
| `smart` | Smart | Lets the engine pick a suitable scheme |

---

## Settings, state and files

Preferences live in `~/.config/monet-gnome/config.json`:

| Key | Default | Meaning |
| --- | --- | --- |
| `mode` | `auto` | `auto`, `light` or `dark` |
| `scheme` | `tonal-spot` | one of the ten scheme keys |
| `engine` | `builtin` | `builtin` or `matugen` |
| `seed` | `auto` | `auto` (wallpaper) or `#rrggbb` |
| `source_index` | `0` | which extracted wallpaper color to use (0–7) |
| `contrast` | `0.0` | palette contrast adjustment (−1.0 to 1.0); applies to both engines |
| `wallpaper` | `""` | optional explicit wallpaper path instead of GNOME's |
| `apply_gtk4` | `true` | write GTK4/libadwaita CSS |
| `apply_gtk3` | `true` | write GTK3 CSS and pick light/dark theme variant |
| `modern_gtk3` | `true` | add rounded/modern GTK3 tweaks |
| `accent_folders` | `true` | tint default Adwaita folders and modernize legacy action icons |
| `apply_qt` | `true` | set Qt GTK platform theme environment and KDE color scheme |
| `apply_flatpak` | `false` | share GTK/KDE config and Qt env with Flatpak |
| `apply_ptyxis` | `true` | write the Monet ANSI palette and select it in Ptyxis profiles |
| `apply_zed` | `true` | generate the Zed Monet theme family and select it in settings |
| `apply_vscode` | `true` | generate a VS Code theme extension and select it in settings |
| `apply_firefox` | `true` | theme Firefox via Pywalfox when installed, otherwise generate userChrome/new-tab CSS |
| `apply_text_editor` | `true` | install Monet light/dark GtkSourceView schemes and select them in Text Editor |
| `apply_shell` | `true` | generate and enable the GNOME Shell user theme |
| `apply_gdm` | `false` | theme the GDM login screen via the privileged helper |
| `sync_accent` | `true` | set GNOME accent to the nearest preset |
| `auto_apply` | `true` | daemon re-themes on changes |

Monet stores state in `~/.local/state/monet-gnome/`:

- `state.json` — original GSettings values (including accent, color scheme,
  GTK theme, User Themes name and Shell extension lists), Ptyxis profile
  palettes, Zed/VS Code settings records, Firefox profile markers,
  Qt/Flatpak snapshots, the GDM install record, file list and the last apply
  summary.
- `backup/` — backups of files it modified (such as an existing Qt env file,
  `kdeglobals`, user theme stylesheet or Shell extension file).
- `matugen.toml` and `matugen-xdg/` — isolated matugen configuration.
- `monet-gnome.log` — background daemon log.

Its cache lives in `~/.cache/monet-gnome/`.

---

## Reset and uninstall

Reset within the GUI or with:

```bash
monet-gnome reset
```

Reset removes every Monet CSS block (preserving the rest of your CSS),
deletes the generated GNOME Shell user theme and Monet's Shell extension,
removes the optional GDM login-screen theme and helper, restores the Monet
Ptyxis profile palettes and removes the generated palette, restores Zed and
VS Code settings (keeping later user edits) and removes or restores generated
theme files, removes Firefox marked blocks/generated CSS, restores the
previous wal `colors.json` when the Pywalfox backend was used, and deletes files
Monet created, restores the original GNOME accent color, `gtk-theme`,
`color-scheme`, the User Themes name and Shell extension lists, restores the
Qt environment file, removes or restores the KDE color scheme and
`kdeglobals`, unsets/reverts the environment variables, reverts Flatpak
overrides, and clears its stored originals. Your saved preferences in
`config.json` are kept.

Uninstall:

```bash
./uninstall.sh             # asks whether to restore your original look first
./uninstall.sh --reset -y  # restore the original look, then remove files
./uninstall.sh --no-reset  # remove app files only; CSS/settings stay
./uninstall.sh --purge     # also delete config, state and backups
```

`uninstall.sh` stops and disables `monet-gnome.service` first, then removes the
package, launcher, desktop entry, icon, AppStream metadata, unit file and any
bundled matugen binary. With the default reset it also removes the generated
Shell theme and Monet's Shell extension and restores your User Themes settings.
Reinstall later and run `monet-gnome reset` if you leave Monet changes in place
with `--no-reset`.

---

## Development

The source layout:

```
monet_gnome/        Python package (engine, backends, CLI, GUI)
data/               icon, desktop entry, AppStream metadata, systemd unit
bin/monet-gnome     launcher (works from the checkout and when installed)
tests/              unit and integration tests
install.sh          installer
uninstall.sh        uninstaller
```

Run the tests:

```bash
python3 -m unittest discover -s tests -t .
```

The tests use isolated temporary HOME and XDG directories, the in-memory
GSettings backend, and seeded app configuration fixtures, and mock
systemd/Flatpak/GDM side effects so they never touch your real desktop.
`tests/test_e2e.py` runs every scheme in light and dark mode through the real
engine and asserts the GTK4, GTK3, Shell, Qt, accent, Flatpak, Ptyxis, Zed,
VS Code, Firefox, Text Editor and GDM outputs, every boolean option, the daemon flow and the
CLI, including reset restoration. Dedicated modules cover the canonical
`ThemeDocument`, JSONC editing, and each app adapter (`test_ptyxis.py`,
`test_zed.py`, `test_vscode.py`, `test_firefox.py`), including JSONC/CSS/user.js
preservation, backups, dry runs and restore semantics. `tests/test_gdm.py`
exercises the GDM helper against a temporary fake filesystem root, including
staged installs, spool sync, removal, validation and failure handling. Tests
that need matugen are skipped when no binary is found; set
`MONET_MATUGEN=/path/to/matugen` to run them and exercise real matugen
generation. Shell stylesheet tests validate the generated CSS with GNOME
Shell's own St stylesheet loader when `gjs` and the Mutter/St typelibs are
installed, and skip that check otherwise. Compile check:

```bash
python3 -m py_compile monet_gnome/*.py
```

---

## Design notes and limitations

- **Native app, not a Mutter patch.** Mutter is only a compositor; it cannot
  recolor GTK/Qt apps. Monet themes through user CSS, GNOME settings, a
  generated user theme, Qt platform theme environment variables and a generated
  KDE color scheme, which works across stock GNOME without patching the
  compositor. The only Shell-side code is a small per-user extension that
  loads Monet's stylesheet on the desktop and lock screen; optional *User
  Themes* is supported as a reload bridge.
- **Icons** are only modified on the default Adwaita family: Monet tints
  folders and supplies modern symbolic fallbacks for legacy GTK/Qt action
  names. Third-party icon themes are never modified; the generated theme is
  rebuilt per palette/mode and removed on reset.
- **GNOME Shell** theming uses Monet's own per-user extension: Monet generates
  the stylesheet from your installed Shell theme and the extension sets it as
  the Shell theme in both `user` and `unlock-dialog` session modes. If the
  installed Shell stylesheet is missing, the Shell backend is unavailable and
  only the synchronized accent color applies. The extension monitors the
  stylesheet and reloads it on every apply, and re-applies it if *User Themes*
  clears the theme when it changes state.
- Apps that hard-code their own colors (or ignore GTK named colors) will not
  change; libadwaita and GTK apps that respect GNOME's named colors do.
- GTK reloads user CSS when an app starts. Running GTK apps may keep their old
  palette until restarted; idle resident apps (Nautilus, GNOME Software) are
  refreshed automatically (or after their last open window closes). A window
  that is already open keeps its old colors until it is closed and reopened.
  Flatpak apps must be fully restarted
  to load new shared CSS and the KDE color scheme. Qt apps read the platform
  theme environment and KDE scheme when they start, and the systemd user
  environment update covers apps launched by the session manager.
- Some apps need a restart — or occasionally a logout — to pick up changes.
  Apps started indirectly (D-Bus-activated services, portal backends,
  background helpers) can keep running with the theme they started with
  until they exit, and a few read settings only at login. If an app looks
  unthemed after applying, restart just that app first; log out and back in
  only if it still looks wrong.
- **Ptyxis, Zed, VS Code, Firefox and Text Editor** are themed through their native
  per-user configuration formats rather than by patching the applications.
  Apps pick up changes on next launch (or live for Zed/VS Code once their theme
  files are reloaded); if an app is open during an apply, restart it to be
  sure. VS Code's generated extension is a normal user extension and can be
  seen in the Extensions view. With the Pywalfox backend, Firefox themes
  through Pywalfox's extension (install its companion host once with
  `pywalfox install`); reset restores your previous wal colors but cannot
  un-apply the theme inside Firefox — disable it from the Pywalfox toolbar
  button if needed. With the CSS backend, Firefox's internal chrome/new-tab
  CSS variable names are best-effort and may need updates when Firefox changes
  its UI; the new-tab/home styling only colors the built-in page, not web
  content.
- **GDM login-screen theming** requires a one-time administrator authorization
  to install its root helper and systemd sync units. It is implemented as a
  root-owned GNOME Shell extension in GDM session mode plus a GDM dconf
  keyfile; it does not patch GDM or GNOME Shell. Unsupported wallpaper formats
  (for example SVG) leave the login background untouched. If systemd system
  units are unavailable, subsequent GDM updates ask for `pkexec`
  authorization again.
- The matugen binary is an external GPL-2.0 program downloaded from its
  official GitHub release at install time; it is not vendored or linked into
  this repository. Monet itself is MIT licensed.

---

</details>

---

## 🤖 AI-assisted project

Monet GNOME is developed with AI coding assistants under human direction: the
maintainer sets the roadmap, reviews every change, and runs the full test
suite before anything is shipped — but a large part of the code, tests and
documentation is machine-generated. Expect the occasional rough edge, and do
report anything that looks off.

Contributions are welcome by hand or by agent — if you use an AI assistant to
hack on Monet, that's fine; just make sure the result is tested.

---

## 📄 License

Monet GNOME is released under the [MIT License](LICENSE).

It can optionally use [matugen](https://github.com/InioX/matugen) by InioX,
licensed under GPL-2.0, as a separate executable.

The bundled GTK3 base theme, [adw-gtk3](https://github.com/lassekongo83/adw-gtk3)
v6.5 by lassekongo83, is licensed under LGPL-2.1 (see
`data/themes/LICENSE-adw-gtk3`); it remains a separate upstream component.
