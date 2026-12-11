# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-29: drag and drop / double-click opens the model from the browser."""

import importlib
import json
import os
import shutil
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

browser_open_module = importlib.import_module("kittens.ui.browser_open")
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


def test_open_from_browser_imports_a_glb_without_a_profile():
    root, model = _game("import_no_profile")
    opened = browser_open_module.open_from_browser(model)
    assert opened == model
    assert any(obj.type == "MESH" for obj in bpy.context.scene.objects)


def test_open_from_browser_prefers_the_blend_source():
    root, model = _game("prefers_source")
    source = _save_source(root)
    opened = browser_open_module.open_from_browser(model, _profile(), _settings(root))
    assert opened == source, f"the .blend source must win over the .glb: {opened}"
    assert Path(bpy.data.filepath) == source


def test_open_from_browser_reports_a_missing_model():
    missing = helpers.temp_dir() / "does_not_exist.glb"
    try:
        browser_open_module.open_from_browser(missing)
    except open_model_module.OpenModelError as error:
        assert str(missing) in str(error), error
    else:
        raise AssertionError("no OpenModelError for a missing model")


def test_browser_open_operator_opens_a_model():
    root, model = _game("operator")
    settings_file = helpers.temp_dir() / "operator_settings.json"
    settings_file.write_text(
        json.dumps({"game_project": str(root), "profile": ""}), encoding="utf-8"
    )
    old = os.environ.get(settings_module.ENV_VAR)
    os.environ[settings_module.ENV_VAR] = str(settings_file)
    kittens = helpers.kittens()
    kittens.register()
    try:
        result = bpy.ops.kittens.browser_open_model(model_path=str(model))
        assert result == {"FINISHED"}, result
        assert any(obj.type == "MESH" for obj in bpy.context.scene.objects)
    finally:
        kittens.unregister()
        if old is None:
            os.environ.pop(settings_module.ENV_VAR, None)
        else:
            os.environ[settings_module.ENV_VAR] = old


if __name__ == "__main__":
    helpers.run(globals())