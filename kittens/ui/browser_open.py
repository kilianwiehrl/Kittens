# SPDX-License-Identifier: GPL-2.0-or-later
"""Open a model from the browser with one gesture (KIT-29).

Dropping a ``.glb`` / ``.gltf`` into the 3D view (via a :class:`bpy.types.FileHandler`),
right-clicking a Kittens asset in the Asset Browser (via ``ASSETBROWSER_MT_context_menu``)
or clicking the panel's "Open selected model" button all call :func:`open_from_browser`,
which delegates to :func:`kittens.core.open_model.open_model` (which opens the editable
``.blend`` source when the profile names one, otherwise imports the ``.glb``).

The operator has no ``UNDO``: opening replaces the open file.
"""

from __future__ import annotations

from pathlib import Path

import bpy

from ..core.open_model import OpenModelError, open_model

BROWSER_OPEN_MODEL_ID = "kittens.browser_open_model"
FILE_HANDLER_ID = "KITTENS_FH_open_model"
ASSET_PATH_PROP = "kittens_model_path"  # custom property on an asset's data block


def _model_path_for(operator) -> str | None:
    """Return the model path the operator was asked to open.

    From ``model_path`` (direct call / panel button / menu entry), else from
    ``directory`` + ``files`` (FileHandler drop).
    """
    if operator.model_path:
        return operator.model_path
    if operator.files and operator.directory:
        return str(Path(operator.directory) / operator.files[0].name)
    return None


def _asset_model_path(asset) -> str | None:
    """Return the model path stored on a Kittens asset, or ``None``.

    KIT-30 stores the path on the asset; until then tests set it themselves.
    Reads the custom property ``kittens_model_path`` from the asset's data block.
    """
    if asset is None:
        return None
    data = getattr(asset, "asset_data", None) or getattr(asset, "id_data", None) or asset
    if hasattr(data, "get"):
        return data.get(ASSET_PATH_PROP)
    return None


class KITTENS_OT_browser_open_model(bpy.types.Operator):
    """Open a model from the model browser (drag-and-drop, right-click, panel button)."""

    bl_idname = BROWSER_OPEN_MODEL_ID
    bl_label = "Open model from browser"
    bl_description = "Open a model from the model browser with one gesture"
    bl_options = {"REGISTER"}  # no UNDO: opening replaces the open file

    model_path: bpy.props.StringProperty(
        name="Model path",
        description="Path of the .glb or .blend model to open",
    )
    directory: bpy.props.StringProperty(
        name="Directory",
        description="Directory of dropped files (set by the FileHandler)",
    )
    files: bpy.props.CollectionProperty(
        name="Files",
        type=bpy.types.OperatorFileListElement,
        description="Dropped files (set by the FileHandler)",
    )

    def execute(self, context):
        path = _model_path_for(self)
        if not path:
            self.report({"ERROR"}, "No model to open")
            return {"CANCELLED"}
        try:
            opened = open_from_browser(path)
        except OpenModelError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Opened {opened.name}")
        return {"FINISHED"}


class KITTENS_FH_open_model(bpy.types.FileHandler):
    """File handler: dropping a ``.glb`` / ``.gltf`` into the 3D view offers "Kittens: open model"."""

    bl_idname = FILE_HANDLER_ID
    bl_label = "Kittens: open model"
    bl_file_extensions = ".glb;.gltf"
    bl_import_operator = BROWSER_OPEN_MODEL_ID

    @classmethod
    def poll_drop(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D"


def _menu_draw(self, context):
    """Right-click menu entry in the Asset Browser: "Open model"."""
    asset = getattr(context, "asset", None)
    if asset is None:
        return
    model_path = _asset_model_path(asset)
    if not model_path:
        return
    self.separator()
    self.operator(BROWSER_OPEN_MODEL_ID, text="Open model", model_path=model_path)


def draw_open_selected_box(layout, context):
    """Draw the "Open selected model" panel button for the Asset Browser selection.

    Greyed out, with a short hint, when no Kittens asset is selected.
    """
    asset = getattr(context, "asset", None)
    model_path = _asset_model_path(asset)
    box = layout.box()
    box.label(text="Open selected model")
    column = box.column(align=True)
    column.scale_y = 1.6
    if model_path:
        column.operator(BROWSER_OPEN_MODEL_ID, text="Open selected model", model_path=model_path)
    else:
        column.operator(BROWSER_OPEN_MODEL_ID, text="Open selected model", model_path="")
        column.enabled = False
        column.label(text="Select a Kittens asset in the Asset Browser.")


def open_from_browser(
    model_path: str | Path,
    profile=None,
    settings=None,
) -> Path:
    """Open a model from the browser: drag-and-drop, right-click or panel button calls this.

    Delegates to :func:`kittens.core.open_model.open_model`, which opens the
    editable ``.blend`` source when the profile names one, otherwise imports
    the ``.glb``.
    """
    return open_model(model_path, profile=profile, settings=settings)


def register():
    bpy.utils.register_class(KITTENS_OT_browser_open_model)
    bpy.utils.register_class(KITTENS_FH_open_model)
    bpy.types.ASSETBROWSER_MT_context_menu.append(_menu_draw)


def unregister():
    bpy.types.ASSETBROWSER_MT_context_menu.remove(_menu_draw)
    bpy.utils.unregister_class(KITTENS_FH_open_model)
    bpy.utils.unregister_class(KITTENS_OT_browser_open_model)