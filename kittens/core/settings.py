# SPDX-License-Identifier: GPL-2.0-or-later
"""Local settings of this machine, read from ``modeler.local.json`` (KIT-11, done).

The file is git-ignored; ``modeler.local.example.json`` in the repository shows its keys. It holds machine paths
only – never commit them. Where the file is looked for, first match wins:

1. the ``path`` given to :func:`load`;
2. the environment variable ``KITTENS_SETTINGS``;
3. the add-on preference "Settings file" (``install.ps1`` sets it to the repository's file);
4. ``modeler.local.json`` in the repository root, when Kittens runs from its source folder (tests).

No file found is not an error: :func:`load` returns empty settings and features that need a path say so.

The file is read as UTF-8, with or without a byte-order mark: Windows PowerShell 5.1's ``UTF8`` encoding and
some editors write one, and it must not break the setup (KIT-57).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

FILE_NAME = "modeler.local.json"
ENV_VAR = "KITTENS_SETTINGS"

# The add-on's package, e.g. "kittens" (from source) or "bl_ext.user_default.kittens" (installed).
ADDON_PACKAGE = __package__.rpartition(".")[0] if __package__ else "kittens"


class SettingsError(Exception):
    """The settings file exists but cannot be read (bad JSON, wrong types)."""


@dataclass
class Settings:
    """This machine's settings. Empty strings mean "not set"."""

    blender: str = ""  # path of blender.exe (used by scripts and tests outside Blender)
    godot: str = ""  # path of the Godot console exe (import check after saving)
    game_project: str = ""  # root folder of the game project the active profile works on
    profile: str = ""  # id of the active project profile, e.g. "st_operators"
    source: Path | None = None  # the file these settings came from; None = no file found
    extra: dict = field(default_factory=dict)  # unknown keys, kept for later features

    @property
    def game_project_path(self) -> Path | None:
        """The game project as a ``Path``, or None when not set."""
        return Path(self.game_project) if self.game_project else None


def _preference_path() -> str:
    try:
        import bpy
    except ImportError:
        return ""
    addon = bpy.context.preferences.addons.get(ADDON_PACKAGE)
    return getattr(addon.preferences, "settings_file", "") if addon and addon.preferences else ""


def find_file(path: str | os.PathLike | None = None) -> Path | None:
    """Return the settings file to use (lookup order in the module docstring), or None if there is none."""
    if path:
        return Path(path)
    candidates = [os.environ.get(ENV_VAR, ""), _preference_path()]
    candidates.append(str(Path(__file__).resolve().parents[2] / FILE_NAME))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def load(path: str | os.PathLike | None = None) -> Settings:
    """Read the settings file and return :class:`Settings`.

    ``path`` given but missing, bad JSON or a non-text value raise :class:`SettingsError` with the file name.
    No file found at all returns empty ``Settings()``. A byte-order mark at the start of the file is ignored.
    """
    file = find_file(path)
    if file is None:
        return Settings()
    if not file.is_file():
        raise SettingsError(f"Settings file not found: {file}")
    try:
        data = json.loads(file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise SettingsError(f"Cannot read settings file {file}: {error}") from error
    if not isinstance(data, dict):
        raise SettingsError(f"Settings file {file} must hold a JSON object")
    known = {}
    for key in ("blender", "godot", "game_project", "profile"):
        value = data.pop(key, "")
        if not isinstance(value, str):
            raise SettingsError(f"Settings file {file}: '{key}' must be text")
        known[key] = value
    return Settings(**known, source=file, extra=data)


def register():
    pass


def unregister():
    pass
