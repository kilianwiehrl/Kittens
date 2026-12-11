# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-19: the model check opens, saves and compares every model of a profile.

Four self-made models fill the shapes a profile has: a crate (material and a ``Muzzle`` empty) and a rigged box
(two bones, one action and a fake-user leftover action) have an editable ``.blend`` source and a game ``.glb``; a
blob has a material and an animated shape key; a figure adds an animation-only clip
(``fig_run``, no mesh of its own, KIT-22) that is checked against its base model. Together they exercise every
row the check writes. The tests run the check in this Blender, not through ``check.ps1``, so no second Blender is
started.
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

CHECK_DIR = helpers.REPO_ROOT / "check"
sys.path.insert(0, str(CHECK_DIR))

compare = importlib.import_module("compare")
godot_import = importlib.import_module("godot_import")
run_check = importlib.import_module("run_check")
profiles_module = importlib.import_module("kittens.core.profiles")
settings_module = importlib.import_module("kittens.core.settings")

MODEL_FOLDER = "game/modules/test/models"
SOURCE_FOLDER = "tools/models/blend"
SOURCED_CHECKS = {
    "game.size",
    "game.markers",
    "game.bones",
    "saved blend.size",
    "saved blend.vertices",
    "saved blend.triangles",
    "saved blend.materials",
    "saved blend.markers",
    "saved blend.bones",
    "saved blend.actions",
    "saved glb.size",
    "saved glb.surface vertices",
    "saved glb.triangles",
    "saved glb.materials",
    "saved glb.markers",
    "saved glb.bones",
    "saved glb.animations",
}
NO_SOURCE_CHECKS = {name for name in SOURCED_CHECKS if not name.startswith("game.")}
CLIP_CHECKS = NO_SOURCE_CHECKS | {"base.bones", "base.animation bones"}


def _profile(root: Path):
    return profiles_module.Profile(
        id="test_game",
        name="Test Game",
        root=root,
        model_folders=["game/modules/*/models/*"],
        source_rules=[{"kinds": [], "folder": "tools/models/blend/{name}.blend"}],
        base_rules=[{"kinds": [], "suffixes": ["_run"]}],
    )


def _settings(root: Path):
    return settings_module.Settings(game_project=str(root))


def _fresh():
    bpy.ops.wm.read_homefile(use_empty=True)


def _export(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    result = bpy.ops.export_scene.gltf(
        filepath=str(path),
        export_format="GLB",
        use_selection=False,
        use_visible=True,
        export_yup=True,
        export_apply=True,
    )
    assert "FINISHED" in result, result


def _make_crate(root: Path):
    """A 1 m x 1 m x 2 m box with a material and a ``Muzzle`` empty 0.5 m along +X."""
    _fresh()
    bpy.ops.mesh.primitive_cube_add(size=1)
    body = bpy.context.object
    body.name = "Crate"
    body.scale = (1, 1, 2)
    material = bpy.data.materials.new("CratePaint")
    body.data.materials.append(material)
    bpy.ops.object.empty_add(type="PLAIN_AXES")
    muzzle = bpy.context.object
    muzzle.name = "Muzzle"
    muzzle.parent = body
    muzzle.location = (0.5, 0, 0)
    bpy.context.view_layer.update()

    source = root / SOURCE_FOLDER / "crate.blend"
    source.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    _export(root / MODEL_FOLDER / "props" / "crate.glb")


def _make_rigged(root: Path):
    """A box with two bones and one keyed action, plus a fake-user action whose target is gone."""
    _fresh()
    bpy.ops.mesh.primitive_cube_add(size=1)
    body = bpy.context.object
    body.name = "RigBody"
    bpy.ops.object.armature_add(enter_editmode=True, location=(0, 0, 0))
    rig = bpy.context.object
    rig.name = "Rig"
    edit_bones = rig.data.edit_bones
    root_bone = edit_bones[0]
    root_bone.name = "Root"
    root_bone.head = (0, 0, 0)
    root_bone.tail = (0, 0, 1)
    spine = edit_bones.new("Spine")
    spine.head = (0, 0, 1)
    spine.tail = (0, 0, 2)
    spine.parent = root_bone
    bpy.ops.object.mode_set(mode="OBJECT")

    body.parent = rig
    modifier = body.modifiers.new("Armature", "ARMATURE")
    modifier.object = rig
    group = body.vertex_groups.new(name="Root")
    group.add(range(len(body.data.vertices)), 1.0, "REPLACE")

    rig.animation_data_create()
    action = bpy.data.actions.new("Idle")
    rig.animation_data.action = action
    pose = rig.pose.bones["Root"]
    pose.rotation_mode = "QUATERNION"
    pose.keyframe_insert("rotation_quaternion", frame=1)
    pose.rotation_quaternion = (0.9238795, 0.3826834, 0.0, 0.0)  # 45 degrees around X at frame 10
    pose.keyframe_insert("rotation_quaternion", frame=10)

    # A leftover action with a fake user and a slot that names a deleted object must not count as an animation.
    bpy.ops.mesh.primitive_cube_add(size=0.1)
    dummy = bpy.context.object
    dummy.name = "Dummy"
    dummy.animation_data_create()
    orphan = bpy.data.actions.new("Orphan")
    dummy.animation_data.action = orphan
    dummy.keyframe_insert("location", frame=1)
    dummy.location = (1, 0, 0)
    dummy.keyframe_insert("location", frame=10)
    orphan.use_fake_user = True
    bpy.data.objects.remove(dummy, do_unlink=True)

    bpy.context.scene.frame_set(1)
    bpy.context.view_layer.update()

    source = root / SOURCE_FOLDER / "rigged.blend"
    source.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    _export(root / MODEL_FOLDER / "people" / "rigged.glb")


def _make_blob(root: Path):
    """A model with a material and an animated shape key, and its own ``.blend`` source."""
    _fresh()
    bpy.ops.mesh.primitive_cube_add(size=1)
    body = bpy.context.object
    body.name = "Blob"
    material = bpy.data.materials.new("BlobPaint")
    body.data.materials.append(material)
    body.shape_key_add(name="Basis", from_mix=False)
    bulge = body.shape_key_add(name="Bulge", from_mix=False)
    for vertex in bulge.data:
        vertex.co *= 1.2
    bulge.value = 0.0
    bulge.keyframe_insert("value", frame=1)
    bulge.value = 1.0
    bulge.keyframe_insert("value", frame=10)
    bpy.context.scene.frame_set(1)
    source = root / SOURCE_FOLDER / "blob.blend"
    source.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    _export(root / MODEL_FOLDER / "props" / "blob.glb")


def _two_bone_rig():
    """An armature with the two bones every self-made rig here has, keyed on ``Root``."""
    bpy.ops.object.armature_add(enter_editmode=True, location=(0, 0, 0))
    rig = bpy.context.object
    rig.name = "Rig"
    edit_bones = rig.data.edit_bones
    root_bone = edit_bones[0]
    root_bone.name = "Root"
    root_bone.head = (0, 0, 0)
    root_bone.tail = (0, 0, 1)
    spine = edit_bones.new("Spine")
    spine.head = (0, 0, 1)
    spine.tail = (0, 0, 2)
    spine.parent = root_bone
    bpy.ops.object.mode_set(mode="OBJECT")

    rig.animation_data_create()
    rig.animation_data.action = bpy.data.actions.new("Idle")
    pose = rig.pose.bones["Root"]
    pose.rotation_mode = "QUATERNION"
    pose.keyframe_insert("rotation_quaternion", frame=1)
    pose.rotation_quaternion = (0.9238795, 0.3826834, 0.0, 0.0)  # 45 degrees around X at frame 10
    pose.keyframe_insert("rotation_quaternion", frame=10)
    bpy.context.scene.frame_set(1)
    bpy.context.view_layer.update()
    return rig


def _make_clip(root: Path):
    """A rigged base model with its source, and an animation-only clip of it: rig and one action, no mesh."""
    _fresh()
    _two_bone_rig()
    source = root / SOURCE_FOLDER / "fig.blend"
    source.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    _export(root / MODEL_FOLDER / "people" / "fig.glb")

    _fresh()
    _two_bone_rig()
    _export(root / MODEL_FOLDER / "people" / "fig_run.glb")


def _game(name: str):
    """Make a throw-away game project with the self-made models."""
    root = helpers.temp_dir() / name
    _make_crate(root)
    _make_rigged(root)
    _make_blob(root)
    _make_clip(root)
    return root, _profile(root), _settings(root)


def _run(name: str, root: Path, profile, local, **options):
    return run_check.run_check(
        settings=local,
        profile=profile,
        temp_dir=helpers.temp_dir() / f"{name}_check",
        results_path=helpers.temp_dir() / f"{name}_results.json",
        log=lambda *args, **kwargs: None,
        **options,
    )


def _checks_for(run, model: str) -> set[str]:
    return {row.check for row in run.results if row.model == model}


def _failure_set(run) -> set[tuple[str, str]]:
    return {(row.model, row.check) for row in run.failures}


def _failure_text(run) -> list[tuple[str, str, str, str]]:
    return [(row.model, row.check, row.expected, row.found) for row in run.failures]


def _snapshot(root: Path) -> dict[str, tuple[int, int]]:
    return {
        path.relative_to(root).as_posix(): (path.stat().st_size, path.stat().st_mtime_ns)
        for path in root.rglob("*")
        if path.is_file()
    }


def test_the_self_made_models_pass():
    root, profile, local = _game("all_models")
    run = _run("all_models", root, profile, local)

    assert set(run.models) == {
        "test/people/fig",
        "test/people/fig_run",
        "test/people/rigged",
        "test/props/blob",
        "test/props/crate",
    }, run.models
    assert not run.failures, _failure_text(run)
    assert run.exit_code == 0
    assert all(row.expected and row.found for row in run.results)

    # Every required comparison must be there: a removed row would otherwise leave the run green.
    assert _checks_for(run, "test/props/crate") == SOURCED_CHECKS
    assert _checks_for(run, "test/people/rigged") == SOURCED_CHECKS
    assert _checks_for(run, "test/people/fig") == SOURCED_CHECKS
    assert _checks_for(run, "test/props/blob") == SOURCED_CHECKS
    assert _checks_for(run, "test/people/fig_run") == CLIP_CHECKS

    # The rigged source keeps its fake-user leftover action in the .blend but the .glb must have one animation.
    rigged_actions = next(
        row for row in run.results if row.model == "test/people/rigged" and row.check == "saved blend.actions"
    )
    assert (rigged_actions.expected, rigged_actions.found) == ("2", "2"), rigged_actions
    for model in ("test/people/rigged", "test/props/blob"):
        animations = [
            row for row in run.results if row.model == model and row.check == "saved glb.animations"
        ]
        assert animations and (animations[0].expected, animations[0].found) == ("1", "1"), animations


def _break_clip_rig(path: Path):
    """Rename a bone in a clip and export it back: a clip built from a different rig."""
    _fresh()
    bpy.ops.import_scene.gltf(filepath=str(path))
    rig = next(obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE")
    rig.data.bones["Spine"].name = "Spine2"
    bpy.context.view_layer.update()
    _export(path)


def _drop_clip_animation(path: Path):
    """Export a clip without its animation: an animation-only file with nothing to drive the rig."""
    _fresh()
    bpy.ops.import_scene.gltf(filepath=str(path))
    for obj in bpy.context.scene.objects:
        if obj.type == "ARMATURE":
            obj.animation_data_clear()
    for action in list(bpy.data.actions):
        bpy.data.actions.remove(action)
    _export(path)


def _scale_game_model(path: Path, factor: float):
    """Import a ``.glb``, scale its roots and export it back - a deliberately broken copy."""
    _fresh()
    bpy.ops.import_scene.gltf(filepath=str(path))
    for obj in bpy.context.scene.objects:
        if obj.parent is None:
            obj.scale = [value * factor for value in obj.scale]
    _export(path)


def _scale_saved_blend(path: Path, factor: float):
    """Open a saved ``.blend``, scale its roots and save it back - a deliberately broken copy."""
    bpy.ops.wm.open_mainfile(filepath=str(path))
    for obj in bpy.context.scene.objects:
        if obj.parent is None:
            obj.scale = [value * factor for value in obj.scale]
    bpy.ops.wm.save_as_mainfile(filepath=str(path))


def test_a_scaled_game_copy_fails():
    root, profile, local = _game("scaled_copy")
    _scale_game_model(root / MODEL_FOLDER / "props" / "crate.glb", 1.05)
    run = _run("scaled_copy", root, profile, local)

    assert _failure_set(run) == {("test/props/crate", "game.size")}, _failure_text(run)
    assert run.exit_code == 1


def test_a_clip_is_compared_with_its_base_model():
    root, profile, local = _game("clip_base")
    run = _run("clip_base", root, profile, local)

    assert not run.failures, _failure_text(run)
    clip_rows = [row for row in run.results if row.model == "test/people/fig_run"]
    assert {row.check for row in clip_rows} == CLIP_CHECKS, sorted(row.check for row in clip_rows)
    assert not [row for row in clip_rows if row.check.startswith("game.")], "a clip has no game.* rows"
    bones = next(row for row in clip_rows if row.check == "base.bones")
    assert (bones.expected, bones.found) == ("2 bones", "2 bones"), bones
    animated = next(row for row in clip_rows if row.check == "base.animation bones")
    assert (animated.expected, animated.found) == ("1 bone", "2 bones"), animated
    assert animated.passed, "an export may key more bones than the base's action does"


def test_a_model_with_no_source_and_no_base_is_a_difference():
    root, profile, local = _game("no_reference")
    lonely = root / MODEL_FOLDER / "props" / "lonely.glb"
    lonely.write_bytes((root / MODEL_FOLDER / "props" / "blob.glb").read_bytes())  # no source, no base

    run = _run("no_reference", root, profile, local)

    assert _failure_set(run) == {("test/props/lonely", "base.source")}, _failure_text(run)
    assert _checks_for(run, "test/props/lonely") == NO_SOURCE_CHECKS | {"base.source"}
    assert run.exit_code == 1
    row = next(result for result in run.failures if result.model == "test/props/lonely")
    assert (row.expected, row.found) == (
        "a .blend source or a base model",
        "none - the model is compared only with its own copy",
    ), row


def test_a_clip_from_a_different_rig_fails():
    root, profile, local = _game("clip_rig")
    _break_clip_rig(root / MODEL_FOLDER / "people" / "fig_run.glb")
    run = _run("clip_rig", root, profile, local)

    assert _failure_set(run) == {("test/people/fig_run", "base.bones")}, _failure_text(run)
    assert run.exit_code == 1


def test_a_clip_without_its_animation_fails():
    root, profile, local = _game("clip_no_animation")
    _drop_clip_animation(root / MODEL_FOLDER / "people" / "fig_run.glb")
    run = _run("clip_no_animation", root, profile, local)

    assert ("test/people/fig_run", "base.animation bones") in _failure_set(run), _failure_text(run)
    assert ("test/people/fig_run", "base.bones") not in _failure_set(run), _failure_text(run)
    row = next(result for result in run.failures if result.check == "base.animation bones")
    assert (row.expected, row.found) == ("1 bone", "0 bones"), row
    assert run.exit_code == 1


def test_a_changed_saved_blend_fails():
    root, profile, local = _game("changed_saved_blend")
    original_save = run_check.save_model.save_model

    def broken_save(*args, **kwargs):
        result = original_save(*args, **kwargs)
        name = args[1] if len(args) > 1 else kwargs.get("name", "")
        if name == "crate":
            _scale_saved_blend(result.blend_path, 1.05)
        return result

    run_check.save_model.save_model = broken_save
    try:
        run = _run("changed_saved_blend", root, profile, local)
    finally:
        run_check.save_model.save_model = original_save

    assert _failure_set(run) == {("test/props/crate", "saved blend.size")}, _failure_text(run)
    assert run.exit_code == 1


def test_a_changed_saved_glb_fails():
    root, profile, local = _game("changed_saved_glb")
    original_save = run_check.save_model.save_model

    def broken_save(*args, **kwargs):
        result = original_save(*args, **kwargs)
        name = args[1] if len(args) > 1 else kwargs.get("name", "")
        if name == "crate":
            _scale_game_model(result.glb_path, 1.05)
        return result

    run_check.save_model.save_model = broken_save
    try:
        run = _run("changed_saved_glb", root, profile, local)
    finally:
        run_check.save_model.save_model = original_save

    assert _failure_set(run) == {("test/props/crate", "saved glb.size")}, _failure_text(run)
    assert run.exit_code == 1


def test_the_check_does_not_write_to_the_game_project():
    root, profile, local = _game("no_writes")
    before = _snapshot(root)
    run = _run("no_writes", root, profile, local)
    assert not run.failures, _failure_text(run)
    assert _snapshot(root) == before, "the check must only write into its temp folder"


def test_the_filter_keeps_one_model():
    root, profile, local = _game("filter")
    run = _run("filter", root, profile, local, filter="rigged")
    assert run.models == ["test/people/rigged"], run.models
    assert not run.failures, _failure_text(run)


def test_a_hidden_armature_is_not_exportable():
    _fresh()
    bpy.ops.mesh.primitive_cube_add(size=1)
    body = bpy.context.object
    body.name = "HiddenBody"
    bpy.ops.object.armature_add(enter_editmode=True, location=(0, 0, 0))
    rig = bpy.context.object
    rig.name = "HiddenRig"
    bpy.ops.object.mode_set(mode="OBJECT")
    body.parent = rig
    body.modifiers.new("Armature", "ARMATURE").object = rig
    rig.animation_data_create()
    rig.animation_data.action = bpy.data.actions.new("HiddenIdle")
    rig.keyframe_insert("location", frame=1)
    rig.location = (1, 0, 0)
    rig.keyframe_insert("location", frame=10)
    rig.hide_set(True)
    bpy.context.view_layer.update()

    measurement = compare.measure()
    assert measurement.vertices > 0, "the skinned mesh must stay visible"
    assert measurement.bones == (), measurement.bones
    assert measurement.animations == 0, measurement.animations


def _add_other_scene(source: Path):
    """Give a source a second scene with a keyed armature; the active scene stays the model."""
    bpy.ops.wm.open_mainfile(filepath=str(source))
    other = bpy.data.scenes.new("Other")
    rig = bpy.data.objects.new("OtherRig", bpy.data.armatures.new("OtherRig"))
    other.collection.objects.link(rig)
    rig.animation_data_create()
    rig.animation_data.action = bpy.data.actions.new("OtherIdle")
    rig.keyframe_insert("location", frame=1)
    rig.location = (1, 0, 0)
    rig.keyframe_insert("location", frame=10)
    bpy.ops.wm.save_as_mainfile(filepath=str(source))


def test_a_second_scene_does_not_animate_the_game_glb():
    root, profile, local = _game("other_scene")
    _add_other_scene(root / SOURCE_FOLDER / "crate.blend")
    run = _run("other_scene", root, profile, local)

    assert not run.failures, _failure_text(run)
    animations = next(
        row for row in run.results if row.model == "test/props/crate" and row.check == "saved glb.animations"
    )
    assert (animations.expected, animations.found) == ("0", "0"), animations


def test_the_godot_step_fails_when_no_godot_is_configured():
    root, profile, local = _game("godot_missing")
    run = _run("godot_missing", root, profile, local, godot=True)

    assert _failure_set(run) == {("*", "godot")}, _failure_text(run)
    assert '"godot"' in run.failures[0].found, run.failures[0]
    assert run.exit_code == 1


def test_godot_rows_are_folded_into_the_run():
    root, profile, local = _game("godot_rows")
    sentinel = compare.CheckResult(
        model="test/props/crate",
        check="godot.import",
        expected="imports without errors",
        found="sentinel failure",
        passed=False,
    )
    original = godot_import.check
    godot_import.check = lambda models, settings, work_dir: [sentinel]
    try:
        run = _run("godot_rows", root, profile, local, godot=True)
    finally:
        godot_import.check = original

    assert sentinel in run.results
    crate = next(row for row in run.model_runs if row.model == "test/props/crate")
    assert not crate.passed and crate.failures == 1, crate
    assert run.exit_code == 1


SAMPLE_GAME = helpers.REPO_ROOT / "samples" / "example_game"


def test_the_shipped_sample_game_passes_the_check():
    """KIT-65: the example profile and the sample game pass the check without a real game project."""
    profile = profiles_module.load("example")
    local = settings_module.Settings(game_project=str(SAMPLE_GAME))
    before = _snapshot(SAMPLE_GAME)
    run = _run("sample_game", SAMPLE_GAME, profile, local)

    assert set(run.models) == {
        "example/buildings/watchtower",
        "example/monsters/slime",
        "example/monsters/slime_walk",
        "example/people/worker",
        "example/weapons/training_pistol",
    }, run.models
    assert not run.failures, _failure_text(run)
    assert run.exit_code == 0
    clip_checks = {row.check for row in run.results if row.model == "example/monsters/slime_walk"}
    assert {"base.bones", "base.animation bones"} <= clip_checks, clip_checks
    assert _snapshot(SAMPLE_GAME) == before, "the check must not write into the sample game"


def test_the_check_names_the_profile_and_where_it_came_from():
    root, profile, local = _game("game_origin")
    game_file = root / profiles_module.GAME_PROFILE
    game_file.parent.mkdir(parents=True, exist_ok=True)
    game_file.write_text(
        json.dumps(
            {
                "name": "Game Own",
                "model_folders": profile.model_folders,
                "source_rules": profile.source_rules,
                "base_rules": profile.base_rules,
            }
        ),
        encoding="utf-8",
    )
    lines = []
    results = helpers.temp_dir() / "game_origin_results.json"

    def collect(*args, **kwargs):
        lines.append("".join(str(arg) for arg in args))

    run = run_check.run_check(
        settings=local,  # no profile id: the game's own file is enough
        temp_dir=helpers.temp_dir() / "game_origin_check",
        results_path=results,
        log=collect,
    )

    assert "== Profile: Game Own (from the game project)" in lines, lines
    assert not run.failures, _failure_text(run)
    document = json.loads(results.read_text(encoding="utf-8"))
    assert document["profile"]["origin"] == "from the game project"
    assert document["profile"]["file"] == str(game_file)
    assert document["profile"]["format"] == 1


if __name__ == "__main__":
    helpers.run(globals())
