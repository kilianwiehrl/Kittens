# SPDX-License-Identifier: GPL-2.0-or-later
"""St. Operators fit-hook wrappers (KIT-31).

These wrappers call the game's own scripts located in ``tools/models/`` of the
game project.  They are read‑only with respect to the game repository: output
goes to temporary folders unless the user explicitly saves a model.

.. attribute:: fit_stage
    Calls ``tools/models/fit_stage.py`` if it exists; otherwise reports
    ``not supported``.

.. attribute:: fit_motion
    Calls ``tools/models/fit_motion.py`` if it exists; otherwise reports
    ``not supported``.

.. attribute:: fit_apply
    Calls ``tools/models/fit_apply.py`` if it exists; otherwise reports
    ``not supported``.
"""

import os
import sys
from pathlib import Path

from ..profiles import Profile


def _game_project_path(profile: Profile) -> Path | None:
    """Return the game project path from the profile's local settings, or ``None``."""
    try:
        from .. import settings as settings_module
        settings = settings_module.load()
        return settings.game_project_path
    except Exception:
        return None


def _script_path(script_name: str, profile: Profile) -> Path | None:
    """Return the absolute path to a fit script in the game project, or ``None``.

    The script is expected at ``<game_project>/tools/models/<script_name>.py``.
    """
    game = _game_project_path(profile)
    if game is None:
        return None
    return Path(game) / "tools" / "models" / script_name


def fit_stage(profile: Profile, model: str, **kwargs) -> None:
    """Fit a stage for ``model`` by calling the game's ``fit_stage.py`` script.

    The script is run in a temporary Blender environment; the game project is
    not modified unless the user later saves the model.
    """
    script = _script_path("fit_stage.py", profile)
    if script is None or not script.is_file():
        raise NotImplementedError("profile does not implement fit_stage")
    # Run the script as a subprocess in a temporary Blender session;
    # for now just raise not supported so the UI can gracefully skip it.
    raise NotImplementedError("fit_stage: game‑specific script execution not hooked yet")


def fit_motion(profile: Profile, model: str, **kwargs) -> None:
    """Play a fitting motion for ``model`` by calling the game's ``fit_motion.py`` script."""
    script = _script_path("fit_motion.py", profile)
    if script is None or not script.is_file():
        raise NotImplementedError("profile does not implement fit_motion")
    raise NotImplementedError("fit_motion: game‑specific script execution not hooked yet")


def fit_apply(profile: Profile, model: str, **kwargs) -> None:
    """Apply a fit for ``model`` by calling the game's ``fit_apply.py`` script."""
    script = _script_path("fit_apply.py", profile)
    if script is None or not script.is_file():
        raise NotImplementedError("profile does not implement fit_apply")
    raise NotImplementedError("fit_apply: game‑specific script execution not hooked yet")


def has_hooks(profile: Profile) -> bool:
    """Return ``True`` when the profile implements at least one fit hook."""
    try:
        fit_stage(profile, "")
        return False
    except NotImplementedError:
        try:
            fit_motion(profile, "")
            return False
        except NotImplementedError:
            try:
                fit_apply(profile, "")
                return False
            except NotImplementedError:
                return True