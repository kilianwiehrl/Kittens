# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-34: "Save into game" puts the gun fit into the game, after asking.

The tests use a stand-in game (a temp folder with a gun model, its source, a protected list and a tiny
``tools/models/fit_apply.py``) and the shipped **St. Operators** profile, so the real hook path – ``fit_apply`` →
the game's own apply script in a background Blender – is checked without the real game. The stand-in script records
the stage copy it read and where the gun was, so a gun moved but not saved is proven to arrive.

Godot is never started: the save takes an ``importer``, and the closing tests check the command and the notes
against recorders instead. Every stage, gun and game file these tests write lives in this file's temp folder.
"""

import contextlib
import importlib
import json
import os
import shutil
import sys
import textwrap
import types
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

helpers.kittens()
fit_save = importlib.import_module("kittens.tools.fit_save")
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

# A stand-in game's tools/models/fit_apply.py: writes what the real script writes, and records what it read.
GAME_APPLY = '''
import json
import os

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
gun = sorted((obj for obj in bpy.data.objects if obj.get("fit_gun")), key=lambda obj: obj.name)[0]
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
hand_edited = os.path.join(HERE, "hand_edited.txt")
with open(hand_edited, encoding="utf-8") as file:
    listed = [line.split("#")[0].strip() for line in file.read().splitlines()]
if name not in listed:
    with open(hand_edited, "a", encoding="utf-8") as file:
        file.write(name + "\\n")
with open(os.path.join(HERE, "applied.json"), "w", encoding="utf-8") as file:
    json.dump({"gun": name, "stage": bpy.data.filepath, "location": list(gun.location)}, file)
print("GUN", name, "moved")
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


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.is_file() else []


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
    assert "Godot" in text, text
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


def test_the_game_gets_the_source_model_and_icon_then_godot_imports():
    game = _stand_in_game("save_apply")
    stage = _open_stage("save_apply")
    scene = bpy.context.scene
    scene.objects["gun_alpha"].location = MOVED  # moved in the stage, not saved
    before_stage = _stamp(stage)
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
    assert (game / MODEL).is_file(), "the model the game loads was not written"
    assert (game / ICON).is_file(), "the gun's icon was not written"
    assert GUN in [line.strip() for line in _lines(game / "tools" / "models" / "hand_edited.txt")], _lines(
        game / "tools" / "models" / "hand_edited.txt"
    )
    assert "already listed" in " ".join(fit_save.plan_files(GUN, profile, settings).lines)
    applied = json.loads((game / "tools" / "models" / "applied.json").read_text(encoding="utf-8"))
    assert applied["gun"] == GUN, applied
    assert Path(applied["stage"]).resolve() == result.copy.resolve(), applied
    assert Path(applied["stage"]).resolve() != stage.resolve(), "the hook read the stage file itself"
    assert (Vector(applied["location"]) - Vector(MOVED)).length < 1e-3, applied
    assert imported == [(game.resolve(), True)], "Godot must be asked after the apply"
    assert any(line.startswith(f"GUN {GUN}") for line in result.changed), result.changed
    assert bpy.data.filepath == str(stage), "the open file was replaced or saved"
    assert _stamp(stage) == before_stage, "the stage file on disk changed"
    assert (scene.objects["gun_alpha"].location - Vector(MOVED)).length < 1e-6, "the unsaved fit was lost"


def test_the_button_saves_the_fit_of_the_only_visible_gun():
    game = _stand_in_game("save_button")
    stage = _open_stage("save_button")
    _hide_beta(bpy.context.scene)
    with _active_settings(game, "st_operators"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            assert bpy.ops.kittens.fit_save() == {"FINISHED"}, "the save left the game alone"
        finally:
            kittens.unregister()
    assert (game / MODEL).is_file(), "the model was not written"
    assert (game / "tools" / "models" / "applied.json").is_file(), "the apply hook did not run"
    assert GUN in [line.strip() for line in _lines(game / "tools" / "models" / "hand_edited.txt")]
    assert bpy.data.filepath == str(stage)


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


def test_godot_is_asked_to_import_the_game_project_once():
    game = _folder("save_godot_game")
    settings = settings_module.Settings(godot="C:/path/to/godot_console.exe")
    command = fit_save.godot_command(settings, game)
    assert command == [settings.godot, "--headless", "--path", str(game), "--import"], command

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


if __name__ == "__main__":
    helpers.run(globals())
