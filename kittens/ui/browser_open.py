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
ASSET_PATH_PROP = "kittens_model_path"  # custom property on the asset's metadata (``asset_data``)
SELECT_HINT = "Select a Kittens asset in the Asset Browser."


def _model_path_for(operator, context=None) -> str | None:
    """Return the model path the operator was asked to open.

    From ``model_path`` (right-click entry / direct call), else from ``directory`` + ``files``
    (FileHandler drop), else the asset selected in the Asset Browser (panel button).
    """
    if operator.model_path:
        return operator.model_path
    if operator.files and operator.directory:
        return str(Path(operator.directory) / operator.files[0].name)
    if context is not None:
        return _asset_model_path(selected_asset(context))
    return None


def _asset_model_path(asset) -> str | None:
    """Return the model path stored on a Kittens asset, or ``None``.

    KIT-62 stores the path as ``asset_data["kittens_model_path"]``. In the Asset Browser,
    ``context.asset`` is an ``AssetRepresentation``: the path is in its ``metadata`` (the same
    ``AssetMetaData``), and the representation itself holds no custom properties. A data block of
    the open file (``bpy.types.ID``) has it in ``asset_data``.
    """
    if asset is None:
        return None
    for holder in (getattr(asset, "metadata", None), getattr(asset, "asset_data", None)):
        if holder is None or not hasattr(holder, "get"):
            continue
        try:
            value = holder.get(ASSET_PATH_PROP)
        except (TypeError, AttributeError):
            continue
        if value:
            return str(value)
    return None


def _asset_browsers(context):
    """The Asset Browser areas of the window, the active one first."""
    window = getattr(context, "window", None)
    screen = getattr(window, "screen", None) or getattr(context, "screen", None)
    if screen is None:
        return []
    browsers = [
        area for area in screen.areas
        if area.type == "FILE_BROWSER" and getattr(area, "ui_type", "") == "ASSETS"
    ]
    active = getattr(context, "area", None)
    browsers.sort(key=lambda area: area != active)
    return browsers


def _asset_in(context, area):
    """The active (else the first selected) asset of one Asset Browser area, or ``None``."""
    regions = [region for region in area.regions if region.type == "WINDOW"]
    override = {"area": area}
    if regions:
        override["region"] = regions[0]
    with context.temp_override(**override):
        asset = getattr(bpy.context, "asset", None)
        if asset is not None:
            return asset
        selected = list(getattr(bpy.context, "selected_assets", None) or [])
    return selected[0] if selected else None


def selected_asset(context):
    """The asset selected in the Asset Browser, also when asked from another area.

    ``context.asset`` exists only inside the Asset Browser. The Kittens panel lives in the 3D
    view's sidebar, so it looks the Asset Browser up in the window and asks it.
    """
    asset = getattr(context, "asset", None)
    if asset is not None:
        return asset
    if not hasattr(context, "temp_override"):
        return None
    for area in _asset_browsers(context):
        try:
            asset = _asset_in(context, area)
        except (TypeError, RuntimeError, AttributeError):
            continue
        if asset is not None:
            return asset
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
        path = _model_path_for(self, context)
        if not path:
            self.report({"ERROR"}, "No model to open. " + SELECT_HINT)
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
    """Right-click menu entry in the Asset Browser: "Open model".

    ``self`` is the menu (``ASSETBROWSER_MT_context_menu``); it draws into ``self.layout``.
    """
    model_path = _asset_model_path(getattr(context, "asset", None))
    if not model_path:
        return
    layout = self.layout
    layout.separator()
    entry = layout.operator(BROWSER_OPEN_MODEL_ID, text="Open model")
    entry.model_path = model_path


def draw_open_selected_box(layout, context):
    """Draw the "Open selected model" panel button for the Asset Browser selection.

    Greyed out, with a short hint, when no Kittens asset is selected. The button sends no path:
    the operator asks the Asset Browser again when it is clicked, so a sidebar drawn before the
    selection changed can never open another model.
    """
    model_path = _asset_model_path(selected_asset(context))
    box = layout.box()
    box.label(text="Open selected model")
    column = box.column(align=True)
    column.scale_y = 1.6
    column.operator(BROWSER_OPEN_MODEL_ID, text="Open selected model")
    if model_path:
        column.label(text=Path(model_path).name)
    else:
        column.enabled = False
        column.label(text=SELECT_HINT)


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


WATCH_SECONDS = 0.5  # how often the sidebar checks the Asset Browser selection
_seen = {}  # window pointer -> the model path selected at the last check


def _watch_selection():
    """Redraw the 3D view sidebars when the Asset Browser selection changes.

    Selecting in the Asset Browser redraws only the Asset Browser, so without this the
    "Open selected model" button would stay greyed out until the sidebar happens to redraw.
    """
    window_manager = getattr(bpy.context, "window_manager", None)
    for window in getattr(window_manager, "windows", ()):
        try:
            with bpy.context.temp_override(window=window):
                path = _asset_model_path(selected_asset(bpy.context))
        except (TypeError, RuntimeError, AttributeError):
            continue
        key = window.as_pointer()
        if _seen.get(key, "") == path:
            continue
        _seen[key] = path
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                for region in area.regions:
                    if region.type == "UI":
                        region.tag_redraw()
    return WATCH_SECONDS


def register():
    bpy.utils.register_class(KITTENS_OT_browser_open_model)
    bpy.utils.register_class(KITTENS_FH_open_model)
    bpy.types.ASSETBROWSER_MT_context_menu.append(_menu_draw)
    if not bpy.app.background and not bpy.app.timers.is_registered(_watch_selection):
        bpy.app.timers.register(_watch_selection, first_interval=WATCH_SECONDS, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_watch_selection):
        bpy.app.timers.unregister(_watch_selection)
    _seen.clear()
    bpy.types.ASSETBROWSER_MT_context_menu.remove(_menu_draw)
    bpy.utils.unregister_class(KITTENS_FH_open_model)
    bpy.utils.unregister_class(KITTENS_OT_browser_open_model)