# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-32: "Show on person" picks a gun, builds the fitting stage and frames it on the test person.

The gun list and the markers use the shipped sample game and the ``example`` profile (KIT-65), so they need no game
project. The whole button is tested with a stand-in game that ships its own profile and a tiny ``fit_stage`` hook in
a temp folder; the hook builds the stage in this Blender, so nothing depends on the real game. The last test uses the
real St. Operators fitting stage when this machine has one and is skipped otherwise.
"""

import contextlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

helpers.kittens()
fit_pick = importlib.import_module("kittens.tools.fit_pick")
panel = importlib.import_module("kittens.ui.panel")
profiles_module = importlib.import_module("kittens.core.profiles")
registry = importlib.import_module("kittens.core.registry")
settings_module = importlib.import_module("kittens.core.settings")

SAMPLE_GAME = helpers.REPO_ROOT / "samples" / "example_game"
PISTOL = "game/example/models/weapons/training_pistol.glb"
CUBE = Path(__file__).resolve().parent / "data" / "cube.glb"
STAGE_NAME = "guns_fit.blend"

# A stand-in game's fit_stage hook: two guns, each with a person and a body, exactly the names the real stage uses.
STAGE_HOOK = '''
import os

import bpy


def fit_stage(request):
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    for index, name in enumerate(("alpha", "beta")):
        gun = bpy.data.objects.new("gun_" + name, None)
        gun.empty_display_size = 0.2
        gun.location = (index * 1.3, 0.0, 1.2)
        gun["fit_gun"] = name
        gun["fit_person"] = "person_" + name
        scene.collection.objects.link(gun)
        person = bpy.data.objects.new("person_" + name, None)
        person.location = (index * 1.3, 0.0, 0.0)
        person.hide_select = True
        scene.collection.objects.link(person)
        bpy.ops.mesh.primitive_cube_add(size=1.8, location=(index * 1.3, 0.0, 0.9))
        body = bpy.context.object
        body.name = "body_" + name
        body.parent = person
        body.matrix_parent_inverse = person.matrix_world.inverted()
        label = bpy.data.objects.new("label_" + name, None)
        label.location = (index * 1.3, 0.0, 2.0)
        scene.collection.objects.link(label)
    stage = os.path.join(str(request.out_dir), "guns_fit.blend")
    bpy.ops.wm.save_as_mainfile(filepath=stage, compress=True)
    return request.done("stage built", [stage])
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


def _settings(game) -> settings_module.Settings:
    return settings_module.Settings(game_project=str(game))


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


def _space():
    """The biggest 3D view's space, or None."""
    areas = [area for area in bpy.context.screen.areas if area.type == "VIEW_3D"] if bpy.context.screen else []
    return areas[0].spaces.active if areas else None


def _git_status(folder: Path) -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(folder), "status", "--porcelain"], capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return "no git"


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
    """A temp game with two gun models, one other model, its own profile and the STAGE_HOOK."""
    game = _folder(name)
    weapons = game / "models" / "weapons"
    weapons.mkdir(parents=True)
    for gun in ("alpha", "beta"):
        shutil.copyfile(SAMPLE_GAME / PISTOL, weapons / f"{gun}.glb")
    people = game / "models" / "people"
    people.mkdir(parents=True)
    shutil.copyfile(CUBE, people / "worker.glb")
    (game / "hooks.py").write_text(textwrap.dedent(STAGE_HOOK), encoding="utf-8")
    profile_folder = game / "kittens"
    profile_folder.mkdir()
    (profile_folder / profiles_module.PROFILE_FILE).write_text(
        json.dumps(
            {
                "name": "Fit Stand-in",
                "model_folders": ["models/*"],
                "markers": {"muzzle": "Muzzle", "grip": "Grip"},
                "hooks": {"fit_stage": "hooks.py"},
            }
        ),
        encoding="utf-8",
    )
    return game


def test_the_gun_list_is_the_catalog_filtered_by_the_muzzle_marker():
    game = _sample("fit_list")
    profile = profiles_module.load("example")
    guns, problem = fit_pick.list_guns(profile, _settings(game), refresh=True)
    assert [gun.name for gun in guns] == ["training_pistol"], (guns, problem)
    assert problem == ""
    assert guns[0].glb_path == game / PISTOL
    assert guns[0].kind == "weapons" and guns[0].module == "example"
    assert "training_pistol.glb" in guns[0].tooltip
    # The other sample models have no Muzzle, so they are no guns.
    assert fit_pick.find_gun("worker", profile, _settings(game)) is None
    assert fit_pick.find_gun("training_pistol", profile, _settings(game)).name == "training_pistol"


def test_a_list_without_a_game_or_a_muzzle_marker_says_why():
    profile = profiles_module.load("example")
    guns, problem = fit_pick.list_guns(profile, settings_module.Settings(), refresh=True)
    assert guns == [] and "game project" in problem.lower(), problem
    no_marker = profiles_module.Profile(
        id="no_marker", name="No Marker", root=helpers.temp_dir(), model_folders=["models/*"], markers={}
    )
    guns, problem = fit_pick.list_guns(no_marker, _settings(helpers.temp_dir()), refresh=True)
    assert guns == [] and "muzzle marker" in problem, problem


def test_marker_matrices_match_where_the_glTF_reader_puts_the_markers():
    profile = profiles_module.load("example")
    glb = SAMPLE_GAME / PISTOL
    matrices = fit_pick.marker_matrices(glb, fit_pick.marker_names(profile))
    assert set(matrices) == {"Muzzle", "Grip"}, matrices
    assert matrices["Grip"].translation.length < 1e-6, "the grip sits at the model's origin"
    assert (matrices["Muzzle"].translation - Vector((0.19, 0.0, 0.07))).length < 1e-5, matrices["Muzzle"]
    bpy.ops.wm.read_homefile(use_empty=True)
    before = set(bpy.data.objects)
    try:
        bpy.ops.import_scene.gltf(filepath=str(glb))
        imported = {
            obj.name.split(".")[0]: obj for obj in bpy.data.objects if obj not in before and obj.type == "EMPTY"
        }
        for name, matrix in matrices.items():
            assert name in imported, (name, imported)
            assert (imported[name].matrix_world.translation - matrix.translation).length < 1e-4, name
    finally:
        for obj in [obj for obj in bpy.data.objects if obj not in before]:
            bpy.data.objects.remove(obj, do_unlink=True)


def test_a_file_that_is_not_a_glb_is_reported():
    path = _folder("fit_bad") / "not_a_glb.glb"
    path.write_text("not binary", encoding="utf-8")
    try:
        fit_pick.marker_matrices(path, ["Muzzle"])
    except ValueError as error:
        assert "not a .glb" in str(error), error
    else:
        raise AssertionError("a text file was read as a .glb")


def test_markers_become_visible_children_of_the_stage_gun():
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=0.2)
    gun = bpy.context.object
    gun.name = "gun_training_pistol"
    gun.matrix_world = Matrix.Translation((3.0, 0.0, 1.0)) @ Matrix.Rotation(0.4, 4, "Z") @ Matrix.Scale(2.0, 4)
    profile = profiles_module.load("example")
    markers = fit_pick.add_markers(gun, SAMPLE_GAME / PISTOL, profile)
    assert [marker.name for marker in markers] == ["Muzzle", "Grip"], markers
    for marker in markers:
        assert marker.parent is gun, marker.name
        assert not marker.hide_get() and not marker.hide_viewport, marker.name
    expected = gun.matrix_world @ Vector((0.19, 0.0, 0.07))
    assert (bpy.data.objects["Muzzle"].matrix_world.translation - expected).length < 1e-4
    again = fit_pick.add_markers(gun, SAMPLE_GAME / PISTOL, profile)
    assert [marker.name for marker in again] == ["Muzzle", "Grip"]
    assert len([obj for obj in bpy.data.objects if obj.name.split(".")[0] == "Muzzle"]) == 1, "a second call duplicates"


def test_show_stage_reveals_one_gun_its_markers_and_person_and_frames_them():
    stage = _folder("fit_stage") / STAGE_NAME
    _small_stage(stage)
    bpy.ops.wm.read_homefile(use_empty=True)
    space = _space()
    distance_before = space.region_3d.view_distance if space is not None else 0.0
    view = fit_pick.show_stage(stage, "beta", profiles_module.load("example"), SAMPLE_GAME / PISTOL)
    scene = bpy.context.scene
    assert Path(bpy.data.filepath) == stage
    assert view.gun is scene.objects["gun_beta"] and view.person is scene.objects["person_beta"]
    assert [marker.name for marker in view.markers] == ["Muzzle", "Grip"], view.markers
    for obj in view.visible:
        assert not obj.hide_get() and not obj.hide_viewport, obj.name
    assert not scene.objects["body_beta"].hide_get(), "the chosen person's body must be visible"
    assert scene.objects["gun_alpha"].hide_get() and scene.objects["person_alpha"].hide_get()
    assert scene.objects["body_alpha"].hide_get() and scene.objects["label_alpha"].hide_get()
    assert not scene.objects["loose"].hide_get(), "an object outside the stage stays visible"
    selected = {obj.name for obj in bpy.context.selected_objects}
    assert selected == {"gun_beta", "Muzzle", "Grip"}, f"only the gun and its markers stay selected: {selected}"
    assert view.framed, "the view must be framed"
    space = _space()
    if space is not None:
        assert space.region_3d.view_distance < distance_before, "the view must zoom in"
        assert space.region_3d.view_distance < 10.0, space.region_3d.view_distance


def test_a_gun_the_stage_does_not_have_is_named_before_the_file_is_replaced():
    stage = _folder("fit_stage_missing") / STAGE_NAME
    _small_stage(stage)
    bpy.ops.wm.read_homefile(use_empty=True)
    before = bpy.data.filepath
    try:
        fit_pick.show_stage(stage, "gamma", profiles_module.load("example"), None)
    except fit_pick.FitStageError as error:
        message = str(error)
        assert "gamma" in message and "alpha" in message and "beta" in message, message
    else:
        raise AssertionError("a gun the stage does not have was shown")
    assert bpy.data.filepath == before, "the stage replaced the open file before it saw the gun was missing"


def test_a_stage_gun_outside_the_catalog_opens_without_markers():
    stage = _folder("fit_stage_extra") / STAGE_NAME
    bpy.ops.wm.read_homefile(use_empty=True)
    gun = bpy.data.objects.new("gun_zeta", None)
    gun["fit_gun"] = "zeta"
    bpy.context.scene.collection.objects.link(gun)
    person = bpy.data.objects.new("person_zeta", None)
    bpy.context.scene.collection.objects.link(person)
    stage.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(stage), compress=True)
    game = _sample("fit_extra")
    with _active_settings(game, "example"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            view = fit_pick.show_stage(stage, "zeta", profiles_module.load("example"), None)
            assert view.markers == (), "a gun outside the catalog has no .glb to read markers from"
            assert Path(bpy.data.filepath) == stage
        finally:
            kittens.unregister()


def test_a_gun_without_its_person_says_so():
    stage = _folder("fit_stage_no_person") / STAGE_NAME
    bpy.ops.wm.read_homefile(use_empty=True)
    gun = bpy.data.objects.new("gun_solo", None)
    bpy.context.scene.collection.objects.link(gun)
    gun["fit_gun"] = "solo"
    stage.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(stage), compress=True)
    try:
        fit_pick.show_stage(stage, "solo", profiles_module.load("example"), None)
    except fit_pick.FitStageError as error:
        assert "person_solo" in str(error), error
    else:
        raise AssertionError("a gun without its person was shown")


def test_a_profile_without_the_hook_says_it_cannot_show_a_gun():
    game = _sample("fit_nohook")
    profile = profiles_module.load("example")
    before = bpy.data.filepath
    try:
        fit_pick.show_on_person("training_pistol", profile, _settings(game))
    except fit_pick.FitStageError as error:
        message = str(error)
        assert "does not support" in message and "Example Game" in message, message
    else:
        raise AssertionError("the example profile built a fitting stage")
    assert bpy.data.filepath == before, "a refused show must not open a file"


def test_the_panel_draws_the_gun_list_button_and_how_to():
    game = _sample("fit_panel")
    with _active_settings(game, "example"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            sections = registry.sections()
            assert "Fit in hands" in sections, list(sections)
            tools = sections["Fit in hands"]
            # The section grows a tool per sub-task (KIT-33 adds "Show walking / reloading"); this test owns one.
            assert "Show on person" in [tool.name for tool in tools], tools
            record = []
            panel.draw_sections(FakeLayout(record), {"Fit in hands": tools})
            assert ("box",) in record and ("label", "Fit in hands") in record, record
            props = [item for item in record if item[0] == "prop"]
            assert props and props[0][1] is bpy.context.scene and props[0][2] == fit_pick.GUN_PROPERTY, props
            assert ("operator", fit_pick.BL_IDNAME, "Show on person") in record, record
            shown = " ".join(item[1] for item in record if item[0] == "label")
            assert "fitting stage" in shown and "in the test person's hands" in shown, shown
        finally:
            kittens.unregister()


def test_the_tool_registers_its_gun_property_and_removes_it_again():
    kittens = helpers.kittens()
    assert not hasattr(bpy.types.Scene, fit_pick.GUN_PROPERTY)
    kittens.register()
    try:
        assert hasattr(bpy.types.Scene, fit_pick.GUN_PROPERTY), "the tool did not add its Gun property"
    finally:
        kittens.unregister()
    assert not hasattr(bpy.types.Scene, fit_pick.GUN_PROPERTY), "the Gun property survived the unregister"


def test_without_guns_the_panel_explains_and_the_button_asks_for_a_gun():
    game = _folder("fit_empty_game")
    with _active_settings(game, "example"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            scene = bpy.context.scene
            assert scene.kittens_fit_gun == fit_pick.NO_GUN, scene.kittens_fit_gun
            record = []
            fit_pick.draw_fit_pick(FakeLayout(record))
            assert [item for item in record if item[0] == "label"], record
            assert not [item for item in record if item[0] == "prop"], "no empty Gun list"
            # A warning is not an error: the button stops without building a stage.
            assert bpy.ops.kittens.fit_pick() == {"CANCELLED"}
        finally:
            kittens.unregister()


def test_the_button_reports_a_profile_without_the_hook():
    game = _sample("fit_nohook_button")
    with _active_settings(game, "example"):
        kittens = helpers.kittens()
        kittens.register()
        try:
            bpy.context.scene.kittens_fit_gun = "training_pistol"
            try:
                bpy.ops.kittens.fit_pick()
            except RuntimeError as error:
                assert "does not support" in str(error), error
            else:
                raise AssertionError("the button showed a gun with a profile that has no fit_stage hook")
        finally:
            kittens.unregister()


def test_the_untouched_button_asks_for_a_gun_before_it_builds_a_stage():
    game = _stand_in_game("fit_pick_first")
    bpy.ops.wm.read_homefile(use_empty=True)
    with _allow_game_hooks(), _active_settings(game):
        kittens = helpers.kittens()
        kittens.register()
        try:
            scene = bpy.context.scene
            assert scene.kittens_fit_gun == fit_pick.PICK_GUN, "the first item must be the pick-a-gun line"
            before = bpy.data.filepath
            assert bpy.ops.kittens.fit_pick() == {"CANCELLED"}
            assert bpy.data.filepath == before, "the button built a stage without a chosen gun"
        finally:
            kittens.unregister()


def test_the_button_builds_the_stage_from_the_hook_and_shows_the_chosen_gun():
    game = _stand_in_game("fit_button")
    with _allow_game_hooks(), _active_settings(game):
        kittens = helpers.kittens()
        kittens.register()
        try:
            scene = bpy.context.scene
            items = fit_pick.gun_items(scene, bpy.context)
            assert [item[0] for item in items] == [fit_pick.PICK_GUN, "alpha", "beta"], items
            scene.kittens_fit_gun = "beta"
            result = bpy.ops.kittens.fit_pick()
            assert result == {"FINISHED"}, result
            opened = bpy.context.scene
            assert Path(bpy.data.filepath).name == STAGE_NAME, bpy.data.filepath
            assert opened.kittens_fit_gun == "beta", "the panel must keep showing the gun that was shown"
            assert not opened.objects["gun_beta"].hide_get() and not opened.objects["person_beta"].hide_get()
            assert not opened.objects["body_beta"].hide_get()
            assert opened.objects["gun_alpha"].hide_get() and opened.objects["person_alpha"].hide_get()
            assert opened.objects["body_alpha"].hide_get() and opened.objects["label_alpha"].hide_get()
            assert opened.objects["Muzzle"].parent is opened.objects["gun_beta"]
            assert opened.objects["Grip"].parent is opened.objects["gun_beta"]
            assert not opened.objects["Muzzle"].hide_get()
        finally:
            kittens.unregister()


def test_the_real_stage_shows_a_gun_and_the_game_stays_untouched():
    """Game-dependent: the real fitting stage opens on one gun; the game repository is not changed."""
    try:
        local = helpers.settings()
    except Exception as error:  # noqa: BLE001
        helpers.skip(f"no local settings: {error}")
    game = local.game_project_path
    stage = game / "tools" / "models" / "fit" / STAGE_NAME if game is not None else None
    gun_glb = game / "game" / "modules" / "shooter" / "models" / "weapons" / "rifle_assault.glb" if game else None
    if stage is None or gun_glb is None or not stage.is_file() or not gun_glb.is_file():
        helpers.skip("no St. Operators fitting stage on this machine")
    status_before = _git_status(game)
    view = fit_pick.show_stage(stage, "rifle_assault", profiles_module.load("st_operators"), gun_glb)
    assert not view.gun.hide_get() and not view.person.hide_get(), "the gun and its person must be visible"
    assert [marker.name for marker in view.markers] == ["Muzzle", "Grip", "Support", "Magazine"], view.markers
    assert view.framed, "the stage must be framed"
    assert _git_status(game) == status_before, "showing the stage must not change the game"


if __name__ == "__main__":
    helpers.run(globals())
