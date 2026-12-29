# Monet GNOME — Architecture

Monet GNOME themes a whole GNOME desktop from one wallpaper-derived
palette: native surfaces (GTK4/libadwaita, GTK3, Qt, GNOME Shell, GDM)
and portable app formats (Ptyxis, Zed, VS Code, Firefox).

## Principles

1. **One canonical palette.** Every surface is generated from a single
   `ThemeDocument` (`monet_gnome/theme_document.py`) built from a
   `Palette` (`palette.py`). No per-app color codegen beyond thin
   format adapters.
2. **Native where possible, portable where needed.** GNOME surfaces use
   GNOME mechanisms (user CSS layers, Shell stylesheets, greeter dconf);
   third-party apps get their own native theme files.
3. **Generate from the system at apply time.** Shell CSS is rewritten
   from the *installed* system stylesheet (e.g. Yaru on Ubuntu), folder
   icons and legacy action fallbacks are recolored from the *installed*
   Adwaita artwork. Nothing system-owned is vendored, so distro themes
   keep working.
4. **Everything reversible.** Every change records originals/backups in
   `State` (`state.py`); reset restores exactly what Monet touched and
   nothing else. User CSS outside Monet's marked blocks is preserved.
5. **Minimal root surface.** The only root component is the GDM helper,
   a self-contained stdlib-only script with strict request validation
   (see *GDM trust boundary*).
6. **Clean-room references.** Behaviour of reference projects
   (gdm-settings, Pywalfox, matugen outputs) may be studied as black-box
   mechanisms only — no copied code.

## Runtime components

```
                 ┌─────────────┐   ┌─────────────┐
                 │ GUI app.py  │   │ CLI cli.py  │
                 └──────┬──────┘   └──────┬──────┘
                        │                 │
                 ┌──────▼─────────────────▼──────┐
        ┌───────►│ Engine (engine.py)            │◄──── watcher.py (daemon)
        │        │  config → mode → palette      │
        │        └──────┬────────────────────────┘
        │               │
        │   ┌───────────▼────────────┐   ┌──────────────────────┐
        │   │ Palette providers      │   │ ThemeDocument        │
        │   │  builtin (palette.py)  │──►│  light + dark roles, │
        │   │  matugen (external,    │   │  ui/terminal/syntax  │
        │   │   pinned download)     │   └──────────┬───────────┘
        │   └────────────────────────┘              │
        │                                           ▼
        │                              Backends (backends.py, ordered)
        │   gtk4 · gtk3 · ptyxis · zed · vscode · firefox · text-editor ·
        │   qt · flatpak · shell · accent-folders · gdm · accent
        │
        └── GDM backend ──► spool ──► systemd path unit ──► root helper
                                                   (gdm_helper.py)
```

- **GUI** (`app.py`): libadwaita control center. Preview is computed by
  workers off the UI thread; changes commit config and re-preview.
- **CLI** (`cli.py`): `apply`, `reset`, `set`, `config`, `status`,
  `preview`, `daemon`, `doctor`, `schemes`.
- **Daemon** (`watcher.py`): user service; watches wallpaper, light/dark
  mode, config and font/icon settings (debounced) and re-applies.
  Its own icon-theme echo is ignored to avoid apply races.
- **Engine** (`engine.py`): resolves mode/wallpaper/seed, builds the
  palette (Smart scheme resolves to a concrete scheme carried by
  `Palette.scheme`), runs backends in order, records state.

## Palette pipeline

1. **Seed**: from wallpaper color extraction (`extract.py`, k-means in
   OKLab, scaled to 80px) or a custom hex.
2. **Provider** (built-in is the default; select matugen in settings):
   - *Built-in* (`palette.py`): calibrated OKLCH generator; scheme
     parameters, semantic tones and contrast coefficients tuned
     black-box against reference outputs.
   - *Matugen* (`matugen.py`, optional): external pinned binary
     (v4.2.0, SHA-256 verified, installed only with
     `install.sh --with-matugen`, never vendored); image-mode panics
     fall back to seed-mode retry.
3. **ThemeDocument**: normalizes either provider's roles into light +
   dark documents with `ui`, `terminal` and `syntax` token sets. App and
   scheme adapters in `ptyxis.py`, `zed.py`, `vscode.py`, `firefox.py`,
   `text_editor.py` and `kde_scheme.py` consume only this document.

## Backends (in apply order)

| Backend | Surface | Mechanism |
|---|---|---|
| `gtk4` | GTK4/libadwaita | Marked CSS block in `~/.config/gtk-4.0` |
| `gtk3` | GTK3 | CSS layer (legacy + modern token names) on bundled adw-gtk3 base (`data/themes`, LGPL-2.1, installed per-user at apply) |
| `ptyxis`, `zed`, `vscode`, `firefox` | Apps | Native theme files; Firefox prefers Pywalfox when ready, CSS fallback otherwise |
| `text-editor` | GNOME Text Editor | GtkSourceView light/dark schemes in the user styles dir + `style-scheme` setting |
| `qt` | Qt apps | `environment.d` + user-manager/D-Bus activation env (`QT_QPA_PLATFORMTHEME=gtk3`), optional `QT_STYLE_OVERRIDE`, and KDE `Monet.colors` + `kdeglobals` selection |
| `flatpak` | Sandboxed apps | User overrides for GTK/KDE config dirs + Qt platform env |
| `shell` | GNOME Shell | Stylesheet generated from the active system theme, loaded by Monet's per-user Shell extension (`shell_extension.py`, also active on lock screen) |
| `accent-folders` | Default icons | `MonetAccentFolders` theme inheriting the user's theme; Adwaita folders + modern symbolic legacy action fallbacks generated at runtime (`folder_icons.py`) |
| `gdm` | Login screen | Root helper (below) |
| `accent` | GNOME accent | Nearest named accent to the seed |

Adding a backend: subclass `Backend` in `backends.py` (`available` /
`apply` / `reset`), register in `BACKENDS`, add a `Config` toggle and a
`SWITCH_CONFIG` row in `app.py`, add tests. App adapters follow the
same shape minus the registry.

## GDM trust boundary

The user process can never write system paths. It stages
`request.json` + CSS + tinted wallpaper + icon-theme tarball into a
`0700` spool; a systemd **path unit** runs the root helper
(`/usr/local/libexec/monet-gnome-gdm-helper`, refreshed via one
`pkexec` apply when stale). The helper validates everything before
touching the system:

- filenames against a strict allowlist; reads with `O_NOFOLLOW` + size caps;
- CSS must carry Monet's marker and contain no `@import`;
- icon tarball members: no absolute/`..` paths, links or devices,
  per-file and total size caps, `index.theme` required;
- dconf interface values: quotes/control characters rejected;
- icon archive failures degrade to a warning (greeter falls back to
  the default icons, Monet's icon-theme key stripped from dconf)
  instead of failing the whole sync;
- request IDs are content hashes, so concurrent GUI/daemon applies of
  the same theme confirm each other instead of racing.

The helper installs: system Shell theme + GDM-only extension, greeter
dconf keyfile (`/usr/share/gdm/dconf/91-monet-gnome` + distro refresh
via `generate-config`/`gdm-runtime-config`), the tinted wallpaper
(also referenced from `#lockDialogGroup` CSS — greeter mode ignores
`picture-uri`), and any Monet icon theme into
`/usr/local/share/icons` (the greeter user cannot see
`~/.local/share/icons`).

## State and reversibility

`State` (`state.py`) persists under `~/.local/state/monet-gnome/`:

- `original`: previous values of every GSettings key Monet changes;
- `files`: backups of every file Monet rewrites (restored byte-for-byte
  on reset; files Monet created are deleted);
- per-backend records (`qt`, `flatpak`, `gdm`, `last`).

Writes are atomic (`util.atomic_write`: temp file + fsync + rename) —
Shell extension filesystem monitors rely on this.

## Vendored / external components

| Component | License | Handling |
|---|---|---|
| adw-gtk3 v6.5 (`data/themes/`) | LGPL-2.1 | Vendored, `LICENSE-adw-gtk3` kept alongside; installed per-user at apply |
| matugen 4.2.0 | GPL-2.0 | External binary, pinned + SHA-256 verified download in `install.sh`; never vendored or linked |
| Monet itself | MIT | — |

## Testing

`unittest` only (no pytest). Every test module imports `tests.common`
**before** `monet_gnome` — it isolates XDG dirs, uses the memory
GSettings backend and deterministic wallpaper fixtures. Full suite:

```
MONET_MATUGEN=~/.local/share/monet-gnome/bin/matugen \
  python3 -m unittest discover -s tests -t .
```

Live iteration: `./install.sh` then `monet-gnome apply` (the running
app/daemon use the installed copy under `~/.local/share/monet-gnome`).

## Known limitations / open decisions

Tracked locally in `MILESTONES.md` (not in git) — open questions, backlog and
the status of the current batch live there.
