# Milestones & work log

This file is the living context for new features and issues. The
maintainer adds context here; in chat they just write **“check”** and
the agent executes what's written below.

## Protocol

1. Maintainer appends context under **Inbox** (new features, bug
   reports, screenshots notes, decisions) — the more context the
   better, links/screenshots welcome.
2. Maintainer writes “check” in chat → agent reads this file, picks up
   actionable items, executes them (code + tests + install + apply),
   then moves finished items to the **Done log**.
3. **If an item needs a decision or the maintainer's intervention
   first, the agent stops and alerts instead of guessing.**
4. **Never commit or push without an explicit “commit” instruction.**
   Commits are one commit per file per batch when asked.

Status legend: ⬜ backlog · 🔄 in progress · ❓ needs decision ·
✅ done (move to Done log)

---

## Current milestone: pre-commit hardening batch

Working tree holds a large uncommitted batch. Committed HEAD is
`5a55de4`; everything below marked ✅ is implemented, tested
(227 tests) and live-applied on the dev machine, awaiting the
maintainer's thorough test + commit instruction.

- ✅ GDM login screen actually works: greeter wallpaper via
  `#lockDialogGroup` CSS in the system stylesheet (greeter ignores
  `picture-uri`), mode-aware tint contrast (45% toward surface),
  Material/accent icon theme installed system-wide for the greeter,
  content-hash request IDs fixing GUI/daemon apply races.
- ✅ Battery-percentage reorder attempt removed entirely (didn't work).
- ✅ adw-gtk3 v6.5 bundled (`data/themes`, LGPL-2.1) as GTK3 base;
  **P0 fix:** `install.sh` now copies `data/themes` (fresh installs
  previously lost the bundle) — verified by fresh-install simulation.
- ✅ Material Symbols removed completely; replaced by accent-colored
  default folders (`MonetAccentFolders`, runtime-recolored Adwaita
  artwork incl. Desktop/Home/special places, inherits user's theme).
  Legacy theme migration cleans up old installs + GDM system copy.
- ✅ GUI wording shortened everywhere (no paths/env/internal names in
  option descriptions); preview mock restyled from macOS traffic
  lights to a GNOME headerbar (centered title, single close button).
- ✅ Audit dead code removed (unused constants/helpers/imports in
  `paths.py`, `engine.py`, `gsettings.py`, `util.py`, `cli.py`,
  `app.py`, `palette.py`, `shell_theme.py`). Kept on purpose:
  `preview.describe_active` (tested helper, app import removed).
- ⏳ **Awaiting:** maintainer thorough test, then explicit commit
  instruction (per-file commits, then push).

## Needs decision ❓

- **D1 — adw-gtk3 `gtk-4.0` bundle:** both vendored theme dirs include
  `gtk-4.0/` (~920 KB). With `gtk-theme=adw-gtk3*`, non-libadwaita
  GTK4 apps load it instead of Adwaita 4 that Monet's GTK4 layer
  assumes. Keep, or strip `gtk-4.0` from the bundle?
- **D2 — Accent folders inherit the user's theme:** with e.g. Papirus
  selected, folders become Adwaita-shaped (accent-tinted Adwaita
  artwork) while everything else stays Papirus. Intended, or should
  accent folders only apply on Adwaita-family themes?
- **D3 — GDM helper robustness:** icon-archive errors currently abort
  the whole GDM sync, and a failed archive install leaves the spool
  request referencing a missing file. Implement warn-and-strip
  degradation?
- **D4 — Publish assets:** refresh README screenshot
  (`images/control-center.png`, still shows old macOS-dot preview)
  and add a metainfo release entry for this batch before publishing?
- **D5 — Engine default:** flip the built-in OKLCH engine to default
  and make matugen download opt-in/removable (needs maintainer
  thorough-test sign-off first)?

## Backlog ⬜

- *(maintainer: new feature/issue context goes here)*

## Inbox 📥

- *(new context lands here; agent triages on “check”)*

---

## Done log

| Date | Item | Notes |
|---|---|---|
| 2026-12-25 | Pre-commit audit fixes | P0 `install.sh` themes copy + dead-code removal; 227 tests pass; fresh-install simulation verified |
| 2026-12-25 | GUI wording + GNOME preview | Short plain descriptions; headerbar mock with centered title + close button |
| 2026-12-25 | Accent folders replace Material Symbols | Runtime Adwaita recolor; Desktop/Home/specials included; legacy migration |
| 2026-12-25 | adw-gtk3 bundled for GTK3 | v6.5 LGPL-2.1 in `data/themes`; README stance flipped |
| 2026-12-25 | GDM greeter fixes | CSS backdrop + contrast tint, system icon theme, content-hash request IDs |
| 2026-12-25 | Battery % reorder removed | Implementation deleted after not working |
