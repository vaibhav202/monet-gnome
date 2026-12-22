"""Persistent state, originals and safety backups."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from . import paths
from .util import atomic_write, read_text

_EMPTY_SECTIONS = ("original", "files", "qt", "flatpak", "gdm", "last")


def _empty() -> dict[str, Any]:
    return {
        "original": {},
        "files": {},
        "qt": {},
        "flatpak": {},
        "gdm": {},
        "last": {},
    }


class State:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or paths.STATE_FILE
        self.data: dict[str, Any] = _empty()
        self.load()

    def load(self) -> None:
        text = read_text(self.path)
        if not text:
            return
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return
        if not isinstance(parsed, dict):
            return
        for section in _EMPTY_SECTIONS:
            value = parsed.get(section)
            if isinstance(value, dict):
                self.data[section] = value

    def save(self) -> None:
        paths.ensure_directories()
        atomic_write(self.path, json.dumps(self.data, indent=2, sort_keys=True) + "\n")

    def exists(self) -> bool:
        return bool(
            self.data.get("original")
            or self.data.get("files")
            or self.data.get("qt")
            or self.data.get("flatpak")
            or self.data.get("gdm")
        )

    # -- original settings -------------------------------------------------
    def remember_original(self, key: str, value: Any) -> None:
        if key not in self.data["original"]:
            self.data["original"][key] = value
            self.save()

    def original(self, key: str, default: Any = None) -> Any:
        return self.data["original"].get(key, default)

    # -- file backups ------------------------------------------------------
    def _backup_name(self, path: Path) -> str:
        digest = hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:16]
        return f"{digest}-{path.name}"

    def backup_file(self, path: Path) -> None:
        """Remember a file's original state; safe to call repeatedly."""
        key = str(path)
        if key in self.data["files"]:
            return
        if path.exists():
            paths.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            backup = paths.BACKUP_DIR / self._backup_name(path)
            shutil.copy2(path, backup)
            self.data["files"][key] = {"existed": True, "backup": str(backup)}
        else:
            self.data["files"][key] = {"existed": False}
        self.save()

    def restore_file(self, path: Path) -> None:
        """Restore a single file recorded by :meth:`backup_file`."""
        key = str(path)
        record = self.data.get("files", {}).pop(key, None)
        if not isinstance(record, dict):
            return
        if record.get("existed"):
            backup = Path(str(record.get("backup", "")))
            if backup.is_file():
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(backup, path)
        else:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        self.save()

    def restore_files(self) -> None:
        for key in list(self.data.get("files", {})):
            self.restore_file(Path(key))

    def clear(self) -> None:
        last = self.data.get("last", {})
        self.data = _empty()
        self.data["last"] = last
        self.save()
