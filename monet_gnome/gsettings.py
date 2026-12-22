"""Minimal GSettings access with schema/key checks."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from .state import State

_SCHEMA_CACHE: dict[tuple[str, str], Gio.SettingsSchema | None] = {}
_SETTINGS_CACHE: dict[tuple[str, str], Gio.Settings] = {}
_SOURCE_CACHE: dict[str, Gio.SettingsSchemaSource | None] = {}


def _dir_key(schema_dir: Path | str | None) -> str:
    return str(Path(schema_dir)) if schema_dir is not None else ""


def _source(schema_dir: Path | str | None = None) -> Gio.SettingsSchemaSource | None:
    if schema_dir is None:
        try:
            return Gio.SettingsSchemaSource.get_default()
        except (GLib.Error, TypeError):
            return None
    key = _dir_key(schema_dir)
    if key not in _SOURCE_CACHE:
        try:
            default = Gio.SettingsSchemaSource.get_default()
            _SOURCE_CACHE[key] = Gio.SettingsSchemaSource.new_from_directory(
                key, default, False
            )
        except (GLib.Error, TypeError):
            _SOURCE_CACHE[key] = None
    return _SOURCE_CACHE[key]


def _schema(
    schema_name: str, schema_dir: Path | str | None = None
) -> Gio.SettingsSchema | None:
    cache_key = (schema_name, _dir_key(schema_dir))
    if cache_key in _SCHEMA_CACHE:
        return _SCHEMA_CACHE[cache_key]
    try:
        source = _source(schema_dir)
        schema = source.lookup(schema_name, True) if source is not None else None
    except (GLib.Error, TypeError):
        schema = None
    _SCHEMA_CACHE[cache_key] = schema
    return schema


def clear_cache() -> None:
    """Forget schema and settings wrappers (used by tests)."""
    _SCHEMA_CACHE.clear()
    _SETTINGS_CACHE.clear()
    _SOURCE_CACHE.clear()


def has_schema(schema_name: str, schema_dir: Path | str | None = None) -> bool:
    return _schema(schema_name, schema_dir) is not None


def has_key(
    schema_name: str, key: str, schema_dir: Path | str | None = None
) -> bool:
    schema = _schema(schema_name, schema_dir)
    if schema is None:
        return False
    try:
        return key in schema.list_keys()
    except (GLib.Error, TypeError):
        return False


def _settings(
    schema_name: str, schema_dir: Path | str | None = None
) -> Gio.Settings | None:
    schema = _schema(schema_name, schema_dir)
    if schema is None:
        return None
    cache_key = (schema_name, _dir_key(schema_dir))
    if cache_key not in _SETTINGS_CACHE:
        try:
            _SETTINGS_CACHE[cache_key] = Gio.Settings.new_full(schema, None, None)
        except (GLib.Error, TypeError):
            try:
                _SETTINGS_CACHE[cache_key] = Gio.Settings.new(schema_name)
            except (GLib.Error, TypeError):
                return None
    return _SETTINGS_CACHE[cache_key]


def get_string(
    schema_name: str,
    key: str,
    default: str = "",
    schema_dir: Path | str | None = None,
) -> str:
    if not has_key(schema_name, key, schema_dir):
        return default
    settings = _settings(schema_name, schema_dir)
    if settings is None:
        return default
    try:
        return settings.get_string(key)
    except (GLib.Error, TypeError):
        return default


def set_string(
    schema_name: str,
    key: str,
    value: str,
    state: State | None = None,
    remember_key: str | None = None,
    schema_dir: Path | str | None = None,
) -> bool:
    if not has_key(schema_name, key, schema_dir):
        return False
    settings = _settings(schema_name, schema_dir)
    if settings is None:
        return False
    if state is not None and remember_key:
        if remember_key not in state.data["original"]:
            try:
                current: str | None = settings.get_string(key)
            except (GLib.Error, TypeError):
                current = None
            state.remember_original(remember_key, current)
    try:
        settings.set_string(key, value)
        Gio.Settings.sync()
        return True
    except (GLib.Error, TypeError):
        return False


def get_boolean(
    schema_name: str,
    key: str,
    default: bool = False,
    schema_dir: Path | str | None = None,
) -> bool:
    if not has_key(schema_name, key, schema_dir):
        return default
    settings = _settings(schema_name, schema_dir)
    if settings is None:
        return default
    try:
        return bool(settings.get_boolean(key))
    except (GLib.Error, TypeError):
        return default


def get_strv(
    schema_name: str,
    key: str,
    default: Iterable[str] = (),
    schema_dir: Path | str | None = None,
) -> list[str]:
    fallback = [str(item) for item in default]
    if not has_key(schema_name, key, schema_dir):
        return fallback
    settings = _settings(schema_name, schema_dir)
    if settings is None:
        return fallback
    try:
        return [str(item) for item in settings.get_strv(key)]
    except (GLib.Error, TypeError):
        return fallback


def set_strv(
    schema_name: str,
    key: str,
    values: Iterable[str],
    schema_dir: Path | str | None = None,
) -> bool:
    if not has_key(schema_name, key, schema_dir):
        return False
    settings = _settings(schema_name, schema_dir)
    if settings is None:
        return False
    try:
        settings.set_strv(key, [str(item) for item in values])
        Gio.Settings.sync()
        return True
    except (GLib.Error, TypeError):
        return False


def sync() -> None:
    try:
        Gio.Settings.sync()
    except (GLib.Error, TypeError):
        pass


def describe(schema_name: str, key: str) -> Any:
    """Return a key's current string value or None for status output."""
    if not has_key(schema_name, key):
        return None
    return get_string(schema_name, key)
