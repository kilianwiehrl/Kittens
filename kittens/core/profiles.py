# SPDX-License-Identifier: GPL-2.0-or-later
"""Project profiles – STUB, filled in by KIT-12.

A profile is a folder ``kittens/profiles/<id>/`` with a ``profile.json`` and optional Python hook scripts. It says
everything game-specific: where the models, their editable sources and icons are, units and axes, marker names, which
models are protected, and which scripts do fitting or rigging. The core never hard-codes one game.

Paths in a profile are relative to the game project from the local settings (``Settings.game_project``); a profile
never holds a machine path. The St. Operators profile follows the contract in ``MODELER.md``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROFILES_DIR = Path(__file__).resolve().parent.parent / "profiles"


class ProfileError(Exception):
    """A profile is missing or broken; the message names the profile and what is wrong."""


@dataclass
class Profile:
    """A loaded project profile. Later issues may add fields; existing ones keep their meaning."""

    id: str
    name: str
    root: Path  # the profile's folder (hook scripts are relative to it)
    model_folders: list[str] = field(default_factory=list)  # globs relative to the game project, e.g. "game/modules/*/models/*"
    source_rules: list[dict] = field(default_factory=list)  # how to find a model's editable .blend source
    icon_folder: str = ""  # pattern for preview icons, relative to the game project
    units: str = "METERS"
    up_axis: str = "+Y"  # axis "up" in the exported .glb
    forward_axis: str = "+X"  # where a gun's muzzle points in Blender
    markers: dict[str, str] = field(default_factory=dict)  # role -> empty name, e.g. {"muzzle": "Muzzle"}
    protected_list: str = ""  # file (relative to the game project) listing hand-edited models never to overwrite
    hooks: dict[str, str] = field(default_factory=dict)  # hook name -> script path (game project or profile folder)
    extra: dict = field(default_factory=dict)  # keys this version does not know yet


def list_ids(profiles_dir: str | os.PathLike | None = None) -> list[str]:
    """Return the ids of all profiles (folder names with a ``profile.json``) in ``profiles_dir``, sorted.

    ``profiles_dir`` defaults to :data:`PROFILES_DIR`. Filled in by KIT-12.
    """
    raise NotImplementedError("profiles.list_ids – KIT-12")


def load(profile_id: str, profiles_dir: str | os.PathLike | None = None) -> Profile:
    """Load the profile ``profile_id`` and return a :class:`Profile`.

    Reads ``<profiles_dir>/<profile_id>/profile.json`` (``profiles_dir`` defaults to :data:`PROFILES_DIR`), checks
    it and fills every field. A missing profile, bad JSON, a missing required key or a wrong type raises
    :class:`ProfileError` with a clear message. Filled in by KIT-12.
    """
    raise NotImplementedError("profiles.load – KIT-12")


def register():
    pass


def unregister():
    pass
