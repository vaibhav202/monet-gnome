"""Command line interface for Monet GNOME."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from dataclasses import fields
from pathlib import Path
from typing import Any

from . import backends, colors, extract, gsettings
from .config import Config, load_config, save_config
from .engine import INTERFACE_SCHEMA, Engine, gnome_wallpaper, resolve_mode
from .palette import SCHEMES, SCHEME_KEYS, Palette
from .paths import APP_NAME, VERSION
from .watcher import log, run_daemon

_BOOL_LITERALS = {
    "1": True,
    "true": True,
    "yes": True,
    "on": True,
    "0": False,
    "false": False,
    "no": False,
    "off": False,
}


# ---------------------------------------------------------------------------
# Terminal helpers


def _supports_color() -> bool:
    return sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _chip(value: str, label: str = "", width: int = 10) -> str:
    if not _supports_color():
        return f"{value}"
    red, green, blue = _hex_to_rgb(value)
    block = " " * width
    return f"\x1b[48;2;{red};{green};{blue}m{block}\x1b[0m {value}"


def _status_icon(status: str) -> str:
    return {
        "applied": "ok",
        "skipped": "--",
        "unavailable": "--",
        "error": "!!",
    }.get(status, status)


def _print_result(result: Any, *, palette: bool = False) -> None:
    if result.error:
        print(f"error: {result.error}", file=sys.stderr)
    if result.palette is not None:
        pal: Palette = result.palette
        verb = "Would apply" if result.dry_run else "Applied"
        print(
            f"{verb} {pal.scheme_label} · {result.mode} · seed {pal.seed} · engine {pal.engine}"
        )
        if palette and _supports_color():
            names = (
                "primary",
                "secondary",
                "tertiary",
                "primary_container",
                "secondary_container",
                "tertiary_container",
                "surface",
                "surface_container",
                "surface_container_high",
                "on_surface",
                "error",
            )
            roles = pal.roles(result.mode)
            print(" ".join(_chip(roles[name]) for name in names if name in roles))
    elif not result.error:
        print("Palette unavailable")
    for warning in result.warnings:
        print(f"warning: {warning}")
    for report in result.reports:
        line = f"  [{_status_icon(report.status)}] {report.title}: {report.detail}"
        print(line)
        for warning in report.warnings:
            print(f"       warning: {warning}")


# ---------------------------------------------------------------------------
# Commands


def cmd_apply(args: argparse.Namespace) -> int:
    config = load_config()
    changed = False
    simple = {
        "scheme": args.scheme,
        "seed": args.seed,
    }
    for key, value in simple.items():
        if value is not None:
            setattr(config, key, value)
            changed = True
    if args.source_index is not None:
        config.source_index = args.source_index
        changed = True
    if args.contrast is not None:
        config.contrast = args.contrast
        changed = True
    if args.wallpaper is not None:
        config.wallpaper = "" if args.wallpaper in ("auto", "none", "-") else str(
            Path(args.wallpaper).expanduser().resolve()
        )
        changed = True
    for attribute in (
        "apply_gtk4",
        "apply_gtk3",
        "apply_qt",
        "apply_flatpak",
        "apply_ptyxis",
        "apply_zed",
        "apply_vscode",
        "apply_firefox",
        "apply_shell",
        "apply_gdm",
        "sync_accent",
        "modern_gtk3",
        "auto_apply",
    ):
        value = getattr(args, attribute, None)
        if value is not None:
            setattr(config, attribute, value)
            changed = True
    config.validate()

    if changed and not args.dry_run:
        save_config(config)
    if changed and args.dry_run:
        # Dry run should preview the requested settings without persisting them.
        pass

    engine = Engine(log=lambda message: print(message, file=sys.stderr))
    result = engine.apply(config=config, dry_run=args.dry_run)
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        _print_result(result, palette=True)
    return 0 if result.ok else 1


def cmd_reset(args: argparse.Namespace) -> int:
    result = Engine().reset(dry_run=args.dry_run)
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print("Would reset Monet GNOME" if args.dry_run else "Reset Monet GNOME")
        for report in result.reports:
            print(f"  [{_status_icon(report.status)}] {report.title}: {report.detail}")
            for warning in report.warnings:
                print(f"       warning: {warning}")
        if not args.dry_run and not load_config().auto_apply:
            print(
                "  note: automatic re-theming is now off so the daemon cannot\n"
                "        undo this reset; re-enable with: monet-gnome set auto_apply=true"
            )
    return 0 if result.ok else 1


def _parse_value(key: str, raw: str) -> Any:
    if key in (
        "apply_gtk4",
        "apply_gtk3",
        "apply_qt",
        "apply_flatpak",
        "apply_ptyxis",
        "apply_zed",
        "apply_vscode",
        "apply_firefox",
        "apply_shell",
        "apply_gdm",
        "sync_accent",
        "auto_apply",
        "modern_gtk3",
    ):
        lowered = raw.strip().lower()
        if lowered not in _BOOL_LITERALS:
            raise ValueError(f"{key} expects true/false, got {raw!r}")
        return _BOOL_LITERALS[lowered]
    if key == "source_index":
        return int(raw)
    if key == "contrast":
        return float(raw)
    return raw


def cmd_set(args: argparse.Namespace) -> int:
    config = load_config()
    allowed = {item.name for item in fields(Config)} - {"last_seed", "last_mode"}
    updates: dict[str, Any] = {}
    for assignment in args.assignments:
        if "=" not in assignment:
            print(f"error: expected key=value, got {assignment!r}", file=sys.stderr)
            return 2
        key, raw = assignment.split("=", 1)
        key = key.strip().replace("-", "_")
        if key not in allowed:
            print(f"error: unknown setting {key!r} (allowed: {', '.join(sorted(allowed))})", file=sys.stderr)
            return 2
        try:
            updates[key] = _parse_value(key, raw)
        except ValueError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2

    for key, value in updates.items():
        setattr(config, key, value)
    config.validate()
    save_config(config)

    if args.apply:
        result = Engine().apply(config=config)
        if args.json:
            print(json.dumps(result.to_dict(), indent=2))
        else:
            print(f"Saved {', '.join(f'{key}={getattr(config, key)}' for key in updates)}")
            _print_result(result)
        return 0 if result.ok else 1

    for key in updates:
        print(f"{key}={getattr(config, key)}")
    print("Saved. Run `monet-gnome apply` or pass --apply to activate.", file=sys.stderr)
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    config = load_config()
    if args.json:
        print(json.dumps(config.to_dict(), indent=2, sort_keys=True))
    else:
        for key, value in config.to_dict().items():
            print(f"{key}={value}")
    return 0


def _human_status(status: dict[str, Any]) -> None:
    print(f"{APP_NAME} {status['version']}")
    system = status["system"]
    print("\nSystem")
    print(f"  color-scheme: {system['color_scheme']} (resolved mode: {system['mode']})")
    print(f"  gtk-theme:    {system['gtk_theme'] or '-'}")
    print(f"  accent-color: {system['accent_color'] or '-'}")
    wallpaper = status["wallpaper"]
    print(f"  wallpaper:    {wallpaper['current'] or 'not found'}")

    config = status["config"]
    print("\nSettings")
    print(
        f"  scheme={config['scheme']} "
        f"seed={config['seed']} source_index={config['source_index']} contrast={config['contrast']}"
    )
    enabled = [
        name
        for name in (
            "apply_gtk4",
            "apply_gtk3",
            "apply_qt",
            "apply_flatpak",
            "apply_ptyxis",
            "apply_zed",
            "apply_vscode",
            "apply_firefox",
            "apply_shell",
            "apply_gdm",
            "sync_accent",
            "auto_apply",
            "modern_gtk3",
        )
        if config[name]
    ]
    print(f"  enabled: {', '.join(enabled) if enabled else 'none'}")

    active = status.get("active") or {}
    print("\nActive theme")
    if active.get("reset"):
        print(f"  reset at {active.get('timestamp', '?')}")
    elif active.get("seed"):
        print(
            f"  {active.get('scheme_label') or active.get('scheme')} · {active.get('mode')} · "
            f"seed {active.get('seed')} · engine {active.get('engine')}"
        )
        print(f"  applied at {active.get('timestamp', '?')}" + ("" if active.get("ok") else " (with errors)"))
    else:
        print("  not applied yet")

    print("\nBackends")
    for backend in status["backends"]:
        mark = "ok" if backend["available"] else "--"
        print(f"  [{mark}] {backend['title']}: {backend['detail']}")


def cmd_status(args: argparse.Namespace) -> int:
    status = Engine().status()
    if args.json:
        print(json.dumps(status, indent=2, sort_keys=True))
    else:
        _human_status(status)
    return 0


_ROLE_LABELS = (
    ("primary", "Primary"),
    ("on_primary", "On primary"),
    ("primary_container", "Primary container"),
    ("on_primary_container", "On primary container"),
    ("secondary", "Secondary"),
    ("secondary_container", "Secondary container"),
    ("tertiary", "Tertiary"),
    ("tertiary_container", "Tertiary container"),
    ("surface", "Surface"),
    ("surface_container_low", "Surface low"),
    ("surface_container", "Surface container"),
    ("surface_container_high", "Surface high"),
    ("surface_container_highest", "Surface highest"),
    ("on_surface", "On surface"),
    ("on_surface_variant", "On surface variant"),
    ("outline", "Outline"),
    ("outline_variant", "Outline variant"),
    ("error", "Error"),
    ("error_container", "Error container"),
    ("success", "Success"),
    ("warning", "Warning"),
)


def cmd_preview(args: argparse.Namespace) -> int:
    config = load_config()
    engine = Engine()
    warnings: list[str] = []
    mode = resolve_mode(config)
    try:
        palette = engine.build_palette(
            config,
            mode,
            seed=args.seed,
            scheme=args.scheme,
            source_index=args.source_index,
            warnings=warnings,
        )
    except Exception as error:  # noqa: BLE001
        print(f"error: {error}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(palette.to_dict(), indent=2))
        return 0

    print(f"{palette.scheme_label} · {mode} · seed {palette.seed} · engine {palette.engine}")
    if palette.source_colors:
        print("Wallpaper colors: " + "  ".join(palette.source_colors))
    for warning in warnings:
        print(f"warning: {warning}")
    print()
    roles = palette.roles(mode)
    for name, label in _ROLE_LABELS:
        if name in roles:
            print(f"  {_chip(roles[name], width=8)}  {roles[name]}  {label}")
    return 0


def cmd_daemon(args: argparse.Namespace) -> int:
    return run_daemon(once=args.once)


def cmd_doctor(args: argparse.Namespace) -> int:
    checks: list[tuple[str, bool, str]] = []

    checks.append(("Python 3.10+", sys.version_info >= (3, 10), sys.version.split()[0]))

    try:
        import gi

        checks.append(("PyGObject", True, getattr(gi, "__version__", "installed")))
    except Exception as error:  # noqa: BLE001
        checks.append(("PyGObject", False, str(error)))

    for namespace, version, label in (
        ("Gtk", "4.0", "GTK4"),
        ("Adw", "1", "libadwaita"),
    ):
        try:
            import gi

            gi.require_version(namespace, version)
            module = __import__("gi.repository", fromlist=[namespace])
            loaded = getattr(module, namespace)
            checks.append((label, True, f"{loaded.get_major_version()}.{loaded.get_minor_version()}.{loaded.get_micro_version()}"))
        except Exception as error:  # noqa: BLE001
            checks.append((label, False, str(error)))

    try:
        import ctypes.util

        gtk3 = ctypes.util.find_library("gtk-3")
        checks.append(("GTK3 runtime", bool(gtk3), gtk3 or "libgtk-3 not found"))
    except Exception as error:  # noqa: BLE001
        checks.append(("GTK3 runtime", False, str(error)))

    checks.append(
        (
            "GNOME interface schema",
            gsettings.has_key(INTERFACE_SCHEMA, "color-scheme"),
            gsettings.get_string(INTERFACE_SCHEMA, "color-scheme", "-"),
        )
    )

    wallpapers = {mode: gnome_wallpaper(mode) for mode in ("light", "dark")}
    present = next((path for path in wallpapers.values() if path), None)
    checks.append(
        (
            "Wallpaper readable",
            present is not None,
            str(present) if present else "no wallpaper image found in GSettings or ~/.config/background",
        )
    )
    if present is not None:
        try:
            extract.extract_clusters(str(present))
            checks.append(("Wallpaper color extraction", True, "OK"))
        except Exception as error:  # noqa: BLE001
            checks.append(("Wallpaper color extraction", False, str(error)))

    qt = backends.qt_plugin_info()
    checks.append(
        (
            "Qt GTK platform theme",
            bool(qt["platform_plugins"]),
            ", ".join(qt["versions"]) + (" + Adwaita widget style" if qt["adwaita_plugins"] else "")
            if qt["platform_plugins"]
            else "install qt6-gtk-platformtheme / qt5-gtk-platformtheme (optional)",
        )
    )
    checks.append(
        (
            "Flatpak",
            shutil.which("flatpak") is not None,
            "installed (optional backend, off by default)" if shutil.which("flatpak") else "not installed (optional)",
        )
    )
    shell_ok, shell_detail = backends.ShellBackend().available()
    checks.append(("GNOME Shell theming", shell_ok, shell_detail))
    gdm_ok, gdm_detail = backends.GdmBackend().available()
    checks.append(("GDM login-screen theming", gdm_ok, gdm_detail))
    gdm_install_cmds: list[str] = []
    if gdm_ok:
        helper = backends._trusted_helper_path()
        helper_stale = helper is not None and backends._gdm_helper_stale()
        if helper is not None:
            if helper_stale:
                helper_detail = "installed but outdated (re-run ./install.sh to update it)"
            elif backends._gdm_auto_sync_ready():
                helper_detail = "installed · automatic background sync active"
            else:
                helper_detail = "installed · updates ask for administrator approval"
            checks.append(("GDM sync helper", True, helper_detail))
        elif backends._gdm_helper_missing():
            checks.append(
                (
                    "GDM sync helper",
                    False,
                    "not installed yet (first enable asks for an administrator password)",
                )
            )
        else:
            checks.append(
                (
                    "GDM sync helper",
                    False,
                    "present but not trusted (must be root-owned; libexec/helper must not be group/world-writable)",
                )
            )
        policy_path = backends._gdm_policy_path()
        policy_ok = backends._gdm_policy_current()
        if policy_ok:
            policy_detail = f"installed ({policy_path})"
        elif policy_path.is_file():
            policy_detail = f"outdated ({policy_path})"
        else:
            policy_detail = f"not installed ({policy_path})"
        checks.append(("GDM polkit policy", policy_ok, policy_detail))
        if not args.json:
            if helper is None or helper_stale:
                gdm_install_cmds.append(
                    "sudo install -D -m 755 -o root -g root "
                    f"{Path(backends.gdm_helper.__file__).resolve()} "
                    f"{backends.gdm_helper.HELPER_PATH}"
                )
            if not policy_ok:
                policy_src = (
                    Path(backends.__file__).resolve().parent.parent
                    / "data"
                    / backends.POLKIT_POLICY_FILE
                )
                gdm_install_cmds.append(
                    f"sudo install -D -m 644 {policy_src} {policy_path}"
                )
    checks.append(
        (
            "systemd user session",
            shutil.which("systemctl") is not None,
            "available" if shutil.which("systemctl") else "not found (Qt env changes apply after next login)",
        )
    )
    checks.append(
        (
            "Display server",
            bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")),
            os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY") or "headless (GUI needs a display)",
        )
    )

    if args.json:
        print(
            json.dumps(
                [{"name": name, "ok": ok, "detail": detail} for name, ok, detail in checks], indent=2
            )
        )
    else:
        for name, ok, detail in checks:
            print(f"  [{'ok' if ok else '!!'}] {name}: {detail}")
        if gdm_install_cmds:
            print()
            print(
                "Install or update the root-owned GDM helper and polkit policy "
                "(requires administrator approval):"
            )
            for command in gdm_install_cmds:
                print(f"  {command}")
    return 0


def cmd_gui(args: argparse.Namespace) -> int:
    from . import app

    return app.main([sys.argv[0]])


def cmd_schemes(_args: argparse.Namespace) -> int:
    print("Schemes:")
    config = load_config()
    engine = Engine()
    base_seed = config.seed if config.seed != "auto" else ""
    if not base_seed:
        try:
            candidates = engine.source_colors(config, "dark")
        except Exception:  # noqa: BLE001
            candidates = []
        if candidates:
            index = min(max(0, config.source_index), len(candidates) - 1)
            base_seed = candidates[index]
    base_seed = base_seed or "#6750a4"
    for key, label in SCHEMES:
        try:
            palette = engine.build_palette(config, "dark", scheme=key, seed=base_seed)
            print(f"  {_chip(palette.dark['primary'], width=8)}  {key:<12} {label}")
        except Exception:  # noqa: BLE001
            print(f"  {key:<12} {label}")
    return 0


# ---------------------------------------------------------------------------
# Parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="monet-gnome",
        description=f"{APP_NAME} {VERSION} — Material You theming for GNOME (GTK4, GTK3, Qt, Flatpak, GNOME Shell, GDM).",
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")
    sub = parser.add_subparsers(dest="command")

    apply_parser = sub.add_parser("apply", help="generate a palette and apply it to enabled backends")
    apply_parser.add_argument("--dry-run", action="store_true", help="preview without changing files or settings")
    apply_parser.add_argument("--scheme", choices=SCHEME_KEYS, help="Material scheme variant")
    apply_parser.add_argument("--seed", help="custom seed color (#rrggbb) or 'auto' to use the wallpaper")
    apply_parser.add_argument("--source-index", type=int, help="which extracted wallpaper color to use (0-7)")
    apply_parser.add_argument("--contrast", type=float, help="palette contrast adjustment (-1.0 to 1.0)")
    apply_parser.add_argument("--wallpaper", help="wallpaper image path, or 'auto' for GNOME's wallpaper")
    for attribute, label in (
        ("apply_gtk4", "GTK4 / libadwaita"),
        ("apply_gtk3", "GTK3"),
        ("apply_qt", "Qt"),
        ("apply_flatpak", "Flatpak"),
        ("apply_ptyxis", "Ptyxis terminal palette"),
        ("apply_zed", "Zed editor theme family"),
        ("apply_vscode", "VS Code theme extension"),
        ("apply_firefox", "Firefox browser, new-tab and home CSS"),
        ("apply_shell", "GNOME Shell theming (Monet's Shell extension)"),
        ("apply_gdm", "GDM login-screen theming (install/update asks for admin authorization)"),
        ("sync_accent", "GNOME accent sync"),
        ("modern_gtk3", "modern GTK3 tweaks"),
        ("auto_apply", "automatic re-theming"),
    ):
        apply_parser.add_argument(
            f"--{attribute.replace('_', '-')}",
            dest=attribute,
            action=argparse.BooleanOptionalAction,
            default=None,
            help=f"enable/disable {label}",
        )
    apply_parser.add_argument("--json", action="store_true")
    apply_parser.set_defaults(func=cmd_apply)

    reset_parser = sub.add_parser("reset", help="remove all Monet changes and restore originals")
    reset_parser.add_argument("--dry-run", action="store_true")
    reset_parser.add_argument("--json", action="store_true")
    reset_parser.set_defaults(func=cmd_reset)

    set_parser = sub.add_parser("set", help="change saved settings (key=value ...)")
    set_parser.add_argument("assignments", nargs="+", metavar="key=value")
    set_parser.add_argument("--apply", action="store_true", help="apply after saving")
    set_parser.add_argument("--json", action="store_true")
    set_parser.set_defaults(func=cmd_set)

    config_parser = sub.add_parser("config", help="show saved settings")
    config_parser.add_argument("--json", action="store_true")
    config_parser.set_defaults(func=cmd_config)

    status_parser = sub.add_parser("status", help="show environment, settings and active theme")
    status_parser.add_argument("--json", action="store_true")
    status_parser.set_defaults(func=cmd_status)

    preview_parser = sub.add_parser("preview", help="preview a palette in the terminal")
    preview_parser.add_argument("--seed", help="seed color (#rrggbb) or 'auto'")
    preview_parser.add_argument("--scheme", choices=SCHEME_KEYS)
    preview_parser.add_argument("--source-index", type=int)
    preview_parser.add_argument("--json", action="store_true")
    preview_parser.set_defaults(func=cmd_preview)

    schemes_parser = sub.add_parser("schemes", help="list Material scheme variants with sample colors")
    schemes_parser.set_defaults(func=cmd_schemes)

    daemon_parser = sub.add_parser("daemon", help="watch wallpaper/dark-mode changes and re-theme automatically")
    daemon_parser.add_argument("--once", action="store_true", help="apply once and exit")
    daemon_parser.set_defaults(func=cmd_daemon)

    doctor_parser = sub.add_parser("doctor", help="check dependencies and environment")
    doctor_parser.add_argument("--json", action="store_true")
    doctor_parser.set_defaults(func=cmd_doctor)

    gui_parser = sub.add_parser("gui", help="open the graphical control center")
    gui_parser.set_defaults(func=cmd_gui)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        if (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")) and sys.stdout.isatty():
            return cmd_gui(args)
        parser.print_help()
        return 0
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        return 130
    except Exception as error:  # noqa: BLE001
        log(f"error in `{args.command}`: {type(error).__name__}: {error}")
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
