# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-27: build the model catalog from the profile's folders."""

import importlib
import json
import os
import shutil
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

library = importlib.import_module("kittens.core.library")
open_model_module = importlib.import_module("kittens.core.open_model")
profiles_module = importlib.import_module("kittens.core.profiles")
settings_module = importlib.import_module("kittens.core.settings")

DATA = Path(__file__).resolve().parent / "data"
CUBE_GLB = DATA / "cube.glb"


def _profile(root, **overrides):
    values = {
        "id": "test_game",
        "name": "Test Game",
        "root": root,
        "model_folders": ["game/modules/*/models/*"],
        "source_rules": [{"kinds": [], "folder": "tools/models/blend/{name}.blend"}],
    }
    values.update(overrides)
    return profiles_module.Profile(**values)


def _settings(root):
    return settings_module.Settings(game_project=str(root))


def _game(name):
    """Make a throw-away game tree with models in several kinds and return (root, profile, settings)."""
    root = helpers.temp_dir() / name
    weapons = root / "game/modules/shooter/models/weapons"
    people = root / "game/modules/shooter/models/people"
    props = root / "game/modules/shooter/models/props"
    for folder in (weapons, people, props):
        folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(CUBE_GLB, weapons / "pistol_test.glb")
    shutil.copyfile(CUBE_GLB, people / "soldier_test.glb")
    shutil.copyfile(CUBE_GLB, props / "crate_test.glb")
    # editable source for the pistol
    source = root / "tools/models/blend/pistol_test.blend"
    source.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    return root, _profile(root), _settings(root)


def test_build_lists_every_model_with_kind_glb_and_source():
    root, profile, local = _game("lists")
    models = library.build(profile, local)
    assert len(models) == 3, [m.name for m in models]

    by_name = {entry.name: entry for entry in models}
    assert set(by_name) == {"pistol_test", "soldier_test", "crate_test"}, by_name
    assert by_name["pistol_test"].kind == "weapons"
    assert by_name["soldier_test"].kind == "people"
    assert by_name["crate_test"].kind == "props"
    assert by_name["pistol_test"].glb_path == root / "game/modules/shooter/models/weapons/pistol_test.glb"
    assert by_name["pistol_test"].source_path == root / "tools/models/blend/pistol_test.blend"
    assert by_name["soldier_test"].source_path is None
    assert by_name["crate_test"].source_path is None


def test_build_sorts_by_path():
    root, profile, local = _game("sort")
    models = library.build(profile, local)
    paths = [str(entry.glb_path) for entry in models]
    assert paths == sorted(paths, key=lambda value: value.casefold()), paths


def test_a_new_glb_appears_on_the_next_build():
    root, profile, local = _game("new_model")
    first = library.build(profile, local)
    assert len(first) == 3

    extra = root / "game/modules/shooter/models/props/extra_test.glb"
    shutil.copyfile(CUBE_GLB, extra)
    second = library.build(profile, local)
    names = {entry.name for entry in second}
    assert "extra_test" in names, names
    assert len(second) == 4


def test_build_writes_a_blender_asset_catalog():
    root, profile, local = _game("catalog")
    catalog_dir = helpers.temp_dir() / "catalog_out"
    library.build(profile, local, catalog_dir=catalog_dir)
    catalog = catalog_dir / library.CATALOG_FILE
    assert catalog.is_file(), catalog
    text = catalog.read_text(encoding="utf-8")
    assert "VERSION 1" in text
    for kind in ("weapons", "people", "props"):
        assert kind in text, (kind, text)


def test_build_returns_empty_without_a_game_project():
    profile = _profile(helpers.temp_dir() / "empty_game")
    assert library.build(profile, settings_module.Settings()) == []


def test_build_returns_empty_without_a_profile():
    root = helpers.temp_dir() / "no_profile"
    (root / "game/modules/shooter/models/weapons").mkdir(parents=True)
    shutil.copyfile(CUBE_GLB, root / "game/modules/shooter/models/weapons/x.glb")
    assert library.build(None, settings_module.Settings(game_project=str(root))) == []


if __name__ == "__main__":
    helpers.run(globals())
