# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Copy weights from body" (KIT-76): one click makes an armour piece follow the person's skeleton.

The panel's "Armour weights" box has a **Preset** choice and the button:

- **Stiff plate** – every connected part of the piece moves as one, on the bone it sits on most (plates, pads);
- **Soft cloth** – the weights are smoothed, so the piece bends gently with the body (coats, belts, ponchos).

Select the piece (click it in the 3D view), pick a preset and click **Copy weights from body**: the piece gets the
bone weights of the nearest skin and an Armature modifier on the person's armature (``core/weights.py`` does the
work). The click is one undo step, so Ctrl+Z takes it back. Without a person in the file or without a selected
piece the box says so, and the button does nothing.
"""

from __future__ import annotations

import textwrap

import bpy

from ..core import weights as weights_module

NAME = "Copy weights from body"
SECTION = "Armour weights"
BL_IDNAME = "kittens.armour_weights"
PRESET_PROPERTY = "kittens_weights_preset"
TEXT_WIDTH = 30  # characters per line in the sidebar (its narrow width)
HOW_TO = (
    "Click the armour piece in the 3D view, pick a preset, then click: the piece follows the person's bones. "
    "Stiff plate keeps each part in one piece, Soft cloth bends with the body. Ctrl+Z undoes it."
)


def check(context=None) -> tuple[object, object, object, str]:
    """Return ``(piece, rig, body, problem)`` for the selected piece; ``problem`` says why it cannot be weighted."""
    context = context or bpy.context
    piece = getattr(context, "active_object", None)
    if piece is not None and not piece.select_get():
        piece = None  # an active object that is not selected is not "the selected piece"
    rig, body, problem = weights_module.person_of(piece)
    if problem:
        return piece, rig, body, problem
    return piece, rig, body, weights_module.piece_problem(piece, body)


def draw_armour_weights(layout) -> None:
    """Draw the Preset choice and what the click will do (``TOOL["draw"]``, called by the panel)."""
    scene = getattr(bpy.context, "scene", None)
    if scene is None or not hasattr(scene, PRESET_PROPERTY):
        return
    layout.prop(scene, PRESET_PROPERTY, text="Preset")
    piece, rig, _body, problem = check()
    if problem:
        _labels(layout, problem, "INFO")
    else:
        _labels(layout, f"Piece: {piece.name} on {rig.name}", "CHECKMARK")


class KITTENS_OT_armour_weights(bpy.types.Operator):
    """Copy the bone weights of the person's skin onto the selected armour piece"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Make the selected armour piece follow the person's skeleton, with the chosen preset"
    bl_options = {"REGISTER", "UNDO"}

    preset: bpy.props.EnumProperty(
        name="Preset",
        description="How the piece follows the body",
        items=weights_module.PRESETS,
        default=weights_module.STIFF,
        options={"SKIP_SAVE"},  # not remembered between clicks, so every click reads the box's choice again
    )

    def execute(self, context):
        if not self.properties.is_property_set("preset"):
            # A click in the panel takes the box's choice; a call or the redo panel may name one itself.
            self.preset = getattr(context.scene, PRESET_PROPERTY, weights_module.STIFF)
        piece, rig, body, problem = check(context)
        if problem:
            self.report({"WARNING"}, problem)
            return {"CANCELLED"}
        try:
            result = weights_module.copy_weights(piece, self.preset, rig=rig, body=body)
        except weights_module.WeightsError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        label = dict((key, text) for key, text, _tip in weights_module.PRESETS)[result.preset]
        self.report(
            {"INFO"},
            f"'{piece.name}' follows {rig.name} now ({label}, {len(result.bones)} bones). Ctrl+Z undoes it.",
        )
        return {"FINISHED"}


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_armour_weights,
    "how_to": HOW_TO,
    "draw": draw_armour_weights,
}


def register():
    """Add the scene's Preset property (the registry registers the operator class)."""
    setattr(
        bpy.types.Scene,
        PRESET_PROPERTY,
        bpy.props.EnumProperty(
            name="Preset",
            description="How the armour piece follows the body",
            items=weights_module.PRESETS,
            default=weights_module.STIFF,
        ),
    )


def unregister():
    """Remove the scene's Preset property again."""
    if hasattr(bpy.types.Scene, PRESET_PROPERTY):
        delattr(bpy.types.Scene, PRESET_PROPERTY)


def _labels(layout, text: str, icon: str = "NONE") -> None:
    """Draw ``text`` as one label per wrapped line (one long label would be cut off in the panel)."""
    for line in textwrap.wrap(text, width=TEXT_WIDTH) or [text]:
        layout.label(text=line, icon=icon)
        icon = "NONE"  # the icon marks the first line only
