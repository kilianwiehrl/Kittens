# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Show poke-through" (KIT-77): see where an armour piece pokes through the body or another piece.

The panel's **Poke-through** box checks the selected armour piece in the **current frame** – pose the person or
step through an animation first, then click:

- **Show poke-through** colours the piece's vertices that lie inside the body or inside another visible gear piece
  red (the rest white) and says how many there are ("12 places poke through"). The 3D view switches to Solid mode
  with "Attribute" colours, so the red shows at once;
- **Clear** removes the marks from every piece again and switches the 3D view back to its material colours. It only
  clears the view – every save leaves the marks out on its own.

``core/clipping.py`` does the work. Both clicks are one undo step each (Ctrl+Z). Without a person in the file or a
selected piece the box says so, and the buttons do nothing.
"""

from __future__ import annotations

import textwrap

import bpy

from ..core import clipping as clipping_module
from ..core import weights as weights_module

NAME = "Show poke-through"
SECTION = "Poke-through"
BL_IDNAME = "kittens.armour_clipping_show"
CLEAR_ID = "kittens.armour_clipping_clear"
TEXT_WIDTH = 30  # characters per line in the sidebar (its narrow width)
HOW_TO = (
    "Pose the person, click the armour piece, then click: red shows where it pokes through the body or another "
    "piece in this frame. Clear removes the red from view; saving leaves the marks out on its own."
)
MARKS_SHADING = "VERTEX"  # the solid view's "Attribute" colours: shows the active colour attribute
PLAIN_SHADING = "MATERIAL"  # Blender's default solid colours


def check(context=None) -> tuple[object, str]:
    """Return ``(piece, problem)`` for the selected piece; ``problem`` says why it cannot be checked."""
    context = context if context is not None else bpy.context
    piece = getattr(context, "active_object", None)
    if piece is not None and not piece.select_get():
        piece = None  # an active object that is not selected is not "the selected piece"
    if piece is None:
        return None, weights_module.piece_problem(None)
    rig, body, problem = weights_module.person_of(piece)
    if problem:
        if rig is not None and piece is weights_module.body_of(rig):
            return piece, weights_module.piece_problem(piece, piece)
        return piece, problem
    return piece, weights_module.piece_problem(piece, body)


def draw_armour_clipping(layout) -> None:
    """Draw what the box checks, the last count and Clear (``TOOL["draw"]``, called by the panel)."""
    piece, problem = check()
    if problem:
        _labels(layout, problem, "INFO")
    else:
        count = clipping_module.marked(piece)
        if count is None:
            _labels(layout, f"Piece: {piece.name}", "CHECKMARK")
        else:
            _labels(layout, f"{piece.name}: {clipping_module.describe(count)}.", "ERROR" if count else "CHECKMARK")
    layout.operator(CLEAR_ID, text="Clear")


def set_view_colours(context, colour_type: str) -> int:
    """Set the solid colours of every 3D view to ``colour_type``; return how many views changed.

    For the marks (:data:`MARKS_SHADING`) a view in Wireframe, Material Preview or Rendered mode is switched to
    Solid, because only Solid shows the attribute colours.
    """
    changed = 0
    manager = getattr(context, "window_manager", None)
    for window in getattr(manager, "windows", ()):
        for area in window.screen.areas:
            if area.type != "VIEW_3D":
                continue
            for space in area.spaces:
                if space.type != "VIEW_3D":
                    continue
                shading = space.shading
                if colour_type == MARKS_SHADING and shading.type != "SOLID":
                    shading.type = "SOLID"
                if shading.color_type != colour_type:
                    shading.color_type = colour_type
                    changed += 1
            area.tag_redraw()
    return changed


class KITTENS_OT_armour_clipping_show(bpy.types.Operator):
    """Mark where the selected armour piece pokes through the body or another piece in this frame"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Colour red where the selected armour piece is inside the body or another piece in this frame"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        piece, problem = check(context)
        if problem:
            self.report({"WARNING"}, problem)
            return {"CANCELLED"}
        if piece.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except RuntimeError as error:
                self.report({"ERROR"}, f"Blender cannot leave {piece.mode.lower()} mode: {error}")
                return {"CANCELLED"}
        try:
            result = clipping_module.show(piece, context.evaluated_depsgraph_get())
        except clipping_module.ClippingError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        set_view_colours(context, MARKS_SHADING)
        where = []
        if result.in_body:
            where.append("the body")
        where.extend(f"'{name}'" for name in sorted(result.in_gear))
        into = f" (into {', '.join(where)})" if where else ""
        self.report(
            {"WARNING" if result.count else "INFO"},
            f"'{piece.name}', frame {context.scene.frame_current}: {clipping_module.describe(result.count)}{into}.",
        )
        return {"FINISHED"}


class KITTENS_OT_armour_clipping_clear(bpy.types.Operator):
    """Remove the poke-through marks from every piece"""

    bl_idname = CLEAR_ID
    bl_label = "Clear"
    bl_description = "Remove the red poke-through marks from every piece"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obj = getattr(context, "active_object", None)
        if obj is not None and obj.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except RuntimeError as error:
                self.report({"ERROR"}, f"Blender cannot leave {obj.mode.lower()} mode: {error}")
                return {"CANCELLED"}
        cleared = clipping_module.clear_all()
        set_view_colours(context, PLAIN_SHADING)
        if cleared:
            self.report({"INFO"}, f"Marks removed from {', '.join(repr(name) for name in cleared)}.")
        else:
            self.report({"INFO"}, "There were no marks to remove.")
        return {"FINISHED"}


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_armour_clipping_show,
    "how_to": HOW_TO,
    "draw": draw_armour_clipping,
}


def register():
    """Register Clear (the registry registers Show poke-through)."""
    bpy.utils.register_class(KITTENS_OT_armour_clipping_clear)


def unregister():
    """Remove Clear again."""
    try:
        bpy.utils.unregister_class(KITTENS_OT_armour_clipping_clear)
    except (RuntimeError, ValueError):
        pass  # already gone


def _labels(layout, text: str, icon: str = "NONE") -> None:
    """Draw ``text`` as one label per wrapped line (one long label would be cut off in the panel)."""
    for line in textwrap.wrap(text, width=TEXT_WIDTH) or [text]:
        layout.label(text=line, icon=icon)
        icon = "NONE"  # the icon marks the first line only
