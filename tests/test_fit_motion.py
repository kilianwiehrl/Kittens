# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-33: "Show walking / reloading" sends the current, unsaved gun fit to the ``fit_motion`` hook.

The preview itself is tested with a stand-in game (a temp folder with two gun models, its own profile and a tiny
``fit_motion`` hook). The hook runs in this Blender, records what the tool sent and writes one stand-in picture, so
nothing depends on the real game or on another Blender. A hook that fails for one gun shows that a failure is
reported and the unsaved fit stays. The panel test uses the shipped sample game and the ``example`` profile, the same
way ``test_fit_stage.py`` does.

The last tests use the shipped **St. Operators** profile and its own hook with a stand-in game script, so the hook's
arguments for a fit copy (``--stage``, ``--gun``, ``--clips``) are checked without the real game.
"""

import contextlib
import importlib
import json
import os
import shutil
import sys
import textwrap
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

helpers.kittens()
fit_drag = importlib.import_module("kittens.tools.fit_drag")
fit_motion = importlib.import_module("kittens.tools.fit_motion")
hooks = importlib.import_module("kittens.core.hooks")
panel = importlib.import_module("kittens.ui.panel")
profiles_module = importlib.import_module("kittens.core.profiles")
registry = importlib.import_module("kittens.core.registry")
settings_module = importlib.import_module("kittens.core.settings")

SAMPLE_GAME = helpers.REPO_ROOT / "samples" / "example_game"
PISTOL = "game/example/models/weapons/training_pistol.glb"
CUBE = Path(__file__).resolve().parent / "data" / "cube.glb"
STAGE_NAME = "guns_fit.blend"
GUN_MOVED = (5.0, 0.5, 1.4)  # where the tests move it without saving

# A stand-in game's fit_motion hook: records the request, writes one picture, and fails for the gun "beta".
# A stand-in game's tools/models/fit_motion.py: records its arguments and writes one picture (KIT-33 hook tests).
GAME_SCRIPT = '''
import json
import os
import sys

argv = sys.argv[sys.argv.index("--") + 1:]
out = argv[argv.index("--out") + 1]
os.makedirs(out, exist_ok=True)
with open(os.path.join(out, "args.json"), "w", encoding="utf-8") as file:
    json.dump(argv, file)
with open(os.path.join(out, "motion_fit.png"), "wb") as file:
    file.write(b"png")
'''

# A stand-in game's fit_motion hook: records the request, writes one picture, and fails for the gun "beta".
MOTION_HOOK = '''
import json
import os


def fit_motion(request):
    if "beta" in request.target:  # a hook that fails for one gun
        raise ValueError("boom")
    record = {
        "target": request.target,
        "save": request.save,
        "options": {key: str(value) for key, value in request.options.items()},
    }
    with open(os.path.join(str(request.out_dir), "record.json"), "w", encoding="utf-8") as file:
        json.dump(record, file)
    picture = os.path.join(str(request.out_dir), "motion_fit.png")
    with open(picture, "wb") as file:
        file.write(b"png")
    return request.done("one picture", [picture])
'''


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


def _folder(name: str) -> Path:
    folder = helpers.temp_dir() / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _sample(name: str) -> Path:
    """A copy of the shipped sample game in the test's temp folder."""
    root = helpers.temp_dir() / name
    shutil.copytree(SAMPLE_GAME, root)
    return root


@contextlib.contextmanager
def _active_settings(game, profile=""):
    """Point the add-on's settings lookup at a temp file (the panel and the operator read it themselves)."""
    path = helpers.temp_dir() / "fit_settings.json"
    path.write_text(json.dumps({"game_project": str(game), "profile": profile}), encoding="utf-8")
    old = os.environ.get(settings_module.ENV_VAR)
    os.environ[settings_module.ENV_VAR] = str(path)
    try:
        yield path
    finally:
        if old is None:
            os.environ.pop(settings_module.ENV_VAR, None)
        else:
            os.environ[settings_module.ENV_VAR] = old


@contextlib.contextmanager
def _allow_game_hooks():
    """KIT-64: a game's own hooks run only when the user allowed the game; a test has no add-on preference."""
    original = profiles_module.game_hooks_allowed
    profiles_module.game_hooks_allowed = lambda *_args, **_kwargs: True
    try:
        yield
    finally:
        profiles_module.game_hooks_allowed = original


def _recorder(opened: list):
    """An opener that records the path it would open, instead of starting the computer's picture viewer."""

    def open(path):
        opened.append(Path(path))
        return True

    return open


def _stamp(path: Path) -> tuple:
    """A file's size and time, to prove it was not written."""
    return (path.stat().st_size, path.stat().st_mtime_ns)


def _snapshot(folder: Path) -> dict:
    """Every file under ``folder`` with its size and time, to prove nothing in the game was written.

    Python's own bytecode cache is left out: importing the hook file writes it, and it says nothing about the game.
    """
    return {
        str(path.relative_to(folder)): _stamp(path)
        for path in folder.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def _small_stage(path: Path) -> None:
    """A stand-in fitting stage like the game's: two guns, each with a person, a body and a label, and a loose cube."""
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    for index, name in enumerate(("alpha", "beta")):
        gun = bpy.data.objects.new(f"gun_{name}", None)
        gun.empty_display_size = 0.2
        gun.location = (index * 1.3, 0.0, 1.2)
        gun["fit_gun"] = name
        gun["fit_person"] = f"person_{name}"
        scene.collection.objects.link(gun)
        person = bpy.data.objects.new(f"person_{name}", None)
        person.location = (index * 1.3, 0.0, 0.0)
        person.hide_select = True
        scene.collection.objects.link(person)
        bpy.ops.mesh.primitive_cube_add(size=1.8, location=(index * 1.3, 0.0, 0.9))
        body = bpy.context.object
        body.name = f"body_{name}"
        body.parent = person
        body.matrix_parent_inverse = person.matrix_world.inverted()
        label = bpy.data.objects.new(f"label_{name}", None)
        label.location = (index * 1.3, 0.0, 2.0)
        scene.collection.objects.link(label)
    loose = bpy.data.objects.new("loose", None)
    scene.collection.objects.link(loose)
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True)


def _stand_in_game(name: str) -> Path:
    """A temp game with two gun models, one other model, its own profile and the MOTION_HOOK."""
    game = _folder(name)
    weapons = game / "models" / "weapons"
    weapons.mkdir(parents=True)
    for gun in ("alpha", "beta"):
        shutil.copyfile(SAMPLE_GAME / PISTOL, weapons / f"{gun}.glb")
    people = game / "models" / "people"
    people.mkdir(parents=True)
    shutil.copyfile(CUBE, people / "worker.glb")
    (game / "hooks.py").write_text(textwrap.dedent(MOTION_HOOK), encoding="utf-8")
    profile_folder = game / "kittens"
    profile_folder.mkdir()
    (profile_folder / profiles_module.PROFILE_FILE).write_text(
        json.dumps(
            {
                "name": "Motion Stand-in",
                "model_folders": ["models/*"],
                "markers": {"muzzle": "Muzzle", "grip": "Grip"},
                "hooks": {"fit_motion": "hooks.py"},
            }
        ),
        encoding="utf-8",
    )
    return game


def _game_with_motion_script(name: str) -> Path:
    """A temp game whose ``tools/models/fit_motion.py`` records its arguments and writes one picture."""
    game = _folder(name)
    scripts = game / "tools" / "models"
    scripts.mkdir(parents=True)
    (scripts / "fit_motion.py").write_text(textwrap.dedent(GAME_SCRIPT), encoding="utf-8")
    return game


def _recorded(out: Path) -> list:
    """The arguments the stand-in game script got."""
    return json.loads((out / "args.json").read_text(encoding="utf-8"))


def _after(arguments: list, option: str):
    """The value after ``option`` in a stand-in script's arguments, or None."""
    return arguments[arguments.index(option) + 1] if option in arguments else None


def _gun_location_in(blend: Path, object_name: str) -> Vector:
    """The local place of an object inside a ``.blend``, read without opening the file."""
    with bpy.data.libraries.load(str(blend), link=False) as (data_from, data_to):
        assert object_name in data_from.objects, (object_name, list(data_from.objects))
        data_to.objects = [object_name]
    obj = data_to.objects[0]
    try:
        return obj.location.copy()
    finally:
        bpy.data.objects.remove(obj, do_unlink=True)


def _hand_on_alpha(scene):
    """A Mixamo-like right arm whose hand follows a Grip marker on gun alpha, linked as Drag into place links it."""
    gun = scene.objects["gun_alpha"]
    grip = bpy.data.objects.new("Grip", None)
    scene.collection.objects.link(grip)
    grip.parent = gun
    armature = bpy.data.armatures.new("rig_alpha")
    rig = bpy.data.objects.new("rig_alpha", armature)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    bones = armature.edit_bones
    upper = bones.new("mixamorig:RightArm")
    upper.head, upper.tail = gun.location + Vector((-0.45, 0.0, 0.25)), gun.location + Vector((-0.25, 0.0, 0.05))
    fore = bones.new("mixamorig:RightForeArm")
    fore.head, fore.tail = upper.tail, gun.location + Vector((-0.08, 0.0, 0.0))
    fore.parent, fore.use_connect = upper, True
    hand = bones.new("mixamorig:RightHand")
    hand.head, hand.tail = fore.tail, gun.location
    hand.parent, hand.use_connect = fore, True
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()
    return fit_drag.link_hand(scene, rig, rig.pose.bones["mixamorig:RightHand"], grip)


def _hide_beta(scene) -> None:
    """Hide the stage's second gun, so the only visible gun is alpha (as the stage hides the guns not chosen)."""
    beta = scene.objects["gun_beta"]
    beta.hide_set(True)
    beta.hide_viewport = True


def test_the_panel_shows_the_button_in_the_fit_in_hands_section():
    game = _sample("motion_panel")
    with _active_settings(game, "example"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            tools = registry.sections()["Fit in hands"]
            # The section holds a tool per sub-task; this test owns the motion preview.
            assert "Show walking / reloading" in [tool.name for tool in tools], tools
            record = []
            panel.draw_sections(FakeLayout(record), {"Fit in hands": tools})
            assert ("box",) in record and ("label", "Fit in hands") in record, record
            assert ("operator", fit_motion.BL_IDNAME, "Show walking / reloading") in record, record
            shown = " ".join(item[1] for item in record if item[0] == "label")
            assert "walking and reloading" in shown and "Nothing is saved" in shown, shown
        finally:
            kittens.unregister()


def test_the_hook_gets_the_unsaved_fit_in_a_copy_and_the_game_untouched():
    game = _stand_in_game("motion_fit")
    stage = _folder("motion_stage") / STAGE_NAME
    _small_stage(stage)
    bpy.ops.wm.open_mainfile(filepath=str(stage))
    before_stage = _stamp(stage)
    before_game = _snapshot(game)
    opened = []
    with _allow_game_hooks(), _active_settings(game):
        profile, settings, problem = fit_motion.active_setup()
        assert profile is not None and not problem, problem
        bpy.context.scene.objects["gun_alpha"].location = GUN_MOVED  # moved in the stage, not saved
        view = fit_motion.show_fit(
            "alpha", profile, settings, out_dir=_folder("motion_out"), opener=_recorder(opened)
        )
        record = json.loads((view.out_dir / "record.json").read_text(encoding="utf-8"))
        assert record["target"] == ["alpha"], record
        assert record["save"] is False, "showing a fit must never save"
        assert "walking" in record["options"]["clips"] and "reloading" in record["options"]["clips"], record
        copy = Path(record["options"]["stage"])
        assert copy == view.stage and copy.is_file() and copy.parent == view.out_dir, copy
        assert copy != stage, "the hook must read a copy, not the stage file"
        assert (opened == [view.out_dir / "motion_fit.png"]), opened
        assert [path.name for path in view.pictures] == ["motion_fit.png"], view.pictures
        assert (_gun_location_in(copy, "gun_alpha") - Vector(GUN_MOVED)).length < 1e-5, "the copy lacks the move"
        assert bpy.data.filepath == str(stage), "the open file was replaced or saved"
    # The stage on disk keeps the gun where it was: the move only went into the copy.
    assert _stamp(stage) == before_stage, "the stage file on disk changed"
    assert _snapshot(game) == before_game, "the game project changed"


def test_the_button_shows_the_fit_and_leaves_the_files_as_they_are():
    game = _stand_in_game("motion_button")
    stage = _folder("motion_button_stage") / STAGE_NAME
    _small_stage(stage)
    bpy.ops.wm.open_mainfile(filepath=str(stage))
    before_stage = _stamp(stage)
    before_game = _snapshot(game)
    with _allow_game_hooks(), _active_settings(game):
        kittens = helpers.kittens()
        kittens.register()
        try:
            scene = bpy.context.scene
            scene.kittens_fit_gun = "alpha"
            scene.objects["gun_alpha"].location = GUN_MOVED
            assert bpy.ops.kittens.fit_motion() == {"FINISHED"}
            assert (scene.objects["gun_alpha"].location - Vector(GUN_MOVED)).length < 1e-6, "the fit was lost"
            assert bpy.data.filepath == str(stage), "the open file was replaced or saved"
        finally:
            kittens.unregister()
    assert _stamp(stage) == before_stage, "the stage file on disk changed"
    assert _snapshot(game) == before_game, "the game project changed"


def test_the_button_asks_for_a_gun_when_the_stage_has_several():
    game = _stand_in_game("motion_several")
    stage = _folder("motion_several_stage") / STAGE_NAME
    _small_stage(stage)
    bpy.ops.wm.open_mainfile(filepath=str(stage))
    with _allow_game_hooks(), _active_settings(game):
        kittens = helpers.kittens()
        kittens.register()
        try:
            scene = bpy.context.scene
            assert scene.kittens_fit_gun == fit_motion.PICK_GUN, scene.kittens_fit_gun
            assert bpy.ops.kittens.fit_motion() == {"CANCELLED"}, "a gun must be chosen in the list"
            assert bpy.data.filepath == str(stage)
        finally:
            kittens.unregister()


def test_the_only_visible_gun_is_used_when_the_list_has_no_value():
    game = _stand_in_game("motion_one")
    stage = _folder("motion_one_stage") / STAGE_NAME
    _small_stage(stage)
    bpy.ops.wm.open_mainfile(filepath=str(stage))
    with _allow_game_hooks(), _active_settings(game):
        kittens = helpers.kittens()
        kittens.register()
        try:
            scene = bpy.context.scene
            name, gun, problem = fit_motion.current_gun(scene)
            assert name == "" and gun is None and "several guns" in problem, (name, gun, problem)
            _hide_beta(scene)
            name, gun, problem = fit_motion.current_gun(scene)
            assert (name, gun.name, problem) == ("alpha", "gun_alpha", ""), (name, gun, problem)
            assert bpy.ops.kittens.fit_motion() == {"FINISHED"}
        finally:
            kittens.unregister()


def test_a_file_that_is_no_stage_says_what_to_do():
    game = _stand_in_game("motion_no_stage")
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=0.2)
    with _allow_game_hooks(), _active_settings(game):
        kittens = helpers.kittens()
        kittens.register()
        try:
            assert bpy.ops.kittens.fit_motion() == {"CANCELLED"}, "a plain file has no fit to show"
            name, gun, problem = fit_motion.current_gun(bpy.context.scene)
            assert name == "" and gun is None and "no fitting stage" in problem, problem
        finally:
            kittens.unregister()


def test_a_profile_without_the_hook_says_so_and_leaves_the_stage_alone():
    game = _sample("motion_nohook")
    stage = _folder("motion_nohook_stage") / STAGE_NAME
    _small_stage(stage)
    bpy.ops.wm.open_mainfile(filepath=str(stage))
    before_stage = _stamp(stage)
    with _active_settings(game, "example"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            _hide_beta(bpy.context.scene)  # one visible gun; the sample's list names no stage gun
            try:
                bpy.ops.kittens.fit_motion()
            except RuntimeError as error:
                assert "does not support showing a fit in motion" in str(error), error
            else:
                raise AssertionError("the button showed a motion with a profile that has no fit_motion hook")
        finally:
            kittens.unregister()
    assert bpy.data.filepath == str(stage)
    assert _stamp(stage) == before_stage
    assert [path.name for path in stage.parent.iterdir()] == [STAGE_NAME], "a fit copy was written beside the stage"


def test_a_failing_hook_is_reported_and_the_unsaved_fit_stays():
    game = _stand_in_game("motion_failing")
    stage = _folder("motion_failing_stage") / STAGE_NAME
    _small_stage(stage)
    bpy.ops.wm.open_mainfile(filepath=str(stage))
    with _allow_game_hooks(), _active_settings(game):
        kittens = helpers.kittens()
        kittens.register()
        try:
            scene = bpy.context.scene
            scene.kittens_fit_gun = "beta"
            mapped = (1.0, 2.0, 1.5)
            scene.objects["gun_beta"].location = mapped
            try:
                bpy.ops.kittens.fit_motion()
            except RuntimeError as error:
                assert "boom" in str(error), error
            else:
                raise AssertionError("a failing hook was reported as success")
            assert (scene.objects["gun_beta"].location - Vector(mapped)).length < 1e-6, "the fit was lost"
        finally:
            kittens.unregister()


def test_the_st_operators_hook_hands_the_fit_copy_and_the_clips_to_the_game():
    game = _game_with_motion_script("hook_fit")
    stage = _folder("hook_fit_stage") / STAGE_NAME
    _small_stage(stage)
    out = _folder("hook_fit_out")
    result = hooks.fit_motion(
        profiles_module.load("st_operators"),
        ["alpha"],
        settings=settings_module.Settings(game_project=str(game)),
        out_dir=out,
        stage=stage,
        clips=["walking", "reloading"],
    )
    assert result.ok, f"{result.message}\n{result.log}"
    arguments = _recorded(out)
    assert arguments[0] == "--stage", arguments
    assert _after(arguments, "--stage") == str(stage), arguments
    assert _after(arguments, "--gun") == "alpha", arguments
    assert _after(arguments, "--clips") == "walking,reloading", arguments
    assert _after(arguments, "--out") == str(out), arguments
    assert [path.name for path in result.outputs] == ["motion_fit.png"], result.outputs


def test_the_st_operators_hook_still_sends_gear_pieces_without_a_stage():
    game = _game_with_motion_script("hook_gear")
    out = _folder("hook_gear_out")
    result = hooks.fit_motion(
        profiles_module.load("st_operators"),
        ["tc_armor_medium", "rig_poncho"],
        settings=settings_module.Settings(game_project=str(game)),
        out_dir=out,
    )
    assert result.ok, f"{result.message}\n{result.log}"
    arguments = _recorded(out)
    assert arguments[:2] == ["tc_armor_medium", "rig_poncho"], arguments
    assert "--stage" not in arguments and "--gun" not in arguments, arguments


def test_the_st_operators_hook_refuses_a_stage_that_is_no_blend():
    game = _game_with_motion_script("hook_bad_stage")
    notes = _folder("hook_bad_stage_files") / "notes.txt"
    notes.write_text("x", encoding="utf-8")
    out = _folder("hook_bad_stage_out")
    result = hooks.fit_motion(
        profiles_module.load("st_operators"),
        ["alpha"],
        settings=settings_module.Settings(game_project=str(game)),
        out_dir=out,
        stage=notes,
    )
    assert result.status == hooks.REFUSED and ".blend" in result.message, result.message
    assert not (out / "args.json").exists(), "the game script ran with a stage that is no .blend"


def test_the_button_hands_the_fit_copy_to_the_game_script():
    game = _game_with_motion_script("hook_button")
    stage = _folder("hook_button_stage") / STAGE_NAME
    _small_stage(stage)
    bpy.ops.wm.open_mainfile(filepath=str(stage))
    bpy.context.scene.objects["gun_alpha"].location = GUN_MOVED  # moved in the stage, not saved
    out = _folder("hook_button_out")
    opened = []
    view = fit_motion.show_fit(
        "alpha",
        profiles_module.load("st_operators"),
        settings_module.Settings(game_project=str(game)),
        out_dir=out,
        opener=_recorder(opened),
    )
    arguments = _recorded(out)
    assert _after(arguments, "--stage") == str(view.stage), arguments
    assert _after(arguments, "--gun") == "alpha", arguments
    assert _after(arguments, "--clips") == "walking,reloading", arguments
    assert [path.name for path in view.pictures] == ["motion_fit.png"], view.pictures
    assert opened == [out / "motion_fit.png"], opened
    assert (_gun_location_in(view.stage, "gun_alpha") - Vector(GUN_MOVED)).length < 1e-5, "the copy lacks the move"
    assert bpy.data.filepath == str(stage), "the open file was replaced or saved"


def test_the_copy_lets_the_hands_go_so_the_moved_grip_shows():
    """KIT-66: the game's fit_motion.py takes the fit from the gun against the holding fist; a fist that follows the
    gun's Grip marker would keep the old grip in every frame. The open stage keeps its hand following."""
    game = _game_with_motion_script("hook_hands")
    stage = _folder("hook_hands_stage") / STAGE_NAME
    _small_stage(stage)
    bpy.ops.wm.open_mainfile(filepath=str(stage))
    scene = bpy.context.scene
    constraint = _hand_on_alpha(scene)
    scene.objects["gun_alpha"].location.z += 0.03
    bpy.context.view_layer.update()
    record = []

    def note(*_args):
        record.append([item.mute for item in fit_drag.follow_constraints(bpy.context.scene)])

    bpy.app.handlers.save_pre.append(note)
    try:
        fit_motion.show_fit(
            "alpha",
            profiles_module.load("st_operators"),
            settings_module.Settings(game_project=str(game)),
            out_dir=_folder("hook_hands_out"),
            opener=_recorder([]),
        )
    finally:
        bpy.app.handlers.save_pre.remove(note)
    assert record == [[True]], f"the fit copy was written with the hand following its marker: {record}"
    assert not constraint.mute, "the open stage stopped its hand following the marker"


if __name__ == "__main__":
    helpers.run(globals())
