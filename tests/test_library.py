# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-27: build the model catalog from the profile's folders."""

import importlib
import json
import os
import shutil
import sys
import uuid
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


def test_the_catalog_file_is_one_blender_reads():
    """Blender ignores the whole file unless its first non-comment line is the version (KIT-27 review)."""
    root, profile, local = _game("catalog_format")
    catalog_dir = helpers.temp_dir() / "catalog_format_out"
    library.build(profile, local, catalog_dir=catalog_dir)
    lines = (catalog_dir / library.CATALOG_FILE).read_text(encoding="utf-8").splitlines()
    content = [line for line in lines if line.strip() and not line.startswith("#")]
    assert content[0] == "VERSION 1", lines
    entries = {}
    for line in content[1:]:
        catalog_uuid, path, simple = line.split(":")
        uuid.UUID(catalog_uuid)
        assert path and simple, line
        entries[path] = catalog_uuid
    assert set(entries) == {"weapons", "people", "props"}, entries
    assert entries["weapons"] == str(library.catalog_id("weapons")), entries


def _raises_library_error(call, words):
    try:
        call()
    except library.LibraryError as error:
        assert words in str(error), error
        return
    raise AssertionError(f"no LibraryError (expected one about {words!r})")


def test_without_a_game_project_build_says_so():
    profile = _profile(helpers.temp_dir() / "empty_game")
    _raises_library_error(lambda: library.build(profile, settings_module.Settings()), "No game project")


def test_a_missing_game_folder_is_named():
    missing = helpers.temp_dir() / "moved_game"
    profile = _profile(missing)
    settings = settings_module.Settings(game_project=str(missing))
    _raises_library_error(lambda: library.build(profile, settings), "does not exist")


def test_without_a_profile_build_says_so():
    root = helpers.temp_dir() / "no_profile"
    (root / "game/modules/shooter/models/weapons").mkdir(parents=True)
    shutil.copyfile(CUBE_GLB, root / "game/modules/shooter/models/weapons/x.glb")
    _raises_library_error(lambda: library.build(None, settings_module.Settings(game_project=str(root))),
                          "No profile")


def test_an_unknown_profile_is_named():
    root = helpers.temp_dir() / "unknown_profile"
    root.mkdir(parents=True, exist_ok=True)
    settings = settings_module.Settings(game_project=str(root), profile="no_such_game")
    _raises_library_error(lambda: library.build(None, settings), "no_such_game")


def test_a_game_without_models_is_an_empty_catalog():
    root = helpers.temp_dir() / "no_models"
    (root / "game/modules/shooter/models/weapons").mkdir(parents=True)
    assert library.build(_profile(root), _settings(root), catalog_dir=helpers.temp_dir() / "no_models_out") == []


def test_only_glb_files_are_listed_like_the_check():
    root, profile, local = _game("gltf")
    shutil.copyfile(CUBE_GLB, root / "game/modules/shooter/models/props/loose.gltf")
    names = {entry.name for entry in library.build(profile, local)}
    assert "loose" not in names, names


if __name__ == "__main__":
    helpers.run(globals())
