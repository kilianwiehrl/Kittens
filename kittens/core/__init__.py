# SPDX-License-Identifier: GPL-2.0-or-later
"""Core of Kittens: settings, profiles, tool registry, open and save. Knows nothing about one game."""
from . import hooks  # noqa: F401 – makes hooks.* available as kittens.core.fit_

# Expose fit functions at core level for convenient imports
fit_stage = hooks.fit_stage
fit_motion = hooks.fit_motion
fit_apply = hooks.fit_apply
