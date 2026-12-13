# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-35: "Drag into place" makes the gun and its markers draggable, the hands follow them, Reset returns.

Everything runs on a stand-in fitting stage that the test builds itself: a small armature built like a Mixamo rig
(connected hand bones on bent arm chains), a gun called ``gun_alpha`` and its marker empties ``Muzzle``, ``Grip``
and ``Support``, all in this Blender. Nothing depends on the game project or on the St. Operators stage, so the
checks work on any machine.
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
HAND_LENGTH = 0.15
RIGHT_ELBOW = Vector((0.34, 0.70, 0.95))  # a bent arm chain, as the aim pose has
LEFT_ELBOW = Vector((-0.34, 0.70, 0.95))
RIGHT_SHOULDER = Vector((0.20, 0.90, 1.05))
LEFT_SHOULDER = Vector((-0.20, 0.90, 1.05))
FAR_SHIFT = Vector((-1.60, 0.0, 0.0))  # the whole left arm stands away, well beyond fit_drag.REACH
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


def _stage(left_hand_far=False, support=True, grip_at=GRIP_AT):
    """Build the stand-in fitting stage and return its gun: a rigged person in the aiming pose, the gun in its hands.

    The person is built like the Mixamo rig the real stage uses: the hand bones are **connected** to bent arm
    chains (shoulder → arm → forearm → hand → finger), the left side first, as in that rig's bone order. The right
    hand's bone head sits 5 cm from the ``Grip`` marker and the left one 5 cm from ``Support``. ``left_hand_far``
    moves the left arm out of the gun's reach, ``support=False`` leaves the Support marker out (a one-handed gun),
    and ``grip_at`` moves the Grip marker between the hands.
    """
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    bpy.ops.object.armature_add(enter_editmode=True, location=(0.0, 0.0, 0.0))
    person = bpy.context.object
    person.name = PERSON
    bones = person.data.edit_bones
    hips = bones[0]
    hips.name = "mixamorig:Hips"
    hips.head = (0.0, 0.90, 1.00)
    hips.tail = (0.0, 0.90, 1.20)
    sides = (
        ("Left", -1.0, LEFT_HAND, LEFT_ELBOW, LEFT_SHOULDER),
        ("Right", 1.0, RIGHT_HAND, RIGHT_ELBOW, RIGHT_SHOULDER),
    )
    for side, sign, hand_at, elbow_at, shoulder_at in sides:
        shift = FAR_SHIFT if side == "Left" and left_hand_far else Vector()
        wrist = hand_at + shift
        shoulder = shoulder_at + shift
        shoulder_bone = bones.new(f"mixamorig:{side}Shoulder")
        shoulder_bone.head = Vector((0.06 * sign, 0.90, 1.05)) + shift
        shoulder_bone.tail = shoulder
        shoulder_bone.parent = hips
        arm = bones.new(f"mixamorig:{side}Arm")
        arm.head = shoulder
        arm.tail = elbow_at + shift
        arm.parent = shoulder_bone
        arm.use_connect = True
        forearm = bones.new(f"mixamorig:{side}ForeArm")
        forearm.head = elbow_at + shift
        forearm.tail = wrist
        forearm.parent = arm
        forearm.use_connect = True
        hand = bones.new(f"mixamorig:{side}Hand")
        hand.head = wrist
        hand.tail = wrist + Vector((0.0, -HAND_LENGTH, 0.0))
        hand.parent = forearm
        hand.use_connect = True
        finger = bones.new(f"mixamorig:{side}HandIndex1")
        finger.head = hand.tail
        finger.tail = hand.tail + Vector((0.0, -0.07, 0.0))
        finger.parent = hand
        finger.use_connect = True
    bpy.ops.object.mode_set(mode="OBJECT")

    bpy.ops.mesh.primitive_cube_add(size=0.5, location=GUN_AT, rotation=(0.0, math.radians(10), math.radians(20)))
    gun = bpy.context.object
    gun.name = GUN
    gun["fit_gun"] = "alpha"
    gun["fit_person"] = PERSON
    placed = [("Muzzle", MUZZLE_AT), ("Grip", grip_at)]
    if support:
        placed.append(("Support", SUPPORT_AT))
    for name, at in placed:
        empty = bpy.data.objects.new(name, None)
        empty.empty_display_type = "PLAIN_AXES"
        scene.collection.objects.link(empty)
        empty.parent = gun
        empty.matrix_parent_inverse = Matrix.Identity(4)
        empty.location = gun.matrix_world.inverted() @ at
    bpy.context.view_layer.update()
    return gun


def _other_person(hand_at):
    """A second person of the stage with one hand at ``hand_at``: not the gun's person, so it must not follow."""
    bpy.ops.object.armature_add(enter_editmode=True, location=(0.0, 0.0, 0.0))
    other = bpy.context.object
    other.name = "person_beta"
    bone = other.data.edit_bones[0]
    bone.name = "mixamorig:RightHand"
    bone.head = hand_at
    bone.tail = hand_at + Vector((0.0, 0.15, 0.0))
    bpy.ops.object.mode_set(mode="OBJECT")


def _bone(name, side="Right"):
    """A pose bone of the stand-in person."""
    return bpy.data.objects[PERSON].pose.bones[f"mixamorig:{side}{name}"]


def _head(side="Right", bone="Hand"):
    """The world place of a hand bone's head (the wrist the arm bends at)."""
    armature = bpy.data.objects[PERSON]
    return armature.matrix_world @ armature.pose.bones[f"mixamorig:{side}{bone}"].head


def _tail(side="Right", bone="Hand"):
    """The world place of a hand bone's tail (what the IK holds on the marker)."""
    armature = bpy.data.objects[PERSON]
    return armature.matrix_world @ armature.pose.bones[f"mixamorig:{side}{bone}"].tail


def _matrix(side="Right"):
    """The world matrix of a hand bone; its rotation shows whether the fist turns with the gun."""
    armature = bpy.data.objects[PERSON]
    return armature.matrix_world @ armature.pose.bones[f"mixamorig:{side}Hand"].matrix


def _target(marker_name):
    """The world place of the empty that the IK of that marker aims at."""
    return bpy.data.objects[fit_drag.REACH_PREFIX + marker_name].matrix_world.translation.copy()


def _follow_constraints(bone):
    """The IK constraints that make a hand's arm follow a marker."""
    return [item for item in bone.constraints if item.type == "IK"]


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
    right_tail, left_tail = _tail("Right"), _tail("Left")
    setup = fit_drag.prepare(gun, _profile())
    assert _links(setup) == {
        (PERSON, "mixamorig:RightHand"): "Grip",
        (PERSON, "mixamorig:LeftHand"): "Support",
    }, _links(setup)
    for armature, bone, marker in setup.hands:
        constraints = _follow_constraints(bone)
        assert len(constraints) == 1, bone.name
        constraint = constraints[0]
        assert constraint.name == fit_drag.FOLLOW_PREFIX + marker.name, constraint.name
        assert constraint.chain_count == fit_drag.ARM_CHAIN, constraint.chain_count
        assert constraint.target is not None, bone.name
        assert constraint.target.name == fit_drag.REACH_PREFIX + marker.name, constraint.target.name
    # Linking changes nothing where the hands are: they keep the place the stage put them in.
    assert (_head("Right") - right_before).length < 1e-6, "the right hand jumped"
    assert (_head("Left") - left_before).length < 1e-6, "the left hand jumped"
    assert (_tail("Right") - right_tail).length < 1e-6, "the right hand jumped"
    assert (_tail("Left") - left_tail).length < 1e-6, "the left hand jumped"

    moved = Vector((0.2, 0.0, 0.0))
    gun.location = gun.location + moved
    bpy.context.view_layer.update()
    # The arms bend, and the hand tails stay on their targets, which moved with the gun.
    assert (_tail("Right") - (right_tail + moved)).length < 1e-4, "the right hand did not follow the gun"
    assert (_tail("Left") - (left_tail + moved)).length < 1e-4, "the left hand did not follow the gun"
    assert (_head("Right") - right_before).length > 0.02, "the right arm did not bend"
    assert (_head("Left") - left_before).length > 0.02, "the left arm did not bend"
    finger = _head("Right", "HandIndex1")
    assert (finger - (right_tail + moved)).length < 1e-4, "the fingers left the hand"

    # A drag of the Grip marker alone bends the arm that holds the gun there, and only that one.
    right_after, left_after = _tail("Right"), _tail("Left")
    grip = bpy.data.objects["Grip"]
    grip.matrix_world = Matrix.Translation((0.0, 0.0, 0.2)) @ grip.matrix_world
    bpy.context.view_layer.update()
    assert (_tail("Right") - (right_after + Vector((0.0, 0.0, 0.2)))).length < 1e-4, "the hand left the Grip marker"
    assert (_tail("Left") - left_after).length < 1e-5, "the other hand moved with a marker it does not hold"


def test_the_fists_turn_with_the_gun():
    gun = _stage()
    fit_drag.prepare(gun, _profile())
    gun_before = gun.matrix_world.copy()
    fists_before = {"Right": _matrix("Right"), "Left": _matrix("Left")}
    gun.matrix_basis = gun.matrix_basis @ Matrix.Rotation(math.radians(20), 4, "Z")
    bpy.context.view_layer.update()
    gun_delta = gun.matrix_world.to_quaternion() @ gun_before.to_quaternion().inverted()
    for side, before in fists_before.items():
        hand_delta = _matrix(side).to_quaternion() @ before.to_quaternion().inverted()
        angle = gun_delta.rotation_difference(hand_delta).angle
        assert math.degrees(min(angle, 2 * math.pi - angle)) < 0.5, f"the {side} fist did not turn with the gun"
    assert (_tail("Right") - _target("Grip")).length < 1e-4, "the right hand left the Grip"
    assert (_tail("Left") - _target("Support")).length < 1e-4, "the left hand left the Support"


def test_a_hand_out_of_reach_is_left_alone():
    gun = _stage(left_hand_far=True)
    setup = fit_drag.prepare(gun, _profile())
    assert list(_links(setup)) == [(PERSON, "mixamorig:RightHand")], _links(setup)
    assert not _follow_constraints(_bone("Hand", "Left")), "a far hand must not follow a marker"


def test_the_nearer_hand_takes_the_only_marker():
    # A one-handed gun: the Grip sits between the hands, nearer the right one, which holds a pistol's grip.
    gun = _stage(grip_at=Vector((0.02, 0.45, 1.05)), support=False)
    setup = fit_drag.prepare(gun, _profile())
    assert _links(setup) == {(PERSON, "mixamorig:RightHand"): "Grip"}, _links(setup)
    assert not _follow_constraints(_bone("Hand", "Left")), "the farther left hand took the marker"


def test_without_a_fit_person_the_rig_at_the_gun_is_taken():
    gun = _stage()
    del gun["fit_person"]
    setup = fit_drag.prepare(gun, _profile())
    assert _links(setup) == {
        (PERSON, "mixamorig:RightHand"): "Grip",
        (PERSON, "mixamorig:LeftHand"): "Support",
    }, _links(setup)


def test_only_the_gun_persons_hands_follow():
    gun = _stage()
    _other_person(Vector((0.21, 0.46, 1.05)))  # another person's hand, 1 cm from Grip
    setup = fit_drag.prepare(gun, _profile())
    assert _links(setup) == {
        (PERSON, "mixamorig:RightHand"): "Grip",
        (PERSON, "mixamorig:LeftHand"): "Support",
    }, _links(setup)
    other = bpy.data.objects["person_beta"].pose.bones["mixamorig:RightHand"]
    assert not other.constraints, "a hand of another person took a marker"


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
    targets = [obj for obj in bpy.context.scene.objects if obj.name.startswith(fit_drag.REACH_PREFIX)]
    assert len(targets) == 2, [obj.name for obj in targets]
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
