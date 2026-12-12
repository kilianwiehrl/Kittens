# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-15: open a project model – its .blend source when the profile names one, otherwise the .glb."""

import importlib
import json
import os
import shutil
import sys
import types
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

open_model_module = importlib.import_module("kittens.core.open_model")
panel = importlib.import_module("kittens.ui.panel")
profiles_module = importlib.import_module("kittens.core.profiles")
settings_module = importlib.import_module("kittens.core.settings")

DATA = Path(__file__).resolve().parent / "data"
CUBE_GLB = DATA / "cube.glb"  # self-made 1 m x 1 m x 2 m box, +Y up glTF
SOURCE_RULE = {"kinds": [], "folder": "tools/models/blend/{name}.blend"}
BASE_RULE = {"kinds": [], "suffixes": ["_run", "_idle"]}


def _profile(**overrides):
    values = {
        "id": "test_game",
        "name": "Test Game",
        "root": helpers.temp_dir(),
        "model_folders": ["game/modules/*/models/*"],
        "source_rules": [dict(SOURCE_RULE)],
    }
    values.update(overrides)
    return profiles_module.Profile(**values)


def _settings(game):
    return settings_module.Settings(game_project=str(game))


def _game(name):
    """Make a throw-away game tree with one weapon model and return ``(root, model_path)``."""
    root = helpers.temp_dir() / name
    models = root / "game/modules/shooter/models/weapons"
    models.mkdir(parents=True)
    model = models / "pistol_test.glb"
    shutil.copyfile(CUBE_GLB, model)
    return root, model


def _save_source(root):
    """Save the current file as this model's editable source and return its path."""
    source = root / "tools/models/blend/pistol_test.blend"
    source.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    return source


def _gun_glb():
    """Self-made gun-like model: a 2 m box away from the origin with a ``Muzzle`` empty 0.5 m along +X."""
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=1)
    box = bpy.context.object
    box.location = (2, 0, 0)
    bpy.ops.object.empty_add(type="PLAIN_AXES")
    marker = bpy.context.object
    marker.name = "Muzzle"
    marker.parent = box
    marker.location = (0.5, 0, 0)
    path = helpers.temp_dir() / "gun_test.glb"
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=False)
    return path


def _mesh():
    bpy.context.view_layer.update()
    return next(obj for obj in bpy.context.scene.objects if obj.type == "MESH")


def _dimensions():
    return tuple(round(value, 3) for value in _mesh().dimensions)


def test_model_parts_reads_module_kind_and_name():
    root, model = _game("parts")
    parts = open_model_module.model_parts(model, _profile(), root)
    assert parts == {"name": "pistol_test", "module": "shooter", "kind": "weapons"}, parts


def test_find_source_follows_the_profile_rule():
    root, model = _game("source_rule")
    source = _save_source(root)
    assert open_model_module.find_source(model, _profile(), _settings(root)) == source


def test_find_source_returns_none_without_a_source_a_project_or_matching_kind():
    root, model = _game("no_source")
    profile = _profile()
    assert open_model_module.find_source(model, profile, _settings(root)) is None
    assert open_model_module.find_source(model, profile, settings_module.Settings()) is None
    _save_source(root)
    people_only = _profile(source_rules=[{"kinds": ["people"], "folder": "tools/models/blend/{name}.blend"}])
    assert open_model_module.find_source(model, people_only, _settings(root)) is None, "weapons must not match people"


def _clip_game(name, base_source=True):
    """A game tree with a base model and its clip; returns ``(root, clip_path, source_path)``."""
    root = helpers.temp_dir() / name
    models = root / "game/modules/shooter/models/monsters"
    models.mkdir(parents=True)
    for model in ("scorpion.glb", "scorpion_run.glb"):
        shutil.copyfile(CUBE_GLB, models / model)
    source = root / "tools/models/blend/scorpion.blend"
    if base_source:
        source.parent.mkdir(parents=True)
        source.write_bytes(b"blend")
    return root, models / "scorpion_run.glb", source


def test_find_base_maps_a_clip_to_its_base_source():
    root, clip, source = _clip_game("base_rule")
    assert open_model_module.find_base(clip, _profile(base_rules=[dict(BASE_RULE)]), _settings(root)) == source


def test_find_base_returns_none_without_a_rule_a_base_or_a_matching_kind():
    root, clip, _source = _clip_game("base_none")
    profile = _profile(base_rules=[dict(BASE_RULE)])
    # The base model itself is not a clip: its name carries no suffix.
    assert open_model_module.find_base(clip.parent / "scorpion.glb", profile, _settings(root)) is None
    assert open_model_module.find_base(clip, _profile(), _settings(root)) is None, "no rule, no base"
    assert open_model_module.find_base(clip, profile, settings_module.Settings()) is None, "no game project"
    people = _profile(base_rules=[{"kinds": ["people"], "suffixes": ["_run"]}])
    assert open_model_module.find_base(clip, people, _settings(root)) is None, "monsters must not match people"
    bare_root, bare_clip, _missing = _clip_game("base_missing", base_source=False)
    assert open_model_module.find_base(bare_clip, profile, _settings(bare_root)) is None, "no base source"
    short = clip.parent / "_run.glb"
    shutil.copyfile(CUBE_GLB, short)
    assert open_model_module.find_base(short, profile, _settings(root)) is None, "a suffix alone names no base"


def test_import_uses_the_profile_units_and_keeps_gltf_up_axis():
    root, model = _game("import")
    opened = open_model_module.open_model(model, _profile(), _settings(root))
    assert opened == model
    assert _dimensions() == (1.0, 1.0, 2.0), _dimensions()  # +Y up glTF comes back as +Z up in Blender
    centimetres = _profile(units="CENTIMETERS", source_rules=[])
    open_model_module.open_model(model, centimetres, _settings(root))
    assert _dimensions() == (0.01, 0.01, 0.02), _dimensions()


def test_import_starts_a_fresh_file_without_the_previous_path():
    root, model = _game("fresh")
    other = helpers.temp_dir() / "some_other_source.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(other))
    assert Path(bpy.data.filepath) == other

    opened = open_model_module.open_model(model, _profile(source_rules=[]), _settings(root))
    assert opened == model
    assert bpy.data.filepath == "", f"an imported model must not keep the old file path: {bpy.data.filepath}"
    remaining = list(bpy.context.scene.objects)
    assert len(remaining) == 1 and remaining[0].type == "MESH", [obj.name for obj in remaining]


def _window(*area_types):
    regions = [types.SimpleNamespace(type="HEADER"), types.SimpleNamespace(type="WINDOW")]
    areas = [types.SimpleNamespace(type=kind, regions=regions) for kind in area_types]
    return types.SimpleNamespace(screen=types.SimpleNamespace(areas=areas))


def test_the_import_gets_the_window_and_its_3d_view():
    # In a real window the file is replaced before the import, and the glTF reader's armature step then needs
    # bpy.context.object; without a window in the context it fails (wind_shark_attack, KIT-47 review).
    window = _window("FILE_BROWSER", "VIEW_3D")
    found = open_model_module._view_context(types.SimpleNamespace(windows=[window]))
    assert found["window"] is window and found["screen"] is window.screen
    assert found["area"].type == "VIEW_3D" and found["region"].type == "WINDOW", found


def test_the_import_gets_the_window_even_without_a_3d_view():
    window = _window("FILE_BROWSER")
    found = open_model_module._view_context(types.SimpleNamespace(windows=[window]))
    assert found == {"window": window, "screen": window.screen}, found


def test_the_import_runs_without_any_window():
    assert open_model_module._view_context(types.SimpleNamespace(windows=[])) == {}


def test_units_scale_children_once_and_move_roots():
    glb = _gun_glb()
    profile = _profile(units="CENTIMETERS", source_rules=[])
    open_model_module.open_model(glb, profile, _settings(glb.parent))
    bpy.context.view_layer.update()

    muzzle = bpy.data.objects["Muzzle"]
    assert tuple(round(value, 4) for value in muzzle.matrix_world.to_scale()) == (0.01, 0.01, 0.01), "double scale"
    box = _mesh()
    assert round(box.location.x, 4) == 0.02, f"the root must move with the model: {box.location.x}"
    assert round(muzzle.matrix_world.translation.x, 4) == 0.025, muzzle.matrix_world.translation


def test_import_refuses_an_up_axis_the_reader_cannot_do():
    root, model = _game("axis")
    try:
        open_model_module.open_model(model, _profile(up_axis="+Z", source_rules=[]), _settings(root))
    except open_model_module.OpenModelError as error:
        assert "+Z" in str(error), error
    else:
        raise AssertionError("no OpenModelError for an unsupported up axis")


def test_operator_opens_a_model():
    root, model = _game("operator")
    settings_file = helpers.temp_dir() / "operator_settings.json"
    settings_file.write_text(json.dumps({"game_project": str(root), "profile": ""}), encoding="utf-8")
    old = os.environ.get(settings_module.ENV_VAR)
    os.environ[settings_module.ENV_VAR] = str(settings_file)  # the same result on every machine
    kittens = helpers.kittens()
    kittens.register()
    try:
        result = bpy.ops.kittens.open_model(filepath=str(model))
        assert result == {"FINISHED"}, result
        assert any(obj.type == "MESH" for obj in bpy.context.scene.objects)
    finally:
        kittens.unregister()
        if old is None:
            os.environ.pop(settings_module.ENV_VAR, None)
        else:
            os.environ[settings_module.ENV_VAR] = old


def test_opening_a_model_keeps_the_kittens_workspace():
    kittens = helpers.kittens()
    kittens.register()
    try:
        workspace_module = importlib.import_module("kittens.ui.workspace")
        workspace_module.ensure_workspace(bpy.context)
        assert workspace_module.find_workspace() is not None
        root, model = _game("workspace")
        open_model_module.open_model(model, _profile(source_rules=[]), _settings(root))
        assert workspace_module.find_workspace() is not None, "importing a model must keep the Kittens workspace"
        _save_source(root)
        open_model_module.open_model(model, _profile(), _settings(root))
        assert workspace_module.find_workspace() is not None, "opening a .blend source must keep the Kittens workspace"
    finally:
        kittens.unregister()


def test_open_model_prefers_the_blend_source():
    root, model = _game("prefers_source")
    source = _save_source(root)
    opened = open_model_module.open_model(model, _profile(), _settings(root))
    assert opened == source, f"the .blend source must win over the .glb: {opened}"
    assert Path(bpy.data.filepath) == source


class FakeLayout:
    """Records what the panel draws, without a Blender interface."""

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


class FakeWindowManager:
    """Stands in for Blender's window manager and records the operator the file browser was asked for."""

    def __init__(self):
        self.calls = []

    def fileselect_add(self, browser_operator):
        self.calls.append(browser_operator)


def _point_settings_at(name, **values):
    """Write a settings file and make it the one ``settings.load()`` finds; returns the old environment value."""
    path = helpers.temp_dir() / name
    path.write_text(json.dumps(values), encoding="utf-8")
    old = os.environ.get(settings_module.ENV_VAR)
    os.environ[settings_module.ENV_VAR] = str(path)
    return old


def _restore_settings(old):
    if old is None:
        os.environ.pop(settings_module.ENV_VAR, None)
    else:
        os.environ[settings_module.ENV_VAR] = old


def test_the_open_browser_starts_in_the_game_model_folder():
    root = helpers.temp_dir() / "browser_folder"
    (root / "game/example/models/weapons").mkdir(parents=True)
    old = _point_settings_at("browser_folder_settings.json", game_project=str(root), profile="example")
    try:
        assert open_model_module.start_folder() == str(root / "game") + os.sep, open_model_module.start_folder()
        # The game project itself is the fallback when the profile's model folders do not exist there.
        bare = helpers.temp_dir() / "browser_folder_bare_game"
        bare.mkdir()
        bare_settings = settings_module.Settings(game_project=str(bare), profile="example")
        assert open_model_module.start_folder(bare_settings) == str(bare) + os.sep
        # No profile, no game project or a broken profile keeps Blender's last folder instead of failing.
        assert open_model_module.start_folder(settings_module.Settings(game_project=str(root))) == ""
        assert open_model_module.start_folder(settings_module.Settings()) == ""
        unknown = settings_module.Settings(game_project=str(root), profile="no_such_profile")
        assert open_model_module.start_folder(unknown) == ""
    finally:
        _restore_settings(old)


def test_the_open_operator_asks_for_a_file_when_it_has_no_path():
    root = helpers.temp_dir() / "browser_invoke"
    model_folder = root / "game/example/models/weapons"
    model_folder.mkdir(parents=True)
    model = model_folder / "training_pistol.glb"
    shutil.copyfile(CUBE_GLB, model)
    old = _point_settings_at("browser_invoke_settings.json", game_project=str(root), profile="example")
    try:
        # A Blender operator cannot be instantiated outside bpy.ops, so invoke runs on a stand-in that only has to
        # carry the filepath; it is the same invoke the panel button and F3 call.
        operator = types.SimpleNamespace(filepath="")
        window_manager = FakeWindowManager()
        context = types.SimpleNamespace(window_manager=window_manager)

        result = open_model_module.KITTENS_OT_open_model.invoke(operator, context, types.SimpleNamespace())
        assert result == {"RUNNING_MODAL"}, result
        assert window_manager.calls == [operator], "the browser must be asked for, not a model opened"
        assert Path(operator.filepath) == root / "game", operator.filepath

        # A path the operator already carries stays, so Blender opens its folder with that file selected.
        operator.filepath = str(model)
        open_model_module.KITTENS_OT_open_model.invoke(operator, context, types.SimpleNamespace())
        assert operator.filepath == str(model), operator.filepath
        assert len(window_manager.calls) == 2, "every invoke asks for the browser again"
    finally:
        _restore_settings(old)


def test_the_open_browser_asks_for_a_model_file_when_none_was_picked():
    """KIT-60: with no file picked Blender hands over the folder; that must not read as a missing model."""
    bpy.ops.wm.read_homefile(use_empty=True)
    before = list(bpy.context.scene.objects)
    root, _model = _game("browser_no_file")
    folder_like_model = root / "game/modules/weapons.glb"
    folder_like_model.mkdir(parents=True)  # a folder may carry a model's suffix
    for filepath in ("", str(root / "game/modules"), str(root / "game/modules") + os.sep, str(folder_like_model)):
        operator = types.SimpleNamespace(filepath=filepath)
        operator.reports = []
        operator.report = lambda typ, msg: operator.reports.append((typ, msg))
        result = open_model_module.KITTENS_OT_open_model.execute(operator, bpy.context)
        assert result == {"CANCELLED"}, (filepath, result)
        assert operator.reports == [({"ERROR"}, "Pick a .glb or .blend file")], (filepath, operator.reports)
    assert list(bpy.context.scene.objects) == before, "a cancelled open must change nothing in the scene"


def test_the_open_browser_still_reports_a_missing_model_file():
    """KIT-60: the pick hint must not hide a model file that is really gone."""
    missing = helpers.temp_dir() / "gone.glb"
    operator = types.SimpleNamespace(filepath=str(missing))
    operator.reports = []
    operator.report = lambda typ, msg: operator.reports.append((typ, msg))
    result = open_model_module.KITTENS_OT_open_model.execute(operator, bpy.context)
    assert result == {"CANCELLED"}, result
    assert len(operator.reports) == 1, operator.reports
    level, message = operator.reports[0]
    assert level == {"ERROR"} and "Model not found" in message and str(missing) in message, operator.reports


def test_a_broken_settings_file_is_reported_not_left_as_a_traceback():
    _root, model = _game("broken_settings")
    broken = helpers.temp_dir() / "broken_settings.json"
    broken.write_text("{ not json", encoding="utf-8")
    old = os.environ.get(settings_module.ENV_VAR)
    os.environ[settings_module.ENV_VAR] = str(broken)
    kittens = helpers.kittens()
    kittens.register()
    try:
        try:
            bpy.ops.kittens.open_model(filepath=str(model))
        except RuntimeError as error:
            assert broken.name in str(error), error
        else:
            raise AssertionError("a broken settings file was not reported")
    finally:
        kittens.unregister()
        _restore_settings(old)


def test_the_file_browser_shows_only_glb_and_blend_files():
    kittens = helpers.kittens()
    kittens.register()
    try:
        properties = bpy.ops.kittens.open_model.get_rna_type().properties
        assert "filter_glob" in properties, "the operator must give the file browser a filter"
        shown = properties["filter_glob"].default
        assert set(shown.split(";")) == {"*.glb", "*.blend"}, shown
    finally:
        kittens.unregister()


def test_the_panel_draws_the_open_button_with_its_how_to():
    kittens = helpers.kittens()
    kittens.register()
    try:
        record = []
        panel.draw_open_box(FakeLayout(record))
        assert record.count(("box",)) == 1, record
        assert ("label", panel.OPEN_BOX_TITLE) in record, record
        assert ("operator", open_model_module.OPEN_MODEL_ID, "Open model") in record, record
        shown = " ".join(item[1] for item in record if item[0] == "label")
        assert ".glb" in shown and ".blend" in shown, record
    finally:
        kittens.unregister()


def test_the_main_panel_draws_open_above_save():
    bpy.ops.wm.read_homefile(use_empty=True)
    kittens = helpers.kittens()
    kittens.register()
    try:
        record = []

        class FakePanel:
            layout = FakeLayout(record)

        panel.KITTENS_PT_main.draw(FakePanel(), bpy.context)
        open_at = record.index(("operator", open_model_module.OPEN_MODEL_ID, "Open model"))
        save_at = record.index(("operator", panel.SAVE_PANEL_ID, "Save model"))
        assert open_at < save_at, record
    finally:
        kittens.unregister()


if __name__ == "__main__":
    helpers.run(globals())
