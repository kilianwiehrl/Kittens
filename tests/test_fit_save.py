# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-34: "Save into game" puts the gun fit into the game, after asking.

The tests use a stand-in game (a temp folder with a gun model, its source, a protected list and a tiny
``tools/models/fit_apply.py``) and the shipped **St. Operators** profile, so the real hook path – ``fit_apply`` →
the game's own apply script in a background Blender – is checked without the real game. The stand-in script checks
that the stage copy holds nothing hidden and applies only the gun that was moved, like the game's own script (both
found by the verification of this ticket). It records the copy it read and the gun's place, so a gun moved but not
saved is proven to arrive.

Godot is never started by the save itself: it takes an ``importer``, and the tests check the command – which must
name the folder that holds ``project.godot``, St. Operators: ``game/`` – and the notes against recorders. One test
starts the real Godot console on a throw-away project and one checks the real game's Godot folder. The last test
builds the real guns stage, hides the other guns like the button and saves it with the real ``fit_apply.py`` and the
real export on a temp game – the defect the verification found, end to end. Those three are skipped without the game
and the Godot console in ``modeler.local.json``.
"""

import contextlib
import hashlib
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
import types
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

helpers.kittens()
fit_drag = importlib.import_module("kittens.tools.fit_drag")
fit_pick = importlib.import_module("kittens.tools.fit_pick")
fit_save = importlib.import_module("kittens.tools.fit_save")
hooks = importlib.import_module("kittens.core.hooks")
panel = importlib.import_module("kittens.ui.panel")
profiles_module = importlib.import_module("kittens.core.profiles")
registry = importlib.import_module("kittens.core.registry")
settings_module = importlib.import_module("kittens.core.settings")

SAMPLE_GAME = helpers.REPO_ROOT / "samples" / "example_game"
PISTOL = SAMPLE_GAME / "game" / "example" / "models" / "weapons" / "training_pistol.glb"
STAGE_NAME = "guns_fit.blend"
GUN = "alpha"
MOVED = (5.0, 0.5, 1.4)  # where the tests move the gun without saving
MODEL = "game/modules/shooter/models/weapons/alpha.glb"
ICON = "game/modules/shooter/icons/weapons/alpha.png"

# A stand-in game's tools/models/fit_apply.py: it reads the stage copy as the real script does – nothing may be
# hidden, only the moved guns are applied – and writes what the real script writes. Like the real script it then
# makes the stage it ran on its new start: a saved gun's origin goes to its new grip (here a fixed place in the gun),
# its fit_start becomes that place, and the stage – the copy – is saved (KIT-67).
GAME_APPLY = '''
import json
import os

import bpy
from mathutils import Matrix, Vector

GRIP = Vector((0.0, 0.0, -0.05))  # where the stand-in "reads" the new grip, in the gun's frame


def hidden(obj):
    try:
        return bool(obj.hide_viewport or obj.hide_get())
    except RuntimeError:
        return bool(obj.hide_viewport)


def matrix(values):
    return Matrix([values[index:index + 4] for index in range(0, 16, 4)])


def moved(obj):
    start = matrix(list(obj["fit_start"]))
    return any(abs(a - b) > 1e-4 for row_a, row_b in zip(obj.matrix_world, start) for a, b in zip(row_a, row_b))


HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
stuck = sorted(obj.name for obj in bpy.context.scene.objects if hidden(obj))
assert not stuck, "the stage copy was saved with hidden objects: " + ", ".join(stuck)
applied = []
for gun in sorted((obj for obj in bpy.context.scene.objects if obj.get("fit_gun")), key=lambda obj: obj.name):
    if not moved(gun):
        continue
    name = gun["fit_gun"]
    for path in (
        os.path.join(HERE, "blend", name + ".blend"),
        os.path.join(ROOT, "game", "modules", "shooter", "models", "weapons", name + ".glb"),
        os.path.join(ROOT, "game", "modules", "shooter", "icons", "weapons", name + ".png"),
    ):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as file:
            file.write("written by the stand-in fit_apply.py")
        print("WROTE", path)
    move = (matrix(list(gun["fit_start"])).inverted() @ gun.matrix_world).translation
    applied.append({"gun": name, "location": list(gun.location), "move": list(move)})
    print("GUN", name, "moved by", tuple(round(value, 3) for value in move))
    gun.matrix_world = gun.matrix_world @ Matrix.Translation(GRIP)  # the origin to the new grip
    bpy.context.view_layer.update()
    gun["fit_start"] = [value for row in gun.matrix_world for value in row]
hand_edited = os.path.join(HERE, "hand_edited.txt")
with open(hand_edited, encoding="utf-8") as file:
    listed = [line.split("#")[0].strip() for line in file.read().splitlines()]
with open(hand_edited, "a", encoding="utf-8") as file:
    for fix in applied:
        if fix["gun"] not in listed:
            file.write(fix["gun"] + "\\n")
with open(os.path.join(HERE, "applied.json"), "w", encoding="utf-8") as file:
    json.dump({"stage": bpy.data.filepath, "guns": applied}, file)
if not applied:
    print("NOTHING MOVED")
else:
    bpy.ops.wm.save_mainfile()  # the stage with the new starting points, as the real script saves it
'''

# A background Blender opens a saved stage copy and reports what the game's script gates on: hidden objects, and
# the guns whose place differs from their fit_start.
PROBE = '''
import json
import sys

import bpy
from mathutils import Matrix


def matrix(values):
    return Matrix([values[index:index + 4] for index in range(0, 16, 4)])


def moved(obj):
    start = matrix(list(obj["fit_start"]))
    return any(abs(a - b) > 1e-4 for row_a, row_b in zip(obj.matrix_world, start) for a, b in zip(row_a, row_b))


def hidden(obj):
    try:
        return bool(obj.hide_viewport or obj.hide_get())
    except RuntimeError:
        return bool(obj.hide_viewport)


out = sys.argv[sys.argv.index("--") + 1]
scene = bpy.context.scene
report = {
    "hidden": sorted(obj.name for obj in scene.objects if hidden(obj)),
    "moved": sorted(obj["fit_gun"] for obj in scene.objects if obj.get("fit_gun") and moved(obj)),
}
with open(out, "w", encoding="utf-8") as file:
    json.dump(report, file)
print("PROBE", report)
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


class DialogManager:
    """Stands in for the window manager: records the confirming window the button opens."""

    def __init__(self):
        self.dialogs = []

    def invoke_props_dialog(self, operator, width=0, **options):
        self.dialogs.append((operator, width))
        return {"RUNNING_MODAL"}


class Button:
    """The save operator's own methods on a plain object: Blender cannot make an operator outside a call."""

    def __init__(self, layout):
        self.layout = layout
        self.reports = []

    def report(self, level, message):
        self.reports.append((level, message))


for _name, _value in vars(fit_save.KITTENS_OT_fit_save).items():
    if callable(_value) and not _name.startswith("__") and _name not in ("bl_rna",):
        setattr(Button, _name, _value)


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
    path = helpers.temp_dir() / "fit_save_settings.json"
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


def _stand_in_game(name: str) -> Path:
    """A temp game with the stand-in fit_apply.py, its protected list, a gun model and that gun's source."""
    game = _folder(name)
    scripts = game / "tools" / "models"
    (scripts / "blend").mkdir(parents=True)
    (scripts / "hand_edited.txt").write_text("# Guns edited by hand.\n", encoding="utf-8")
    (scripts / "fit_apply.py").write_text(textwrap.dedent(GAME_APPLY), encoding="utf-8")
    (scripts / "blend" / f"{GUN}.blend").write_text("the gun's source", encoding="utf-8")
    weapons = game / "game" / "modules" / "shooter" / "models" / "weapons"
    weapons.mkdir(parents=True)
    shutil.copyfile(PISTOL, weapons / f"{GUN}.glb")  # carries the Muzzle and Grip markers
    return game


def _small_stage(path: Path) -> None:
    """A stand-in fitting stage like the game's: two guns, each with a person, a body and a label, and a loose cube.

    Each gun carries the game's ``fit_start`` (its place when the stage was made), so the apply's "only what was
    moved changes" rule can be checked.
    """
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
    bpy.context.view_layer.update()
    for name in ("alpha", "beta"):
        gun = scene.objects[f"gun_{name}"]
        gun["fit_start"] = [value for row in gun.matrix_world for value in row]
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True)


def _open_stage(name: str) -> Path:
    """Write a small stage into the temp folder, open it, and return its path."""
    stage = _folder(f"{name}_stage") / STAGE_NAME
    _small_stage(stage)
    bpy.ops.wm.open_mainfile(filepath=str(stage))
    return stage


def _hide_beta(scene) -> None:
    """Hide the stage's second gun, so the only visible gun is alpha (as the stage hides the guns not chosen)."""
    beta = scene.objects["gun_beta"]
    beta.hide_set(True)
    beta.hide_viewport = True


def _hands_on_alpha(scene):
    """Give gun alpha a Grip marker and a person's right arm that holds it, linked as Drag into place links it.

    The arm is built like a Mixamo arm (upper arm, forearm and a hand connected to it), and the hand follows the
    marker through the tool's own :func:`fit_drag.link_hand`; the gun and the marker get their saved fit as
    :func:`fit_drag.prepare` gives it. Returns ``(rig, grip, constraint)``.
    """
    gun = scene.objects["gun_alpha"]
    grip = bpy.data.objects.new("Grip", None)
    grip.empty_display_size = 0.03
    scene.collection.objects.link(grip)
    grip.parent = gun
    grip.location = (0.0, 0.0, -0.05)
    armature = bpy.data.armatures.new("rig_alpha")
    rig = bpy.data.objects.new("rig_alpha", armature)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    bones = armature.edit_bones
    shoulder = gun.location + Vector((-0.45, 0.0, 0.25))
    elbow = gun.location + Vector((-0.25, 0.0, 0.05))
    wrist = gun.location + Vector((-0.08, 0.0, -0.05))
    upper = bones.new("mixamorig:RightArm")
    upper.head, upper.tail = shoulder, elbow
    fore = bones.new("mixamorig:RightForeArm")
    fore.head, fore.tail = elbow, wrist
    fore.parent, fore.use_connect = upper, True
    hand = bones.new("mixamorig:RightHand")
    hand.head, hand.tail = wrist, wrist + Vector((0.08, 0.0, 0.0))
    hand.parent, hand.use_connect = fore, True
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()
    constraint = fit_drag.link_hand(scene, rig, rig.pose.bones["mixamorig:RightHand"], grip)
    for part in (gun, grip):
        part[fit_drag.DRAG_KEY] = 1
    fit_drag.remember([gun, grip])
    bpy.context.view_layer.update()
    return rig, grip, constraint


@contextlib.contextmanager
def _mute_states_at_save(record: list):
    """Record, while a file is written, whether each hand-follow constraint of the open scene was muted."""

    def note(*_args):
        record.append([item.mute for item in fit_drag.follow_constraints(bpy.context.scene)])

    bpy.app.handlers.save_pre.append(note)
    try:
        yield record
    finally:
        bpy.app.handlers.save_pre.remove(note)


def _hidden(scene) -> list[str]:
    """The names of the scene's hidden objects (``hide_viewport`` or the view layer's ``hide_set``)."""
    names = []
    for obj in scene.objects:
        try:
            hidden = obj.hide_viewport or obj.hide_get()
        except RuntimeError:
            hidden = obj.hide_viewport
        if hidden:
            names.append(obj.name)
    return sorted(names)


def _stamp(path: Path) -> tuple:
    """A file's size and time, to prove it was not written."""
    return (path.stat().st_size, path.stat().st_mtime_ns)


def _snapshot(folder: Path) -> dict:
    """Every file under ``folder`` with its size and time, to prove nothing in the game was written."""
    return {
        str(path.relative_to(folder)): _stamp(path)
        for path in folder.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def _hashes(folder: Path) -> dict:
    """Every file under ``folder`` with the hash of its bytes, to prove nothing in a game changed byte for byte.

    The stand-in's own record of its run (``applied.json``) is no game file and is left out.
    """
    return {
        str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts and path.name != "applied.json"
    }


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.is_file() else []


def _copy_objects(copy: Path) -> dict:
    """``{name: hide_viewport}`` for every object inside a saved ``.blend``, read without opening it."""
    with bpy.data.libraries.load(str(copy), link=False) as (data_from, data_to):
        data_to.objects = list(data_from.objects)
    try:
        return {obj.name: obj.hide_viewport for obj in data_to.objects if obj is not None}
    finally:
        for obj in data_to.objects:
            if obj is not None:
                bpy.data.objects.remove(obj, do_unlink=True)


def _stage_gun_names(stage: Path) -> list[str]:
    """The model names of a stage file's gun objects, read without opening it."""
    with bpy.data.libraries.load(str(stage), link=False) as (data_from, _data_to):
        names = list(data_from.objects)
    return sorted(name[4:] for name in names if name.startswith("gun_"))


def _temp_game(real_game: Path, gun_name: str, name: str = "save_real_game") -> Path:
    """A temp game with only what the real apply needs for one gun: its scripts, the source and the output folders."""
    temp = _folder(name)
    scripts = temp / "tools" / "models"
    (scripts / "blend").mkdir(parents=True)
    for name in ("fit_apply.py", "build_guns.py", "bake_blend.py", "gunkit.py", "guns.py"):
        source = real_game / "tools" / "models" / name
        if source.is_file():
            shutil.copyfile(source, scripts / name)
    shutil.copyfile(real_game / "tools" / "models" / "hand_edited.txt", scripts / "hand_edited.txt")
    shutil.copyfile(
        real_game / "tools" / "models" / "blend" / f"{gun_name}.blend", scripts / "blend" / f"{gun_name}.blend"
    )
    module = real_game / "game" / "modules" / "shooter"
    weapons = temp / "game" / "modules" / "shooter" / "models" / "weapons"
    icons = temp / "game" / "modules" / "shooter" / "icons" / "weapons"
    weapons.mkdir(parents=True)
    icons.mkdir(parents=True)
    # Like the game: the model and its icon are already there, and the apply writes them again.
    if (module / "models" / "weapons" / f"{gun_name}.glb").is_file():
        shutil.copyfile(module / "models" / "weapons" / f"{gun_name}.glb", weapons / f"{gun_name}.glb")
    if (module / "icons" / "weapons" / f"{gun_name}.png").is_file():
        shutil.copyfile(module / "icons" / "weapons" / f"{gun_name}.png", icons / f"{gun_name}.png")
    return temp


def _git_status(folder: Path) -> str:
    """``git status --porcelain`` of a repository, to prove the real game did not change."""
    try:
        return subprocess.run(
            ["git", "-C", str(folder), "status", "--porcelain"], capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return "no git"


def _probe(copy: Path) -> dict:
    """Open ``copy`` in a background Blender and report its hidden objects and its moved guns."""
    out = copy.parent / "probe.json"
    script = copy.parent / "probe.py"
    script.write_text(textwrap.dedent(PROBE), encoding="utf-8")
    request = hooks.FitRequest(
        "fit_apply", profiles_module.load("st_operators"), settings_module.Settings(), "probe", copy.parent
    )
    process = request.run_blender(script, [str(out)], blend=copy, read_only=[])
    assert process.returncode == 0, process.stdout + process.stderr
    assert out.is_file(), process.stdout + process.stderr
    return json.loads(out.read_text(encoding="utf-8"))


def test_the_button_is_shipped_in_the_fit_in_hands_section():
    found, problems = registry.discover()
    assert problems == [], problems
    by_name = {item.name: item for item in found}
    assert fit_save.NAME in by_name, sorted(by_name)
    item = by_name[fit_save.NAME]
    assert item.section == "Fit in hands", item.section
    assert item.module == "fit_save", item.module
    assert item.operator.bl_idname == "kittens.fit_save", item.operator.bl_idname
    assert "asks" in item.how_to.lower() and "godot" in item.how_to.lower(), item.how_to


def test_the_panel_shows_the_save_button_in_the_fit_in_hands_box():
    game = _sample("save_panel")
    with _active_settings(game, "example"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            tools = registry.sections()["Fit in hands"]
            # The section holds a tool per sub-task; this test owns the save.
            assert fit_save.NAME in [tool.name for tool in tools], tools
            record = []
            panel.draw_sections(FakeLayout(record), {"Fit in hands": tools})
            assert ("operator", fit_save.BL_IDNAME, fit_save.NAME) in record, record
            shown = " ".join(item[1] for item in record if item[0] == "label")
            assert "hand_edited.txt" in shown and "Godot imports it afterwards" in shown, shown
        finally:
            kittens.unregister()


def test_the_plan_names_every_file_the_save_writes():
    game = _stand_in_game("save_plan")
    profile = profiles_module.load("st_operators")
    settings = settings_module.Settings(game_project=str(game), profile="st_operators")

    plan = fit_save.plan_files(GUN, profile, settings)
    text = " ".join(plan.lines)
    for expected in (
        "tools/models/blend/alpha.blend",
        MODEL,
        ICON,
        "tools/models/hand_edited.txt",
        "game/modules/shooter/data/weapons.json",
    ):
        assert expected in text, (expected, text)
    assert plan.lines[0] == "Save the fit of 'alpha' into the game?", plan.lines[0]
    assert "the gun is added" in text, text
    assert "Only what you moved changes" in text, text
    assert 'it needs "godot" in modeler.local.json' in text, text
    assert plan.gun == GUN and plan.stage is None, plan
    assert {path.name for path in plan.files} == {
        "alpha.blend",
        "alpha.glb",
        "alpha.png",
        "hand_edited.txt",
        "weapons.json",
    }, plan.files


def test_the_plan_says_when_the_gun_is_listed_already():
    game = _stand_in_game("save_listed")
    (game / "tools" / "models" / "hand_edited.txt").write_text("# edited by hand\nalpha\n", encoding="utf-8")
    profile = profiles_module.load("st_operators")
    settings = settings_module.Settings(game_project=str(game), profile="st_operators")

    text = " ".join(fit_save.plan_files(GUN, profile, settings).lines)
    assert "already listed" in text and "the gun is added" not in text, text


def test_the_plan_names_the_godot_project_folder():
    game = _stand_in_game("save_plan_godot")
    (game / "game" / fit_save.GODOT_PROJECT_FILE).write_text("config_version=5\n", encoding="utf-8")
    profile = profiles_module.load("st_operators")
    settings = settings_module.Settings(game_project=str(game), profile="st_operators", godot="godot.exe")

    text = " ".join(fit_save.plan_files(GUN, profile, settings).lines)
    assert "Then Godot imports game once." in text, text


def test_the_button_asks_first_and_names_the_files_it_writes():
    game = _stand_in_game("save_ask")
    stage = _open_stage("save_ask")
    _hide_beta(bpy.context.scene)
    before = _snapshot(game)
    record = []
    button = Button(FakeLayout(record))
    dialogs = DialogManager()
    context = types.SimpleNamespace(scene=bpy.context.scene, window_manager=dialogs)

    with _active_settings(game, "st_operators"):
        assert button.invoke(context, None) == {"RUNNING_MODAL"}, button.reports
        assert dialogs.dialogs == [(button, fit_save.DIALOG_WIDTH)], dialogs.dialogs
        assert button.reports == [], button.reports
        button.draw(context)

    shown = " ".join(item[1] for item in record if item[0] == "label")
    assert "Save the fit of 'alpha' into the game?" in shown, shown
    for expected in ("tools/models/blend/alpha.blend", MODEL, ICON, "hand_edited.txt", "weapons.json", "Godot"):
        assert expected in shown, (expected, shown)
    assert _snapshot(game) == before, "the button wrote into the game before the user confirmed"
    assert bpy.data.filepath == str(stage)


def test_the_copy_hides_nothing_and_the_stage_keeps_its_hidden_guns():
    """Defect the verification found: a hidden person makes the game take every gun for moved."""
    _open_stage("save_visible")
    scene = bpy.context.scene
    _hide_beta(scene)
    scene.objects["gun_alpha"].location = MOVED
    bpy.context.view_layer.update()
    assert "gun_beta" in _hidden(scene), "the stage must hide the other gun for this test"

    copy = fit_save.save_fit_copy(_folder("save_visible_out"))

    flags = _copy_objects(copy)
    assert flags, "the copy holds no objects"
    assert set(flags.values()) == {False}, sorted(name for name, hidden in flags.items() if hidden)
    assert "gun_beta" in _hidden(scene), "the open stage lost its hidden gun"
    assert (scene.objects["gun_alpha"].location - Vector(MOVED)).length < 1e-6, "the unsaved fit was lost"


def test_the_copy_lets_the_hands_go_and_the_stage_keeps_them_following():
    """KIT-66: the game reads the grip off the fists, so they must not follow the markers in the fit copy."""
    _open_stage("save_hands")
    scene = bpy.context.scene
    _rig, _grip, constraint = _hands_on_alpha(scene)
    scene.objects["gun_alpha"].location.z += 0.03
    bpy.context.view_layer.update()
    assert not constraint.mute, "the hand must follow before the save"

    with _mute_states_at_save([]) as record:
        fit_save.save_fit_copy(_folder("save_hands_out"))

    assert record == [[True]], f"the copy was written with the hands following: {record}"
    assert not constraint.mute, "the open stage stopped its hand following the marker"
    assert constraint.target is not None and constraint.target.name == fit_drag.REACH_PREFIX + "Grip", constraint.target


def test_a_hand_muted_by_the_user_stays_muted():
    """Only the constraints that were acting are let go and taken back: a muted one is the user's choice."""
    _open_stage("save_hands_muted")
    _rig, _grip, constraint = _hands_on_alpha(bpy.context.scene)
    constraint.mute = True
    with fit_drag.hands_let_go() as muted:
        assert muted == 0, muted
    assert constraint.mute, "the user's mute was taken back"


def test_a_grip_marker_moved_on_its_own_is_refused():
    """MODELER.md Decisions (KIT-66): a fit is made by moving the gun; a Grip dragged alone would be lost silently."""
    game = _stand_in_game("save_marker")
    _open_stage("save_marker")
    scene = bpy.context.scene
    _hide_beta(scene)
    _rig, grip, _constraint = _hands_on_alpha(scene)
    profile = profiles_module.load("st_operators")
    settings = settings_module.Settings(game_project=str(game), profile="st_operators")

    scene.objects["gun_alpha"].location.z += 0.03  # the gun moved, its markers with it: a fit
    bpy.context.view_layer.update()
    assert fit_save.moved_markers(scene, GUN, profile) == [], "a gun move is no marker move"

    grip.location.z += 0.02  # the Grip alone
    bpy.context.view_layer.update()
    assert fit_save.moved_markers(scene, GUN, profile) == ["Grip"], fit_save.moved_markers(scene, GUN, profile)
    before = _snapshot(game)
    try:
        fit_save.save_into_game(GUN, profile, settings, out_dir=_folder("save_marker_out"))
    except fit_save.FitSaveError as error:
        assert "Grip" in str(error) and "moving the gun" in str(error), error
    else:
        raise AssertionError("a Grip moved on its own was saved")
    assert _snapshot(game) == before, "the refused save wrote into the game"

    fit_drag.reset(scene)  # the hint's way out: back to the saved fit, then move the gun
    assert fit_save.moved_markers(scene, GUN, profile) == [], "Reset left the Grip moved"


def test_a_copy_does_not_move_the_fit_reset_returns_to():
    """Blender runs save_post for a copy too; only a save of the stage itself is the new saved fit."""
    _open_stage("save_baseline")
    scene = bpy.context.scene
    _rig, _grip, _constraint = _hands_on_alpha(scene)
    gun = scene.objects["gun_alpha"]
    saved = fit_drag.saved_fit(gun).copy()
    fit_drag.register()
    try:
        gun.location.z += 0.03
        bpy.context.view_layer.update()
        fit_save.save_fit_copy(_folder("save_baseline_out"))
        assert fit_drag._same(fit_drag.saved_fit(gun), saved), "the fit copy moved the saved fit"
        bpy.ops.wm.save_mainfile()
        assert fit_drag._same(fit_drag.saved_fit(gun), gun.matrix_basis), "saving the stage kept the old fit"
    finally:
        fit_drag.unregister()


def test_the_game_gets_the_source_model_and_icon_then_godot_imports():
    game = _stand_in_game("save_apply")
    stage = _open_stage("save_apply")
    scene = bpy.context.scene
    _hide_beta(scene)
    scene.objects["gun_alpha"].location = MOVED  # moved in the stage, not saved
    bpy.context.view_layer.update()
    before_stage = _stamp(stage)
    before_model = _stamp(game / MODEL)
    assert not (game / ICON).exists(), "the test game must start without an icon"
    profile = profiles_module.load("st_operators")
    settings = settings_module.Settings(game_project=str(game), profile="st_operators")
    imported = []

    def importer(settings_argument, game_argument):
        imported.append((Path(game_argument).resolve(), (game / "tools" / "models" / "applied.json").is_file()))
        return fit_save.GODOT_DONE

    result = fit_save.save_into_game(
        GUN, profile, settings, out_dir=_folder("save_apply_out"), importer=importer
    )

    assert result.imported, result.godot
    assert (game / "tools" / "models" / "blend" / "alpha.blend").read_text(encoding="utf-8").startswith("written")
    assert _stamp(game / MODEL) != before_model, "the model the game loads was not written"
    assert (game / ICON).is_file(), "the gun's icon was not written"
    assert GUN in [line.strip() for line in _lines(game / "tools" / "models" / "hand_edited.txt")], _lines(
        game / "tools" / "models" / "hand_edited.txt"
    )
    assert "already listed" in " ".join(fit_save.plan_files(GUN, profile, settings).lines)
    applied = json.loads((game / "tools" / "models" / "applied.json").read_text(encoding="utf-8"))
    assert [fix["gun"] for fix in applied["guns"]] == [GUN], applied
    assert Path(applied["stage"]).resolve() == result.copy.resolve(), applied
    assert Path(applied["stage"]).resolve() != stage.resolve(), "the hook read the stage file itself"
    assert (Vector(applied["guns"][0]["location"]) - Vector(MOVED)).length < 1e-3, applied
    # Only the moved gun changes: the stage's other gun is untouched in the game.
    assert not (game / "game/modules/shooter/models/weapons/beta.glb").exists(), "an untouched gun was written"
    assert not (game / "game/modules/shooter/icons/weapons/beta.png").exists(), "an untouched gun's icon was written"
    assert "beta" not in [line.strip() for line in _lines(game / "tools" / "models" / "hand_edited.txt")]
    assert imported == [(game.resolve(), True)], "Godot must be asked after the apply"
    assert any(line.startswith(f"GUN {GUN}") for line in result.changed), result.changed
    assert bpy.data.filepath == str(stage), "the open file was replaced or saved"
    assert _stamp(stage) == before_stage, "the stage file on disk changed"
    # The unsaved fit is kept, and the open stage took the game's new start (KIT-67): the stand-in moved the gun's
    # origin to its grip, 5 cm down in the gun's frame.
    assert (scene.objects["gun_alpha"].location - (Vector(MOVED) + Vector((0.0, 0.0, -0.05)))).length < 1e-5, (
        "the unsaved fit was lost, or the stage did not take the game's new start"
    )
    assert "gun_beta" in _hidden(scene), "the open stage lost its hidden gun"


def test_the_button_saves_the_fit_of_the_only_visible_gun():
    game = _stand_in_game("save_button")
    stage = _open_stage("save_button")
    scene = bpy.context.scene
    _hide_beta(scene)
    scene.objects["gun_alpha"].location = MOVED  # moved in the stage, not saved
    bpy.context.view_layer.update()
    before_model = _stamp(game / MODEL)
    with _active_settings(game, "st_operators"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            assert bpy.ops.kittens.fit_save() == {"FINISHED"}, "the save left the game alone"
        finally:
            kittens.unregister()
    assert _stamp(game / MODEL) != before_model, "the model was not written"
    assert (game / "tools" / "models" / "applied.json").is_file(), "the apply hook did not run"
    assert GUN in [line.strip() for line in _lines(game / "tools" / "models" / "hand_edited.txt")]
    assert bpy.data.filepath == str(stage)


def test_a_second_save_without_a_move_changes_nothing():
    """KIT-67: after a save the open stage is the new start, so a second click without a move writes nothing.

    The stand-in game moves the saved gun's origin to its new grip and stores that as ``fit_start`` in the copy, as
    the real script does; the open stage must follow without moving what the user sees, and Reset returns there.
    """
    game = _stand_in_game("save_twice")
    stage = _open_stage("save_twice")
    scene = bpy.context.scene
    _hide_beta(scene)
    rig, grip, constraint = _hands_on_alpha(scene)
    gun = scene.objects["gun_alpha"]
    gun.location.z += 0.03  # moved by hand after Drag into place, not saved
    bpy.context.view_layer.update()
    seen_gun = gun.matrix_world.translation.copy()
    seen_grip = grip.matrix_world.copy()
    stage_before = _stamp(stage)
    profile = profiles_module.load("st_operators")
    settings = settings_module.Settings(game_project=str(game), profile="st_operators")
    imported = []

    def importer(*args):
        imported.append(args)
        return fit_save.GODOT_DONE

    first = fit_save.save_into_game(GUN, profile, settings, out_dir=_folder("save_twice_1"), importer=importer)
    assert first.moved and first.followed, (first.changed, first.followed)
    assert any(line.startswith("GUN alpha moved by (0.0, 0.0, 0.03)") for line in first.changed), first.changed
    # The open gun starts where the game left it: origin at the new grip, fit_start equal to its place now.
    start = Vector(list(gun["fit_start"])[3::4][:3])
    assert (start - gun.matrix_world.translation).length < 1e-5, (start, gun.matrix_world.translation)
    assert (gun.matrix_world.translation - (seen_gun + Vector((0.0, 0.0, -0.05)))).length < 1e-5, "origin not moved"
    # Nothing the user sees moved: the marker and the hand holding it stay put, and the hand still follows.
    assert all(
        abs(a - b) < 1e-5 for row_a, row_b in zip(grip.matrix_world, seen_grip) for a, b in zip(row_a, row_b)
    ), "the Grip marker moved when the stage took its new start"
    assert not constraint.mute and constraint.target is not None, "the hand stopped following"
    assert fit_drag.reset(scene) == 0, "Reset does not return to the fit just saved"
    assert _stamp(stage) == stage_before, "the save wrote the stage file on disk"

    before = _hashes(game)
    second = fit_save.save_into_game(GUN, profile, settings, out_dir=_folder("save_twice_2"), importer=importer)
    assert not second.moved, second.changed
    assert second.summary() == "Nothing was moved in the stage, so the game did not change.", second.summary()
    assert _hashes(game) == before, "the second click changed the game"
    assert len(imported) == 1, "Godot was started for a save that changed nothing"

    gun.location.x += 0.01  # a further move after the first save
    bpy.context.view_layer.update()
    third = fit_save.save_into_game(GUN, profile, settings, out_dir=_folder("save_twice_3"), importer=importer)
    assert third.moved, third.changed
    assert any(line.startswith("GUN alpha moved by (0.01, 0.0, 0.0)") for line in third.changed), (
        "the further move was not saved as only that move: " + "; ".join(third.changed)
    )


def test_a_click_without_a_move_changes_nothing_in_the_game():
    """Only what was moved changes: a stage where nothing was moved writes no gun and starts no Godot."""
    game = _stand_in_game("save_nothing")
    stage = _open_stage("save_nothing")
    _hide_beta(bpy.context.scene)
    before_model = _stamp(game / MODEL)
    before_list = _lines(game / "tools" / "models" / "hand_edited.txt")
    profile = profiles_module.load("st_operators")
    settings = settings_module.Settings(game_project=str(game), profile="st_operators")
    imported = []

    def importer(settings_argument, game_argument):
        imported.append((settings_argument, game_argument))
        return fit_save.GODOT_DONE

    result = fit_save.save_into_game(GUN, profile, settings, out_dir=_folder("save_nothing_out"), importer=importer)

    applied = json.loads((game / "tools" / "models" / "applied.json").read_text(encoding="utf-8"))
    assert applied["guns"] == [], applied
    assert _stamp(game / MODEL) == before_model, "a gun that was not moved got a new model"
    assert not (game / ICON).exists(), "a gun that was not moved got a new icon"
    assert _lines(game / "tools" / "models" / "hand_edited.txt") == before_list
    assert imported == [], "Godot must not be started when nothing was moved"
    assert result.moved is False and result.imported is False, result
    assert result.summary() == "Nothing was moved in the stage, so the game did not change.", result.summary()
    assert bpy.data.filepath == str(stage)


def test_two_moved_guns_are_refused():
    """The window names one gun's files and the game changes every moved gun: two moved guns need two saves."""
    game = _stand_in_game("save_two")
    _open_stage("save_two")
    scene = bpy.context.scene
    scene.objects["gun_alpha"].location = MOVED
    scene.objects["gun_beta"].location = MOVED
    bpy.context.view_layer.update()
    assert fit_save.moved_guns(scene) == ["alpha", "beta"], fit_save.moved_guns(scene)
    before = _snapshot(game)
    profile = profiles_module.load("st_operators")
    settings = settings_module.Settings(game_project=str(game), profile="st_operators")

    try:
        fit_save.save_into_game(GUN, profile, settings, out_dir=_folder("save_two_out"))
    except fit_save.FitSaveError as error:
        assert "one fit at a time" in str(error) and "beta" in str(error), error
    else:
        raise AssertionError("two moved guns were saved without naming both")
    assert _snapshot(game) == before, "the refused save wrote into the game"

    button = Button(FakeLayout([]))
    dialogs = DialogManager()
    with _active_settings(game, "st_operators"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            scene.kittens_fit_gun = GUN  # the Gun list names the gun; both guns are visible and moved
            context = types.SimpleNamespace(scene=scene, window_manager=dialogs)
            assert button.invoke(context, None) == {"CANCELLED"}, "the window opened with an incomplete file list"
        finally:
            kittens.unregister()
    assert dialogs.dialogs == [], dialogs.dialogs
    assert button.reports and "one fit at a time" in button.reports[-1][1], button.reports


def test_several_visible_guns_need_the_list():
    game = _stand_in_game("save_several")
    _open_stage("save_several")
    before = _snapshot(game)
    with _active_settings(game, "st_operators"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            assert bpy.ops.kittens.fit_save() == {"CANCELLED"}, "a gun must be chosen in the list"
            name, gun, problem = fit_save.current_gun(bpy.context.scene)
            assert name == "" and gun is None and "several guns" in problem, (name, gun, problem)
        finally:
            kittens.unregister()
    assert _snapshot(game) == before


def test_a_file_that_is_no_stage_says_what_to_do():
    game = _stand_in_game("save_no_stage")
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=0.2)
    before = _snapshot(game)
    with _active_settings(game, "st_operators"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            assert bpy.ops.kittens.fit_save() == {"CANCELLED"}, "a plain file has no fit to save"
            name, gun, problem = fit_save.current_gun(bpy.context.scene)
            assert name == "" and gun is None and "no fitting stage" in problem, problem
        finally:
            kittens.unregister()
    assert _snapshot(game) == before


def test_an_unsaved_stage_is_refused():
    game = _stand_in_game("save_unsaved")
    bpy.ops.wm.read_homefile(use_empty=True)
    profile = profiles_module.load("st_operators")
    settings = settings_module.Settings(game_project=str(game), profile="st_operators")
    try:
        fit_save.save_into_game(GUN, profile, settings, out_dir=_folder("save_unsaved_out"))
    except fit_save.FitSaveError as error:
        assert "Save the fitting stage first" in str(error), error
    else:
        raise AssertionError("a file that was never saved was accepted as a stage")
    assert not (game / "tools" / "models" / "applied.json").exists()


def test_a_profile_without_the_apply_hook_says_so_and_writes_nothing():
    game = _sample("save_nohook")
    stage = _open_stage("save_nohook")
    before = _stamp(stage)
    before_game = _snapshot(game)
    profile = profiles_module.load("example")
    settings = settings_module.Settings(game_project=str(game), profile="example")
    out = _folder("save_nohook_out")
    try:
        fit_save.save_into_game("training_pistol", profile, settings, out_dir=out)
    except fit_save.FitSaveError as error:
        assert "does not support applying a fit" in str(error), error
    else:
        raise AssertionError("a profile without a fit_apply hook saved a fit")
    assert _stamp(stage) == before, "the stage file on disk changed"
    assert _snapshot(game) == before_game, "the game project changed"
    assert [path.name for path in out.iterdir()] == [], list(out.iterdir())


def test_godot_is_asked_to_import_the_godot_project():
    game = _folder("save_godot_game")
    project = game / "game"
    project.mkdir()
    (project / fit_save.GODOT_PROJECT_FILE).write_text("config_version=5\n", encoding="utf-8")
    settings = settings_module.Settings(godot="C:/path/to/godot_console.exe")

    assert fit_save.godot_project(game) == project, "the Godot project is game/, not the game repository root"
    command = fit_save.godot_command(settings, game)
    assert command == [settings.godot, "--headless", "--path", str(project), "--import"], command

    root_game = _folder("save_godot_root")
    (root_game / fit_save.GODOT_PROJECT_FILE).write_text("config_version=5\n", encoding="utf-8")
    assert fit_save.godot_project(root_game) == root_game, "a project at the game root wins"

    cache_game = _folder("save_godot_cache")
    (cache_game / ".cache").mkdir()
    (cache_game / ".cache" / fit_save.GODOT_PROJECT_FILE).write_text("x", encoding="utf-8")
    try:
        fit_save.godot_project(cache_game)
    except fit_save.FitSaveError as error:
        assert "project.godot" in str(error), error
    else:
        raise AssertionError("a project.godot in a cache folder was taken for the game's Godot project")

    calls = []

    def runner(arguments, **options):
        calls.append((arguments, options))
        return types.SimpleNamespace(returncode=0)

    assert fit_save.godot_import(settings, game, runner=runner) == fit_save.GODOT_DONE
    assert calls[0][0] == command, calls
    assert calls[0][1]["timeout"] == fit_save.GODOT_TIMEOUT, calls
    failed = fit_save.godot_import(
        settings, game, runner=lambda arguments, **options: types.SimpleNamespace(returncode=3)
    )
    assert "exit code 3" in failed and "open the game in Godot once" in failed, failed

    def broken(arguments, **options):
        raise OSError("no such file")

    assert "could not be started" in fit_save.godot_import(settings, game, runner=broken)
    try:
        fit_save.godot_command(settings_module.Settings(), game)
    except fit_save.FitSaveError as error:
        assert "modeler.local.json" in str(error), error
    else:
        raise AssertionError("a missing Godot path was accepted")


def test_a_missing_godot_is_a_note_not_a_failed_save():
    game = _stand_in_game("save_no_godot")
    settings = settings_module.Settings(game_project=str(game), profile="st_operators")
    note = fit_save.godot_import(settings, game)
    assert "Godot was not started" in note and "modeler.local.json" in note, note


def _local():
    """This machine's settings, or a skip when there are none."""
    try:
        return helpers.settings()
    except Exception as error:  # noqa: BLE001 – no local file is a skip, not a failure
        helpers.skip(f"no local settings: {error}")


def test_godot_imports_a_temporary_project():
    """Game-dependent: the real Godot console imports a project from the folder the command names."""
    local = _local()
    if not local.godot or not Path(local.godot).is_file():
        helpers.skip('no Godot in modeler.local.json; set "godot" to run the real import')
    game = _folder("save_godot_real")
    project = game / "game"
    project.mkdir()
    (project / fit_save.GODOT_PROJECT_FILE).write_text(
        'config_version=5\n\n[application]\n\nconfig/name="Kittens save test"\n', encoding="utf-8"
    )
    note = fit_save.godot_import(settings_module.Settings(godot=local.godot), game)
    assert note == fit_save.GODOT_DONE, note
    assert (project / ".godot").is_dir(), "Godot wrote no import folder in the temporary project"


def test_the_real_game_godot_project_is_found():
    """Game-dependent: the folder with project.godot is the game or directly inside it."""
    local = _local()
    game = local.game_project_path
    if game is None or not game.is_dir():
        helpers.skip("no game project in modeler.local.json")
    project = fit_save.godot_project(game)
    assert (project / fit_save.GODOT_PROJECT_FILE).is_file(), project
    assert project == game or project.parent == game, project


def test_the_real_stage_saves_only_the_moved_gun():
    """Game-dependent end to end: the real stage, the real ``fit_apply.py`` and the real export, on a temp game.

    This is what the verification failed: the copy must hold nothing hidden, and only the gun the user moved may
    differ from its ``fit_start``. The apply runs on a temp game that holds only what it needs for that one gun –
    the game's scripts, the gun's source and the output folders – so the real game stays untouched.
    """
    local = _local()
    game = local.game_project_path
    if game is None or not (game / "tools" / "models" / "fit_stage.py").is_file():
        helpers.skip("no St. Operators game project in modeler.local.json")
    profile = profiles_module.load("st_operators")
    built = hooks.fit_stage(profile, "guns", settings=local, out_dir=_folder("save_real_stage"))
    if not built.ok:
        if "No such file" in built.log and "person" in built.log.lower():
            helpers.skip("the game's test person .blend is not on this machine")
        assert built.ok, f"{built.message}\n{built.log}"
    stage = built.outputs[0]
    with_source = [
        name
        for name in _stage_gun_names(stage)
        if (game / "tools" / "models" / "blend" / f"{name}.blend").is_file()
    ]
    if not with_source:
        helpers.skip("no gun of the stage has its source .blend on this machine")
    gun_name = "pistol_45" if "pistol_45" in with_source else with_source[0]

    fit_pick.show_stage(stage, gun_name, profile)  # hides every other gun and person, as the button does
    scene = bpy.context.scene
    scene.objects[f"gun_{gun_name}"].location.z += 0.01  # moved by hand, not saved
    bpy.context.view_layer.update()
    assert _hidden(scene), "the stage hides nothing; this test would prove nothing"

    copy = fit_save.save_fit_copy(_folder("save_real_copy"))
    assert _hidden(scene), "the open stage lost its hidden objects"
    report = _probe(copy)
    assert report["hidden"] == [], report["hidden"]
    assert report["moved"] == [gun_name], report["moved"]

    temp = _temp_game(game, gun_name)
    status_before = _git_status(game)
    imported = []
    settings = settings_module.Settings(game_project=str(temp), profile="st_operators")
    result = fit_save.save_into_game(
        gun_name,
        profile,
        settings,
        out_dir=_folder("save_real_out"),
        importer=lambda *_args: imported.append(_args) or fit_save.GODOT_DONE,
    )
    assert result.moved, result.changed
    weapons = temp / "game/modules/shooter/models/weapons"
    icons = temp / "game/modules/shooter/icons/weapons"
    assert (weapons / f"{gun_name}.glb").is_file(), f"the real apply wrote no model\n{result.changed}"
    assert (icons / f"{gun_name}.png").is_file(), "the real apply wrote no icon"
    assert gun_name in [line.strip() for line in _lines(temp / "tools/models/hand_edited.txt")]
    assert [path.name for path in weapons.iterdir()] == [f"{gun_name}.glb"], (
        "the real apply wrote another gun too: " + ", ".join(path.name for path in weapons.iterdir())
    )
    assert any(line.startswith(f"GUN {gun_name}") for line in result.changed), result.changed
    assert imported and imported[0][1] == temp, "Godot must be asked after the apply"
    assert _git_status(game) == status_before, "the real game changed"


def test_the_real_stage_saves_a_gun_moved_after_drag_into_place():
    """KIT-66 on the real stage: after Drag into place, a gun moved 3 cm is saved with a grip about 3 cm away.

    The hands follow the markers in the open stage, but the copy lets them go, so the real ``fit_apply.py`` reads the
    fist where the stage's pose has it and the gun 3 cm off it.
    """
    local = _local()
    game = local.game_project_path
    if game is None or not (game / "tools" / "models" / "fit_stage.py").is_file():
        helpers.skip("no St. Operators game project in modeler.local.json")
    profile = profiles_module.load("st_operators")
    built = hooks.fit_stage(profile, "guns", settings=local, out_dir=_folder("drag_real_stage"))
    if not built.ok:
        if "No such file" in built.log and "person" in built.log.lower():
            helpers.skip("the game's test person .blend is not on this machine")
        assert built.ok, f"{built.message}\n{built.log}"
    stage = built.outputs[0]
    with_source = [
        name
        for name in _stage_gun_names(stage)
        if (game / "tools" / "models" / "blend" / f"{name}.blend").is_file()
    ]
    if not with_source:
        helpers.skip("no gun of the stage has its source .blend on this machine")
    gun_name = "pistol_45" if "pistol_45" in with_source else with_source[0]

    glb = game / "game" / "modules" / "shooter" / "models" / "weapons" / f"{gun_name}.glb"
    if not glb.is_file():
        helpers.skip(f"the game has no {glb.name} to read the markers from")
    view = fit_pick.show_stage(stage, gun_name, profile, glb)  # with the gun's markers, as Show on person opens it
    scene = bpy.context.scene
    setup = fit_drag.prepare(view.gun, profile, scene)
    assert setup.hands, "Drag into place linked no hand; this test would prove nothing"
    view.gun.location.z += 0.03  # up 3 cm; the markers and the hands come with it
    bpy.context.view_layer.update()

    temp = _temp_game(game, gun_name, "drag_real_game")
    status_before = _git_status(game)
    settings = settings_module.Settings(game_project=str(temp), profile="st_operators")
    result = fit_save.save_into_game(
        gun_name, profile, settings, out_dir=_folder("drag_real_out"), importer=lambda *_args: fit_save.GODOT_DONE
    )
    assert result.moved, result.changed
    line = next((line for line in result.changed if line.startswith(f"GUN {gun_name}")), "")
    match = re.search(r"grip moved by \(([^)]*)\)", line)
    assert match, result.changed
    grip = Vector([float(value) for value in match.group(1).split(",")])
    assert 0.025 < grip.length < 0.035, f"the grip moved {grip.length * 1000:.1f} mm, not about 30 mm: {line}"
    assert all(not item.mute for item in fit_drag.follow_constraints(scene)), "the open stage let its hands go"
    assert _git_status(game) == status_before, "the real game changed"


def test_the_real_stage_saves_a_fit_once():
    """KIT-67 on the real stage: save a dragged gun, save again without a move – the second click changes nothing.

    Then a further 1 cm move is saved as only that move, Reset returns to the saved fit, and the stage saved to disk
    agrees with the game (no gun differs from its ``fit_start``).
    """
    local = _local()
    game = local.game_project_path
    if game is None or not (game / "tools" / "models" / "fit_stage.py").is_file():
        helpers.skip("no St. Operators game project in modeler.local.json")
    profile = profiles_module.load("st_operators")
    built = hooks.fit_stage(profile, "guns", settings=local, out_dir=_folder("twice_real_stage"))
    if not built.ok:
        if "No such file" in built.log and "person" in built.log.lower():
            helpers.skip("the game's test person .blend is not on this machine")
        assert built.ok, f"{built.message}\n{built.log}"
    stage = built.outputs[0]
    with_source = [
        name
        for name in _stage_gun_names(stage)
        if (game / "tools" / "models" / "blend" / f"{name}.blend").is_file()
    ]
    if not with_source:
        helpers.skip("no gun of the stage has its source .blend on this machine")
    gun_name = "pistol_45" if "pistol_45" in with_source else with_source[0]
    glb = game / "game" / "modules" / "shooter" / "models" / "weapons" / f"{gun_name}.glb"
    if not glb.is_file():
        helpers.skip(f"the game has no {glb.name} to read the markers from")

    view = fit_pick.show_stage(stage, gun_name, profile, glb)
    scene = bpy.context.scene
    setup = fit_drag.prepare(view.gun, profile, scene)
    assert setup.hands, "Drag into place linked no hand; this test would prove nothing"
    view.gun.location.z += 0.03
    bpy.context.view_layer.update()
    markers_seen = {marker.name: marker.matrix_world.copy() for marker in setup.markers}

    temp = _temp_game(game, gun_name, "twice_real_game")
    status_before = _git_status(game)
    settings = settings_module.Settings(game_project=str(temp), profile="st_operators")
    done = lambda *_args: fit_save.GODOT_DONE  # noqa: E731 - Godot is not what this test checks

    first = fit_save.save_into_game(gun_name, profile, settings, out_dir=_folder("twice_real_1"), importer=done)
    assert first.moved and first.followed, (first.changed, first.followed)
    assert 0.025 < _grip_move(first, gun_name) < 0.035, first.changed
    for marker in setup.markers:
        assert all(
            abs(a - b) < 1e-4
            for row_a, row_b in zip(marker.matrix_world, markers_seen[marker.name])
            for a, b in zip(row_a, row_b)
        ), f"{marker.name} moved when the stage took its new start"
    assert all(not item.mute for item in fit_drag.follow_constraints(scene)), "the hands stopped following"
    assert fit_drag.reset(scene) == 0, "Reset does not return to the fit just saved"

    before = _hashes(temp)
    second = fit_save.save_into_game(gun_name, profile, settings, out_dir=_folder("twice_real_2"), importer=done)
    assert not second.moved, second.changed
    assert _hashes(temp) == before, "the second click changed the game"

    view.gun.location.z += 0.01
    bpy.context.view_layer.update()
    third = fit_save.save_into_game(gun_name, profile, settings, out_dir=_folder("twice_real_3"), importer=done)
    assert third.moved, third.changed
    assert 0.007 < _grip_move(third, gun_name) < 0.013, f"not only the further 1 cm: {third.changed}"

    bpy.ops.wm.save_mainfile()  # the user saves the stage itself
    report = _probe(Path(bpy.data.filepath))
    # Only the saved gun is asked: the stage hides the other guns, and a hidden gun is not evaluated in the file, so
    # the probe takes those for moved whatever this ticket does (the copies Kittens writes show everything).
    assert gun_name not in report["moved"], f"the stage on disk disagrees with the game about {gun_name}: {report}"
    assert _git_status(game) == status_before, "the real game changed"


def _grip_move(result, gun_name: str) -> float:
    """How far the game's ``GUN`` line says the grip moved, in metres."""
    line = next((line for line in result.changed if line.startswith(f"GUN {gun_name}")), "")
    match = re.search(r"grip moved by \(([^)]*)\)", line)
    assert match, result.changed
    return Vector([float(value) for value in match.group(1).split(",")]).length


if __name__ == "__main__":
    helpers.run(globals())
