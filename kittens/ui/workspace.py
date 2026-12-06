# SPDX-License-Identifier: GPL-2.0-or-later
"""The Kittens workspace – STUB, filled in by KIT-13.

A beginner-friendly workspace: one big 3D view, the Kittens side panel (``ui/panel.py``) and room for the model
browser (epic 2) – no other editors. An "Open Kittens workspace" button/menu entry creates it or switches to it.
"""

from __future__ import annotations

WORKSPACE_NAME = "Kittens"


def ensure_workspace(context) -> "bpy.types.WorkSpace":  # noqa: F821 – bpy only exists inside Blender
    """Create the Kittens workspace if it does not exist, switch to it and return it. Filled in by KIT-13."""
    raise NotImplementedError("workspace.ensure_workspace – KIT-13")


def register():
    """Register the "Open Kittens workspace" operator and its menu entry. Filled in by KIT-13."""


def unregister():
    """Unregister what :func:`register` registered. Filled in by KIT-13."""
