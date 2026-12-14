# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-76: "Copy weights from body" makes an armour piece follow the person's skeleton.

Everything is built in the test, no binary file: a small Mixamo-style person (Hips, a right upper arm, forearm and
hand along +X) whose skin is a tube of thin rings weighted to the arm bones, and armour pieces made of rings around
it – a bracer on the forearm, an elbow pad across the elbow and a plate on the upper arm, as separate parts of one
mesh. The forearm is turned 90° to see how the piece follows.
"""

import importlib
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

helpers.kittens()
weights = importlib.import_module("kittens.core.weights")
armour_weights = importlib.import_module("kittens.tools.armour_weights")
panel = importlib.import_module("kittens.ui.panel")
registry = importlib.import_module("kittens.core.registry")

SHOULDER, ELBOW, WRIST, FINGERS = 0.2, 0.5, 0.8, 0.9  # x of the arm's joints (m)
HEIGHT = 1.4  # the arm's height (z)
SKIN_RADIUS = 0.04
GAP = 0.005  # the pieces sit 5 mm outside the skin
FOREARM = "mixamorig:RightForeArm"
ARM = "mixamorig:RightArm"
# The parts of the test piece: (first x, last x), each its own connected tube.
BRACER = (0.58, 0.76)
ELBOW_PAD = (0.44, 0.56)
ARM_PLATE = (0.26, 0.40)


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
        return {FOREARM: 1.0 - share, "mixamorig:RightHand": share}
    return {"mixamorig:RightHand": 1.0}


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
    joints = (("mixamorig:RightArm", SHOULDER, ELBOW), (FOREARM, ELBOW, WRIST), ("mixamorig:RightHand", WRIST, FINGERS))
    parent = hips
    for name, head, tail in joints:
        bone = bones.new(name)
        bone.head, bone.tail = (head, 0.0, HEIGHT), (tail, 0.0, HEIGHT)
        bone.parent = parent
        bone.use_connect = parent is not hips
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


def _piece(name="gear_arm_guard", parts=(BRACER, ELBOW_PAD, ARM_PLATE)):
    """The armour piece: one mesh with a ring tube per part, 5 mm outside the skin, parented to the rig."""
    piece = _mesh(name, lambda bm: [_ring_tube(bm, a, b, SKIN_RADIUS + GAP) for a, b in parts])
    piece.parent = bpy.data.objects["Rig"]
    return piece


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


def _bend(rig, degrees=90.0):
    """Turn the forearm by ``degrees`` round its own Z axis (the elbow's hinge) and update the scene."""
    pose = rig.pose.bones[FOREARM]
    pose.rotation_mode = "XYZ"
    pose.rotation_euler = (0.0, 0.0, math.radians(degrees))
    bpy.context.view_layer.update()


def _posed(obj):
    """The object's posed vertices in world space (its modifiers applied)."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        return [evaluated.matrix_world @ vertex.co for vertex in mesh.vertices], [tuple(p.vertices) for p in mesh.polygons]
    finally:
        evaluated.to_mesh_clear()


def _rest_x(piece):
    return [(piece.matrix_world @ vertex.co).x for vertex in piece.data.vertices]


def _parts_of(piece):
    edges = weights._edges(piece)
    return weights._parts(len(piece.data.vertices), edges)


def _neighbour_difference(rows, piece, bones):
    """How much neighbouring vertices differ: the mean over the edges of the squared weight difference.

    Squared, because a ramp spread over more edges is smoother although its total change stays the same.
    """
    table = numpy.array([[row.get(bone, 0.0) for bone in bones] for row in rows])
    edges = weights._edges(piece)
    return float(((table[edges[:, 0]] - table[edges[:, 1]]) ** 2).sum(axis=1).mean())


# --- the box -----------------------------------------------------------------------------------------------------


def test_the_box_has_the_button_and_the_two_presets():
    tools, problems = registry.discover()
    assert not [p for p in problems if "armour_weights" in p], problems
    tool = next(tool for tool in tools if tool.module == "armour_weights")
    assert tool.section == "Armour weights" and tool.name == "Copy weights from body"
    labels = [text for _key, text, _tip in weights.PRESETS]
    assert labels == ["Stiff plate", "Soft cloth"], labels
    kittens = helpers.kittens()
    kittens.register()
    try:
        assert hasattr(bpy.types.Scene, armour_weights.PRESET_PROPERTY)
        _person()
        record = []
        armour_weights.draw_armour_weights(_FakeLayout(record))
        assert ("prop", armour_weights.PRESET_PROPERTY, "Preset") in record, record
    finally:
        kittens.unregister()


def test_without_a_person_or_a_selected_piece_the_box_says_so():
    kittens = helpers.kittens()
    kittens.register()
    try:
        bpy.ops.wm.read_homefile(use_empty=True)
        loose = _mesh("gear_loose", lambda bm: _ring_tube(bm, 0.0, 0.1, 0.05))
        _select(loose)
        record = []
        armour_weights.draw_armour_weights(_FakeLayout(record))
        said = " ".join(item[1] for item in record if item[0] == "label")
        assert "No person" in said, said
        assert bpy.ops.kittens.armour_weights() == {"CANCELLED"}
        assert not loose.vertex_groups and not loose.modifiers, "nothing may change without a person"

        rig, body = _person()
        _piece()
        _select(None)
        record = []
        armour_weights.draw_armour_weights(_FakeLayout(record))
        said = " ".join(item[1] for item in record if item[0] == "label")
        assert "Select the armour piece" in said, said
        assert bpy.ops.kittens.armour_weights() == {"CANCELLED"}

        _select(body)
        assert "body" in armour_weights.check()[3], "the body itself is not an armour piece"
        assert bpy.ops.kittens.armour_weights() == {"CANCELLED"}
    finally:
        kittens.unregister()


# --- the weights -------------------------------------------------------------------------------------------------


def test_the_piece_hangs_on_the_armature_with_at_most_four_bones_summing_to_one():
    for preset in (weights.STIFF, weights.SOFT):
        rig, _body = _person()
        piece = _piece()
        piece.vertex_groups.new(name="keep_me")  # a group that is not a bone stays
        result = weights.copy_weights(piece, preset)
        modifiers = [modifier for modifier in piece.modifiers if modifier.type == "ARMATURE"]
        assert len(modifiers) == 1 and modifiers[0].object is rig, preset
        bone_names = {bone.name for bone in rig.data.bones}
        groups = [group.name for group in piece.vertex_groups if group.name in bone_names]
        assert sorted(groups) == sorted(result.bones) and len(set(groups)) == len(groups), (preset, groups)
        assert "keep_me" in piece.vertex_groups
        rows = _bone_rows(piece, rig)
        used = set().union(*rows)
        assert used == set(groups), f"{preset}: one group per bone the piece uses ({used} vs {groups})"
        for index, row in enumerate(rows):
            assert 1 <= len(row) <= 4, (preset, index, row)
            assert abs(sum(row.values()) - 1.0) < 1e-4, (preset, index, row)


def test_more_than_four_bones_are_cut_to_four():
    limited = weights.limit(numpy.array([[0.3, 0.25, 0.2, 0.15, 0.1, 0.005]]))
    assert numpy.count_nonzero(limited) == 4 and abs(limited.sum() - 1.0) < 1e-9, limited


def test_stiff_plate_moves_every_part_as_one():
    rig, _body = _person()
    piece = _piece()
    result = weights.copy_weights(piece, weights.STIFF)
    assert result.parts == 3, result.parts
    rest, _faces = _posed(piece)
    _bend(rig, 90.0)
    bent, _faces = _posed(piece)
    parts = _parts_of(piece)
    moved = max((a - b).length for a, b in zip(rest, bent))
    assert moved > 0.05, "the bracer must follow the turned forearm"
    worst = 0.0
    for part in set(parts.tolist()):
        members = [index for index, value in enumerate(parts) if value == part]
        for i in members[::3]:
            for j in members[1::5]:
                before = (rest[i] - rest[j]).length
                after = (bent[i] - bent[j]).length
                worst = max(worst, abs(before - after))
    assert worst < 0.001, f"a part changed its shape by {worst * 1000:.2f} mm"


def test_soft_cloth_is_smoother_than_the_raw_copy():
    rig, body = _person()
    piece = _piece(parts=(ELBOW_PAD,))  # one part across the elbow, where the skin's weights change
    bones = weights.deform_bones(rig)
    raw = weights.limit(weights.sample_weights(piece, body, rig, bones))
    raw_rows = [{bones[c]: float(row[c]) for c in numpy.nonzero(row)[0]} for row in raw]
    weights.copy_weights(piece, weights.SOFT)
    soft_rows = _bone_rows(piece, rig)
    raw_difference = _neighbour_difference(raw_rows, piece, bones)
    soft_difference = _neighbour_difference(soft_rows, piece, bones)
    assert raw_difference > 0.0, "the elbow pad must sit where the skin's weights change"
    assert soft_difference < raw_difference, (soft_difference, raw_difference)
    stiff_piece = _piece("gear_stiff", parts=(ELBOW_PAD,))
    weights.copy_weights(stiff_piece, weights.STIFF)
    assert _neighbour_difference(_bone_rows(stiff_piece, rig), stiff_piece, bones) == 0.0, "stiff: one bone a part"


def test_the_bracer_stays_on_the_turned_forearm():
    for preset in (weights.STIFF, weights.SOFT):
        rig, body = _person()
        piece = _piece(parts=(BRACER,))
        weights.copy_weights(piece, preset)
        _bend(rig, 90.0)
        skin, faces = _posed(body)
        tree = BVHTree.FromPolygons(skin, faces)
        bent, _faces = _posed(piece)
        near = [index for index, x in enumerate(_rest_x(piece)) if WRIST - 0.2 <= x <= WRIST - 0.04]
        assert near, "the bracer must have vertices on the forearm"
        worst = max(tree.find_nearest(bent[index])[3] for index in near)
        assert worst < 0.01, f"{preset}: a bracer vertex is {worst * 100:.2f} cm from the skin"
        tip = rig.matrix_world @ rig.pose.bones[FOREARM].tail
        assert tip.y > 0.2 or tip.y < -0.2, "the forearm must really be turned"


def test_a_piece_on_another_rig_and_a_bone_parent_are_put_right():
    rig, _body = _person()
    other = bpy.data.objects.new("Other", bpy.data.armatures.new("Other"))
    bpy.context.scene.collection.objects.link(other)
    piece = _piece(parts=(BRACER,))
    stray = piece.modifiers.new("Old", "ARMATURE")
    stray.object = other
    world = piece.matrix_world.copy()
    piece.parent_type = "BONE"
    piece.parent_bone = FOREARM
    piece.matrix_world = world
    result = weights.copy_weights(piece, weights.STIFF, rig=rig, body=bpy.data.objects["Body"])
    armature_modifiers = [modifier for modifier in piece.modifiers if modifier.type == "ARMATURE"]
    assert [modifier.object for modifier in armature_modifiers] == [rig], armature_modifiers
    assert piece.parent_type == "OBJECT", "a bone parent would move the piece twice"
    assert (piece.matrix_world.translation - world.translation).length < 1e-6
    assert result.bones == [FOREARM], result.bones


# --- the button and Ctrl+Z ---------------------------------------------------------------------------------------


def test_the_button_uses_the_box_preset_and_ctrl_z_undoes_it():
    kittens = helpers.kittens()
    kittens.register()
    try:
        rig, _body = _person()
        piece = _piece()
        _select(piece)
        setattr(bpy.context.scene, armour_weights.PRESET_PROPERTY, weights.SOFT)  # as a click in the box sets it
        assert getattr(bpy.context.scene, armour_weights.PRESET_PROPERTY) == weights.SOFT
        record = []
        armour_weights.draw_armour_weights(_FakeLayout(record))
        said = " ".join(item[1] for item in record if item[0] == "label")
        assert "gear_arm_guard" in said, said
        assert "UNDO" in armour_weights.KITTENS_OT_armour_weights.bl_options, "the button must be an undo step"
        bpy.ops.ed.undo_push(message="the file")
        bpy.ops.ed.undo_push(message="before the weights")
        assert bpy.ops.kittens.armour_weights() == {"FINISHED"}
        piece = bpy.data.objects["gear_arm_guard"]
        rows = _bone_rows(piece, rig)
        assert any(len(row) > 1 for row in rows), "Soft cloth blends bones over the elbow"
        assert [m.object for m in piece.modifiers if m.type == "ARMATURE"] == [rig]
        # A click in the panel pushes the undo step itself (the UNDO option); called from Python, the test does it.
        bpy.ops.ed.undo_push(message=armour_weights.NAME)
        bpy.ops.ed.undo()
        piece = bpy.data.objects["gear_arm_guard"]  # undo reloads the data: fetch it again
        assert not piece.vertex_groups, "Ctrl+Z must take the weights away"
        assert not piece.modifiers, "Ctrl+Z must take the Armature modifier away"
        bpy.ops.ed.redo()
        piece = bpy.data.objects["gear_arm_guard"]
        assert piece.vertex_groups and piece.modifiers, "the weights were one undo step"
    finally:
        kittens.unregister()


def test_a_second_click_takes_the_box_choice_again():
    kittens = helpers.kittens()
    kittens.register()
    try:
        rig, _body = _person()
        piece = _piece(parts=(ELBOW_PAD,))
        _select(piece)
        setattr(bpy.context.scene, armour_weights.PRESET_PROPERTY, weights.SOFT)
        assert bpy.ops.kittens.armour_weights() == {"FINISHED"}
        assert any(len(row) > 1 for row in _bone_rows(piece, rig)), "Soft cloth first"
        setattr(bpy.context.scene, armour_weights.PRESET_PROPERTY, weights.STIFF)
        assert bpy.ops.kittens.armour_weights() == {"FINISHED"}
        assert all(len(row) == 1 for row in _bone_rows(piece, rig)), "the second click must use Stiff plate"
    finally:
        kittens.unregister()


def test_the_panel_draws_the_box():
    kittens = helpers.kittens()
    kittens.register()
    try:
        _person()
        sections = registry.sections()
        assert "Armour weights" in sections, list(sections)
        record = []
        panel.draw_sections(_FakeLayout(record), {"Armour weights": sections["Armour weights"]})
        assert ("operator", armour_weights.BL_IDNAME, "Copy weights from body") in record, record
    finally:
        kittens.unregister()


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
        return None


if __name__ == "__main__":
    helpers.run(globals())
