# SPDX-License-Identifier: GPL-2.0-or-later
"""Save the open model – STUB, filled in by KIT-16.

Saving writes two files: the editable ``.blend`` source and the ``.glb`` the game loads, exported with the profile's
units and axes (markers become glTF nodes). A model on the profile's protected list (St. Operators:
``tools/models/hand_edited.txt``) is refused unless the user ticks "I edited this by hand". This module also holds
the "Save model" operator the panel shows.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .profiles import Profile
from .settings import Settings


class ProtectedModelError(Exception):
    """The model is on the profile's protected list and "I edited this by hand" was not ticked."""


@dataclass
class SaveResult:
    """The files :func:`save_model` wrote."""

    blend_path: Path
    glb_path: Path


def is_protected(name: str, profile: Profile, settings: Settings) -> bool:
    """Return True when the model ``name`` (file name without extension) is on the profile's protected list.

    No protected list in the profile, or the list file missing, means nothing is protected. Filled in by KIT-16.
    """
    raise NotImplementedError("save_model.is_protected – KIT-16")


def save_model(
    target_dir: str | os.PathLike,
    name: str | None = None,
    *,
    hand_edited: bool = False,
    profile: Profile | None = None,
    settings: Settings | None = None,
) -> SaveResult:
    """Save the current scene as ``<target_dir>/<name>.blend`` and export ``<target_dir>/<name>.glb``.

    ``name`` defaults to the open file's name. A protected model (:func:`is_protected`) raises
    :class:`ProtectedModelError` unless ``hand_edited`` is True. ``profile`` and ``settings`` default to the active
    ones. Filled in by KIT-16.
    """
    raise NotImplementedError("save_model.save_model – KIT-16")


def register():
    """Register the "Save model" operator (with the "I edited this by hand" checkbox). Filled in by KIT-16."""


def unregister():
    """Unregister what :func:`register` registered. Filled in by KIT-16."""
