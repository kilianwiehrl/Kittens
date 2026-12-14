# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-78: "Save into game" puts the fitted armour piece into the game, after asking.

Most tests use a stand-in game (a temp folder with a profile and a tiny ``fit_apply`` hook) and self-made stage
files, so the whole button – the piece lookup, the confirming window, the visible copy, the hook call and the new
start – is checked without the real game. The stand-in hook applies only the pieces that were moved, writes
``tools/models/gear_fit.json`` and makes the stage copy its new start, as the game's own ``fit_apply.py`` does.

Two tests are game-dependent and skipped without the real game: one proves the real game project stays unchanged,
the other runs the game's real ``fit_gear.py`` on a temp game and checks that a person rebuild puts the piece at the
saved place within 1 mm.
"""

import contextlib
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import textwrap
import types
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

helpers.kittens()
armour_save = importlib.import_module("kittens.tools.armour_save")
armour_pick = importlib.import_module("kittens.tools.armour_pick")
clipping = importlib.import_module("kittens.core.clipping")
hooks = importlib.import_module("kittens.core.hooks")
panel = importlib.import_module("kittens.ui.panel")
profiles_module = importlib.import_module("kittens.core.profiles")
registry = importlib.import_module("kittens.core.registry")
settings_module = importlib.import_module("kittens.core.settings")

SAMPLE_GAME = helpers.REPO_ROOT / "samples" / "example_game"
SLOTS = ("chest_plate", "waist_belt")  # the pieces of the stand-in stages
STAGE_NAME = "armour_fit.blend"

# A stand-in game's tools/models/fit_apply.py, run in a background Blender with the stage copy open. It reads the
# copy exactly as the real script does – nothing may be hidden, only the pieces that moved are applied – writes
# gear_fit.json and makes the copy its new start. The stage part of the real script does the same before it starts
# the person rebuild in another Blender.
GAME_APPLY = '''
import json
import os
import sys

import bpy
from mathutils import Matrix, Vector


def matrix(values):
    return Matrix([values[index:index + 4] for index in range(0, 16, 4)])


def hidden(obj):
    try:
        return bool(obj.hide_viewport or obj.hide_get())
    except RuntimeError:
        return bool(obj.hide_viewport)


def moved(now, start):
    return any(abs(a - b) > 1e-4 for row_a, row_b in zip(now, start) for a, b in zip(row_a, row_b))


def stage_apply(game):
    scene = bpy.context.scene
    stuck = sorted(obj.name for obj in scene.objects if hidden(obj))
    assert not stuck, "the stage copy was saved with hidden objects: " + ", ".join(stuck)
    path = os.path.join(game, "tools", "models", "gear_fit.json")
    saved = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    applied = []
    for piece in sorted((obj for obj in scene.objects if obj.get("fit_piece")), key=lambda obj: obj.name):
        person = scene.objects[piece["fit_person"]]
        local = person.matrix_world.inverted() @ piece.matrix_world
        start = matrix(list(piece["fit_start"]))
        if not moved(local, start):
            continue
        change = local @ start.inverted()
        previous = matrix(saved[piece["fit_piece"]]) if piece["fit_piece"] in saved else Matrix.Identity(4)
        total = change @ previous
        saved[piece["fit_piece"]] = [round(value, 6) for row in total for value in row]
        applied.append(
            {
                "piece": piece["fit_piece"],
                "change": [value for row in change for value in row],
                "local": [value for row in local for value in row],
                "total": [value for row in total for value in row],
            }
        )
        print("PIECE", piece["fit_piece"], "moved", tuple(round(value, 3) for value in change.to_translation()))
        piece["fit_start"] = [value for row in local for value in row]
    if not applied:
        print("NOTHING MOVED")
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as file:
        json.dump(saved, file, indent=1)
    record = os.path.join(game, "tools", "models", "armour_applied.json")
    with open(record, "w", encoding="utf-8") as file:
        json.dump({"stage": bpy.data.filepath, "pieces": applied}, file)
    bpy.ops.wm.save_mainfile()  # the stage with the new starting points, as the real script saves it


def fit_apply(request):
    if not request.save:
        return request.refused("applying a fit writes into the game; it runs only when you save")
    game = str(request.game)
    script = os.path.abspath(__file__)
    process = request.run_blender(script, [game], blend=request.target, read_only=[])
    if process.returncode != 0:
        lines = (process.stdout + process.stderr).splitlines()
        return request.failed("applying the fit failed: " + (lines[-1] if lines else "no output"),
                              process.stdout + process.stderr)
    changed = [line.strip() for line in process.stdout.splitlines()
               if line.startswith(("PIECE", "NOTHING MOVED"))]
    return request.done("Fit applied: " + "; ".join(changed), [], process.stdout + process.stderr)


if __name__ == "__main__":
    stage_apply(sys.argv[sys.argv.index("--") + 1])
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


for _name, _value in vars(armour_save.KITTENS_OT_armour_save).items():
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
    path = helpers.temp_dir() / "armour_save_settings.json"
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


def _settings(game=None) -> settings_module.Settings:
    return settings_module.Settings(game_project=str(game) if game is not None else "")


def _st_operators():
    return profiles_module.load("st_operators")


def _game_profile(game):
    """The temp game's own profile, with its hooks allowed (KIT-64), as the active project would load it."""
    with _allow_game_hooks():
        profile = profiles_module.load_active(_settings(game), required=False)
    assert profile is not None, "the temp game has no loadable profile"
    return profile


def _stand_in_game(name: str) -> Path:
    """A temp game with its own profile and the GAME_APPLY hook; it needs no models."""
    game = _folder(name)
    (game / "tools" / "models").mkdir(parents=True, exist_ok=True)
    (game / "hooks.py").write_text(textwrap.dedent(GAME_APPLY), encoding="utf-8")
    profile_folder = game / "kittens"
    profile_folder.mkdir()
    (profile_folder / profiles_module.PROFILE_FILE).write_text(
        json.dumps(
            {
                "format": 1,
                "name": "Armour Stand-in",
                "model_folders": ["models/*"],
                "hooks": {"fit_apply": "hooks.py"},
            }
        ),
        encoding="utf-8",
    )
    return game


# --- stages -------------------------------------------------------------------------------------------------------


def _rig(name="Rig"):
    """A small Mixamo-style rig: the Hips bone that makes an armature a person."""
    rig_data = bpy.data.armatures.new("BodyRig")
    rig = bpy.data.objects.new(name, rig_data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    hips = rig_data.edit_bones.new("mixamorig:Hips")
    hips.head, hips.tail = (0.0, 0.0, 0.0), (0.0, 0.0, 0.2)
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.select_set(False)
    return rig


def _box(name, centre, size):
    """A box mesh at ``centre`` (world); the stage's body or gear piece."""
    x, y, z = centre
    corners = [(x + dx * size, y + dy * size, z + dz * size) for dx in (-1, 1) for dy in (-1, 1) for dz in (-1, 1)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(corners, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _small_stage(path: Path, slots=SLOTS) -> None:
    """A stand-in armour stage on disk, as the game's fit_stage.py -- armour writes it (one person per piece)."""
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    for index, slot in enumerate(slots):
        person = _rig(f"person_gear_{slot}")
        person.location = (index * 1.3, 0.0, 0.0)
        person.hide_select = True
        body = _box(f"body_{slot}", (index * 1.3, 0.0, 0.9), 0.9)
        body.parent = person
        body.matrix_parent_inverse = person.matrix_world.inverted()
        piece = _box(f"gear_{slot}", (index * 1.3, 0.0, 1.0), 0.15)
        piece.parent = person
        piece.matrix_parent_inverse = person.matrix_world.inverted()
        bpy.context.view_layer.update()
        piece["fit_piece"] = piece.name
        piece["fit_person"] = person.name
        piece["fit_start"] = [
            value for row in (person.matrix_world.inverted() @ piece.matrix_world) for value in row
        ]
        label = bpy.data.objects.new(f"label_{slot}", None)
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


def _hide_piece(scene, slot: str) -> None:
    """Hide a stage piece as the panel hides the pieces the user did not choose."""
    piece = scene.objects[f"gear_{slot}"]
    piece.hide_set(True)
    piece.hide_viewport = True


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


def _matrix(values) -> Matrix:
    return Matrix([values[index : index + 4] for index in range(0, 16, 4)])


def _local(piece, person) -> Matrix:
    return person.matrix_world.inverted() @ piece.matrix_world


# --- files --------------------------------------------------------------------------------------------------------


def _stamp(path: Path) -> tuple:
    """A file's size and time, to prove it was not written."""
    return (path.stat().st_size, path.stat().st_mtime_ns)


def _snapshot(folder: Path) -> dict:
    """Every file under ``folder`` with its size and time, to prove nothing was written."""
    return {
        str(path.relative_to(folder)): _stamp(path)
        for path in folder.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def _hashes(folder: Path) -> dict:
    """Every file under ``folder`` with the hash of its bytes, to prove nothing changed.

    The stand-in's own record of its run (``armour_applied.json``) is no game file and is left out.
    """
    return {
        str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts and path.name != "armour_applied.json"
    }


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _real_game():
    """The real game project from ``modeler.local.json``, or None (then the "untouched" checks are skipped)."""
    try:
        local = settings_module.load()
    except settings_module.SettingsError:
        return None
    game = local.game_project_path
    return game if game is not None and game.is_dir() else None


REAL_GAME_PARTS = (
    "game/modules/*/models/people/*",
    "tools/models/blend/*",
    "tools/models/*.json",
    "tools/models/fit/*",
)


def _real_snapshot() -> dict | None:
    """The real game's person and fit files, or None when there is no real game."""
    game = _real_game()
    if game is None:
        return None
    files = {}
    for pattern in REAL_GAME_PARTS:
        for path in game.glob(pattern):
            if path.is_file() and "__pycache__" not in path.parts:
                files[str(path.relative_to(game))] = _stamp(path)
    return files


# --- the button in the panel --------------------------------------------------------------------------------------


def test_the_button_is_shipped_in_the_armour_on_person_section():
    found, problems = registry.discover()
    assert problems == [], problems
    by_module = {item.module: item for item in found}
    assert "armour_save" in by_module, sorted(by_module)
    item = by_module["armour_save"]
    assert item.name == armour_save.NAME, item.name
    assert item.section == "Armour on person", item.section
    assert item.module == "armour_save", item.module
    assert item.operator.bl_idname == "kittens.armour_save", item.operator.bl_idname
    assert "asks" in item.how_to.lower() and "rebuild" in item.how_to.lower(), item.how_to


def test_the_panel_shows_the_save_button_in_the_armour_box():
    game = _sample("save_panel")
    with _active_settings(game, "example"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            sections = registry.sections()
            assert "Armour on person" in sections, list(sections)
            tools = sections["Armour on person"]
            assert armour_save.NAME in [tool.name for tool in tools], tools
            record = []
            panel.draw_sections(FakeLayout(record), {"Armour on person": tools})
            assert ("operator", armour_save.BL_IDNAME, armour_save.NAME) in record, record
            shown = " ".join(item[1] for item in record if item[0] == "label")
            assert "Armour on person" in shown and "person rebuild" in shown, shown
        finally:
            kittens.unregister()


# --- which piece is saved -----------------------------------------------------------------------------------------


def test_the_only_visible_piece_is_the_one_that_is_saved():
    _open_stage("save_visible")
    scene = bpy.context.scene
    _hide_piece(scene, "waist_belt")
    name, piece, person, problem = armour_save.current_piece(scene)
    assert problem == "", problem
    assert name == "gear_chest_plate" and piece is scene.objects["gear_chest_plate"], (name, piece)
    assert person is scene.objects["person_gear_chest_plate"], person
    assert armour_save.slot_of(name) == "chest_plate"


def test_a_file_that_is_no_armour_stage_says_what_to_do():
    game = _sample("save_no_stage")
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=0.2)
    with _active_settings(game, "example"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            assert bpy.ops.kittens.armour_save() == {"CANCELLED"}, "a plain file has no fit to save"
            name, piece, person, problem = armour_save.current_piece(bpy.context.scene)
            assert name == "" and piece is None and person is None, (name, piece, person)
            assert "no armour stage" in problem, problem
        finally:
            kittens.unregister()


def test_several_visible_pieces_need_the_piece_list():
    _open_stage("save_several")
    scene = bpy.context.scene
    assert armour_save.moved_pieces(scene) == []
    name, piece, person, problem = armour_save.current_piece(scene)
    assert name == "" and piece is None and person is None, (name, piece, person)
    assert "several pieces" in problem, problem


def test_the_piece_picked_in_the_armour_list_is_the_one_that_is_saved():
    """KIT-75's Piece list names a stage piece ``gear_<slot>``; the save takes that one."""
    _open_stage("save_picked")
    kittens = helpers.kittens()
    kittens.register()
    try:
        scene = bpy.context.scene
        assert armour_save.PIECE_PROPERTY == armour_pick.PIECE_PROPERTY, "the tools must share the Piece property"
        items = [item[0] for item in armour_pick.piece_items(scene, bpy.context)]
        assert "gear_waist_belt" in items, items
        scene.kittens_armour_piece = "gear_waist_belt"
        name, piece, person, problem = armour_save.current_piece(scene)
        assert problem == "", problem
        assert name == "gear_waist_belt" and piece is scene.objects["gear_waist_belt"], (name, piece)
        assert person is scene.objects["person_gear_waist_belt"], person
        assert armour_save.slot_of(name) == "waist_belt"
    finally:
        kittens.unregister()


def test_a_moved_second_piece_is_refused():
    """The game applies every moved piece; the window names one fit, so a second one must stop the save."""
    game = _stand_in_game("save_two")
    _open_stage("save_two")
    scene = bpy.context.scene
    chest = scene.objects["gear_chest_plate"]
    waist = scene.objects["gear_waist_belt"]
    chest.location.x += 0.02
    waist.location.x += 0.01
    bpy.context.view_layer.update()
    assert armour_save.moved_pieces(scene) == ["gear_chest_plate", "gear_waist_belt"], armour_save.moved_pieces(scene)
    before = _snapshot(game)
    profile = _st_operators()
    settings = _settings(game)
    try:
        armour_save.save_into_game("gear_chest_plate", profile, settings, out_dir=_folder("save_two_out"))
    except armour_save.ArmourSaveError as error:
        assert "one fit at a time" in str(error) and "gear_waist_belt" in str(error), error
    else:
        raise AssertionError("two moved pieces were saved without naming both")
    assert _snapshot(game) == before, "the refused save wrote into the game"


def test_an_unsaved_stage_is_refused():
    game = _folder("save_unsaved")
    bpy.ops.wm.read_homefile(use_empty=True)
    try:
        armour_save.save_into_game("gear_chest_plate", _st_operators(), _settings(game), out_dir=_folder("unsaved_out"))
    except armour_save.ArmourSaveError as error:
        assert "Save the fitting stage first" in str(error), error
    else:
        raise AssertionError("a file that was never saved was accepted as a stage")


def test_a_profile_without_the_apply_hook_says_so_and_writes_nothing():
    game = _sample("save_nohook")
    stage = _open_stage("save_nohook")
    before = _stamp(stage)
    before_game = _snapshot(game)
    out = _folder("save_nohook_out")
    try:
        armour_save.save_into_game("gear_chest_plate", profiles_module.load("example"), _settings(game), out_dir=out)
    except armour_save.ArmourSaveError as error:
        assert "does not support applying a fit" in str(error), error
    else:
        raise AssertionError("a profile without a fit_apply hook saved a fit")
    assert _stamp(stage) == before, "the stage file on disk changed"
    assert _snapshot(game) == before_game, "the game project changed"
    assert [path.name for path in out.iterdir()] == [], list(out.iterdir())


# --- the stage copy and the asking window -------------------------------------------------------------------------


def test_the_copy_hides_nothing_and_the_open_stage_keeps_its_hidden_piece():
    _open_stage("save_copy")
    scene = bpy.context.scene
    _hide_piece(scene, "waist_belt")
    chest = scene.objects["gear_chest_plate"]
    chest.location.x += 0.02
    bpy.context.view_layer.update()
    assert "gear_waist_belt" in _hidden(scene), "the stage must hide the other piece for this test"

    copy = armour_save.save_fit_copy(_folder("save_copy_out"))

    flags = _copy_objects(copy)
    assert flags, "the copy holds no objects"
    assert set(flags.values()) == {False}, sorted(name for name, hidden in flags.items() if hidden)
    assert "gear_waist_belt" in _hidden(scene), "the open stage lost its hidden piece"
    assert abs(chest.location.x - 0.02) < 1e-6, chest.location


def test_the_fit_copy_has_no_poke_through_marks_and_the_open_stage_keeps_them():
    """KIT-85: the marks may be shown while saving; the fit copy the hook reads must not carry them."""
    _open_stage("save_marks")
    piece = bpy.context.scene.objects["gear_chest_plate"]
    clipping.mark(piece, [0, 1])
    assert clipping.marked(piece) == 2

    copy = armour_save.save_fit_copy(_folder("save_marks_out"))

    assert clipping.marked(piece) == 2, "the open stage lost its marks"
    bpy.ops.wm.open_mainfile(filepath=str(copy))
    copied = bpy.context.scene.objects["gear_chest_plate"]
    assert clipping.marked(copied) is None, "the fit copy carries the poke-through marks"
    assert copied.data.color_attributes.get(clipping.ATTRIBUTE) is None, "the fit copy kept the mark attribute"


def test_the_button_asks_first_and_writes_nothing_before_ok():
    game = _stand_in_game("save_ask")
    stage = _open_stage("save_ask")
    scene = bpy.context.scene
    _hide_piece(scene, "waist_belt")
    scene.objects["gear_chest_plate"].location.x += 0.02
    bpy.context.view_layer.update()
    before = _snapshot(game)
    record = []
    button = Button(FakeLayout(record))
    dialogs = DialogManager()
    context = types.SimpleNamespace(scene=scene, window_manager=dialogs)

    with _allow_game_hooks(), _active_settings(game):
        assert button.invoke(context, None) == {"RUNNING_MODAL"}, button.reports
        assert dialogs.dialogs == [(button, armour_save.DIALOG_WIDTH)], dialogs.dialogs
        assert button.reports == [], button.reports
        button.draw(context)

    shown = " ".join(item[1] for item in record if item[0] == "label")
    assert "Save the fit of 'chest_plate' into the game?" in shown, shown
    assert "only the piece you moved changes" in shown, shown
    assert _snapshot(game) == before, "the button wrote into the game before the user confirmed"
    assert bpy.data.filepath == str(stage)


# --- saving -------------------------------------------------------------------------------------------------------


def test_the_game_gets_the_new_matrix_and_the_stage_takes_the_new_start():
    game = _stand_in_game("save_matrix")
    stage = _open_stage("save_matrix")
    scene = bpy.context.scene
    _hide_piece(scene, "waist_belt")
    piece = scene.objects["gear_chest_plate"]
    person = scene.objects["person_gear_chest_plate"]
    start = _matrix(list(piece["fit_start"]))
    piece.location.x += 0.02  # moved by hand, not saved
    bpy.context.view_layer.update()
    now = _local(piece, person)
    stage_before = _stamp(stage)
    real_before = _real_snapshot()
    profile = _game_profile(game)
    settings = _settings(game)

    with _allow_game_hooks():
        result = armour_save.save_into_game(
            "gear_chest_plate", profile, settings, out_dir=_folder("save_matrix_out")
        )

    assert result.moved and result.followed, (result.changed, result.followed)
    saved = _read(game / "tools" / "models" / "gear_fit.json")
    assert "gear_chest_plate" in saved, saved
    total = _matrix(saved["gear_chest_plate"])
    assert all(
        abs(a - b) < 1e-5 for row_a, row_b in zip(total @ start, now) for a, b in zip(row_a, row_b)
    ), (total @ start, now)
    assert abs((total @ start).translation.x - 0.02) < 1e-5, (total @ start).translation
    applied = _read(game / "tools" / "models" / "armour_applied.json")
    assert [item["piece"] for item in applied["pieces"]] == ["gear_chest_plate"], applied
    assert Path(applied["stage"]).resolve() == result.copy.resolve(), applied
    assert Path(applied["stage"]).resolve() != stage.resolve(), "the hook read the stage file itself"
    assert any(line.startswith("PIECE gear_chest_plate") for line in result.changed), result.changed
    assert "Godot" in result.summary() and "Saved the fit" in result.summary(), result.summary()
    # The open stage took the saved fit as its new start; nothing the user sees moved.
    assert all(
        abs(a - b) < 1e-5 for row_a, row_b in zip(_matrix(list(piece["fit_start"])), now) for a, b in zip(row_a, row_b)
    ), "the open stage kept the old start"
    assert all(
        abs(a - b) < 1e-5
        for row_a, row_b in zip(_local(piece, person), now)
        for a, b in zip(row_a, row_b)
    ), "the piece moved when the stage took its new start"
    assert "gear_waist_belt" in _hidden(scene), "the open stage lost its hidden piece"
    assert _stamp(stage) == stage_before, "the save wrote the stage file on disk"
    assert _real_snapshot() == real_before, "the real game project changed"


def test_a_second_save_without_a_move_changes_nothing():
    """KIT-67 for armour: the open stage is the new start, so a second click writes nothing."""
    game = _stand_in_game("save_twice")
    _open_stage("save_twice")
    scene = bpy.context.scene
    _hide_piece(scene, "waist_belt")
    piece = scene.objects["gear_chest_plate"]
    person = scene.objects["person_gear_chest_plate"]
    piece.location.x += 0.02
    bpy.context.view_layer.update()
    profile = _game_profile(game)
    settings = _settings(game)

    with _allow_game_hooks():
        first = armour_save.save_into_game("gear_chest_plate", profile, settings, out_dir=_folder("save_twice_1"))
    assert first.moved and first.followed, (first.changed, first.followed)
    first_total = _matrix(_read(game / "tools" / "models" / "gear_fit.json")["gear_chest_plate"])
    before = _hashes(game)

    with _allow_game_hooks():
        second = armour_save.save_into_game("gear_chest_plate", profile, settings, out_dir=_folder("save_twice_2"))
    assert not second.moved, second.changed
    assert second.summary() == "Nothing was moved in the stage, so the game did not change.", second.summary()
    assert "NOTHING MOVED" in second.changed, second.changed
    assert _hashes(game) == before, "the second click changed the game"

    piece.location.x += 0.01  # a further move after the first save
    bpy.context.view_layer.update()
    with _allow_game_hooks():
        third = armour_save.save_into_game("gear_chest_plate", profile, settings, out_dir=_folder("save_twice_3"))
    assert third.moved, third.changed
    third_total = _matrix(_read(game / "tools" / "models" / "gear_fit.json")["gear_chest_plate"])
    delta = third_total @ first_total.inverted()
    assert abs(delta.translation.x - 0.01) < 1e-5, f"not only the further 1 cm: {delta.translation}"
    assert delta.translation.length < 0.0101, delta.translation


def test_a_click_without_a_move_changes_nothing_in_the_game():
    game = _stand_in_game("save_nothing")
    _open_stage("save_nothing")
    _hide_piece(bpy.context.scene, "waist_belt")
    before = _snapshot(game)
    profile = _game_profile(game)
    settings = _settings(game)

    with _allow_game_hooks():
        result = armour_save.save_into_game(
            "gear_chest_plate", profile, settings, out_dir=_folder("save_nothing_out")
        )

    assert result.moved is False and result.followed is False, result
    assert result.summary() == "Nothing was moved in the stage, so the game did not change.", result.summary()
    assert _snapshot(game) == before, "a click without a move changed the game"
    assert not (game / "tools" / "models" / "gear_fit.json").exists(), "a click without a move wrote gear_fit.json"


# --- the game's own person rebuild --------------------------------------------------------------------------------


def _binary() -> str:
    return bpy.app.binary_path


def _run_fit_gear(script: Path, person: Path, out: Path, piece: Path) -> subprocess.CompletedProcess:
    """Run the game's real fit_gear.py for one chest piece in a background Blender."""
    command = [
        _binary(), "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(script), "--",
        str(person), str(out), "person_test", "--gear", f"chest:{piece}",
        "--tris", "80", "--tex", "64", "--voxel", "0.004", "--rigid",
    ]
    finished = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert finished.returncode == 0, finished.stdout + finished.stderr
    return finished


def _tiny_person(folder: Path) -> Path:
    """A small MPFB-like person: a Mixamo-style rig and a body mesh with the game's body vertex group."""
    bpy.ops.wm.read_homefile(use_empty=True)
    rig_data = bpy.data.armatures.new("BodyRig")
    rig = bpy.data.objects.new("Rig", rig_data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bones = rig_data.edit_bones
    hips = bones.new("mixamorig:Hips")
    hips.head, hips.tail = (0.0, 0.0, 0.9), (0.0, 0.0, 1.0)
    spine = bones.new("mixamorig:Spine2")
    spine.head, spine.tail, spine.parent = (0.0, 0.0, 1.2), (0.0, 0.0, 1.4), hips
    neck = bones.new("mixamorig:Neck")
    neck.head, neck.tail, neck.parent = (0.0, 0.0, 1.5), (0.0, 0.0, 1.6), spine
    head = bones.new("mixamorig:Head")
    head.head, head.tail, head.parent = (0.0, 0.0, 1.6), (0.0, 0.0, 1.8), neck
    left = bones.new("mixamorig:LeftArm")
    left.head, left.tail, left.parent = (0.25, 0.0, 1.45), (0.5, 0.0, 1.45), spine
    right = bones.new("mixamorig:RightArm")
    right.head, right.tail, right.parent = (-0.25, 0.0, 1.45), (-0.5, 0.0, 1.45), spine
    bpy.ops.object.mode_set(mode="OBJECT")

    mesh = bpy.data.meshes.new("Body")
    levels = [index * 0.05 for index in range(35)]
    verts = [(x, y, z) for z in levels for x, y in ((0.1, 0.08), (0.1, -0.08), (-0.1, -0.08), (-0.1, 0.08))]
    faces = []
    for ring in range(len(levels) - 1):
        base = ring * 4
        for side in range(4):
            faces.append((base + side, base + (side + 1) % 4, base + 4 + (side + 1) % 4, base + 4 + side))
    faces.append((0, 3, 2, 1))
    top = (len(levels) - 1) * 4
    faces.append((top, top + 1, top + 2, top + 3))
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    body = bpy.data.objects.new("Body", mesh)
    bpy.context.scene.collection.objects.link(body)
    body.parent = rig
    body.matrix_parent_inverse = rig.matrix_world.inverted()
    body.vertex_groups.new(name="body").add(list(range(len(verts))), 1.0, "REPLACE")
    body.modifiers.new("Armature", "ARMATURE").object = rig
    person = folder / "base_person.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(person), compress=True)
    return person


def _tiny_piece(folder: Path) -> Path:
    """A small box piece with one material, as a raw gear .glb the game's fit_gear.py imports."""
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=0.3)
    piece = bpy.context.object
    piece.name = piece.data.name = "piece"
    material = bpy.data.materials.new("piece_mat")
    material.use_nodes = True
    material.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.8, 0.25, 0.1, 1.0)
    piece.data.materials.append(material)
    path = folder / "piece.glb"
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=True)
    return path


def _stage_from_rebuilt(path: Path, stage: Path) -> None:
    """Turn a rebuilt person into the game's armour stage: its gear piece with the pivot in its middle."""
    bpy.ops.wm.open_mainfile(filepath=str(path))
    rig = next(obj for obj in bpy.data.objects if obj.type == "ARMATURE")
    piece = next(obj for obj in bpy.data.objects if obj.type == "MESH" and obj.name.startswith("gear_"))
    centre = sum((piece.matrix_world @ Vector(corner) for corner in piece.bound_box), Vector()) / 8
    piece.data.transform(Matrix.Translation(-centre))
    piece.location = centre
    piece.rotation_mode = "XYZ"
    bpy.context.view_layer.update()
    piece["fit_piece"] = piece.name
    piece["fit_person"] = rig.name
    piece["fit_start"] = [
        value for row in (rig.matrix_world.inverted() @ piece.matrix_world) for value in row
    ]
    bpy.ops.wm.save_as_mainfile(filepath=str(stage), compress=True)


def _centre(obj) -> Vector:
    return sum((obj.matrix_world @ Vector(corner) for corner in obj.bound_box), Vector()) / 8


def test_the_real_fit_gear_rebuild_puts_the_piece_at_the_saved_place():
    """Game-dependent: save a moved piece, then let the game's real fit_gear.py rebuild the person.

    The rebuild must put the piece where the stage has it, within 1 mm. A box piece and a move of 5 x the rebuild's
    4 mm voxel keep the remesh's own centre exact, so the check measures the saved place, not the remesh.
    """
    real = _real_game()
    if real is None or not (real / "tools" / "models" / "fit_gear.py").is_file():
        helpers.skip("no St. Operators game project with fit_gear.py in modeler.local.json")
    game = _stand_in_game("save_real_game")
    scripts = game / "tools" / "models"
    shutil.copyfile(real / "tools" / "models" / "fit_gear.py", scripts / "fit_gear.py")
    assets = _folder("save_real_assets")
    person = _tiny_person(assets)
    piece = _tiny_piece(assets)

    baseline = _folder("save_real_baseline")
    _run_fit_gear(scripts / "fit_gear.py", person, baseline, piece)
    rebuilt = baseline / "person_test.blend"
    assert rebuilt.is_file(), "the game's fit_gear.py wrote no person"

    stage = _folder("save_real_stage") / STAGE_NAME
    _stage_from_rebuilt(rebuilt, stage)
    bpy.ops.wm.open_mainfile(filepath=str(stage))
    scene = bpy.context.scene
    gear = next(obj for obj in scene.objects if obj.get("fit_piece"))
    gear.location.x += 0.02  # 5 x the rebuild's 4 mm voxel
    bpy.context.view_layer.update()
    expected = _centre(gear)

    profile = _game_profile(game)
    settings = _settings(game)
    real_before = _real_snapshot()
    with _allow_game_hooks():
        result = armour_save.save_into_game(gear.name, profile, settings, out_dir=_folder("save_real_out"))
    assert result.moved, result.changed
    assert (game / "tools" / "models" / "gear_fit.json").is_file(), "the game wrote no gear_fit.json"

    rebuilt_again = _folder("save_real_rebuilt")
    _run_fit_gear(scripts / "fit_gear.py", person, rebuilt_again, piece)
    bpy.ops.wm.open_mainfile(filepath=str(rebuilt_again / "person_test.blend"))
    rebuilt_piece = next(obj for obj in bpy.data.objects if obj.get("fit_piece") or obj.name.startswith("gear_"))
    actual = _centre(rebuilt_piece)
    distance = (actual - expected).length
    assert distance < 0.001, (
        f"the rebuilt piece is {distance * 1000:.2f} mm from the saved place: {actual} vs {expected}"
    )
    assert _real_snapshot() == real_before, "the real game project changed"


if __name__ == "__main__":
    helpers.run(globals())
