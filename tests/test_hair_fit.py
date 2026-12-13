# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-71: fit the person's hair under its helmets – one button trims the hair for good.

The person is made here, the way the game's ``fit_gear.py`` leaves one in the file: a body on a Mixamo rig, a hair
mesh with MPFB's marker, and gear pieces named ``gear_<name>``. A helmet is a ``gear_`` mesh rigidly weighted to
``mixamorig:Head`` (the game's ``RIGID_SLOTS``), so a piece with weights on more bones is a skinned piece (a hood of
the ``head`` slot) and must not count.

The helmet shell is a self-made UV sphere, so the tests can check a vertex against it with the sphere's own
formula instead of the code's ray test: ``|p - centre| < radius`` is inside. Two hair vertices start inside the
sphere and two start outside it.
"""

import importlib
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

hair_fit = importlib.import_module("kittens.core.hair_fit")
person_hair_helmets = importlib.import_module("kittens.tools.person_hair_helmets")
people = importlib.import_module("kittens.core.people")

HELMET_NAME = "gear_test_helmet"
CENTRE = Vector((0.0, 0.0, 0.675))  # the middle of the head
RADIUS = 0.12
INSIDE = ((0.0, 0.0, 0.675), (0.05, 0.05, 0.70))  # hair vertices that already fit
OUTSIDE = ((0.0, 0.0, 0.90), (0.25, 0.0, 0.675))  # hair vertices that stick out


def _empty():
    bpy.ops.wm.read_homefile(use_empty=True)


def _rig():
    """A small Mixamo-style rig: Hips, Spine and the Head bone the helmets hang on."""
    rig_data = bpy.data.armatures.new("BodyRig")
    rig = bpy.data.objects.new("Rig", rig_data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    hips = rig_data.edit_bones.new("mixamorig:Hips")
    hips.head, hips.tail = (0.0, 0.0, 0.0), (0.0, 0.0, 0.2)
    spine = rig_data.edit_bones.new("mixamorig:Spine")
    spine.head, spine.tail, spine.parent = (0.0, 0.0, 0.2), (0.0, 0.0, 0.4), hips
    head = rig_data.edit_bones.new("mixamorig:Head")
    head.head, head.tail, head.parent = (0.0, 0.0, 0.6), (0.0, 0.0, 0.75), spine
    bpy.ops.object.mode_set(mode="OBJECT")
    return rig


def _body(rig):
    """MPFB's basemesh: the person's body, with the marker MPFB gives it."""
    body = bpy.data.objects.new("Body", bpy.data.meshes.new("Body"))
    bpy.context.scene.collection.objects.link(body)
    body[people.OBJECT_TYPE_PROP] = "Basemesh"
    body.parent = rig
    body.modifiers.new("Armature", "ARMATURE").object = rig
    return body


def _hang(obj, rig, weights):
    """Weight ``obj`` to the rig's bones (short name -> weight) and hang it on the rig, as fit_gear.py does."""
    for bone, weight in weights.items():
        obj.vertex_groups.new(name=bone).add(range(len(obj.data.vertices)), weight, "REPLACE")
    obj.parent = rig
    obj.matrix_parent_inverse = rig.matrix_world.inverted()
    obj.modifiers.new("Armature", "ARMATURE").object = rig
    return obj


def _hair(body, rig, points=INSIDE + OUTSIDE):
    """A hair mesh as MPFB leaves it: named after the body, marked as hair, on the Head bone."""
    mesh = bpy.data.meshes.new("Body.short01")
    mesh.from_pydata(list(points), [], [(0, 1, 3)] if len(points) >= 4 else [])
    mesh.update()
    obj = bpy.data.objects.new("Body.short01", mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj[people.OBJECT_TYPE_PROP] = "Hair"
    obj[people.ASSET_SOURCE_PROP] = "hair/short01/short01.mhclo"
    obj.parent = body
    obj.vertex_groups.new(name="mixamorig:Head").add(range(len(mesh.vertices)), 1.0, "REPLACE")
    obj.modifiers.new("Armature", "ARMATURE").object = rig
    return obj


def _helmet(rig, name=HELMET_NAME, centre=CENTRE, radius=RADIUS, weights=None):
    """A self-made helmet shell: a UV sphere that sits over the head, rigid on the Head bone."""
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, radius=radius, location=centre)
    obj = bpy.context.view_layer.objects.active
    obj.name = obj.data.name = name
    obj.parent = None
    if weights is None:
        return _hang(obj, rig, {"mixamorig:Head": 1.0})
    return _hang(obj, rig, weights)


def _person(hair=True, helmet=True, helmet_weights=None):
    """A person with hair and (unless asked otherwise) one helmet shell."""
    _empty()
    rig = _rig()
    body = _body(rig)
    if hair:
        _hair(body, rig)
    if helmet:
        _helmet(rig, weights=helmet_weights)
    return rig


def _hair_vertices(obj=None):
    obj = obj or bpy.data.objects["Body.short01"]
    matrix = obj.matrix_world
    return [matrix @ vertex.co for vertex in obj.data.vertices]


def _distance(point):
    """How far a world point is from the helmet shell's centre (inside the sphere when below its radius)."""
    return (Vector(point) - CENTRE).length


class Layout:
    """A stand-in for the panel layout that records the labels a tool's ``draw`` shows."""

    def __init__(self):
        self.labels = []
        self.scale_y = 1.0

    def label(self, text="", **options):
        self.labels.append((text, options.get("icon", "NONE")))

    def box(self):
        return self

    def column(self, align=False):
        return self

    def operator(self, idname, text="", **options):
        return None

    @property
    def text(self):
        return " ".join(text for text, _icon in self.labels)


def test_the_box_names_the_helmet_pieces():
    tool = person_hair_helmets.TOOL
    assert tool["name"] == "Fit hair under helmets", tool["name"]
    assert tool["section"] == "Hair under helmets", tool["section"]
    assert "helmet" in tool["how_to"].casefold(), tool["how_to"]
    assert tool["operator"].bl_idname == "kittens.fit_hair_under_helmets", tool["operator"].bl_idname
    assert callable(tool["draw"]), "the box must say which pieces it uses"

    _person()
    layout = Layout()
    tool["draw"](layout)
    assert HELMET_NAME in layout.text, layout.labels
    assert "Uses:" in layout.text, layout.labels


def test_the_click_puts_every_hair_vertex_inside_the_helmet():
    _person()
    result = hair_fit.fit()
    assert result.pieces == (HELMET_NAME,), result.pieces
    assert result.moved == len(OUTSIDE), result.moved
    assert result.kept == len(INSIDE), result.kept
    for point in _hair_vertices():
        assert _distance(point) < RADIUS, f"hair vertex outside the helmet: {tuple(point)}"
    assert result.summary == "2 hair vertices trimmed under 1 helmet/mask piece", result.summary


def test_hair_vertices_already_inside_do_not_move():
    _person()
    before = [tuple(point) for point in _hair_vertices()]
    hair_fit.fit()
    after = [tuple(point) for point in _hair_vertices()]
    for index in range(len(INSIDE)):
        assert after[index] == before[index], (before[index], after[index])
    for index in range(len(INSIDE), len(before)):
        assert after[index] != before[index], f"vertex {index} was outside and did not move: {after[index]}"


def test_the_hair_still_follows_the_head_bone():
    rig = _person()
    hair_fit.fit()
    hair = bpy.data.objects["Body.short01"]
    assert any(
        modifier.type == "ARMATURE" and modifier.object is rig for modifier in hair.modifiers
    ), "the trim must keep the armature"
    group = hair.vertex_groups.get("mixamorig:Head")
    assert group is not None, "the trim must keep the hair's bone weights"
    assert all(
        any(ge.group == group.index and ge.weight == 1.0 for ge in vertex.groups)
        for vertex in hair.data.vertices
    ), "a hair vertex lost its Head weight"

    before = _evaluated_points(hair)
    pose_head = rig.pose.bones["mixamorig:Head"]
    pose_head.rotation_mode = "XYZ"
    pose_head.rotation_euler = (0.0, 0.0, math.radians(30))
    bpy.context.view_layer.update()
    after = _evaluated_points(hair)
    moved = max((a - b).length for a, b in zip(after, before))
    assert moved > 0.001, f"the hair did not follow the Head bone: moved {moved:.4f} m at most"


def _evaluated_points(obj):
    """The hair's vertices after the armature, in world space (what the user sees in the 3D view)."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        matrix = evaluated.matrix_world
        return [matrix @ vertex.co for vertex in mesh.vertices]
    finally:
        evaluated.to_mesh_clear()


def test_the_click_is_one_undo_step_that_moves_only_the_hair():
    """Ctrl+Z cannot be pressed headless (Blender refuses ``ed.undo`` without a window), so this checks the two
    things the key needs: the button is a single ``UNDO`` operator, and the click changes nothing but the hair."""
    operator = person_hair_helmets.KITTENS_OT_fit_hair_under_helmets
    assert "UNDO" in operator.bl_options, "without UNDO, Ctrl+Z would not take the trim back"
    rig = _person()
    hair = bpy.data.objects["Body.short01"]
    helmet = bpy.data.objects[HELMET_NAME]
    body = bpy.data.objects["Body"]
    before = {
        "hair": [tuple(point) for point in _hair_vertices()],
        "helmet": [tuple(helmet.matrix_world @ vertex.co) for vertex in helmet.data.vertices],
        "bones": {name: tuple(bone.matrix_local) for name, bone in rig.data.bones.items()},
        "body_matrix": tuple(tuple(row) for row in body.matrix_world),
    }
    kittens = helpers.kittens()
    kittens.register()
    try:
        assert bpy.ops.kittens.fit_hair_under_helmets() == {"FINISHED"}
    finally:
        kittens.unregister()
    assert [tuple(point) for point in _hair_vertices()] != before["hair"], "the click changed nothing"
    assert [tuple(helmet.matrix_world @ vertex.co) for vertex in helmet.data.vertices] == before["helmet"], (
        "the trim must not move the helmet"
    )
    assert {name: tuple(bone.matrix_local) for name, bone in rig.data.bones.items()} == before["bones"], (
        "the trim must not touch the skeleton"
    )
    assert tuple(tuple(row) for row in body.matrix_world) == before["body_matrix"], "the body must stay as it is"


def test_without_hair_the_box_says_so_and_the_button_is_greyed_out():
    _person(hair=False)
    found = hair_fit.find()
    assert not found.ready, found
    assert found.message == hair_fit.NO_HAIR, found.message
    assert not hair_fit.find().ready
    assert person_hair_helmets.KITTENS_OT_fit_hair_under_helmets.poll(None) is False

    layout = Layout()
    person_hair_helmets.TOOL["draw"](layout)
    assert "hair" in layout.text.casefold(), layout.labels
    assert "pick a hairstyle" in layout.text.casefold(), layout.labels


def test_without_helmet_pieces_the_box_says_so_and_the_button_is_greyed_out():
    _person(helmet=False)
    found = hair_fit.find()
    assert not found.ready, found
    assert found.message == hair_fit.NO_HELMETS, found.message
    assert "helmet" in found.message.casefold(), found.message
    assert person_hair_helmets.KITTENS_OT_fit_hair_under_helmets.poll(None) is False

    layout = Layout()
    person_hair_helmets.TOOL["draw"](layout)
    assert "helmet" in layout.text.casefold(), layout.labels


def test_a_skinned_piece_on_the_head_is_not_a_helmet():
    """The head slot (a hood) is skinned like the body; only a piece rigid on the Head is a helmet or mask."""
    _person(helmet=True, helmet_weights={"mixamorig:Head": 0.6, "mixamorig:Neck": 0.4})
    assert hair_fit.helmet_objects(hair_fit.head_rig()) == [], "a skinned piece must not count as a helmet"
    assert hair_fit.find().message == hair_fit.NO_HELMETS


def test_the_hair_fits_under_two_helmets_at_once():
    """Two overlapping shells: every vertex must be inside both (the tightest helmet decides)."""
    _person()
    _helmet(bpy.data.objects["Rig"], name="gear_test_mask", centre=Vector((0.0, 0.0, 0.69)), radius=0.1)
    result = hair_fit.fit()
    assert sorted(result.pieces) == ["gear_test_helmet", "gear_test_mask"], result.pieces
    for point in _hair_vertices():
        assert _distance(point) < RADIUS, tuple(point)
        assert (Vector(point) - Vector((0.0, 0.0, 0.69))).length < 0.1, f"outside the mask shell: {tuple(point)}"


def test_the_hair_fits_under_two_helmets_that_leave_no_simple_anchor():
    """Two shells that overlap only in a lens: the head's middle is outside both middles, so the search must find
    the lens (a real person's helmets sit high and the neck is open)."""
    rig = _person()
    bpy.data.objects.remove(bpy.data.objects[HELMET_NAME], do_unlink=True)
    _helmet(rig, name="gear_test_shell_a", centre=Vector((0.0, 0.0, 0.675)), radius=0.12)
    _helmet(rig, name="gear_test_shell_b", centre=Vector((0.15, 0.0, 0.675)), radius=0.12)
    shells = [hair_fit._shell(piece) for piece in hair_fit.helmet_objects(rig)]
    assert not hair_fit._inside_all(CENTRE, shells), "the head's middle must start outside one shell"
    anchor = hair_fit._anchor(hair_fit.find(rig), shells)
    assert anchor is not None, "the search found no anchor although the shells overlap"
    assert hair_fit._inside_all(anchor, shells), f"the anchor is outside a shell: {tuple(anchor)}"
    result = hair_fit.fit()
    assert result.pieces == ("gear_test_shell_a", "gear_test_shell_b"), result.pieces
    for point in _hair_vertices():
        assert (point - Vector((0.0, 0.0, 0.675))).length < 0.1200001, tuple(point)
        assert (point - Vector((0.15, 0.0, 0.675))).length < 0.1200001, tuple(point)


def test_helmets_without_a_common_inside_are_refused():
    """Two helmets that do not overlap: there is no point where the hair fits under both, so the click says so."""
    rig = _person()
    _helmet(rig, name="gear_test_far", centre=Vector((0.6, 0.0, 0.675)), radius=0.08)
    before = [tuple(point) for point in _hair_vertices()]
    try:
        hair_fit.fit()
    except hair_fit.HairFitError as error:
        assert "no space inside all of them" in str(error), str(error)
    else:
        raise AssertionError("helmets that do not overlap must be refused")
    assert [tuple(point) for point in _hair_vertices()] == before, "a refused trim must not move the hair"


def test_a_file_without_a_person_says_so():
    _empty()
    found = hair_fit.find()
    assert not found.ready, found
    assert found.message == hair_fit.NO_PERSON, found.message
    assert person_hair_helmets.KITTENS_OT_fit_hair_under_helmets.poll(None) is False
    try:
        hair_fit.fit()
    except hair_fit.HairFitError as error:
        assert "No person" in str(error), str(error)
    else:
        raise AssertionError("fit without a person must be refused")


if __name__ == "__main__":
    helpers.run(globals())
