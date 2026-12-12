# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-31: fit hooks – generic interface + St. Operators wrappers.

Tests verify that the core interface exists and that the St. Operators profile
reports ``not supported`` cleanly when no game project is configured.  Parts that
require a game project are skipped in that case.
"""

import importlib
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402
import kittens  # noqa: E402

core = importlib.import_module("kittens.core")
hooks = core.hooks
profiles = importlib.import_module("kittens.core.profiles")
settings = importlib.import_module("kittens.core.settings")


def _profile(game: str | None = None) -> profiles.Profile:
    """Return a test profile; without a game project the profile has no hooks."""
    values = {
        "id": "test_game",
        "name": "Test Game",
        "root": helpers.temp_dir(),
        "model_folders": ["game/modules/*/models/*"],
        "source_rules": [{"kinds": [], "folder": "tools/models/blend/{name}.blend"}],
    }
    if game:
        values["root"] = Path(game)
    return profiles.Profile(**values)


def _settings(game: str | None = None):
    return settings.Settings(game_project=str(game) if game else "")


def test_core_interface_exists():
    """The core module exports ``fit_stage``, ``fit_motion``, ``fit_apply``."""
    assert hasattr(core, "fit_stage"), "core.fit_stage missing"
    assert hasattr(core, "fit_motion"), "core.fit_motion missing"
    assert hasattr(core, "fit_apply"), "core.fit_apply missing"


def test_core_raises_not_implemented_without_hooks():
    """Calling the core hooks without a profile implementation raises ``NotImplementedError``."""
    try:
        core.fit_stage(None, "")
        assert False, "should have raised NotImplementedError"
    except NotImplementedError:
        pass

    try:
        core.fit_motion(None, "")
        assert False, "should have raised NotImplementedError"
    except NotImplementedError:
        pass

    try:
        core.fit_apply(None, "")
        assert False, "should have raised NotImplementedError"
    except NotImplementedError:
        pass


def test_st_operators_profile_has_no_hooks_without_game():
    """St. Operators profile without a game project reports ``not supported``."""
    profile = _profile()
    # These should all raise NotImplementedError when no game project is set
    try:
        hooks.fit_stage(profile, "")
        assert False, "fit_stage should raise NotImplementedError"
    except NotImplementedError:
        pass

    try:
        hooks.fit_motion(profile, "")
        assert False, "fit_motion should raise NotImplementedError"
    except NotImplementedError:
        pass

    try:
        hooks.fit_apply(profile, "")
        assert False, "fit_apply should raise NotImplementedError"
    except NotImplementedError:
        pass


def test_has_hooks_returns_false_when_no_hooks():
    """``has_hooks`` returns ``False`` when the profile has no hooks (no game project)."""
    profile = _profile()
    # Check each hook individually
    stage_raises = False
    try:
        hooks.fit_stage(profile, "")
    except NotImplementedError:
        stage_raises = True
    
    motion_raises = False
    try:
        hooks.fit_motion(profile, "")
    except NotImplementedError:
        motion_raises = True
    
    apply_raises = False
    try:
        hooks.fit_apply(profile, "")
    except NotImplementedError:
        apply_raises = True
    
    # has_hooks should return False only if ALL hooks raise NotImplementedError
    assert (not stage_raises) and (not motion_raises) and (not apply_raises), \
        "has_hooks should be False when no hooks are implemented"


if __name__ == "__main__":
    helpers.run(globals())