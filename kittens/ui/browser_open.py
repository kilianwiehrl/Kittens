# SPDX-License-Identifier: GPL-2.0-or-later
"""Open a model from the browser with one gesture (KIT-29).

Dragging a model into the 3D view or double-clicking it in the model browser calls
:func:`open_from_browser`, which delegates to :func:`kittens.core.open_model.open_model`
(which opens the editable ``.blend`` source when the profile names one, otherwise
imports the ``.glb``).
"""

from __future__ import annotations

from pathlib import Path

import bpy

from ..core.open_model import OpenModelError, open_model

BROWSER_OPEN_MODEL_ID = "kittens.browser_open_model"


class KITTENS_OT_browser_open_model(bpy.types.Operator):
    """Open a model from the model browser (drag-and-drop or double-click)."""

    bl_idname = BROWSER_OPEN_MODEL_ID
    bl_label = "Open model from browser"
    bl_description = "Open a model from the model browser with one gesture"
    bl_options = {"REGISTER", "UNDO"}

    model_path: bpy.props.StringProperty(
        name="Model path",
        description="Path of the .glb or .blend model to open",
    )

    def execute(self, context):
        try:
            opened = open_model(self.model_path)
        except OpenModelError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Opened {opened.name}")
        return {"FINISHED"}


def open_from_browser(
    model_path: str | Path,
    profile=None,
    settings=None,
) -> Path:
    """Open a model from the browser: drag-and-drop or double-click calls this.

    Delegates to :func:`kittens.core.open_model.open_model`, which opens the
    editable ``.blend`` source when the profile names one, otherwise imports
    the ``.glb``.
    """
    return open_model(model_path, profile=profile, settings=settings)


def register():
    bpy.utils.register_class(KITTENS_OT_browser_open_model)


def unregister():
    bpy.utils.unregister_class(KITTENS_OT_browser_open_model)