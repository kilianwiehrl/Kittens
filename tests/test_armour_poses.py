# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-80: the "Poses" box – play the game's clips on the person, step through them, go back to the rest pose.

The tests build a small Mixamo-style person and a clip skeleton whose bones roll differently (as the game's clips
do), export the clip as ``.fbx`` into a stand-in game and play it. The last tests use the real St. Operators game
from ``modeler.local.json`` (its ``person_test`` and its clips) and are skipped without it.
"""

import importlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

helpers.kittens()
clips = importlib.import_module("kittens.core.clips")
profiles = importlib.import_module("kittens.core.profiles")
settings_module = importlib.import_module("kittens.core.settings")
armour_poses = importlib.import_module("kittens.tools.armour_poses")
registry = importlib.import_module("kittens.core.registry")

ARM = "mixamorig:RightArm"
FOREARM = "mixamorig:RightForeArm"
HIPS = "mixamorig:Hips"
CLIP_FOLDER = "game/clips"
REAL_CLIPS = ("run", "aim", "reload")
REAL_PERSON = "game/modules/shooter/models/people/person_test.glb"
ARM_TURN = math.radians(70)  # how far the stand-in clip turns the right arm at its last frame
HIPS_DROP = 0.3  # how far the stand-in clip's hips go down at its last frame (clip size: 2 m tall)
CLIP_FRAMES = (1, 10)


class FakeLayout:
    """Records what a draw function draws, without a Blender interface."""

    def __init__(self, record):
        self.record = record
        self.scale_y = 1.0

    def box(self):
        return FakeLayout(self.record)

    def column(self, align=False):
        return FakeLayout(self.record)

    def label(self, text="", **options):
        self.record.append(("label", text))

    def operator(self, idname, text="", **options):
        self.record.append(("operator", idname, text))
        return None  # like the panel's other stand-in layouts: no button properties


def _folder(name: str) -> Path:
    folder = helpers.temp_dir() / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _armature(name, bones, scale=1.0):
    """An armature ``name`` with ``bones`` = [(bone, head, tail, roll, parent)], linked to the scene."""
    rig = bpy.data.objects.new(name, bpy.data.armatures.new(name))
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    edit = rig.data.edit_bones
    for bone, head, tail, roll, parent in bones:
        new = edit.new(bone)
        new.head, new.tail, new.roll = head, tail, roll
        if parent:
            new.parent = edit[parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.scale = (scale, scale, scale)
    return rig


def _skeleton(height=1.0, roll=0.0):
    """Hips, spine and a right arm along +X, ``height`` m to the shoulder; every bone rolled by ``roll``."""
    return [
        (HIPS, (0, 0, 0.6 * height), (0, 0, 0.7 * height), roll, None),
        ("mixamorig:Spine", (0, 0, 0.7 * height), (0, 0, height), roll, HIPS),
        (ARM, (0.1 * height, 0, height), (0.4 * height, 0, height), roll, "mixamorig:Spine"),
        (FOREARM, (0.4 * height, 0, height), (0.7 * height, 0, height), roll, ARM),
    ]


def _person():
    """A fresh file with the stand-in person: armature ``Rig`` (1.4 m to the shoulder) and a skinned body."""
    bpy.ops.wm.read_homefile(use_empty=True)
    rig = _armature("Rig", _skeleton(1.4))
    mesh = bpy.data.meshes.new("Body")
    mesh.from_pydata([(0.2, 0, 1.4), (0.5, 0, 1.4), (0.9, 0, 1.4), (0, 0, 0.9)], [], [(0, 1, 2, 3)])
    body = bpy.data.objects.new("Body", mesh)
    bpy.context.scene.collection.objects.link(body)
    body.vertex_groups.new(name="body").add([0, 1, 2, 3], 1.0, "REPLACE")
    body.parent = rig
    body.modifiers.new("Armature", "ARMATURE").object = rig
    return rig


def _own_action(rig):
    """Give the person an action of its own (its spine leans), as a game person may have."""
    rig.animation_data_create()
    bone = rig.pose.bones["mixamorig:Spine"]
    bone.rotation_mode = "QUATERNION"
    for frame, angle in ((1, 0.0), (5, 0.4)):
        bone.rotation_quaternion = Matrix.Rotation(angle, 4, "X").to_quaternion()
        bone.keyframe_insert("rotation_quaternion", frame=frame)
    rig.animation_data.action.name = "own_lean"
    return rig.animation_data.action


def _keys(action):
    """Every key of ``action`` as ``(path, index, frame, value)``, for comparing before and after."""
    curves = []
    for layer in getattr(action, "layers", ()):
        for strip in layer.strips:
            for bag in strip.channelbags:
                curves.extend(bag.fcurves)
    return sorted(
        (curve.data_path, curve.array_index, round(point.co[0], 4), round(point.co[1], 6))
        for curve in curves
        for point in curve.keyframe_points
    )


def _clip_file(game: Path, name: str) -> Path:
    """Export a clip ``name``.fbx into ``game``: a 2 m skeleton rolled 90°, half size, arm turning, hips dropping.

    The clip skeleton is added to the open file only for the export and removed again with its action; the scene's
    frame range is set to the clip's while it is baked and put back afterwards.
    """
    folder = game / CLIP_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.fbx"
    scene = bpy.context.scene
    view_layer = bpy.context.view_layer
    kept = scene.frame_start, scene.frame_end, scene.frame_current, view_layer.objects.active
    selected = [obj for obj in view_layer.objects if obj.select_get()]
    actions = set(bpy.data.actions)
    source = _armature("ClipRig", _skeleton(2.0, roll=math.radians(90)), scale=0.5)
    try:
        source.animation_data_create()
        arm, hips = source.pose.bones[ARM], source.pose.bones[HIPS]
        arm.rotation_mode = hips.rotation_mode = "QUATERNION"
        for frame, share in zip(CLIP_FRAMES, (0.0, 1.0)):
            arm.rotation_quaternion = Matrix.Rotation(ARM_TURN * share, 4, "Y").to_quaternion()
            arm.keyframe_insert("rotation_quaternion", frame=frame)
            hips.location = (0.0, -HIPS_DROP * share * 2, 0.0)  # bone-local y runs along the hips bone (up)
            hips.keyframe_insert("location", frame=frame)
        scene.frame_start, scene.frame_end = CLIP_FRAMES
        for obj in view_layer.objects:
            obj.select_set(obj is source)
        bpy.ops.export_scene.fbx(
            filepath=str(path), use_selection=True, object_types={"ARMATURE"}, add_leaf_bones=False,
            bake_anim=True, bake_anim_use_all_actions=False, bake_anim_use_nla_strips=False,
        )
    finally:
        data = source.data
        bpy.data.objects.remove(source)
        bpy.data.armatures.remove(data)
        for action in [action for action in bpy.data.actions if action not in actions]:
            bpy.data.actions.remove(action)
        scene.frame_start, scene.frame_end = kept[0], kept[1]
        scene.frame_set(kept[2])
        for obj in view_layer.objects:
            obj.select_set(obj in selected)
        view_layer.objects.active = kept[3]
    return path


def _stand_in(name="game", clip_names=("run", "aim")):
    """A stand-in game with clip files and a profile that names them (plus a skipped model file)."""
    game = _folder(name)
    for clip in clip_names:
        _clip_file(game, clip)
    (game / CLIP_FOLDER / "ybot.fbx").write_bytes((game / CLIP_FOLDER / f"{clip_names[0]}.fbx").read_bytes())
    (game / CLIP_FOLDER / "notes.txt").write_text("not a clip", encoding="utf-8")
    profile_dir = _folder(f"{name}_profiles") / "stand_in"
    profile_dir.mkdir(exist_ok=True)
    (profile_dir / "profile.json").write_text(
        json.dumps(
            {
                "name": "Stand-in",
                "model_folders": ["game/models/*"],
                "clips": {"files": f"{CLIP_FOLDER}/*.fbx", "skip": ["ybot"]},
            }
        ),
        encoding="utf-8",
    )
    return game, profiles.load("stand_in", profile_dir.parent)


def _world_turn(rig, bone):
    """How far ``bone`` of ``rig`` is turned away from its rest pose now, in world space."""
    posed = (rig.matrix_world @ rig.pose.bones[bone].matrix).to_3x3().normalized().to_quaternion()
    rest = (rig.matrix_world @ rig.data.bones[bone].matrix_local).to_3x3().normalized().to_quaternion()
    return posed @ rest.inverted()


def _pose(rig):
    return {bone.name: bone.matrix.copy() for bone in rig.pose.bones}


def _changed(first, second) -> float:
    """The biggest turn (degrees) of a bone between two poses."""
    return max(math.degrees(first[name].to_quaternion().rotation_difference(second[name].to_quaternion()).angle)
               for name in first)


# --- the profile key ----------------------------------------------------------------------------------------------


def test_the_st_operators_profile_names_its_clips():
    pattern, skip = clips.source_of(profiles.load("st_operators"))
    assert pattern == "game/modules/shooter/models/soldier/*.fbx", pattern
    assert skip == ["ybot"], skip


def test_a_profile_without_the_key_says_no_clips():
    profile = profiles.load("example")
    assert clips.source_of(profile) == ("", [])
    assert clips.list_clips(profile, helpers.temp_dir()) == ([], "No clips in this profile.")
    assert clips.NO_CLIPS == "No clips in this profile."


def test_a_broken_key_is_a_message_not_an_exception():
    profile = profiles.Profile(id="x", name="Broken", root=helpers.temp_dir(), extra={"clips": {"files": "C:/x/*.fbx"}})
    found, message = clips.list_clips(profile, helpers.temp_dir())
    assert found == [] and "relative to the game project" in message, message
    profile.extra = {"clips": "game/*.fbx"}
    assert "must be an object" in clips.list_clips(profile, helpers.temp_dir())[1]
    profile.extra = {"clips": {"files": "game/*.fbx", "skip": "ybot"}}
    assert "list of file names" in clips.list_clips(profile, helpers.temp_dir())[1]


def test_the_list_holds_the_clip_files_only():
    _person()
    game, profile = _stand_in("list_game")
    found, message = clips.list_clips(profile, game)
    assert message == "", message
    assert [clip.name for clip in found] == ["aim", "run"], found  # sorted; ybot skipped, notes.txt no clip
    assert clips.list_clips(profile, None)[1].startswith("No game project"), "a missing game project is said"


# --- playing ------------------------------------------------------------------------------------------------------


def test_a_clip_moves_the_person_as_the_clip_moves():
    rig = _person()
    game, profile = _stand_in("play_game")
    objects, armatures = set(bpy.data.objects), set(bpy.data.armatures)
    played = clips.play(rig, clips.find_clip(clips.list_clips(profile, game)[0], "run"))
    scene = bpy.context.scene
    # The FBX round trip may move the frames (Blender's FBX import starts at 2); the length stays.
    start, end = played.frame_start, played.frame_end
    assert end - start == CLIP_FRAMES[1] - CLIP_FRAMES[0], (start, end)
    assert (scene.frame_start, scene.frame_end, scene.frame_current) == (start, end, start)
    assert set(bpy.data.objects) == objects and set(bpy.data.armatures) == armatures, "the clip's import stays"
    assert all(name.startswith("mixamorig:") for name in played.bones), played.bones
    assert ARM in played.bones and HIPS in played.bones, played.bones
    assert rig.animation_data.action.name == "Kittens clip: run"
    assert clips.playing(rig) == "run"

    first = _pose(rig)
    assert math.degrees(_world_turn(rig, ARM).angle) < 0.5, "frame 1 of the clip is its rest pose"
    hips_rest = (rig.matrix_world @ rig.pose.bones[HIPS].head).z
    scene.frame_set(end)
    assert _changed(first, _pose(rig)) > 60, "the pose changes between two frames"
    # The clip turns its arm 70° about the arm's own (rolled) Y axis, which is the arm's length (world X).
    turn = _world_turn(rig, ARM)
    expected = Matrix.Rotation(ARM_TURN, 3, "X").to_quaternion()
    assert math.degrees(turn.rotation_difference(expected).angle) < 1.0, (turn, expected)
    assert math.degrees(_world_turn(rig, FOREARM).rotation_difference(expected).angle) < 1.0, "the child follows"
    # The clip's hips drop 0.3 of its height; the person's drop as much of its own height.
    drop = hips_rest - (rig.matrix_world @ rig.pose.bones[HIPS].head).z
    assert abs(drop - HIPS_DROP * 1.4) < 0.01, drop


def test_step_goes_one_frame_and_wraps():
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, 10
    scene.frame_set(10)
    assert clips.step(scene, 1) == 1
    assert clips.step(scene, -1) == 10
    assert clips.step(scene, -1) == 9


def test_rest_leaves_the_rest_pose_and_the_own_actions_as_they_were():
    rig = _person()
    own = _own_action(rig)
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 3, 50
    scene.frame_set(7)
    rest = {bone.name: bone.matrix_local.copy() for bone in rig.data.bones}
    own_keys = _keys(own)
    slot = rig.animation_data.action_slot.identifier
    actions = set(bpy.data.actions)
    game, profile = _stand_in("rest_game")
    found = clips.list_clips(profile, game)[0]
    assert set(bpy.data.actions) == actions and bpy.context.scene.frame_current == 7, "the stand-in leaves no trace"

    assert not own.use_fake_user
    clips.play(rig, clips.find_clip(found, "run"))
    assert own.use_fake_user, "while the clip plays, a save must keep the unassigned own action"
    clips.play(rig, clips.find_clip(found, "aim"))  # a second clip replaces the first
    assert [a.name for a in bpy.data.actions if a.name.startswith("Kittens clip")] == ["Kittens clip: aim"]
    assert clips.rest(rig) is True

    assert {bone.name: bone.matrix_local for bone in rig.data.bones} == rest, "the rest pose is unchanged"
    assert rig.animation_data.action == own and rig.animation_data.action_slot.identifier == slot
    assert _keys(own) == own_keys, "the person's own action is unchanged"
    assert not own.use_fake_user, "its fake user is as it was"
    assert set(bpy.data.actions) <= actions, [a.name for a in bpy.data.actions]
    assert (scene.frame_start, scene.frame_end, scene.frame_current) == (3, 50, 7)
    assert clips.playing(rig) == "" and clips.STATE_PROP not in rig
    for bone in rig.pose.bones:
        if bone.name != "mixamorig:Spine":  # the own action poses the spine at frame 7
            assert bone.matrix_basis == Matrix.Identity(4), bone.name


def test_rest_without_an_own_action_leaves_none():
    rig = _person()
    game, profile = _stand_in("rest_none_game")
    clips.play(rig, clips.list_clips(profile, game)[0][0])
    clips.rest(rig)
    assert rig.animation_data.action is None
    assert all(bone.matrix_basis == Matrix.Identity(4) for bone in rig.pose.bones)
    assert clips.rest(rig) is False, "a second rest finds no clip"


def test_a_file_that_is_no_clip_is_refused():
    rig = _person()
    bad = _folder("bad_clip") / "broken.fbx"
    bad.write_text("no fbx", encoding="utf-8")
    try:
        clips.play(rig, clips.Clip("broken", bad))
    except clips.ClipsError as error:
        assert "broken" in str(error), error
    else:
        raise AssertionError("a broken file must raise ClipsError")
    assert rig.animation_data is None or rig.animation_data.action is None
    assert clips.STATE_PROP not in rig, "a refused clip leaves nothing on the person"


# --- the panel box ------------------------------------------------------------------------------------------------


def test_the_poses_box_is_a_tool():
    tools, problems = registry.discover()
    assert not [problem for problem in problems if "armour_poses" in problem], problems
    tool = next(tool for tool in tools if tool.module == "armour_poses")
    assert (tool.section, tool.name) == ("Poses", "Back to rest pose"), tool


def _with_clips(found, message=""):
    """Let the tool see ``found`` clips (instead of the ones in modeler.local.json) while a test runs."""
    armour_poses.active_clips = lambda: (found, message)


def test_the_box_lists_the_clips_and_plays_one():
    original = armour_poses.active_clips
    try:
        rig = _person()
        game, profile = _stand_in("box_game")
        _with_clips(*clips.list_clips(profile, game))
        armour_poses.register()
        record = []
        armour_poses.draw_armour_poses(FakeLayout(record))
        buttons = [entry[2] for entry in record if entry[0] == "operator" and entry[1] == armour_poses.PLAY_ID]
        assert buttons == ["aim", "run"], record

        assert bpy.ops.kittens.armour_poses_play(clip="aim") == {"FINISHED"}
        assert clips.playing(rig) == "aim"
        record = []
        armour_poses.draw_armour_poses(FakeLayout(record))
        assert ("operator", armour_poses.STEP_ID, "One frame back") in record, "frame buttons show while a clip plays"
        start = bpy.context.scene.frame_start
        assert bpy.context.scene.frame_current == start
        assert bpy.ops.kittens.armour_poses_step(frames=1) == {"FINISHED"}
        assert bpy.context.scene.frame_current == start + 1
        assert bpy.ops.kittens.armour_poses_step(frames=-1) == {"FINISHED"}
        assert bpy.context.scene.frame_current == start
        bpy.utils.register_class(armour_poses.KITTENS_OT_armour_poses_rest)
        try:
            assert bpy.ops.kittens.armour_poses_rest() == {"FINISHED"}
        finally:
            bpy.utils.unregister_class(armour_poses.KITTENS_OT_armour_poses_rest)
        assert clips.playing(rig) == ""
    finally:
        armour_poses.active_clips = original
        armour_poses.unregister()


def test_the_box_says_no_clips_in_this_profile():
    original = armour_poses.active_clips
    try:
        _person()
        _with_clips(*clips.list_clips(profiles.load("example"), helpers.temp_dir()))
        record = []
        armour_poses.draw_armour_poses(FakeLayout(record))
        assert ("label", "No clips in this profile.") in record, record
        assert not [entry for entry in record if entry[0] == "operator"], record
    finally:
        armour_poses.active_clips = original


# --- the real game ------------------------------------------------------------------------------------------------


def _real_game():
    try:
        game = settings_module.load().game_project_path
    except settings_module.SettingsError:
        return None
    return game if game is not None and (game / REAL_PERSON).is_file() else None


def _real_person(game):
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(game / REAL_PERSON))
    return next(obj for obj in bpy.data.objects if obj.type == "ARMATURE")


def test_run_aim_and_reload_move_person_test():
    """Game-dependent: the game's clips on the game's person_test – the pose changes between two frames."""
    game = _real_game()
    if game is None:
        helpers.skip("no St. Operators game project with person_test in modeler.local.json")
    found, message = clips.list_clips(profiles.load("st_operators"), game)
    assert not message, message
    rig = _real_person(game)
    scene = bpy.context.scene
    for name in REAL_CLIPS:
        clip = clips.find_clip(found, name)
        assert clip is not None, f"the game has no '{name}' clip: {[c.name for c in found]}"
        played = clips.play(rig, clip)
        assert all(bone.startswith("mixamorig:") for bone in played.bones), played.bones
        assert len(played.bones) >= 50, f"{name}: only {len(played.bones)} bones match"
        first = _pose(rig)
        scene.frame_set((played.frame_start + played.frame_end) // 2)
        assert _changed(first, _pose(rig)) > 1.0, f"{name}: the pose does not change between two frames"
    clips.rest(rig)
    assert rig.animation_data is None or rig.animation_data.action is None


def test_crouch_moves_person_test():
    """Game-dependent: the crouch clip, once the game has one (St. Operators has none so far)."""
    game = _real_game()
    if game is None:
        helpers.skip("no St. Operators game project with person_test in modeler.local.json")
    found, _message = clips.list_clips(profiles.load("st_operators"), game)
    clip = next((clip for clip in found if "crouch" in clip.name.casefold()), None)
    if clip is None:
        helpers.skip(f"the game has no crouch clip yet (clips: {', '.join(c.name for c in found)})")
    rig = _real_person(game)
    played = clips.play(rig, clip)
    first = _pose(rig)
    bpy.context.scene.frame_set(played.frame_end)
    assert _changed(first, _pose(rig)) > 1.0, "crouch: the pose does not change"


if __name__ == "__main__":
    helpers.run(globals())
