# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-75: "Show on person" lists the person's armour pieces and shows one on the person.

The piece list, the stage view and the gizmos are tested with self-made files (a small Mixamo-style person with
``gear_`` meshes, and a stand-in armour stage on disk), so they need no game project. The whole button is tested with
a stand-in game that ships its own profile and a tiny ``fit_stage`` hook in a temp folder; the hook builds the
armour stage in this Blender, so nothing depends on the real game. The last test uses the real St. Operators armour
stage when this machine has one and is skipped otherwise.
"""

import contextlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

helpers.kittens()
armour_pick = importlib.import_module("kittens.tools.armour_pick")
panel = importlib.import_module("kittens.ui.panel")
profiles_module = importlib.import_module("kittens.core.profiles")
registry = importlib.import_module("kittens.core.registry")
settings_module = importlib.import_module("kittens.core.settings")

SAMPLE_GAME = helpers.REPO_ROOT / "samples" / "example_game"
STAGE_NAME = "armour_fit.blend"
SLOTS = ("chest_plate", "head_hood", "waist_belt")  # what the stand-in stage and its person have

# A stand-in game's fit_stage hook: the armour stage with one person, body, piece and label per slot, exactly the
# names and properties the game's own script makes. The target it got is written into the stage, so a test can see it.
STAGE_HOOK = '''
import os

import bpy


def person(scene, name, x):
    """A person as the game's stage makes it: a copy of the Mixamo rig, out of the way of selection."""
    data = bpy.data.armatures.new("BodyRig")
    rig = bpy.data.objects.new(name, data)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    hips = data.edit_bones.new("mixamorig:Hips")
    hips.head, hips.tail = (0.0, 0.0, 0.0), (0.0, 0.0, 0.2)
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.select_set(False)
    rig.location = (x, 0.0, 0.0)
    rig.hide_select = True
    return rig


def fit_stage(request):
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    scene["hook_target"] = str(request.target)
    for index, slot in enumerate(("chest_plate", "head_hood", "waist_belt")):
        person_obj = person(scene, "person_gear_" + slot, index * 1.3)
        bpy.ops.mesh.primitive_cube_add(size=1.8, location=(index * 1.3, 0.0, 0.9))
        body = bpy.context.object
        body.name = "body_" + slot
        body.parent = person_obj
        body.matrix_parent_inverse = person_obj.matrix_world.inverted()
        bpy.ops.mesh.primitive_cube_add(size=0.3, location=(index * 1.3, 0.0, 1.0))
        piece = bpy.context.object
        piece.name = piece.data.name = "gear_" + slot
        piece.parent = person_obj
        piece.matrix_parent_inverse = person_obj.matrix_world.inverted()
        piece["fit_piece"] = piece.name
        piece["fit_person"] = person_obj.name
        label = bpy.data.objects.new("label_" + slot, None)
        label.location = (index * 1.3, 0.0, 2.0)
        scene.collection.objects.link(label)
    out = os.path.join(str(request.out_dir), "armour_fit.blend")
    bpy.ops.wm.save_as_mainfile(filepath=out, compress=True)
    return request.done("armour stage built", [out])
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


def _settings(game=None) -> settings_module.Settings:
    return settings_module.Settings(game_project=str(game) if game is not None else "")


def _sample(name: str) -> Path:
    """A copy of the shipped sample game in the test's temp folder."""
    root = helpers.temp_dir() / name
    shutil.copytree(SAMPLE_GAME, root)
    return root


@contextlib.contextmanager
def _active_settings(game, profile=""):
    """Point the add-on's settings lookup at a temp file (the panel and the operator read it themselves)."""
    path = helpers.temp_dir() / "armour_settings.json"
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


def _space():
    """The biggest 3D view's space, or None."""
    areas = [area for area in bpy.context.screen.areas if area.type == "VIEW_3D"] if bpy.context.screen else []
    return areas[0].spaces.active if areas else None


def _snapshot(folder: Path) -> dict:
    """Every file of a small game folder with its content, to prove it stayed as it was.

    Python's bytecode cache for the hook file (``__pycache__``) is left out: it is what the import writes, not a
    change to the game's own files.
    """
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(Path(folder).rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def _git_status(folder: Path) -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(folder), "status", "--porcelain"], capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return "no git"


# --- the person and the pieces ------------------------------------------------------------------------------------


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
    spine = rig_data.edit_bones.new("mixamorig:Spine")
    spine.head, spine.tail, spine.parent = (0.0, 0.0, 0.2), (0.0, 0.0, 0.4), hips
    bpy.ops.object.mode_set(mode="OBJECT")
    return rig


def _gear(rig, name, location=(0.0, 0.0, 1.0)):
    """A gear piece as the game's fit_gear.py hangs it on the person: a mesh named gear_<slot>, parented to the rig."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(
        [(-0.1, -0.1, -0.1), (0.1, -0.1, -0.1), (0.1, 0.1, -0.1), (-0.1, 0.1, -0.1)],
        [],
        [(0, 1, 2, 3)],
    )
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = location
    obj.parent = rig
    obj.matrix_parent_inverse = rig.matrix_world.inverted()
    obj.modifiers.new("Armature", "ARMATURE").object = rig
    return obj


def _person_with_gear():
    """An empty file with one person and the three gear pieces of :data:`SLOTS`."""
    bpy.ops.wm.read_homefile(use_empty=True)
    rig = _rig()
    for index, slot in enumerate(SLOTS):
        _gear(rig, "gear_" + slot, location=(0.0, 0.0, 1.0 + index * 0.2))
    return rig


def _small_stage(path: Path) -> None:
    """A stand-in armour stage on disk, as the game's fit_stage.py -- armour writes it."""
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    for index, slot in enumerate(SLOTS):
        person = _rig(f"person_gear_{slot}")
        person.location = (index * 1.3, 0.0, 0.0)
        person.hide_select = True
        bpy.ops.mesh.primitive_cube_add(size=1.8, location=(index * 1.3, 0.0, 0.9))
        body = bpy.context.object
        body.name = f"body_{slot}"
        body.parent = person
        body.matrix_parent_inverse = person.matrix_world.inverted()
        bpy.ops.mesh.primitive_cube_add(size=0.3, location=(index * 1.3, 0.0, 1.0))
        piece = bpy.context.object
        piece.name = piece.data.name = f"gear_{slot}"
        piece.parent = person
        piece.matrix_parent_inverse = person.matrix_world.inverted()
        piece["fit_piece"] = piece.name
        piece["fit_person"] = person.name
        label = bpy.data.objects.new(f"label_{slot}", None)
        label.location = (index * 1.3, 0.0, 2.0)
        scene.collection.objects.link(label)
    loose = bpy.data.objects.new("loose", None)
    scene.collection.objects.link(loose)
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True)


def _stand_in_game(name: str) -> Path:
    """A temp game with its own profile and the STAGE_HOOK; it has no models, because the hook needs none."""
    game = _folder(name)
    (game / "models").mkdir()
    (game / "hooks.py").write_text(textwrap.dedent(STAGE_HOOK), encoding="utf-8")
    profile_folder = game / "kittens"
    profile_folder.mkdir()
    (profile_folder / profiles_module.PROFILE_FILE).write_text(
        json.dumps(
            {
                "name": "Armour Stand-in",
                "model_folders": ["models/*"],
                "hooks": {"fit_stage": "hooks.py"},
            }
        ),
        encoding="utf-8",
    )
    return game


# --- the piece list -----------------------------------------------------------------------------------------------


def test_the_piece_list_shows_the_persons_gear_with_its_slot():
    rig = _person_with_gear()
    bpy.ops.mesh.primitive_cube_add(size=0.2)
    bpy.context.object.name = "Body"  # the body is no gear piece
    pieces, problem = armour_pick.list_pieces()
    assert problem == "", problem
    assert [piece.slot for piece in pieces] == ["chest_plate", "head_hood", "waist_belt"], pieces
    assert [piece.name for piece in pieces] == ["gear_chest_plate", "gear_head_hood", "gear_waist_belt"], pieces
    assert "Slot 'head_hood'" in pieces[1].tooltip, pieces[1].tooltip
    assert armour_pick.slot_of("gear_rig_poncho") == "rig_poncho"
    assert armour_pick.list_pieces([rig])[0] == pieces


def test_a_file_without_a_person_or_gear_says_why_there_is_no_list():
    bpy.ops.wm.read_homefile(use_empty=True)
    pieces, problem = armour_pick.list_pieces()
    assert pieces == [] and problem == armour_pick.NO_PERSON, problem
    assert armour_pick.person_rigs() == []
    _rig()
    pieces, problem = armour_pick.list_pieces()
    assert pieces == [] and problem == armour_pick.NO_GEAR, problem


def test_a_profile_without_the_hook_lists_the_pieces_but_says_it_cannot_show_them():
    game = _sample("armour_nohook")
    profile = profiles_module.load("example")
    _person_with_gear()
    before = bpy.data.filepath
    with _active_settings(game, "example"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            record = []
            armour_pick.draw_armour_pick(FakeLayout(record))
            props = [item for item in record if item[0] == "prop"]
            assert props and props[0][2] == armour_pick.PIECE_PROPERTY, record
            shown = " ".join(item[1] for item in record if item[0] == "label")
            assert "does not support" in shown and "Example Game" in shown, shown
            items = armour_pick.piece_items(bpy.context.scene, bpy.context)
            assert [item[0] for item in items] == [armour_pick.PICK_PIECE, *[f"gear_{slot}" for slot in SLOTS]], items
            try:
                armour_pick.show_on_person("gear_head_hood", profile, _settings(game))
            except armour_pick.FitStageError as error:
                assert "does not support" in str(error), error
            else:
                raise AssertionError("the example profile built an armour stage")
        finally:
            kittens.unregister()
    assert bpy.data.filepath == before, "a refused show must not open a file"


# --- showing one piece --------------------------------------------------------------------------------------------


def test_show_stage_shows_one_piece_and_its_person_and_frames_it():
    stage = _folder("armour_stage") / STAGE_NAME
    _small_stage(stage)
    bpy.ops.wm.read_homefile(use_empty=True)
    space = _space()
    distance_before = space.region_3d.view_distance if space is not None else 0.0
    view = armour_pick.show_stage(stage, "gear_head_hood")
    scene = bpy.context.scene
    assert Path(bpy.data.filepath) == stage
    assert view.piece is scene.objects["gear_head_hood"], view.piece
    assert view.person is scene.objects["person_gear_head_hood"], view.person
    for obj in view.visible:
        assert not obj.hide_get() and not obj.hide_viewport, obj.name
    assert not scene.objects["body_head_hood"].hide_get(), "the chosen person's body must be visible"
    assert scene.objects["gear_chest_plate"].hide_get() and scene.objects["person_gear_chest_plate"].hide_get()
    assert scene.objects["body_chest_plate"].hide_get() and scene.objects["label_chest_plate"].hide_get()
    assert scene.objects["label_head_hood"].hide_get(), "labels stay out of the way"
    assert not scene.objects["loose"].hide_get(), "an object outside the stage stays visible"
    selected = {obj.name for obj in bpy.context.selected_objects}
    assert selected == {"gear_head_hood"}, f"only the piece stays selected: {selected}"
    assert bpy.context.view_layer.objects.active is scene.objects["gear_head_hood"]
    assert view.framed, "the view must be framed"
    space = _space()
    if space is not None:
        assert space.region_3d.view_distance < distance_before, "the view must zoom in"
        assert space.region_3d.view_distance < 10.0, space.region_3d.view_distance


def test_the_piece_can_be_moved_with_the_gizmos_at_once():
    stage = _folder("armour_gizmos") / STAGE_NAME
    _small_stage(stage)
    bpy.ops.wm.read_homefile(use_empty=True)
    view = armour_pick.show_stage(stage, "gear_waist_belt")
    piece = view.piece
    assert view.gizmos, "no 3D view to turn the gizmos on in"
    for flag in armour_pick.GIZMO_FLAGS:
        space = _space()
        assert getattr(space, flag) is True, f"the gizmo '{flag}' must be on"
    assert not piece.hide_select, "the piece must stay selectable for the gizmos"
    assert tuple(piece.lock_location) == (False, False, False), piece.lock_location
    assert tuple(piece.lock_rotation) == (False, False, False), piece.lock_rotation
    assert tuple(piece.lock_scale) == (False, False, False), "a locked piece cannot be moved with the gizmos"
    before = piece.matrix_world.translation.copy()
    piece.location.x += 0.1
    bpy.context.view_layer.update()
    assert (piece.matrix_world.translation - before).length > 0.05, "a move must show at once"


def test_a_piece_the_stage_does_not_have_is_named_before_the_file_is_replaced():
    stage = _folder("armour_stage_missing") / STAGE_NAME
    _small_stage(stage)
    bpy.ops.wm.read_homefile(use_empty=True)
    before = bpy.data.filepath
    try:
        armour_pick.show_stage(stage, "gear_greaves")
    except armour_pick.FitStageError as error:
        message = str(error)
        assert "gear_greaves" in message and "gear_chest_plate" in message, message
    else:
        raise AssertionError("a piece the stage does not have was shown")
    assert bpy.data.filepath == before, "the stage replaced the open file before it saw the piece was missing"


def test_a_piece_without_its_person_says_so():
    stage = _folder("armour_stage_no_person") / STAGE_NAME
    bpy.ops.wm.read_homefile(use_empty=True)
    piece = bpy.data.objects.new("gear_solo", None)
    piece["fit_piece"] = "gear_solo"
    bpy.context.scene.collection.objects.link(piece)
    stage.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(stage), compress=True)
    try:
        armour_pick.show_stage(stage, "gear_solo")
    except armour_pick.FitStageError as error:
        assert "person_gear_solo" in str(error), error
    else:
        raise AssertionError("a piece without its person was shown")


# --- the panel and the button -------------------------------------------------------------------------------------


def test_the_panel_draws_the_piece_list_button_and_how_to():
    _person_with_gear()
    game = _sample("armour_panel")
    with _active_settings(game, "example"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            sections = registry.sections()
            assert "Armour on person" in sections, list(sections)
            tools = sections["Armour on person"]
            assert "Show on person" in [tool.name for tool in tools], tools
            record = []
            panel.draw_sections(FakeLayout(record), {"Armour on person": tools})
            assert ("box",) in record and ("label", "Armour on person") in record, record
            props = [item for item in record if item[0] == "prop"]
            assert props and props[0][1] is bpy.context.scene, props
            assert props[0][2] == armour_pick.PIECE_PROPERTY, props
            assert ("operator", armour_pick.BL_IDNAME, "Show on person") in record, record
            shown = " ".join(item[1] for item in record if item[0] == "label")
            assert "armour stage opens" in shown and "gizmos" in shown, shown
        finally:
            kittens.unregister()


def test_the_tool_registers_its_piece_property_and_removes_it_again():
    kittens = helpers.kittens()
    assert not hasattr(bpy.types.Scene, armour_pick.PIECE_PROPERTY)
    kittens.register()
    try:
        assert hasattr(bpy.types.Scene, armour_pick.PIECE_PROPERTY), "the tool did not add its Piece property"
    finally:
        kittens.unregister()
    assert not hasattr(bpy.types.Scene, armour_pick.PIECE_PROPERTY), "the Piece property survived the unregister"


def test_the_untouched_button_asks_for_a_piece_before_it_builds_a_stage():
    game = _stand_in_game("armour_button_first")
    bpy.ops.wm.read_homefile(use_empty=True)
    with _active_settings(game):
        kittens = helpers.kittens()
        kittens.register()
        try:
            scene = bpy.context.scene
            assert scene.kittens_armour_piece == armour_pick.NO_PIECE, scene.kittens_armour_piece
            before = bpy.data.filepath
            assert bpy.ops.kittens.armour_pick() == {"CANCELLED"}
            assert bpy.data.filepath == before, "the button built a stage without a chosen piece"
        finally:
            kittens.unregister()


def test_the_button_builds_the_armour_stage_from_the_hook_and_shows_the_piece():
    game = _stand_in_game("armour_button")
    before = _snapshot(game)
    _person_with_gear()
    with _allow_game_hooks(), _active_settings(game):
        kittens = helpers.kittens()
        kittens.register()
        try:
            scene = bpy.context.scene
            items = armour_pick.piece_items(scene, bpy.context)
            assert [item[0] for item in items] == [armour_pick.PICK_PIECE, *[f"gear_{slot}" for slot in SLOTS]], items
            scene.kittens_armour_piece = "gear_waist_belt"
            result = bpy.ops.kittens.armour_pick()
            assert result == {"FINISHED"}, result
            opened = bpy.context.scene
            stage = Path(bpy.data.filepath)
            assert stage.name == STAGE_NAME, bpy.data.filepath
            assert str(game) not in str(stage), f"the stage must not be built inside the game: {stage}"
            assert Path(tempfile.gettempdir()) in stage.parents, f"the stage must live in a temp folder: {stage}"
            assert opened.get("hook_target") == "armour", "the hook must get the armour target, not the guns one"
            assert not opened.objects["gear_waist_belt"].hide_get()
            assert not opened.objects["person_gear_waist_belt"].hide_get()
            assert not opened.objects["body_waist_belt"].hide_get(), "the piece's person must be visible"
            assert opened.objects["gear_chest_plate"].hide_get()
            assert opened.objects["person_gear_chest_plate"].hide_get()
            assert opened.objects["label_chest_plate"].hide_get()
            assert opened.kittens_armour_piece == "gear_waist_belt", "the list must keep the piece that was shown"
        finally:
            kittens.unregister()
    assert _snapshot(game) == before, "the game project must stay as it is"


def test_the_real_armour_stage_shows_a_piece_and_the_game_stays_untouched():
    """Game-dependent: the real armour stage opens on one piece; the game repository is not changed."""
    try:
        local = helpers.settings()
    except Exception as error:  # noqa: BLE001
        helpers.skip(f"no local settings: {error}")
    game = local.game_project_path
    stage = game / "tools" / "models" / "fit" / STAGE_NAME if game is not None else None
    if stage is None or not stage.is_file():
        helpers.skip("no St. Operators armour stage on this machine")
    pieces = sorted(
        name for name in armour_pick._stage_object_names(stage) if name.startswith(armour_pick.GEAR_PREFIX)
    )
    if not pieces:
        helpers.skip("the armour stage has no gear pieces")
    status_before = _git_status(game)
    view = armour_pick.show_stage(stage, pieces[0])
    assert not view.piece.hide_get() and not view.person.hide_get(), "the piece and its person must be visible"
    assert view.person.name == f"person_{pieces[0]}", view.person.name
    assert view.framed, "the stage must be framed"
    assert _git_status(game) == status_before, "showing the stage must not change the game"


if __name__ == "__main__":
    helpers.run(globals())
