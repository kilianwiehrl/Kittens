# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-79: the "Weight brush" box – pick a bone, paint add/remove, Done cleans the piece up.

The test builds a small Mixamo-style person (Hips and a right arm along +X) with a skin tube and an armour piece of
two tubes around it, and gives the piece real weights through KIT-76's ``copy_weights``. Everything is built in the
test, no binary file.
"""

import importlib
import math
import sys
from pathlib import Path

import bmesh
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

helpers.kittens()
weights = importlib.import_module("kittens.core.weights")
armour_brush = importlib.import_module("kittens.tools.armour_brush")
panel = importlib.import_module("kittens.ui.panel")
registry = importlib.import_module("kittens.core.registry")

SHOULDER, ELBOW, WRIST, FINGERS = 0.2, 0.5, 0.8, 0.9  # x of the arm's joints (m)
HEIGHT = 1.4  # the arm's height (z)
SKIN_RADIUS = 0.04
GAP = 0.005  # the piece sits 5 mm outside the skin
FOREARM = "mixamorig:RightForeArm"
ARM = "mixamorig:RightArm"
HAND = "mixamorig:RightHand"
SPINE = "mixamorig:Spine"


def _ring_tube(bm, x_from, x_to, radius, step=0.01, sides=12):
    """Rings of ``sides`` vertices from ``x_from`` to ``x_to`` round the arm's axis, joined into one tube."""
    count = max(2, int(round((x_to - x_from) / step)) + 1)
    rings = []
    for index in range(count):
        x = x_from + (x_to - x_from) * index / (count - 1)
        ring = [
            bm.verts.new((x, radius * math.cos(2 * math.pi * k / sides), HEIGHT + radius * math.sin(2 * math.pi * k / sides)))
            for k in range(sides)
        ]
        rings.append(ring)
    for a, b in zip(rings, rings[1:]):
        for k in range(sides):
            bm.faces.new((a[k], a[(k + 1) % sides], b[(k + 1) % sides], b[k]))
    return rings


def _mesh(name, build):
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    build(bm)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _skin_weights(x):
    """The skin's weights at ``x``: upper arm, a 6 cm blend over the elbow, forearm, a blend into the hand."""
    if x < SHOULDER:
        return {"mixamorig:Hips": 1.0}
    if x < ELBOW - 0.03:
        return {ARM: 1.0}
    if x < ELBOW + 0.03:
        share = (x - (ELBOW - 0.03)) / 0.06
        return {ARM: 1.0 - share, FOREARM: share}
    if x < WRIST - 0.02:
        return {FOREARM: 1.0}
    if x < WRIST + 0.02:
        share = (x - (WRIST - 0.02)) / 0.04
        return {FOREARM: 1.0 - share, HAND: share}
    return {HAND: 1.0}


def _person():
    """A fresh file with the stand-in person: armature ``Rig`` and skinned body ``Body``; returns ``(rig, body)``."""
    bpy.ops.wm.read_homefile(use_empty=True)
    rig = bpy.data.objects.new("Rig", bpy.data.armatures.new("Rig"))
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    bones = rig.data.edit_bones
    hips = bones.new("mixamorig:Hips")
    hips.head, hips.tail = (0.0, 0.0, HEIGHT - 0.4), (0.0, 0.0, HEIGHT - 0.2)
    spine = bones.new(SPINE)
    spine.head, spine.tail = (0.0, 0.0, HEIGHT - 0.2), (0.0, 0.0, HEIGHT + 0.1)
    spine.parent = hips
    joints = ((ARM, SHOULDER, ELBOW), (FOREARM, ELBOW, WRIST), (HAND, WRIST, FINGERS))
    parent = spine
    for name, head, tail in joints:
        bone = bones.new(name)
        bone.head, bone.tail = (head, 0.0, HEIGHT), (tail, 0.0, HEIGHT)
        bone.parent = parent
        bone.use_connect = parent is not spine
        parent = bone
    bpy.ops.object.mode_set(mode="OBJECT")
    body = _mesh("Body", lambda bm: _ring_tube(bm, 0.1, 0.9, SKIN_RADIUS))
    groups = {}
    skin = body.vertex_groups.new(name="body")
    for vertex in body.data.vertices:
        skin.add([vertex.index], 1.0, "REPLACE")
        for bone, weight in _skin_weights(vertex.co.x).items():
            group = groups.get(bone) or groups.setdefault(bone, body.vertex_groups.new(name=bone))
            group.add([vertex.index], weight, "REPLACE")
    body.parent = rig
    modifier = body.modifiers.new("Armature", "ARMATURE")
    modifier.object = rig
    return rig, body


def _piece(name="gear_arm_guard", parts=((0.58, 0.76), (0.26, 0.40))):
    """The armour piece: one mesh with a ring tube per part, 5 mm outside the skin, parented to the rig."""
    piece = _mesh(name, lambda bm: [_ring_tube(bm, a, b, SKIN_RADIUS + GAP) for a, b in parts])
    piece.parent = bpy.data.objects["Rig"]
    return piece


def _weighted_piece(preset=weights.SOFT, **kwargs):
    """A piece with real skin weights from KIT-76's ``copy_weights``; returns ``(rig, piece)``."""
    rig, _body = _person()
    piece = _piece(**kwargs)
    weights.copy_weights(piece, preset)
    return rig, piece


def _select(obj):
    for other in bpy.context.selected_objects:
        other.select_set(False)
    if obj is not None:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def _bone_rows(piece, rig):
    """Per vertex: {bone: weight} of the piece's groups named after the rig's bones."""
    bones = {bone.name for bone in rig.data.bones}
    names = {group.index: group.name for group in piece.vertex_groups if group.name in bones}
    return [
        {names[entry.group]: entry.weight for entry in vertex.groups if entry.group in names and entry.weight > 0}
        for vertex in piece.data.vertices
    ]


def _group_values(piece, name):
    """The weight of every vertex in group ``name`` (0 when it is not a member)."""
    group = piece.vertex_groups.get(name)
    if group is None:
        return None
    return [
        next((entry.weight for entry in vertex.groups if entry.group == group.index), 0.0)
        for vertex in piece.data.vertices
    ]


# --- the box -----------------------------------------------------------------------------------------------------


def test_the_box_lists_the_bones_the_piece_uses_and_the_buttons():
    kittens = helpers.kittens()
    kittens.register()
    try:
        rig, piece = _weighted_piece()
        _select(piece)
        items = armour_brush.bone_items(None, None)
        listed = [item[0] for item in items]
        assert set(listed) == set(armour_brush.used_bones(piece, rig)), listed
        assert ARM in listed and FOREARM in listed, listed
        assert "body" not in listed, "only bones are listed"
        record = []
        armour_brush.draw_armour_brush(_FakeLayout(record))
        assert ("prop", armour_brush.BONE_PROPERTY, "Bone") in record, record
        assert ("operator", armour_brush.STROKE_ID, "Add") in record, record
        assert ("operator", armour_brush.STROKE_ID, "Remove") in record, record
        assert ("operator", armour_brush.DONE_ID, "Done") in record, record
    finally:
        kittens.unregister()


def test_without_weights_the_box_points_to_copy_weights_from_body():
    kittens = helpers.kittens()
    kittens.register()
    try:
        _person()
        loose = _piece()
        _select(loose)
        record = []
        armour_brush.draw_armour_brush(_FakeLayout(record))
        said = " ".join(item[1] for item in record if item[0] == "label")
        assert "Copy weights from body" in said, said
        assert bpy.ops.kittens.armour_brush_paint() == {"CANCELLED"}
        assert bpy.ops.kittens.armour_brush_done() == {"CANCELLED"}
        assert loose.mode == "OBJECT" and not loose.vertex_groups
    finally:
        kittens.unregister()


def test_the_person_s_own_body_is_not_painted():
    kittens = helpers.kittens()
    kittens.register()
    try:
        _weighted_piece()
        body = bpy.data.objects["Body"]
        _select(body)
        _piece, _rig, problem = armour_brush.check()
        assert "the person's body" in problem, problem
        assert bpy.ops.kittens.armour_brush_paint() == {"CANCELLED"}
        assert body.mode == "OBJECT"
    finally:
        kittens.unregister()


def test_without_a_piece_the_box_says_which_piece_to_select():
    kittens = helpers.kittens()
    kittens.register()
    try:
        _person()
        _select(None)
        record = []
        armour_brush.draw_armour_brush(_FakeLayout(record))
        said = " ".join(item[1] for item in record if item[0] == "label")
        assert "Select the armour piece" in said, said
        assert bpy.ops.kittens.armour_brush_paint() == {"CANCELLED"}
    finally:
        kittens.unregister()


# --- painting ----------------------------------------------------------------------------------------------------


def test_paint_starts_weight_painting_with_the_chosen_bone():
    kittens = helpers.kittens()
    kittens.register()
    try:
        rig, piece = _weighted_piece()
        _select(piece)
        setattr(bpy.context.scene, armour_brush.BONE_PROPERTY, FOREARM)  # as a click in the box sets it
        assert bpy.ops.kittens.armour_brush_paint() == {"FINISHED"}
        assert piece.mode == "WEIGHT_PAINT", piece.mode
        assert piece.vertex_groups.active.name == FOREARM, piece.vertex_groups.active.name
        assert armour_brush._set_brush("ADD") == "adds"
    finally:
        if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        kittens.unregister()


def test_add_and_remove_set_what_the_brush_does():
    kittens = helpers.kittens()
    kittens.register()
    try:
        _rig, piece = _weighted_piece()
        _select(piece)
        setattr(bpy.context.scene, armour_brush.BONE_PROPERTY, FOREARM)
        assert bpy.ops.kittens.armour_brush_stroke(direction="SUB") == {"FINISHED"}
        assert getattr(bpy.context.scene, armour_brush.DIRECTION_PROPERTY) == "SUB"
        assert piece.mode == "WEIGHT_PAINT"
        brush = bpy.context.scene.tool_settings.weight_paint.brush
        assert brush is not None and brush.blend == "SUB", getattr(brush, "blend", None)
        assert bpy.ops.kittens.armour_brush_stroke(direction="ADD") == {"FINISHED"}
        assert brush.blend == "ADD", brush.blend
    finally:
        if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        kittens.unregister()


# --- Done and its clean-up ---------------------------------------------------------------------------------------


def test_done_limits_to_four_bones_that_sum_to_one():
    kittens = helpers.kittens()
    kittens.register()
    try:
        rig, piece = _weighted_piece()
        extra = piece.vertex_groups.new(name=SPINE)  # a fifth bone on every vertex, sums above 1
        for vertex in piece.data.vertices:
            extra.add([vertex.index], 0.2, "REPLACE")
        _select(piece)
        setattr(bpy.context.scene, armour_brush.BONE_PROPERTY, FOREARM)
        assert bpy.ops.kittens.armour_brush_paint() == {"FINISHED"}
        assert bpy.ops.kittens.armour_brush_done() == {"FINISHED"}
        assert piece.mode == "OBJECT", piece.mode
        for index, row in enumerate(_bone_rows(piece, rig)):
            assert 1 <= len(row) <= 4, (index, row)
            assert abs(sum(row.values()) - 1.0) < 1e-4, (index, row)
    finally:
        if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        kittens.unregister()


def test_done_leaves_groups_that_are_not_bones_alone():
    kittens = helpers.kittens()
    kittens.register()
    try:
        rig, piece = _weighted_piece()
        marker = piece.vertex_groups.new(name="keep_me")
        for vertex in piece.data.vertices:
            if vertex.index % 3 == 0:
                marker.add([vertex.index], 0.37, "REPLACE")
        before = _group_values(piece, "keep_me")
        bone_before = _bone_rows(piece, rig)
        extra = piece.vertex_groups.new(name=SPINE)
        for vertex in piece.data.vertices:
            extra.add([vertex.index], 0.4, "REPLACE")
        _select(piece)
        assert bpy.ops.kittens.armour_brush_done() == {"FINISHED"}
        assert _group_values(piece, "keep_me") == before, "a group that is not a bone must not change"
        assert any(piece.vertex_groups.get(name) for name in {ARM, FOREARM, HAND}), "the bone groups stay"
        for index, row in enumerate(_bone_rows(piece, rig)):
            assert abs(sum(row.values()) - 1.0) < 1e-4, (index, row)
    finally:
        kittens.unregister()


def test_done_removes_a_bone_group_that_becomes_empty():
    rig, piece = _person()
    piece = _piece()
    spare = piece.vertex_groups.new(name=HAND)  # a bone of the rig the piece does not really use
    spare.add([0], 0.0, "REPLACE")
    result = armour_brush.clean_up(piece, rig)
    assert result.bones == [], result.bones
    assert piece.vertex_groups.get(HAND) is None, "an empty bone group is removed"


# --- Ctrl+Z ------------------------------------------------------------------------------------------------------


def test_ctrl_z_undoes_a_stroke():
    kittens = helpers.kittens()
    kittens.register()
    try:
        rig, piece = _weighted_piece()
        _select(piece)
        setattr(bpy.context.scene, armour_brush.BONE_PROPERTY, FOREARM)
        bpy.ops.ed.undo_push(message="the file")
        assert bpy.ops.kittens.armour_brush_paint() == {"FINISHED"}
        group = piece.vertex_groups[FOREARM]
        before = _group_values(piece, FOREARM)[10]
        # A stroke pushes its own undo step when it starts; the test stores the same step by hand.
        bpy.ops.ed.undo_push(message="a stroke")
        group.add([10], 0.123, "REPLACE")
        assert abs(_group_values(piece, FOREARM)[10] - before) > 1e-6, "the stroke must change the weight"
        bpy.ops.ed.undo()
        piece = bpy.data.objects["gear_arm_guard"]
        assert abs(_group_values(piece, FOREARM)[10] - before) < 1e-6, "Ctrl+Z must take the stroke back"
    finally:
        if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        kittens.unregister()


def test_ctrl_z_undoes_the_done_clean_up():
    kittens = helpers.kittens()
    kittens.register()
    try:
        _rig, piece = _weighted_piece()
        piece.vertex_groups.new(name=SPINE).add([0], 0.5, "REPLACE")  # a fifth bone, so Done has work to do
        _select(piece)
        bpy.ops.ed.undo_push(message="the file")
        bpy.ops.ed.undo_push(message="before Done")
        assert bpy.ops.kittens.armour_brush_done() == {"FINISHED"}
        piece = bpy.data.objects["gear_arm_guard"]
        cleaned = _group_values(piece, SPINE)
        assert cleaned is None or cleaned[0] < 0.5, "Done must make the weights sum to 1"
        assert piece.mode == "OBJECT"
        bpy.ops.ed.undo()
        piece = bpy.data.objects["gear_arm_guard"]
        assert abs(_group_values(piece, SPINE)[0] - 0.5) < 1e-6, "Ctrl+Z must undo the clean-up"
    finally:
        if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        kittens.unregister()


# --- the panel and the registry ----------------------------------------------------------------------------------


def test_the_panel_draws_the_weight_brush_box():
    kittens = helpers.kittens()
    kittens.register()
    try:
        _rig, piece = _weighted_piece()
        _select(piece)
        sections = registry.sections()
        assert armour_brush.SECTION in sections, list(sections)
        record = []
        panel.draw_sections(_FakeLayout(record), {armour_brush.SECTION: sections[armour_brush.SECTION]})
        assert ("operator", armour_brush.BL_IDNAME, armour_brush.NAME) in record, record
        assert ("operator", armour_brush.DONE_ID, "Done") in record, record
    finally:
        kittens.unregister()


def test_the_tool_registers_its_extra_operators():
    tools, problems = registry.discover()
    assert not [problem for problem in problems if "armour_brush" in problem], problems
    tool = next(tool for tool in tools if tool.module == "armour_brush")
    assert tool.section == "Weight brush" and tool.name == "Paint"
    kittens = helpers.kittens()
    kittens.register()
    try:
        for name in (armour_brush.BONE_PROPERTY, armour_brush.DIRECTION_PROPERTY):
            assert hasattr(bpy.types.Scene, name), name
        assert hasattr(bpy.ops.kittens, "armour_brush_stroke")
        assert hasattr(bpy.ops.kittens, "armour_brush_done")
    finally:
        kittens.unregister()
    for name in (armour_brush.BONE_PROPERTY, armour_brush.DIRECTION_PROPERTY):
        assert not hasattr(bpy.types.Scene, name), name


class _FakeLayout:
    """Records what a draw function draws, without a Blender interface."""

    def __init__(self, record):
        self.record = record
        self.scale_y = 1.0

    def box(self):
        self.record.append(("box",))
        return _FakeLayout(self.record)

    def column(self, align=False):
        self.record.append(("column",))
        return _FakeLayout(self.record)

    def row(self, align=False):
        self.record.append(("row",))
        return _FakeLayout(self.record)

    def label(self, text="", **options):
        self.record.append(("label", text))

    def prop(self, owner, name, text="", **options):
        self.record.append(("prop", name, text))

    def operator(self, idname, text="", **options):
        self.record.append(("operator", idname, text))
        return _Button()


class _Button:
    """The operator button a draw function gets back: takes the properties a click would store."""

    def __init__(self):
        self.direction = None


if __name__ == "__main__":
    helpers.run(globals())
