# SPDX-License-Identifier: GPL-2.0-or-later
"""Open a project model – STUB, filled in by KIT-15.

Opening prefers the model's editable ``.blend`` source when the profile's source rules name one (St. Operators:
``tools/models/blend/<gun>.blend``); otherwise the ``.glb`` is imported into a new scene with the profile's
units and axes. This module also holds the "Open model" operator the panel shows.
"""

from __future__ import annotations

import os
from pathlib import Path

from .profiles import Profile
from .settings import Settings


def find_source(model_path: str | os.PathLike, profile: Profile, settings: Settings) -> Path | None:
    """Return the editable ``.blend`` source of the model at ``model_path`` by the profile's source rules.

    Returns None when the profile names no source or the file does not exist. Filled in by KIT-15.
    """
    raise NotImplementedError("open_model.find_source – KIT-15")


def open_model(
    path: str | os.PathLike,
    profile: Profile | None = None,
    settings: Settings | None = None,
) -> Path:
    """Open the model at ``path`` (a ``.glb`` or ``.blend``) and return the file that was actually opened.

    A ``.glb`` with a source (:func:`find_source`) opens the ``.blend``; without one the ``.glb`` is imported with
    the profile's units/axes. ``profile`` and ``settings`` default to the active ones from the local settings.
    Filled in by KIT-15.
    """
    raise NotImplementedError("open_model.open_model – KIT-15")


def register():
    """Register the "Open model" operator. Filled in by KIT-15."""


def unregister():
    """Unregister what :func:`register` registered. Filled in by KIT-15."""
