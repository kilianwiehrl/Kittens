# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-27: build the model catalog from the profile's folders.

The tests copy the shipped sample game (KIT-65) into their own temp folder and use the shipped ``example``
profile, so they need no game project on this machine.
"""

import importlib
import shutil
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

library = importlib.import_module("kittens.core.library")
profiles_module = importlib.import_module("kittens.core.profiles")
settings_module = importlib.import_module("kittens.core.settings")

DATA = Path(__file__).resolve().parent / "data"
CUBE_GLB = DATA / "cube.glb"
SAMPLE_GAME = helpers.REPO_ROOT / "samples" / "example_game"
MODEL_FOLDER = "game/example/models"


def _profile():
    return profiles_module.load("example")


def _settings(root):
    return settings_module.Settings(game_project=str(root))


def _game(name):
    """Copy the shipped sample game into a temp folder; return (root, profile, settings)."""
    root = helpers.temp_dir() / name
    shutil.copytree(SAMPLE_GAME, root)
    return root, _profile(), _settings(root)


def test_build_lists_every_model_with_kind_glb_and_source():
    root, profile, local = _game("lists")
    models = library.build(profile, local)
    assert len(models) == 5, [m.name for m in models]

    by_name = {entry.name: entry for entry in models}
    assert set(by_name) == {"slime", "slime_walk", "training_pistol", "watchtower", "worker"}, by_name
    assert by_name["watchtower"].kind == "buildings"
    assert by_name["slime"].kind == "monsters"
    assert by_name["slime_walk"].kind == "monsters"
    assert by_name["worker"].kind == "people"
    assert by_name["training_pistol"].kind == "weapons"
    assert all(entry.module == "example" for entry in models), models
    assert by_name["training_pistol"].glb_path == root / MODEL_FOLDER / "weapons/training_pistol.glb"
    assert by_name["training_pistol"].source_path == root / "sources/training_pistol.blend"
    assert by_name["slime"].source_path == root / "sources/slime.blend"
    assert by_name["slime_walk"].source_path is None, "a clip has no source of its own"
    assert by_name["watchtower"].source_path == root / "sources/watchtower.blend"
    assert by_name["worker"].source_path == root / "sources/worker.blend"


def test_build_sorts_by_path():
    root, profile, local = _game("sort")
    models = library.build(profile, local)
    paths = [str(entry.glb_path) for entry in models]
    assert paths == sorted(paths, key=lambda value: value.casefold()), paths


def test_a_new_glb_appears_on_the_next_build():
    root, profile, local = _game("new_model")
    first = library.build(profile, local)
    assert len(first) == 5

    extra = root / MODEL_FOLDER / "buildings/extra_test.glb"
    shutil.copyfile(CUBE_GLB, extra)
    second = library.build(profile, local)
    names = {entry.name for entry in second}
    assert "extra_test" in names, names
    assert len(second) == 6


def test_build_writes_a_blender_asset_catalog():
    root, profile, local = _game("catalog")
    catalog_dir = helpers.temp_dir() / "catalog_out"
    library.build(profile, local, catalog_dir=catalog_dir)
    catalog = catalog_dir / library.CATALOG_FILE
    assert catalog.is_file(), catalog
    text = catalog.read_text(encoding="utf-8")
    assert "VERSION 1" in text
    for kind in ("buildings", "monsters", "people", "weapons"):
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
    assert set(entries) == {"buildings", "monsters", "people", "weapons"}, entries
    assert entries["weapons"] == str(library.catalog_id("weapons")), entries


def _raises_library_error(call, words):
    try:
        call()
    except library.LibraryError as error:
        assert words in str(error), error
        return
    raise AssertionError(f"no LibraryError (expected one about {words!r})")


def test_without_a_game_project_build_says_so():
    profile = _profile()
    _raises_library_error(lambda: library.build(profile, settings_module.Settings()), "No game project")


def test_a_missing_game_folder_is_named():
    missing = helpers.temp_dir() / "moved_game"
    profile = _profile()
    settings = settings_module.Settings(game_project=str(missing))
    _raises_library_error(lambda: library.build(profile, settings), "does not exist")


def test_without_a_profile_build_says_so():
    root = helpers.temp_dir() / "no_profile"
    (root / MODEL_FOLDER / "weapons").mkdir(parents=True)
    shutil.copyfile(CUBE_GLB, root / MODEL_FOLDER / "weapons/x.glb")
    _raises_library_error(lambda: library.build(None, settings_module.Settings(game_project=str(root))),
                          "No profile")


def test_an_unknown_profile_is_named():
    root = helpers.temp_dir() / "unknown_profile"
    root.mkdir(parents=True, exist_ok=True)
    settings = settings_module.Settings(game_project=str(root), profile="no_such_game")
    _raises_library_error(lambda: library.build(None, settings), "no_such_game")


def test_a_game_without_models_is_an_empty_catalog():
    root = helpers.temp_dir() / "no_models"
    (root / MODEL_FOLDER / "weapons").mkdir(parents=True)
    assert library.build(_profile(), _settings(root), catalog_dir=helpers.temp_dir() / "no_models_out") == []


def test_only_glb_files_are_listed_like_the_check():
    root, profile, local = _game("gltf")
    shutil.copyfile(CUBE_GLB, root / MODEL_FOLDER / "buildings/loose.gltf")
    names = {entry.name for entry in library.build(profile, local)}
    assert "loose" not in names, names


if __name__ == "__main__":
    helpers.run(globals())
