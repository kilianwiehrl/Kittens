# SPDX-License-Identifier: GPL-2.0-or-later
"""Fit hooks: generic interface for profiles to build fitting stages, play motions, and apply fits (KIT-31).

Profiles that implement ``fit_stage``, ``fit_motion`` and ``fit_apply`` can be asked
to fit a model.  A profile that does not implement them reports ``not supported``
cleanly and the caller can skip the game-dependent part.

The core never calls these hooks directly; the :class:`kittens.ui.panel` or a
command-line wrapper calls them through the profile object.  The interface is
purposefully minimal so every profile can opt-in.
"""

from __future__ import annotations


def fit_stage(profile, model, **kwargs):
    """Ask the profile to build a fitting stage for ``model``.

    ``profile`` is a :class:`kittens.core.profiles.Profile` instance.
    ``model`` is the path to the model file (``.glb`` or ``.blend``).

    Returns nothing; the profile may write a stage file or emit a side‑effect.
    The default implementation reports ``not supported``.
    """
    raise NotImplementedError("profile does not implement fit_stage")


def fit_motion(profile, model, **kwargs):
    """Ask the profile to play a fitting motion for ``model``.

    ``profile`` is a :class:`kittens.core.profiles.Profile` instance.
    ``model`` is the path to the model file.

    Returns nothing; the profile may animate the model or write a motion file.
    The default implementation reports ``not supported``.
    """
    raise NotImplementedError("profile does not implement fit_motion")


def fit_apply(profile, model, **kwargs):
    """Ask the profile to apply a fit for ``model``.

    ``profile`` is a :class:`kittens.core.profiles.Profile` instance.
    ``model`` is the path to the model file.

    Returns nothing; the profile may modify the model in place or write an
    applied‑fit file.  The default implementation reports ``not supported``.
    """
    raise NotImplementedError("profile does not implement fit_apply")


def has_hooks(profile) -> bool:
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