# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-15: open a project model – its .blend source when the profile names one, otherwise the .glb."""

import importlib
import shutil
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

open_model_module = importlib.import_module("kittens.core.open_model")
profiles_module = importlib.import_module("kittens.core.profiles")
settings_module = importlib.import_module("kittens.core.settings")

DATA = Path(__file__).resolve().parent / "data"
CUBE_GLB = DATA / "cube.glb"  # self-made 1 m x 1 m x 2 m box, +Y up glTF
SOURCE_RULE = {"kinds": [], "folder": "tools/models/blend/{name}.blend"}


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


def test_import_uses_the_profile_units_and_keeps_gltf_up_axis():
    root, model = _game("import")
    opened = open_model_module.open_model(model, _profile(), _settings(root))
    assert opened == model
    assert _dimensions() == (1.0, 1.0, 2.0), _dimensions()  # +Y up glTF comes back as +Z up in Blender
    centimetres = _profile(units="CENTIMETERS", source_rules=[])
    open_model_module.open_model(model, centimetres, _settings(root))
    assert _dimensions() == (0.01, 0.01, 0.02), _dimensions()


def test_import_refuses_an_up_axis_the_reader_cannot_do():
    root, model = _game("axis")
    try:
        open_model_module.open_model(model, _profile(up_axis="+Z", source_rules=[]), _settings(root))
    except open_model_module.OpenModelError as error:
        assert "+Z" in str(error), error
    else:
        raise AssertionError("no OpenModelError for an unsupported up axis")


def test_operator_opens_a_model():
    kittens = helpers.kittens()
    kittens.register()
    try:
        root, model = _game("operator")
        result = bpy.ops.kittens.open_model(filepath=str(model))
        assert result == {"FINISHED"}, result
        assert any(obj.type == "MESH" for obj in bpy.context.scene.objects)
    finally:
        kittens.unregister()


def test_open_model_prefers_the_blend_source():
    root, model = _game("prefers_source")
    source = _save_source(root)
    opened = open_model_module.open_model(model, _profile(), _settings(root))
    assert opened == source, f"the .blend source must win over the .glb: {opened}"
    assert Path(bpy.data.filepath) == source


if __name__ == "__main__":
    helpers.run(globals())
