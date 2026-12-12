# SPDX-License-Identifier: GPL-2.0-or-later
"""Kittens – make and change game models in Blender.

This file only wires the parts together: it registers the add-on preferences and calls ``register()`` /
``unregister()`` of every module in ``MODULES``. The parts live in ``core/``, ``ui/`` and ``tools/``; each is
filled in by its own Jira issue (see the module docstrings), so they can be built in parallel.
"""

import importlib

import bpy

from .core import open_model, profiles, registry, save_model, settings, hooks
from .ui import browser_open, panel, workspace

# Order matters: the registry finds the tools before the panel draws their sections.
MODULES = (settings, profiles, registry, open_model, save_model, workspace, panel, browser_open)


class KittensPreferences(bpy.types.AddonPreferences):
    """Add-on preferences: this machine's ``modeler.local.json``, and whether a game's own profile may run hooks."""

    bl_idname = __package__

    settings_file: bpy.props.StringProperty(
        name="Settings file",
        description="Path of modeler.local.json (Blender, Godot, game project, active profile)",
        subtype="FILE_PATH",
        default="",
    )

    game_hooks_game: bpy.props.StringProperty(
        name="Allowed game project",
        description=(
            "The one game project whose own profile may run its Python hook scripts; naming another game withdraws "
            "this one. Empty: no game's hooks run"
        ),
        subtype="DIR_PATH",
        default="",
    )

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "settings_file")
        layout.separator()
        layout.label(text="Game profile hooks")
        layout.prop(self, "game_hooks_game")
        layout.label(text="One game at a time. Empty: no game's hook scripts run.", icon="INFO")


def register():
    bpy.utils.register_class(KittensPreferences)
    for module in MODULES:
        module.register()


def unregister():
    for module in reversed(MODULES):
        module.unregister()
    bpy.utils.unregister_class(KittensPreferences)


def reload():
    """Reload every module (development: run after changing the code, then ``register()`` again)."""
    for module in MODULES:
        importlib.reload(module)
