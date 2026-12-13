# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-69: head presets on the same body – only the head moves, the neck and the skeleton stay.

The person is a stand-in built here with an MPFB adult's proportions (``_person``): an armature with the Mixamo
Hips, Spine, Neck and Head bones, a body mesh (a neck and trunk made of many thin rings, so there are vertices right
at the neck border, and an egg-shaped head), an eyebrow strip on the face and a shirt that ends below the neck. The
real St. Operators person is checked too when this machine has the game (it is opened, never saved).
"""

import importlib
import math
import struct
import subprocess
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

people = importlib.import_module("kittens.core.people")
registry = importlib.import_module("kittens.core.registry")
person_head = importlib.import_module("kittens.tools.person_head")

REPO_ROOT = Path(__file__).resolve().parent.parent
HEADS = REPO_ROOT / "kittens" / "data" / "heads"
NECK_START = Vector((0.0, -0.015, 1.503))
HEAD_START = Vector((0.0, -0.023, 1.545))
BORDER_BAND = 0.002  # metres above the neck border that count as "on the border"
BORDER_LIMIT = 0.0001  # 0.1 mm
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MPFB_SUFFIXES = (".mhclo", ".mhmat", ".target", ".gz", ".thumb", ".obj", ".mhskel", ".proxy")


# ---- the stand-in person ----------------------------------------------------------------------------------------


def _person():
    """A person with an MPFB adult's head and neck: rig, body, eyebrows on the face and a shirt below the neck."""
    bpy.ops.wm.read_homefile(use_empty=True)
    rig = bpy.data.objects.new("Rig", bpy.data.armatures.new("Rig"))
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    bones = rig.data.edit_bones
    hips = bones.new("mixamorig:Hips")
    hips.head, hips.tail = (0.0, 0.0, 1.0), (0.0, 0.0, 1.1)
    spine = bones.new("mixamorig:Spine")
    spine.head, spine.tail, spine.parent = (0.0, 0.0, 1.1), (0.0, -0.015, 1.3), hips
    neck = bones.new("mixamorig:Neck")
    neck.head, neck.tail, neck.parent = NECK_START, HEAD_START, spine
    head = bones.new("mixamorig:Head")
    head.head, head.tail, head.parent = HEAD_START, HEAD_START + Vector((0.0, -0.006, 0.206)), neck
    bpy.ops.object.mode_set(mode="OBJECT")

    body = _mesh("Body", rig, _body_shape)
    _mesh("Body.eyebrow001", rig, _eyebrow_shape)
    _mesh("Body.shirt", rig, _shirt_shape)
    return body, rig


def _mesh(name, rig, build):
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    build(bm)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = rig
    obj.modifiers.new("Armature", "ARMATURE").object = rig
    return obj


def _body_shape(bm):
    # The neck and trunk: rings 1 mm apart through the neck, so many vertices sit right at the border.
    rings = [1.0 + 0.05 * step for step in range(9)] + [1.45 + 0.001 * step for step in range(111)]
    previous = None
    for z in rings:
        ring = [bm.verts.new((0.055 * _cos(i), -0.02 + 0.055 * _sin(i), z)) for i in range(32)]
        if previous is not None:
            for i in range(32):
                bm.faces.new((previous[i], previous[(i + 1) % 32], ring[(i + 1) % 32], ring[i]))
        previous = ring
    head = bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=32, radius=1.0)
    for vertex in head["verts"]:
        x, y, z = vertex.co
        vertex.co = Vector((0.0, -0.065, 1.645)) + Vector((x * 0.078, y * 0.1, z * 0.118))


def _eyebrow_shape(bm):
    bmesh.ops.create_grid(bm, x_segments=6, y_segments=2, size=0.03, matrix=Matrix.Translation((0.0, -0.17, 1.66)))


def _shirt_shape(bm):
    bmesh.ops.create_cone(
        bm, cap_ends=False, segments=32, radius1=0.17, radius2=0.07, depth=0.45,
        matrix=Matrix.Translation((0.0, -0.02, 1.25)),
    )


def _cos(i):
    return math.cos(2 * math.pi * i / 32)


def _sin(i):
    return math.sin(2 * math.pi * i / 32)


def _found():
    person, message = people.find_person()
    assert person is not None, message
    return person


def _world(obj):
    """The mesh's own (rest) vertices in world space, without the shape keys."""
    return [obj.matrix_world @ vertex.co for vertex in obj.data.vertices]


def _shaped(obj):
    """The mesh's vertices in world space with the head shape key at its value (as the rest pose shows them)."""
    keys = obj.data.shape_keys
    if keys is None:
        return _world(obj)
    key = keys.key_blocks.get(person_head.SHAPE_KEY)
    if key is None:
        return _world(obj)
    reference = keys.reference_key.data
    return [
        obj.matrix_world @ (base.co + (shaped.co - base.co) * key.value)
        for base, shaped in zip(reference, key.data)
    ]


def _bones(rig):
    return {bone.name: bone.matrix_local.copy() for bone in rig.data.bones}


def _check_only_the_head_moves(body, rig, preset, before):
    """Below the neck nothing moves, on the border less than 0.1 mm, and the head does move."""
    frame = person_head.head_frame(rig)
    neck_start = rig.matrix_world @ rig.data.bones["mixamorig:Neck"].head_local
    after = _shaped(body)
    border, below, head = 0, 0, 0.0
    for old, new in zip(before, after):
        moved = (new - old).length
        height = person_head.border_height(frame, old)
        if (old - neck_start).dot(frame.up) < 0.0 or height <= 0.0:
            below += 1
            assert moved == 0.0, f"{preset.id}: a vertex below the neck moved {moved * 1000:.4f} mm at {tuple(old)}"
        elif height <= BORDER_BAND:
            border += 1
            assert moved < BORDER_LIMIT, (
                f"{preset.id}: a vertex on the neck border moved {moved * 1000:.4f} mm at {tuple(old)}"
            )
        else:
            head = max(head, moved)
    assert below > 0 and border > 0, f"the test body must have vertices below and on the border ({below}, {border})"
    assert head > 0.002, f"{preset.id}: the head moved only {head * 1000:.2f} mm"
    return border


# ---- the presets and their pictures ----------------------------------------------------------------------------


def test_the_presets_have_names_numbers_and_pictures_made_here():
    presets = person_head.load_presets()
    assert len(presets) >= 6, f"want a choice of heads, found {len(presets)}"
    for preset in presets:
        assert preset.picture is not None, f"{preset.id} has no picture"
        assert preset.picture.parent == HEADS, f"{preset.id}: its picture must be in kittens/data/heads"
        data = preset.picture.read_bytes()
        assert data.startswith(PNG_MAGIC), f"{preset.picture.name} is not a PNG"
        width, height = struct.unpack(">II", data[16:24])
        assert (width, height) == (128, 128), f"{preset.picture.name} is {width}x{height}"
        assert b"tEXt" not in data and b"iTXt" not in data, f"{preset.picture.name} carries text (a file name?)"
        assert any(preset.shape.values()), f"{preset.id} changes nothing"
    files = sorted(path.name for path in HEADS.iterdir() if path.is_file())
    assert not [name for name in files if name.endswith(MPFB_SUFFIXES)], f"MPFB files in the heads folder: {files}"
    expected = {"heads.json", "make_pictures.py"} | {preset.picture.name for preset in presets}
    assert set(files) == expected, f"unexpected files in kittens/data/heads: {sorted(set(files) - expected)}"


def test_the_picture_script_makes_every_picture_from_nothing_but_blender():
    out = helpers.temp_dir() / "head_pictures"
    result = subprocess.run(
        [bpy.app.binary_path, "-b", "--factory-startup", "--python-exit-code", "1",
         "-P", str(HEADS / "make_pictures.py"), "--", "--out", str(out)],
        capture_output=True, text=True, timeout=600,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    made = sorted(path.name for path in out.glob("*.png"))
    shipped = sorted(preset.picture.name for preset in person_head.load_presets())
    assert made == shipped, f"the script made {made}, the presets name {shipped}"


def test_broken_preset_files_are_named():
    folder = helpers.temp_dir() / "broken_heads"
    folder.mkdir(parents=True, exist_ok=True)
    cases = {
        "not_json.json": ("{", "not valid JSON"),
        "no_list.json": ('{"heads": 1}', '"heads" list'),
        "no_id.json": ('{"heads": [{"name": "A"}]}', '"id" and a "name"'),
        "twice.json": ('{"heads": [{"id": "a", "name": "A"}, {"id": "A", "name": "B"}]}', "used twice"),
        "unknown.json": ('{"heads": [{"id": "a", "name": "A", "shape": {"nose": 1}}]}', "unknown shape nose"),
        "text.json": ('{"heads": [{"id": "a", "name": "A", "shape": {"jaw": "big"}}]}', "jaw must be a number"),
    }
    for name, (text, words) in cases.items():
        path = folder / name
        path.write_text(text, encoding="utf-8")
        try:
            person_head.load_presets(path)
        except person_head.HeadError as error:
            assert words in str(error) and name in str(error), f"{name}: {error}"
        else:
            raise AssertionError(f"{name} was accepted")
    big = folder / "big.json"
    big.write_text('{"heads": [{"id": "a", "name": "A", "shape": {"jaw": 5}}]}', encoding="utf-8")
    assert person_head.load_presets(big)[0].shape["jaw"] == person_head.SHAPE_LIMIT, "numbers are kept in range"


# ---- only the head moves ---------------------------------------------------------------------------------------


def test_every_head_moves_only_the_head_vertices():
    body, rig = _person()
    before = _world(body)
    for preset in person_head.load_presets():
        person_head.put_on_head(_found(), preset)
        border = _check_only_the_head_moves(body, rig, preset, before)
    assert border > 20, f"too few border vertices tested: {border}"


def test_the_meshes_on_the_face_follow_and_the_shirt_gets_nothing():
    body, rig = _person()
    eyebrow, shirt = bpy.data.objects["Body.eyebrow001"], bpy.data.objects["Body.shirt"]
    before = _world(eyebrow)
    changed = person_head.put_on_head(_found(), person_head.find_preset("long"))
    assert body in changed and eyebrow in changed, [obj.name for obj in changed]
    assert shirt not in changed and shirt.data.shape_keys is None, "the shirt ends below the neck: no shape key"
    frame = person_head.head_frame(rig)
    shape = person_head.find_preset("long").shape
    for old, new in zip(before, _shaped(eyebrow)):
        expected = old + person_head.displacement(frame, shape, old)
        assert (new - expected).length < 1e-6, "the eyebrows must move with the same change as the face"


def test_the_bones_stay_as_they_are():
    body, rig = _person()
    bones = _bones(rig)
    for preset in person_head.load_presets():
        person_head.put_on_head(_found(), preset)
    person_head.put_on_head(_found(), None)
    after = _bones(rig)
    assert len(after) == len(bones), f"bone count changed: {len(bones)} -> {len(after)}"
    for name, matrix in bones.items():
        assert after[name] == matrix, f"the rest matrix of {name} changed"


def test_standard_head_gives_the_body_back_exactly():
    body, rig = _person()
    before = [vertex.co.copy() for vertex in body.data.vertices]
    person_head.put_on_head(_found(), person_head.find_preset("round"))
    person_head.put_on_head(_found(), person_head.find_preset("narrow"))  # a second head replaces the first
    assert len(body.data.shape_keys.key_blocks) == 2, "one basis and one head key, never a pile of keys"
    person_head.put_on_head(_found(), None)
    assert body.data.shape_keys is None, "the basis Kittens added goes again"
    assert [vertex.co for vertex in body.data.vertices] == before, "the body must be exactly as before"
    assert people.find_person()[0].choices.get("head") is None, "the choice is cleared"


def test_a_mesh_shared_with_another_person_is_copied_first():
    body, rig = _person()
    other = bpy.data.objects.new("OtherBody", body.data)  # a fitting stage holds copies of one person
    bpy.context.scene.collection.objects.link(other)
    other.location.x = 2.0
    shared = body.data
    person_head.put_on_head(_found(), person_head.find_preset("long"))
    assert body.data is not shared, "the person must get a mesh of its own"
    assert other.data is shared and shared.shape_keys is None, "the other person must not change"


def test_a_body_with_its_own_shape_keys_keeps_them():
    body, rig = _person()
    body.shape_key_add(name="Basis")
    body.shape_key_add(name="smile")
    person_head.put_on_head(_found(), person_head.find_preset("square_jaw"))
    person_head.put_on_head(_found(), None)
    names = [key.name for key in body.data.shape_keys.key_blocks]
    assert names == ["Basis", "smile"], f"the body's own keys must stay: {names}"


# ---- the choice is kept ----------------------------------------------------------------------------------------


def test_the_choice_survives_save_and_reopen():
    body, rig = _person()
    person_head.put_on_head(_found(), person_head.find_preset("strong_chin"))
    shaped = _shaped(body)
    path = helpers.temp_dir() / "head_person.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.wm.open_mainfile(filepath=str(path))
    person = _found()
    assert person_head.current_head(person) == "strong_chin", person.choices
    reopened = _shaped(person.body)
    assert max((a - b).length for a, b in zip(shaped, reopened)) < 1e-7, "the head shape must be saved"


def test_ctrl_z_undoes_the_head():
    _person()
    kittens = helpers.kittens()
    kittens.register()
    try:
        before = _world(bpy.data.objects["Body"])
        bpy.ops.ed.undo_push(message="the file")
        bpy.ops.ed.undo_push(message="before the head")
        assert bpy.ops.kittens.person_head(preset="round") == {"FINISHED"}
        assert person_head.current_head(_found()) == "round"
        assert "UNDO" in person_head.KITTENS_OT_person_head.bl_options, "the button must be an undo step"
        # A click in the panel pushes the undo step itself (the UNDO option); called from Python, the test does it.
        bpy.ops.ed.undo_push(message=person_head.NAME)
        bpy.ops.ed.undo()
        body = bpy.data.objects["Body"]  # undo reloads the data: fetch it again
        assert body.data.shape_keys is None, "Ctrl+Z must take the head key away"
        assert person_head.current_head(_found()) == "", "Ctrl+Z must take the choice back"
        assert _shaped(body) == before
        bpy.ops.ed.redo()
        assert person_head.current_head(_found()) == "round", "the head was one undo step"
    finally:
        kittens.unregister()


def test_the_operator_refuses_an_unknown_head_and_a_file_without_a_person():
    kittens = helpers.kittens()
    _person()
    kittens.register()
    try:
        try:
            bpy.ops.kittens.person_head(preset="no_such_head")
        except RuntimeError as error:
            assert "no_such_head" in str(error), error
        assert bpy.data.objects["Body"].data.shape_keys is None, "nothing may change"
        bpy.ops.wm.read_homefile(use_empty=True)
        try:
            bpy.ops.kittens.person_head(preset="round")
        except RuntimeError as error:
            assert "No person" in str(error), error
        else:
            raise AssertionError("a file without a person must be refused")
    finally:
        kittens.unregister()


# ---- the panel -------------------------------------------------------------------------------------------------


class Button:
    preset = ""


class FakeLayout:
    """Records what a draw function draws, without a Blender interface."""

    def __init__(self, record):
        self.record = record

    def grid_flow(self, **options):
        self.record.append(("grid",))
        return FakeLayout(self.record)

    def column(self, align=False):
        return FakeLayout(self.record)

    def template_icon(self, icon_value=0, scale=1.0):
        self.record.append(("picture", icon_value))

    def label(self, text="", **options):
        self.record.append(("label", text))

    def operator(self, idname, text="", depress=False, **options):
        button = Button()
        self.record.append(("operator", idname, text, depress, button))
        return button


def test_the_tool_is_a_head_box_in_the_panel():
    tools, problems = registry.discover()
    assert not [problem for problem in problems if "person_head" in problem], problems
    tool = next(tool for tool in tools if tool.module == "person_head")
    assert tool.section == "Head", tool.section
    assert tool.draw is not None and tool.draw.__name__ == "draw_heads", "the box lists the heads above the button"


def test_the_head_box_lists_every_head_and_shows_the_one_on():
    _person()
    person_head.put_on_head(_found(), person_head.find_preset("long"))
    record = []
    person_head.draw_heads(FakeLayout(record))
    buttons = [entry for entry in record if entry[0] == "operator"]
    presets = person_head.load_presets()
    assert [entry[4].preset for entry in buttons] == [preset.id for preset in presets], buttons
    assert [entry[2] for entry in buttons] == [preset.name for preset in presets]
    assert [entry[4].preset for entry in buttons if entry[3]] == ["long"], "only the head on the person is pressed"
    assert ("label", "Now: Long") in record, record


def test_without_a_person_the_box_says_so_instead_of_a_list():
    bpy.ops.wm.read_homefile(use_empty=True)
    record = []
    person_head.draw_heads(FakeLayout(record))
    assert not [entry for entry in record if entry[0] in ("operator", "grid", "picture")], record
    text = " ".join(entry[1] for entry in record if entry[0] == "label")
    assert text.startswith("No person in this file"), text


# ---- the real person -------------------------------------------------------------------------------------------


def test_the_real_person_keeps_its_neck_and_bones():
    """Game-dependent: every head on St. Operators' fitting stage person (opened, never saved)."""
    try:
        local = helpers.settings()
    except Exception as error:  # noqa: BLE001
        helpers.skip(f"no local settings: {error}")
    game = local.game_project_path
    stage = game / "tools" / "models" / "fit" / "guns_fit.blend" if game is not None else None
    if stage is None or not stage.is_file():
        helpers.skip("no St. Operators fitting stage on this machine")
    bpy.ops.wm.open_mainfile(filepath=str(stage))
    person = _found()
    body, rig = person.body, person.armature
    bones = _bones(rig)
    before = _world(body)
    for preset in person_head.load_presets():
        person_head.put_on_head(_found(), preset)
        _check_only_the_head_moves(body, rig, preset, before)
    assert _bones(rig) == bones, "the bones must not change"
    bpy.ops.wm.read_homefile(use_empty=True)  # leave the stage unsaved


if __name__ == "__main__":
    helpers.run(globals())
