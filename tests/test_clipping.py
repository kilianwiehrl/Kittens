# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-77: the "Poke-through" box – mark where an armour piece is inside the body or another piece.

The test builds a small Mixamo-style person (Hips and a right arm along +X) with a skin tube of 4 cm radius, and
armour pieces as ring tubes round the arm, so how deep a piece sits is known exactly. Everything is built in the
test, no binary file.
"""

import importlib
import json
import math
import struct
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

helpers.kittens()
clipping = importlib.import_module("kittens.core.clipping")
armour_clipping = importlib.import_module("kittens.tools.armour_clipping")
panel = importlib.import_module("kittens.ui.panel")
registry = importlib.import_module("kittens.core.registry")

SHOULDER, ELBOW, WRIST, FINGERS = 0.2, 0.5, 0.8, 0.9  # x of the arm's joints (m)
HEIGHT = 1.4  # the arm's height (z)
SKIN_RADIUS = 0.04
ARM = "mixamorig:RightArm"
FOREARM = "mixamorig:RightForeArm"
HAND = "mixamorig:RightHand"
PIECE_FROM, PIECE_TO = 0.28, 0.42  # the piece sits on the upper arm, where the skin follows ARM only


def _ring_tube(bm, x_from, x_to, radius, step=0.01, sides=16, y=0.0):
    """Rings of ``sides`` vertices from ``x_from`` to ``x_to`` round the arm's axis (moved by ``y``), as one tube."""
    count = max(2, int(round((x_to - x_from) / step)) + 1)
    rings = []
    for index in range(count):
        x = x_from + (x_to - x_from) * index / (count - 1)
        rings.append(
            [
                bm.verts.new(
                    (x, y + radius * math.cos(2 * math.pi * k / sides), HEIGHT + radius * math.sin(2 * math.pi * k / sides))
                )
                for k in range(sides)
            ]
        )
    for a, b in zip(rings, rings[1:]):
        for k in range(sides):
            bm.faces.new((a[k], a[(k + 1) % sides], b[(k + 1) % sides], b[k]))


def _mesh(name, build):
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    build(bm)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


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
    parent = hips
    for name, head, tail in ((ARM, SHOULDER, ELBOW), (FOREARM, ELBOW, WRIST), (HAND, WRIST, FINGERS)):
        bone = bones.new(name)
        bone.head, bone.tail = (head, 0.0, HEIGHT), (tail, 0.0, HEIGHT)
        bone.parent = parent
        parent = bone
    bpy.ops.object.mode_set(mode="OBJECT")
    body = _mesh("Body", lambda bm: _ring_tube(bm, 0.1, 0.9, SKIN_RADIUS))
    skin = body.vertex_groups.new(name="body")
    groups = {name: body.vertex_groups.new(name=name) for name in ("mixamorig:Hips", ARM, FOREARM, HAND)}
    for vertex in body.data.vertices:
        x = vertex.co.x
        bone = "mixamorig:Hips" if x < SHOULDER else ARM if x < ELBOW else FOREARM if x < WRIST else HAND
        skin.add([vertex.index], 1.0, "REPLACE")
        groups[bone].add([vertex.index], 1.0, "REPLACE")
    body.parent = rig
    body.modifiers.new("Armature", "ARMATURE").object = rig
    return rig, body


def _piece(name="gear_arm_guard", radius=SKIN_RADIUS + 0.01, y=0.0):
    """An armour piece: a ring tube round the upper arm, parented to the rig (not skinned, so poses leave it)."""
    piece = _mesh(name, lambda bm: _ring_tube(bm, PIECE_FROM, PIECE_TO, radius, y=y))
    piece.parent = bpy.data.objects["Rig"]
    return piece


def _select(obj):
    for other in bpy.context.selected_objects:
        other.select_set(False)
    if obj is not None:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def _said(record):
    return " ".join(item[1] for item in record if item[0] == "label")


# --- finding the places ------------------------------------------------------------------------------------------


def test_a_piece_pushed_2_cm_into_the_body_is_found():
    _rig, body = _person()
    piece = _piece(radius=SKIN_RADIUS - 0.02)
    result = clipping.find(piece)
    assert result.body == body.name
    assert result.count == len(piece.data.vertices), (result.count, len(piece.data.vertices))
    assert result.in_body == result.inside and not result.in_gear


def test_the_same_piece_1_cm_outside_the_skin_gets_0():
    _person()
    piece = _piece(radius=SKIN_RADIUS + 0.01)
    result = clipping.find(piece)
    assert result.count == 0, result.inside
    assert clipping.describe(result.count) == "Nothing pokes through"


def test_only_the_side_pushed_into_the_body_is_found():
    _person()
    piece = _piece(radius=SKIN_RADIUS + 0.01, y=-0.03)  # moved 3 cm: its +y side 2 cm in, the -y side 4 cm out
    result = clipping.find(piece)
    assert 0 < result.count < len(piece.data.vertices), result.count
    for vertex in piece.data.vertices:
        from_axis = math.hypot(vertex.co.y, vertex.co.z - HEIGHT)
        if from_axis < SKIN_RADIUS - 0.002:
            assert vertex.index in result.inside, (vertex.index, from_axis)  # inside the skin: found
        elif from_axis > SKIN_RADIUS + 0.002:
            assert vertex.index not in result.inside, (vertex.index, from_axis)  # outside: not found
    assert all(piece.data.vertices[index].co.y > 0.0 for index in result.inside), "only the +y side is in"


def test_the_current_frame_is_checked():
    rig, _body = _person()
    piece = _piece(radius=SKIN_RADIUS + 0.01)
    scene = bpy.context.scene
    bone = rig.pose.bones[ARM]
    bone.keyframe_insert("location", frame=1)
    scene.frame_set(10)
    bone.matrix = Matrix.Translation((0.0, -0.03, 0.0)) @ bone.matrix  # the arm moves 3 cm towards -y
    bone.keyframe_insert("location", frame=10)
    scene.frame_set(1)
    assert clipping.find(piece).count == 0, "at frame 1 the arm is at rest"
    scene.frame_set(10)
    found = clipping.find(piece)
    assert found.count > 0, "at frame 10 the posed skin moved into the piece"
    for index in found.inside:
        assert piece.data.vertices[index].co.y < 0.0, "the skin moved towards -y"


def test_a_piece_inside_another_gear_piece_is_found():
    _person()
    piece = _piece(radius=SKIN_RADIUS + 0.01)
    sleeve = _piece("gear_sleeve", radius=SKIN_RADIUS + 0.015)  # the sleeve's face 5 mm outside the piece
    result = clipping.find(piece)
    assert sleeve.name in result.in_gear, result.in_gear
    assert result.count == len(piece.data.vertices) and not result.in_body
    sleeve.hide_set(True)  # a hidden piece is not checked against
    assert clipping.find(piece).count == 0


def test_a_layer_worn_under_another_piece_is_not_poking_through():
    _person()
    piece = _piece(radius=SKIN_RADIUS + 0.01)
    _piece("gear_coat", radius=SKIN_RADIUS + 0.04)  # 3 cm over the piece: the piece is a layer under the coat
    assert clipping.find(piece).count == 0


def test_the_count_in_words():
    assert clipping.describe(12) == "12 places poke through"
    assert clipping.describe(1) == "1 place pokes through"
    assert clipping.describe(0) == "Nothing pokes through"


def test_without_a_person_the_check_says_so():
    bpy.ops.wm.read_homefile(use_empty=True)
    loose = _mesh("gear_loose", lambda bm: _ring_tube(bm, 0.3, 0.4, 0.05))
    try:
        clipping.find(loose)
    except clipping.ClippingError as error:
        assert "No person" in str(error) or "person" in str(error).lower(), str(error)
    else:
        raise AssertionError("a piece without a person must not be checked")


# --- the marks ---------------------------------------------------------------------------------------------------


def test_show_marks_the_places_red_and_the_rest_white():
    _person()
    piece = _piece(radius=SKIN_RADIUS + 0.01, y=-0.03)
    result = clipping.show(piece)
    attribute = piece.data.color_attributes.get(clipping.ATTRIBUTE)
    assert attribute is not None and attribute.domain == "POINT"
    assert piece.data.color_attributes.active_color_name == clipping.ATTRIBUTE, "the viewport shows the marks"
    inside = set(result.inside)
    for index, value in enumerate(attribute.data):
        colour = tuple(round(channel, 3) for channel in value.color)
        assert colour == (clipping.RED if index in inside else clipping.WHITE), (index, colour)
    assert clipping.marked(piece) == result.count


def test_clear_removes_the_marks_and_gives_back_the_earlier_colour():
    _person()
    piece = _piece(radius=SKIN_RADIUS - 0.02)
    own = piece.data.color_attributes.new("Col", "BYTE_COLOR", "CORNER")
    piece.data.color_attributes.active_color = own
    clipping.show(piece)
    assert clipping.marked(piece) == len(piece.data.vertices)
    assert clipping.clear(piece) is True
    assert piece.data.color_attributes.get(clipping.ATTRIBUTE) is None
    assert clipping.marked(piece) is None
    assert piece.data.color_attributes.active_color_name == "Col"
    assert clipping.PREVIOUS_KEY not in piece.data, "no helper property is left on the mesh"
    assert clipping.clear(piece) is False, "a second Clear finds nothing"


def _glb_colour_attributes(path):
    """The vertex attribute names (``COLOR_0``, …) of every primitive in a ``.glb``."""
    data = Path(path).read_bytes()
    length = struct.unpack_from("<I", data, 12)[0]
    document = json.loads(data[20 : 20 + length])
    return [name for mesh in document.get("meshes", []) for prim in mesh["primitives"] for name in prim["attributes"]]


def test_the_exported_glb_carries_no_marks_after_clear():
    _person()
    piece = _piece(radius=SKIN_RADIUS - 0.02)
    clipping.show(piece)
    out = helpers.temp_dir() / "marked.glb"
    bpy.ops.export_scene.gltf(filepath=str(out), export_format="GLB", export_vertex_color="ACTIVE")
    assert any(name.startswith("COLOR_") for name in _glb_colour_attributes(out)), "the check must see marks"
    clipping.clear_all()
    out = helpers.temp_dir() / "cleared.glb"
    # The project's own export (core/save_model.py) plus "export the active colour": still no colour attribute.
    bpy.ops.export_scene.gltf(
        filepath=str(out),
        export_format="GLB",
        use_visible=True,
        export_yup=True,
        export_apply=True,
        export_vertex_color="ACTIVE",
    )
    names = _glb_colour_attributes(out)
    assert names, "the export must hold the meshes"
    assert not any(name.startswith("COLOR_") for name in names), names


# --- the box and its buttons -------------------------------------------------------------------------------------


def test_the_box_shows_the_buttons_and_the_count():
    kittens = helpers.kittens()
    kittens.register()
    try:
        _person()
        piece = _piece(radius=SKIN_RADIUS - 0.02)
        _select(piece)
        sections = registry.sections()
        assert armour_clipping.SECTION == "Poke-through" and armour_clipping.SECTION in sections, list(sections)
        record = []
        panel.draw_sections(_FakeLayout(record), {armour_clipping.SECTION: sections[armour_clipping.SECTION]})
        assert ("operator", armour_clipping.BL_IDNAME, "Show poke-through") in record, record
        assert ("operator", armour_clipping.CLEAR_ID, "Clear") in record, record
        assert bpy.ops.kittens.armour_clipping_show() == {"FINISHED"}
        record = []
        armour_clipping.draw_armour_clipping(_FakeLayout(record))
        said = _said(record)
        assert f"{len(piece.data.vertices)} places poke" in said, said
    finally:
        kittens.unregister()


def test_show_and_clear_buttons():
    kittens = helpers.kittens()
    kittens.register()
    try:
        _person()
        piece = _piece(radius=SKIN_RADIUS + 0.01, y=-0.03)
        other = _piece("gear_other", radius=SKIN_RADIUS - 0.02)
        other.hide_set(True)
        _select(piece)
        assert bpy.ops.kittens.armour_clipping_show() == {"FINISHED"}
        assert 0 < clipping.marked(piece) < len(piece.data.vertices)
        assert clipping.marked(other) is None, "only the selected piece is marked"
        assert bpy.ops.kittens.armour_clipping_clear() == {"FINISHED"}
        assert clipping.marked(piece) is None
        assert bpy.ops.kittens.armour_clipping_clear() == {"FINISHED"}, "Clear without marks is harmless"
    finally:
        kittens.unregister()


def test_without_a_piece_or_on_the_body_the_box_says_what_to_select():
    kittens = helpers.kittens()
    kittens.register()
    try:
        _rig, body = _person()
        _select(None)
        record = []
        armour_clipping.draw_armour_clipping(_FakeLayout(record))
        assert "Select the armour piece" in _said(record), _said(record)
        assert bpy.ops.kittens.armour_clipping_show() == {"CANCELLED"}
        _select(body)
        _piece_, problem = armour_clipping.check()
        assert "the person's body" in problem, problem
        assert bpy.ops.kittens.armour_clipping_show() == {"CANCELLED"}
        assert clipping.marked(body) is None
    finally:
        kittens.unregister()


def test_show_is_one_undo_step():
    kittens = helpers.kittens()
    kittens.register()
    try:
        _person()
        piece = _piece(radius=SKIN_RADIUS - 0.02)
        _select(piece)
        bpy.ops.ed.undo_push(message="the file")
        bpy.ops.ed.undo_push(message="before Show")
        assert bpy.ops.kittens.armour_clipping_show() == {"FINISHED"}
        assert clipping.marked(bpy.data.objects["gear_arm_guard"]) is not None
        bpy.ops.ed.undo()
        assert clipping.marked(bpy.data.objects["gear_arm_guard"]) is None, "Ctrl+Z must take the marks back"
    finally:
        kittens.unregister()


def test_the_tool_registers_and_unregisters_clear():
    tools, problems = registry.discover()
    assert not [problem for problem in problems if "armour_clipping" in problem], problems
    tool = next(tool for tool in tools if tool.module == "armour_clipping")
    assert tool.section == "Poke-through" and tool.name == "Show poke-through"
    kittens = helpers.kittens()
    kittens.register()
    try:
        assert hasattr(bpy.ops.kittens, "armour_clipping_clear")
        assert bpy.ops.kittens.armour_clipping_clear.poll() in (True, False)
    finally:
        kittens.unregister()
    assert "KITTENS_OT_armour_clipping_clear" not in dir(bpy.types)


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
        return object()


if __name__ == "__main__":
    helpers.run(globals())
