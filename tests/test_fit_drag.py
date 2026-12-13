# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-35: "Drag into place" makes the gun and its markers draggable, the hands follow them, Reset returns.

Everything runs on a stand-in fitting stage that the test builds itself: a small armature with Mixamo hand bones,
a gun called ``gun_alpha`` and its marker empties ``Muzzle``, ``Grip`` and ``Support``, all in this Blender. Nothing
depends on the game project or on the St. Operators stage, so the checks work on any machine.
"""

import contextlib
import importlib
import json
import math
import os
import sys
import types
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

helpers.kittens()
fit_drag = importlib.import_module("kittens.tools.fit_drag")
panel = importlib.import_module("kittens.ui.panel")
profiles_module = importlib.import_module("kittens.core.profiles")
registry = importlib.import_module("kittens.core.registry")
settings_module = importlib.import_module("kittens.core.settings")

GUN = "gun_alpha"
PERSON = "person_alpha"
GUN_AT = Vector((0.0, 0.60, 1.05))
GRIP_AT = Vector((0.20, 0.45, 1.05))  # 5 cm from the right hand's bone head
SUPPORT_AT = Vector((-0.20, 0.45, 1.05))  # 5 cm from the left hand's bone head
MUZZLE_AT = Vector((0.90, 0.60, 1.05))
RIGHT_HAND = Vector((0.20, 0.40, 1.05))
LEFT_HAND = Vector((-0.20, 0.40, 1.05))
FAR_HAND = Vector((1.60, 0.40, 1.05))  # well beyond fit_drag.REACH from every marker
MARKERS = {"muzzle": "Muzzle", "grip": "Grip", "support": "Support", "magazine": "Magazine"}


class FakeLayout:
    """Records what a draw function draws, without a Blender interface."""

    def __init__(self, record):
        self.record = record
        self.scale_y = 1.0

    def box(self):
        self.record.append(("box",))
        return FakeLayout(self.record)

    def column(self, align=False):
        self.record.append(("column",))
        return FakeLayout(self.record)

    def label(self, text="", **options):
        self.record.append(("label", text))

    def prop(self, owner, name, text="", **options):
        self.record.append(("prop", owner, name, text))

    def operator(self, idname, text="", **options):
        self.record.append(("operator", idname, text))
        return None


def _profile(forward="+X", markers=None, name="Drag stand-in"):
    """A profile of the test's own: the game's marker roles, no game project needed."""
    return profiles_module.Profile(
        id="drag_stand_in",
        name=name,
        root=helpers.temp_dir(),
        model_folders=["models/*"],
        forward_axis=forward,
        markers=dict(MARKERS if markers is None else markers),
    )


def _stage(left_hand_far=False):
    """Build the stand-in fitting stage and return its gun: a rigged person in the aiming pose, the gun in its hands.

    The right hand's bone head sits 5 cm from the ``Grip`` marker and the left one 5 cm from ``Support``, as the
    game's stage lines them up. ``left_hand_far`` moves the left hand out of the gun's reach.
    """
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    bpy.ops.object.armature_add(enter_editmode=True, location=(0.0, 0.0, 0.0))
    person = bpy.context.object
    person.name = PERSON
    bones = person.data.edit_bones
    root = bones[0]
    root.name = "mixamorig:Hips"
    root.head = (0.0, 0.0, 0.0)
    root.tail = (0.0, 0.0, 1.0)
    for side, head in (("Right", RIGHT_HAND), ("Left", FAR_HAND if left_hand_far else LEFT_HAND)):
        hand = bones.new(f"mixamorig:{side}Hand")
        hand.head = head
        hand.tail = head + Vector((0.0, 0.15, 0.0))
        hand.parent = root
        finger = bones.new(f"mixamorig:{side}HandIndex1")
        finger.head = head + Vector((0.0, 0.15, 0.0))
        finger.tail = head + Vector((0.0, 0.22, 0.0))
        finger.parent = hand
    bpy.ops.object.mode_set(mode="OBJECT")

    bpy.ops.mesh.primitive_cube_add(size=0.5, location=GUN_AT, rotation=(0.0, math.radians(10), math.radians(20)))
    gun = bpy.context.object
    gun.name = GUN
    gun["fit_gun"] = "alpha"
    gun["fit_person"] = PERSON
    for name, at in (("Muzzle", MUZZLE_AT), ("Grip", GRIP_AT), ("Support", SUPPORT_AT)):
        empty = bpy.data.objects.new(name, None)
        empty.empty_display_type = "PLAIN_AXES"
        scene.collection.objects.link(empty)
        empty.parent = gun
        empty.matrix_parent_inverse = Matrix.Identity(4)
        empty.location = gun.matrix_world.inverted() @ at
    bpy.context.view_layer.update()
    return gun


def _bone(name, side="Right"):
    """A pose bone of the stand-in person."""
    return bpy.data.objects[PERSON].pose.bones[f"mixamorig:{side}{name}"]


def _head(side="Right", bone="Hand"):
    """The world place of a hand bone's head (what the hand follows with)."""
    armature = bpy.data.objects[PERSON]
    return armature.matrix_world @ armature.pose.bones[f"mixamorig:{side}{bone}"].head


def _follow_constraints(bone):
    return [item for item in bone.constraints if item.type == "CHILD_OF"]


def _links(setup):
    return {(armature.name, bone.name): marker.name for armature, bone, marker in setup.hands}


def _game():
    """A temp game project with the stand-in profile (the profile's markers, the barrel along +X)."""
    game = helpers.temp_dir() / "drag_game"
    folder = game / "kittens"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / profiles_module.PROFILE_FILE).write_text(
        json.dumps(
            {
                "name": "Drag stand-in",
                "model_folders": ["models/*"],
                "forward_axis": "+X",
                "markers": MARKERS,
            }
        ),
        encoding="utf-8",
    )
    return game


@contextlib.contextmanager
def _active_settings(game):
    """Point the add-on's settings lookup at a temp file (the operator reads it itself)."""
    path = helpers.temp_dir() / "drag_settings.json"
    path.write_text(json.dumps({"game_project": str(game), "profile": ""}), encoding="utf-8")
    old = os.environ.get(settings_module.ENV_VAR)
    os.environ[settings_module.ENV_VAR] = str(path)
    try:
        yield path
    finally:
        if old is None:
            os.environ.pop(settings_module.ENV_VAR, None)
        else:
            os.environ[settings_module.ENV_VAR] = old


# --- the button and its controls ----------------------------------------------------------------------------------

def test_the_button_is_shipped_in_the_fit_in_hands_section():
    found, problems = registry.discover()
    assert problems == [], problems
    by_name = {item.name: item for item in found}
    assert fit_drag.NAME in by_name, sorted(by_name)
    item = by_name[fit_drag.NAME]
    assert item.section == "Fit in hands", item.section
    assert item.module == "fit_drag", item.module
    assert item.operator.bl_idname == fit_drag.BL_IDNAME, item.operator.bl_idname
    assert item.how_to.strip(), "the button needs a how-to text"
    assert callable(item.draw), "the tool draws its own controls (the Reset button)"


def test_the_panel_draws_the_drag_button_and_the_reset_button():
    gun = _stage()
    fit_drag.prepare(gun, _profile())
    found, problems = registry.discover()
    assert problems == [], problems
    item = next(item for item in found if item.module == "fit_drag")
    record = []
    panel.draw_sections(FakeLayout(record), {"Fit in hands": [item]})
    buttons = [entry for entry in record if entry[0] == "operator"]
    assert ("operator", fit_drag.BL_IDNAME, "Drag into place") in buttons, buttons
    assert ("operator", fit_drag.RESET_ID, fit_drag.RESET_TEXT) in buttons, buttons
    labels = [entry[1] for entry in record if entry[0] == "label"]
    assert "Fit in hands" in labels, labels


def test_the_reset_button_only_shows_when_a_fit_was_set_up():
    bpy.ops.wm.read_homefile(use_empty=True)
    record = []
    fit_drag.draw_reset(FakeLayout(record))
    assert record == [], record


def test_gizmos_are_switched_on_in_a_3d_view():
    space = types.SimpleNamespace(
        type="VIEW_3D",
        show_gizmo=False,
        show_gizmo_tool=False,
        show_gizmo_object_translate=False,
        show_gizmo_object_rotate=False,
    )
    assert fit_drag.show_gizmos(space) is True
    assert (space.show_gizmo, space.show_gizmo_tool) == (True, True)
    assert (space.show_gizmo_object_translate, space.show_gizmo_object_rotate) == (True, True)
    # A context without a 3D view has no gizmos to switch on: the tool says so instead of failing.
    assert fit_drag.target_space(types.SimpleNamespace()) is None
    assert fit_drag.show_gizmos(types.SimpleNamespace(type="VIEW_3D")) is False


# --- the gun and its markers ---------------------------------------------------------------------------------------

def test_prepare_makes_the_gun_and_its_markers_draggable():
    gun = _stage()
    setup = fit_drag.prepare(gun, _profile())
    assert [marker.name for marker in setup.markers] == ["Muzzle", "Grip", "Support"], setup.markers
    for part in (gun, *setup.markers):
        assert part.get(fit_drag.DRAG_KEY) == 1, part.name
        assert not part.hide_get() and not part.hide_viewport, part.name
        assert not part.hide_select, part.name
        assert part.select_get(), part.name
        assert part.lock_rotation[0], f"{part.name} must not roll about the barrel"
    assert bpy.context.view_layer.objects.active is gun
    assert gun.get(fit_drag.BARREL_KEY) == 0, gun.get(fit_drag.BARREL_KEY)
    # The other parts of the stage are not part of this fit and stay unselected.
    assert not bpy.data.objects[PERSON].select_get()


def test_the_barrel_axis_follows_the_profile():
    assert fit_drag.barrel_axis(_profile(forward="+X")) == 0
    assert fit_drag.barrel_axis(_profile(forward="+Y")) == 1
    assert fit_drag.barrel_axis(_profile(forward="-X")) == 0
    assert fit_drag.barrel_axis(_profile(forward="+Z")) == 2
    assert fit_drag.barrel_axis(None) == 0


def test_a_marker_the_stage_does_not_have_is_left_out():
    gun = _stage()
    setup = fit_drag.prepare(gun, _profile())
    assert "Magazine" not in [marker.name for marker in setup.markers], "the stage has no Magazine"
    assert [role for role, _name in fit_drag.marker_roles(_profile())] == [
        "muzzle",
        "grip",
        "support",
        "magazine",
    ]


def test_the_gun_and_its_markers_are_found_in_the_stage():
    gun = _stage()
    scene = bpy.context.scene
    assert fit_drag.marker_objects(scene, gun, _profile()) == [
        bpy.data.objects["Muzzle"],
        bpy.data.objects["Grip"],
        bpy.data.objects["Support"],
    ]
    assert [marker.name for marker in fit_drag.held_markers(fit_drag.marker_objects(scene, gun, _profile()), _profile())] == [
        "Grip",
        "Support",
    ], "only the grip and support take a hand"


def test_the_only_shown_gun_of_the_stage_is_used():
    gun = _stage()
    name, found, problem = fit_drag.current_gun(bpy.context.scene)
    assert (name, found, problem) == ("alpha", gun, ""), (name, found, problem)
    gun.hide_set(True)
    gun.hide_viewport = True
    name, found, problem = fit_drag.current_gun(bpy.context.scene)
    assert name == "" and found is None and "hidden" in problem, problem
    bpy.ops.wm.read_homefile(use_empty=True)
    name, found, problem = fit_drag.current_gun(bpy.context.scene)
    assert name == "" and "no fitting stage" in problem, problem


# --- the hands follow the markers ----------------------------------------------------------------------------------

def test_the_hands_follow_the_gun_live():
    gun = _stage()
    right_before, left_before = _head("Right"), _head("Left")
    setup = fit_drag.prepare(gun, _profile())
    assert _links(setup) == {
        (PERSON, "mixamorig:RightHand"): "Grip",
        (PERSON, "mixamorig:LeftHand"): "Support",
    }, _links(setup)
    for armature, bone, marker in setup.hands:
        assert _follow_constraints(bone), bone.name
        assert bone.constraints[fit_drag.FOLLOW_PREFIX + marker.name].target is marker
    # Linking changes nothing where the hands are: they keep the place the stage put them in.
    assert (_head("Right") - right_before).length < 1e-6, "the right hand jumped"
    assert (_head("Left") - left_before).length < 1e-6, "the left hand jumped"

    moved = Vector((0.5, 0.0, 0.0))
    gun.location = gun.location + moved
    bpy.context.view_layer.update()
    assert (_head("Right") - (right_before + moved)).length < 1e-5, "the right hand did not follow the gun"
    assert (_head("Left") - (left_before + moved)).length < 1e-5, "the left hand did not follow the gun"
    finger = _head("Right", "HandIndex1")
    assert (finger - (RIGHT_HAND + moved + Vector((0.0, 0.15, 0.0)))).length < 1e-5, "the fingers left the hand"

    # A drag of the Grip marker alone moves the hand that holds the gun there, and only that one.
    right_after, left_after = _head("Right"), _head("Left")
    grip = bpy.data.objects["Grip"]
    before_drag = grip.matrix_world.translation.copy()
    grip.matrix_world = Matrix.Translation((0.0, 0.0, 0.2)) @ grip.matrix_world
    bpy.context.view_layer.update()
    grip_moved = grip.matrix_world.translation - before_drag
    assert (grip_moved - Vector((0.0, 0.0, 0.2))).length < 1e-5, grip_moved
    assert (_head("Right") - right_after - grip_moved).length < 1e-5, "the hand left the Grip marker"
    assert (_head("Left") - left_after).length < 1e-6, "the other hand moved with a marker it does not hold"


def test_a_hand_out_of_reach_is_left_alone():
    gun = _stage(left_hand_far=True)
    setup = fit_drag.prepare(gun, _profile())
    assert list(_links(setup)) == [(PERSON, "mixamorig:RightHand")], _links(setup)
    assert not _follow_constraints(_bone("Hand", "Left")), "a far hand must not follow a marker"


def test_hand_bones_are_found_by_name():
    assert fit_drag.is_hand_bone("mixamorig:RightHand")
    assert fit_drag.is_hand_bone("mixamorig:LeftHand")
    assert fit_drag.is_hand_bone("Hand.L") and fit_drag.is_hand_bone("hand_r")
    assert not fit_drag.is_hand_bone("mixamorig:RightHandIndex1"), "a finger is no hand"
    assert not fit_drag.is_hand_bone("Handle")
    assert not fit_drag.is_hand_bone("")


# --- turning about the barrel is locked ----------------------------------------------------------------------------

def test_the_gun_never_rolls_about_its_barrel():
    gun = _stage()
    kittens = helpers.kittens()
    kittens.register()
    try:
        fit_drag.prepare(gun, _profile())
        bpy.context.view_layer.update()
        barrel = gun.matrix_basis.to_3x3().col[0].normalized()

        gun.matrix_basis = gun.matrix_basis @ Matrix.Rotation(math.radians(40), 4, "X")  # roll about the barrel
        bpy.context.view_layer.update()
        assert fit_drag.roll_degrees(gun.matrix_basis) < 1e-3, "the gun kept a roll"
        assert barrel.angle(gun.matrix_basis.to_3x3().col[0].normalized()) < 1e-3, "the barrel direction changed"

        turned = Matrix.Rotation(math.radians(35), 4, "Z") @ gun.matrix_basis  # a normal turn stays
        gun.matrix_basis = turned
        bpy.context.view_layer.update()
        assert fit_drag.roll_degrees(gun.matrix_basis) < 1e-3, "a turn must not add a roll"
        assert (gun.matrix_basis.to_quaternion().rotation_difference(turned.to_quaternion())).angle < 1e-4, (
            "the turn itself was undone"
        )
    finally:
        kittens.unregister()


def test_top_up_keeps_the_barrel_scale_and_place():
    matrix = (
        Matrix.Translation((1.0, 2.0, 3.0))
        @ Matrix.Rotation(math.radians(25), 4, "Z")
        @ Matrix.Rotation(math.radians(30), 4, "X")
        @ Matrix.Diagonal((1.5, 1.0, 0.5, 1.0))
    )
    fixed = fit_drag.top_up(matrix, 0)
    assert fixed is not None
    assert fit_drag.roll_degrees(fixed) < 1e-6, fit_drag.roll_degrees(fixed)
    assert (fixed.translation - Vector((1.0, 2.0, 3.0))).length < 1e-6, "the place moved"
    assert [round(fixed.to_3x3().col[index].length, 6) for index in range(3)] == [1.5, 1.0, 0.5], fixed.to_3x3()
    # A barrel that stands on end has no top to keep.
    straight_up = Matrix.Rotation(math.radians(-90), 4, "Y")
    assert fit_drag.top_up(straight_up, 0) is None


# --- Reset ---------------------------------------------------------------------------------------------------------

def test_reset_puts_the_gun_and_its_markers_back():
    gun = _stage()
    fit_drag.prepare(gun, _profile())
    saved = {part.name: part.matrix_basis.copy() for part in bpy.context.scene.objects if part.get("kittens_fit_drag")}
    gun.location = (1.0, 2.0, 3.0)
    grip = bpy.data.objects["Grip"]
    grip.location = grip.location + Vector((0.1, 0.0, 0.0))
    support = bpy.data.objects["Support"]
    support.location = support.location + Vector((0.0, 0.1, 0.0))
    bpy.context.view_layer.update()

    assert fit_drag.reset() == 3, "the gun, Grip and Support had moved"
    for name, matrix in saved.items():
        part = bpy.data.objects[name]
        difference = max(abs(part.matrix_basis[row][col] - matrix[row][col]) for row in range(4) for col in range(4))
        assert difference < 1e-6, f"{name} is {difference} away from where it was"
    # The hands went back with the markers.
    assert (_head("Right") - RIGHT_HAND).length < 1e-5, "the right hand did not go back"
    assert fit_drag.reset() == 0, "a second Reset has nothing to do"


def test_reset_returns_to_the_fit_that_was_saved():
    gun = _stage()
    fit_drag.register()
    try:
        fit_drag.prepare(gun, _profile())
        gun.location = gun.location + Vector((0.25, 0.0, 0.0))
        stage = helpers.temp_dir() / "drag_stage.blend"
        bpy.ops.wm.save_as_mainfile(filepath=str(stage), compress=True)
        assert stage.is_file()
        gun.location = gun.location + Vector((0.25, 0.0, 0.0))  # moved again, not saved
        bpy.context.view_layer.update()

        assert fit_drag.reset() == 1
        assert abs(gun.location.x - (GUN_AT.x + 0.25)) < 1e-5, (
            f"Reset went to {gun.location.x}, not to the saved {GUN_AT.x + 0.25}"
        )
    finally:
        fit_drag.unregister()


def test_reset_without_a_drag_setup_says_what_to_do():
    bpy.ops.wm.read_homefile(use_empty=True)
    try:
        fit_drag.reset()
    except fit_drag.FitDragError as error:
        assert "Drag into place" in str(error), error
    else:
        raise AssertionError("Reset moved something without a fit")


def test_a_second_setup_keeps_one_link_and_the_first_saved_fit():
    gun = _stage()
    profile = _profile()
    first = fit_drag.prepare(gun, profile)
    assert first.remembered == 4, first.remembered
    gun.location = gun.location + Vector((0.3, 0.0, 0.0))
    bpy.context.view_layer.update()
    second = fit_drag.prepare(gun, profile)
    assert second.remembered == 0, "a second setup must not make the moved gun the saved fit"
    assert len(_follow_constraints(_bone("Hand", "Right"))) == 1, "a second setup stacked constraints"
    assert fit_drag.reset() == 1
    assert (gun.location - GUN_AT).length < 1e-5, gun.location


# --- the buttons ---------------------------------------------------------------------------------------------------

def test_the_button_sets_up_the_gun_and_the_reset_button_puts_it_back():
    gun = _stage()
    with _active_settings(_game()):
        kittens = helpers.kittens()
        kittens.register()
        try:
            assert bpy.ops.kittens.fit_drag() == {"FINISHED"}
            assert gun.get(fit_drag.DRAG_KEY) == 1
            assert len(_follow_constraints(_bone("Hand", "Right"))) == 1
            gun.location = gun.location + Vector((0.4, 0.0, 0.0))
            bpy.context.view_layer.update()
            assert bpy.ops.kittens.fit_reset() == {"FINISHED"}
            assert (gun.location - GUN_AT).length < 1e-5, gun.location
        finally:
            kittens.unregister()


def test_the_button_works_without_a_value_in_the_gun_list():
    gun = _stage()
    with _active_settings(_game()):
        kittens = helpers.kittens()
        kittens.register()
        try:
            assert hasattr(bpy.context.scene, fit_drag.GUN_PROPERTY), "the Gun list is part of the fit tools"
            assert bpy.ops.kittens.fit_drag() == {"FINISHED"}, "the stage's only gun must be used"
            assert gun.get(fit_drag.DRAG_KEY) == 1
        finally:
            kittens.unregister()


def test_a_file_that_is_no_stage_asks_for_a_gun():
    bpy.ops.wm.read_homefile(use_empty=True)
    with _active_settings(_game()):
        kittens = helpers.kittens()
        kittens.register()
        try:
            bpy.ops.mesh.primitive_cube_add(size=0.2)
            assert bpy.ops.kittens.fit_drag() == {"CANCELLED"}, "a plain file has no gun to drag"
            name, found, problem = fit_drag.current_gun(bpy.context.scene)
            assert name == "" and found is None and "no fitting stage" in problem, problem
        finally:
            kittens.unregister()


if __name__ == "__main__":
    helpers.run(globals())
