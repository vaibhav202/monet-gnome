"""Persistent user configuration for Monet GNOME."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
import json
import re
from typing import Any

from . import paths
from .palette import SCHEME_KEYS
from .util import atomic_write, read_text

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

MODES = ("auto", "light", "dark")
ENGINES = ("builtin", "matugen")


@dataclass
class Config:
    mode: str = "auto"
    scheme: str = "tonal-spot"
    engine: str = "builtin"
    seed: str = "auto"
    source_index: int = 0
    contrast: float = 0.0
    apply_gtk4: bool = True
    apply_gtk3: bool = True
    apply_qt: bool = True
    apply_flatpak: bool = False
    apply_ptyxis: bool = True
    apply_zed: bool = True
    apply_vscode: bool = True
    apply_firefox: bool = True
    apply_text_editor: bool = True
    apply_shell: bool = True
    apply_gdm: bool = False
    sync_accent: bool = True
    auto_apply: bool = True
    modern_gtk3: bool = True
    accent_folders: bool = True
    wallpaper: str = ""
    last_seed: str = ""
    last_mode: str = ""

    def validate(self) -> "Config":
        if self.mode not in MODES:
            self.mode = "auto"
        if self.scheme not in SCHEME_KEYS:
            self.scheme = "tonal-spot"
        if self.engine not in ENGINES:
            # Includes legacy "auto" configs: the built-in engine is the default.
            self.engine = "builtin"
        if self.seed != "auto" and not _HEX_RE.match(self.seed):
            self.seed = "auto"
        if self.seed != "auto":
            self.seed = self.seed.lower()

        for attribute in (
            "apply_gtk4",
            "apply_gtk3",
            "apply_qt",
            "apply_flatpak",
            "apply_ptyxis",
            "apply_zed",
            "apply_vscode",
            "apply_firefox",
            "apply_text_editor",
            "apply_shell",
            "apply_gdm",
            "sync_accent",
            "auto_apply",
            "modern_gtk3",
            "accent_folders",
        ):
            setattr(self, attribute, bool(getattr(self, attribute)))

        try:
            self.source_index = max(0, min(7, int(self.source_index)))
        except (TypeError, ValueError):
            self.source_index = 0
        try:
            self.contrast = max(-1.0, min(1.0, float(self.contrast)))
        except (TypeError, ValueError):
            self.contrast = 0.0

        self.wallpaper = str(self.wallpaper or "")
        if self.last_mode not in ("light", "dark", ""):
            self.last_mode = ""
        if self.last_seed and not _HEX_RE.match(self.last_seed):
            self.last_seed = ""
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_config() -> Config:
    text = read_text(paths.CONFIG_FILE)
    if not text:
        return Config().validate()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return Config().validate()
    if not isinstance(data, dict):
        return Config().validate()

    allowed = {item.name for item in fields(Config)}
    values = {key: value for key, value in data.items() if key in allowed}
    try:
        config = Config(**values)
    except TypeError:
        config = Config()
    return config.validate()


def save_config(config: Config) -> None:
    paths.ensure_directories()
    atomic_write(
        paths.CONFIG_FILE,
        json.dumps(config.to_dict(), indent=2, sort_keys=True) + "\n",
    )


def update_config(**changes: Any) -> Config:
    config = load_config()
    for key, value in changes.items():
        if hasattr(config, key):
            setattr(config, key, value)
    config.validate()
    save_config(config)
    return config
