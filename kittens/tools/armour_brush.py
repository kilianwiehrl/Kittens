# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Weight brush" (KIT-79): fix the weights of an armour piece with a simple brush.

The panel's **Weight brush** box is the easy way to correct a spot of an armour piece after
"Copy weights from body" (KIT-76) without learning Blender's weight painting:

- the **Bone** list holds the bones the selected piece uses, so a bone is picked by name and not in a long list of
  the armature's bones;
- **Paint** switches to weight painting with that bone's vertex group active;
- **Add** and **Remove** are the two big buttons that set the paint brush to add or to take weight away;
- **Done** goes back to object mode and cleans the piece up the way glTF and the game need it: at most four bones a
  vertex, tiny weights dropped, and every vertex with weights summing to 1 (``core/weights.py``'s ``limit``).

Only the bone groups are cleaned; a vertex group that is not a bone stays exactly as it is. A stroke is one of
Blender's own undo steps, so Ctrl+Z takes a stroke back, and Done is an undo step too. A piece without weights is not
painted: the box says to use "Copy weights from body" first.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass

import bpy
import numpy

from ..core import weights as weights_module

NAME = "Paint"
SECTION = "Weight brush"
BL_IDNAME = "kittens.armour_brush_paint"
STROKE_ID = "kittens.armour_brush_stroke"
DONE_ID = "kittens.armour_brush_done"
BONE_PROPERTY = "kittens_brush_bone"
DIRECTION_PROPERTY = "kittens_brush_direction"
NO_BONE = "(no weights)"
TEXT_WIDTH = 30  # characters per line in the sidebar (its narrow width)
BUTTON_HEIGHT = 1.6  # the panel's big-button height
DIRECTIONS = (
    ("ADD", "Add", "Painting adds weight to the chosen bone"),
    ("SUB", "Remove", "Painting takes weight away from the chosen bone"),
)
BRUSH_BLEND = {"ADD": "ADD", "SUB": "SUB"}  # the weight brush's blend mode: add weight / subtract it
WEIGHT_PAINT_MODE = "WEIGHT_PAINT"
NO_WEIGHTS = 'This piece has no weights yet. Use "Copy weights from body" first.'
HOW_TO = (
    "Pick a bone, click Paint, then paint on the piece. Add and Remove choose what the brush does. Ctrl+Z takes a "
    "stroke back; Done finishes and makes every vertex use at most 4 bones that sum to 1."
)


class BrushError(Exception):
    """Painting cannot start; the message says what is missing or wrong."""


@dataclass
class CleanUp:
    """What Done changed: the bones the piece keeps and how many vertices were cleaned or had no weights."""

    bones: list[str]
    limited: int
    unweighted: int


# --- the selected piece and its bones -----------------------------------------------------------------------------


def check(context=None) -> tuple[object, object, str]:
    """Return ``(piece, rig, problem)`` for the selected piece; ``problem`` says why it cannot be painted."""
    context = context if context is not None else bpy.context
    piece = getattr(context, "active_object", None)
    if piece is not None and not piece.select_get():
        piece = None  # an active object that is not selected is not "the selected piece"
    if piece is None:
        return None, None, weights_module.piece_problem(None)
    rig, body, problem = weights_module.person_of(piece)
    if problem:
        if rig is not None and piece is weights_module.body_of(rig):
            # A selected body has no body to copy from; say what the piece problem says, not that the person is gone.
            return piece, rig, weights_module.piece_problem(piece, piece)
        return piece, rig, problem
    piece_problem = weights_module.piece_problem(piece, body)
    if piece_problem:
        return piece, rig, piece_problem
    if not used_bones(piece, rig):
        return piece, rig, NO_WEIGHTS
    return piece, rig, ""


def used_bones(piece, rig) -> list[str]:
    """The bones the piece uses: its vertex groups named after the armature's deforming bones, in armature order."""
    if piece is None or rig is None or piece.type != "MESH":
        return []
    names = {group.name for group in piece.vertex_groups}
    return [bone for bone in weights_module.deform_bones(rig) if bone in names]


def chosen_bone(piece, scene=None) -> str:
    """The bone picked in the box, else the piece's first bone; ``""`` when the piece uses no bone."""
    scene = scene if scene is not None else getattr(bpy.context, "scene", None)
    value = getattr(scene, BONE_PROPERTY, "") if scene is not None and hasattr(scene, BONE_PROPERTY) else ""
    if value and piece is not None and piece.vertex_groups.get(value) is not None:
        return value
    rig, _body, _problem = weights_module.person_of(piece)
    bones = used_bones(piece, rig)
    return bones[0] if bones else ""


def bone_items(_self=None, _context=None):
    """The Bone list of the box: one item per bone the selected piece uses."""
    piece = getattr(bpy.context, "active_object", None)
    if piece is not None and not piece.select_get():
        piece = None
    rig, _body, _problem = weights_module.person_of(piece) if piece is not None else (None, None, "")
    bones = used_bones(piece, rig) if piece is not None else []
    if not bones:
        return [(NO_BONE, "(no weights)", "Select an armour piece with weights first")]
    return [(bone, bone, f"Paint the weights of {bone}") for bone in bones]


# --- painting ----------------------------------------------------------------------------------------------------


def start_painting(context, piece, bone: str, direction: str | None = None) -> str:
    """Make ``piece`` active and enter weight painting on ``bone``'s group; return the brush's words.

    ``direction`` (``ADD`` or ``SUB``) sets what the brush does; without it the value remembered in the scene is
    used. Raises :class:`BrushError` when the piece has no such group or Blender cannot start painting.
    """
    if not piece.select_get():
        _select(context, piece)
    group = piece.vertex_groups.get(bone)
    if group is None:
        raise BrushError(f"The piece '{piece.name}' has no vertex group '{bone}'.")
    if piece.mode != WEIGHT_PAINT_MODE:
        context.view_layer.objects.active = piece
        try:
            bpy.ops.object.mode_set(mode=WEIGHT_PAINT_MODE)
        except RuntimeError as error:
            raise BrushError(f"Blender cannot start weight painting: {error}") from error
    piece.vertex_groups.active = group
    return _set_brush(direction or _direction(context))


def _direction(context) -> str:
    """The direction remembered in the scene (``ADD`` unless the user picked Remove)."""
    scene = getattr(context, "scene", None)
    value = getattr(scene, DIRECTION_PROPERTY, "ADD") if scene is not None else "ADD"
    return value if value in BRUSH_BLEND else "ADD"


def _set_brush(direction: str) -> str:
    """Set the weight paint brush to add or remove; return what the brush does now."""
    settings = getattr(bpy.context.scene.tool_settings, "weight_paint", None)
    brush = getattr(settings, "brush", None) if settings is not None else None
    blend = BRUSH_BLEND.get(direction, "ADD")
    if brush is not None:
        try:
            brush.blend = blend
        except (AttributeError, TypeError):
            return "adds"  # a brush without a blend mode only adds; Blender's default
    return "adds" if blend == "ADD" else "removes"


def _select(context, piece) -> None:
    """Make ``piece`` the only selected object and the active one."""
    for other in list(context.selected_objects):
        other.select_set(False)
    piece.select_set(True)
    context.view_layer.objects.active = piece


# --- Done: the clean-up -------------------------------------------------------------------------------------------


def clean_up(piece, rig) -> CleanUp:
    """At most four bones a vertex, tiny weights dropped and sums of 1 – only for the piece's bone groups.

    The work is ``core/weights.py``'s :func:`limit`, so the same rules apply as for "Copy weights from body". A
    vertex with no bone weights is left as it is, and a group that is not one of the armature's bones is never
    touched. A bone group that ends up empty is removed.
    """
    bones = weights_module.deform_bones(rig)
    bone_set = set(bones)
    by_index = {group.index: group for group in piece.vertex_groups}
    names = [group.name for group in piece.vertex_groups if group.name in bone_set]
    if not names:
        return CleanUp([], 0, len(piece.data.vertices))
    columns = {name: column for column, name in enumerate(names)}
    matrix = numpy.zeros((len(piece.data.vertices), len(names)))
    for vertex in piece.data.vertices:
        for entry in vertex.groups:
            group = by_index.get(entry.group)
            if group is not None and group.name in columns:
                matrix[vertex.index, columns[group.name]] = entry.weight
    weighted = matrix.sum(axis=1) > 0.0
    if weighted.any():
        matrix[weighted] = weights_module.limit(matrix[weighted])
    for name in names:
        group = piece.vertex_groups.get(name)
        if group is None:
            continue
        values = matrix[:, columns[name]]
        for index in numpy.nonzero(values)[0]:
            group.add([int(index)], float(values[index]), "REPLACE")
        gone = numpy.nonzero(values == 0.0)[0]
        if len(gone):
            group.remove([int(index) for index in gone])
    for name in names:
        group = piece.vertex_groups.get(name)
        if group is not None and not matrix[:, columns[name]].any():
            piece.vertex_groups.remove(group)
    kept = [group.name for group in piece.vertex_groups if group.name in bone_set]
    return CleanUp(kept, int(weighted.sum()), int((~weighted).sum()))


# --- the box -----------------------------------------------------------------------------------------------------


def draw_armour_brush(layout) -> None:
    """Draw the Bone list, Add/Remove and Done (``TOOL["draw"]``, called by the panel above Paint)."""
    scene = getattr(bpy.context, "scene", None)
    if scene is None or not hasattr(scene, BONE_PROPERTY):
        return
    _piece, _rig, problem = check()
    if problem:
        _labels(layout, problem, "INFO")
        return
    layout.prop(scene, BONE_PROPERTY, text="Bone")
    column = layout.column(align=True)
    column.scale_y = BUTTON_HEIGHT
    row = column.row(align=True)
    add = row.operator(STROKE_ID, text="Add")
    add.direction = "ADD"
    remove = row.operator(STROKE_ID, text="Remove")
    remove.direction = "SUB"
    column.operator(DONE_ID, text="Done")


class KITTENS_OT_armour_brush_paint(bpy.types.Operator):
    """Paint the weights of the chosen bone on the selected armour piece"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Switch to weight painting on the chosen bone of the selected armour piece"
    bl_options = {"REGISTER"}

    def execute(self, context):
        piece, _rig, problem = check(context)
        if problem:
            self.report({"WARNING"}, problem)
            return {"CANCELLED"}
        bone = chosen_bone(piece, context.scene)
        try:
            doing = start_painting(context, piece, bone)
        except BrushError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report(
            {"INFO"},
            f"The brush {doing} weight on '{bone}' of '{piece.name}'. Click Done when finished; Ctrl+Z takes a "
            "stroke back.",
        )
        return {"FINISHED"}


class KITTENS_OT_armour_brush_stroke(bpy.types.Operator):
    """Set the brush to add weight or to remove it"""

    bl_idname = STROKE_ID
    bl_label = "Add or remove weight"
    bl_description = "Paint adds weight with Add and takes it away with Remove"
    bl_options = {"REGISTER"}

    direction: bpy.props.EnumProperty(
        name="Direction",
        description="What the brush does",
        items=DIRECTIONS,
        default="ADD",
        options={"SKIP_SAVE"},
    )

    def execute(self, context):
        setattr(context.scene, DIRECTION_PROPERTY, self.direction)  # Paint remembers the choice
        piece, _rig, problem = check(context)
        if problem:
            self.report({"WARNING"}, problem)
            return {"CANCELLED"}
        bone = chosen_bone(piece, context.scene)
        try:
            doing = start_painting(context, piece, bone, self.direction)
        except BrushError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, f"The brush {doing} weight on '{bone}' of '{piece.name}'.")
        return {"FINISHED"}


class KITTENS_OT_armour_brush_done(bpy.types.Operator):
    """Finish painting and make the piece's weights clean"""

    bl_idname = DONE_ID
    bl_label = "Done"
    bl_description = "Go back to object mode and make every vertex use at most 4 bones that sum to 1"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        piece, rig, problem = check(context)
        if problem:
            self.report({"WARNING"}, problem)
            return {"CANCELLED"}
        if piece.mode == WEIGHT_PAINT_MODE:
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except RuntimeError as error:
                self.report({"ERROR"}, f"Blender cannot leave weight painting: {error}")
                return {"CANCELLED"}
        result = clean_up(piece, rig)
        self.report(
            {"INFO"},
            f"'{piece.name}' is clean: {len(result.bones)} bones, at most 4 a vertex, weights summing to 1. "
            "Ctrl+Z undoes it.",
        )
        return {"FINISHED"}


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_armour_brush_paint,
    "how_to": HOW_TO,
    "draw": draw_armour_brush,
}


def register():
    """Add the box's properties and the two extra operators (the registry registers Paint)."""
    setattr(
        bpy.types.Scene,
        BONE_PROPERTY,
        bpy.props.EnumProperty(
            name="Bone",
            description="The bone whose weights are painted",
            items=bone_items,
        ),
    )
    setattr(
        bpy.types.Scene,
        DIRECTION_PROPERTY,
        bpy.props.EnumProperty(
            name="Direction",
            description="What the brush does",
            items=DIRECTIONS,
            default="ADD",
        ),
    )
    bpy.utils.register_class(KITTENS_OT_armour_brush_stroke)
    bpy.utils.register_class(KITTENS_OT_armour_brush_done)


def unregister():
    """Remove the two extra operators and the box's properties again."""
    for operator in (KITTENS_OT_armour_brush_done, KITTENS_OT_armour_brush_stroke):
        try:
            bpy.utils.unregister_class(operator)
        except (RuntimeError, ValueError):
            pass  # already gone
    for name in (DIRECTION_PROPERTY, BONE_PROPERTY):
        if hasattr(bpy.types.Scene, name):
            delattr(bpy.types.Scene, name)


def _labels(layout, text: str, icon: str = "NONE") -> None:
    """Draw ``text`` as one label per wrapped line (one long label would be cut off in the panel)."""
    for line in textwrap.wrap(text, width=TEXT_WIDTH) or [text]:
        layout.label(text=line, icon=icon)
        icon = "NONE"  # the icon marks the first line only
