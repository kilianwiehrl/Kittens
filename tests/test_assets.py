# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-62: create and refresh real Blender Asset Browser entries in headless mode."""

import importlib
import sys
import types
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

assets = importlib.import_module("kittens.core.assets")
library = importlib.import_module("kittens.core.library")
previews = importlib.import_module("kittens.core.previews")
settings_module = importlib.import_module("kittens.core.settings")


def _samples(folder):
    folder.mkdir(parents=True, exist_ok=True)
    models = []
    pictures = []
    for name, kind in (("pistol_45", "weapons"), ("warehouse", "buildings")):
        model_path = folder / f"{name}.glb"
        model_path.write_bytes(b"self-made test model")
        picture_path = folder / f"{name}.png"
        image = bpy.data.images.new(f"{name} preview", width=8, height=8, alpha=True)
        image.pixels.foreach_set([0.25, 0.6, 0.9, 1.0] * 64)
        image.filepath_raw = str(picture_path)
        image.file_format = "PNG"
        image.save()
        bpy.data.images.remove(image)

        models.append(library.ModelEntry(name, "test_module", kind, model_path))
        pictures.append(previews.Preview(model_path, image_path=picture_path))
    return models, pictures


def _read_objects(blend_path):
    with bpy.data.libraries.load(str(blend_path), link=False) as (source, destination):
        destination.objects = list(source.objects)
    return list(destination.objects)


def _remove_objects(objects):
    for obj in objects:
        if obj is not None and obj.name in bpy.data.objects:
            bpy.data.objects.remove(obj, do_unlink=True)


def test_written_blend_contains_assets_and_metadata():
    folder = helpers.temp_dir() / "asset-library-test"
    models, pictures = _samples(folder / "inputs")
    result = assets.write_assets(models, pictures, folder / "library")

    assert result.asset_count == 2
    assert not result.errors
    assert result.library_path.is_file()
    catalog_file = folder / "library" / library.CATALOG_FILE
    catalog_text = catalog_file.read_text(encoding="utf-8")
    assert str(library.catalog_id("weapons")) in catalog_text
    assert str(library.catalog_id("buildings")) in catalog_text

    objects = _read_objects(result.library_path)
    try:
        assert len(objects) == 2
        by_name = {obj.name: obj for obj in objects}
        for model in models:
            obj = by_name[model.name]
            assert obj.asset_data is not None
            assert obj.asset_data.catalog_id == str(library.catalog_id(model.kind))
            assert obj.asset_data[assets.MODEL_PATH_PROPERTY] == str(model.glb_path.resolve())
            assert assets.MODEL_PATH_PROPERTY not in obj.keys(), "the path belongs to the asset's metadata"
            assert obj.preview is not None and any(obj.preview.image_size)
            assert obj.type == "EMPTY", "the asset is a light stand-in, not the imported model"
    finally:
        _remove_objects(objects)


def test_second_write_removes_models_that_disappeared():
    folder = helpers.temp_dir() / "asset-library-refresh-test"
    models, pictures = _samples(folder / "inputs")
    library_dir = folder / "library"
    first = assets.write_assets(models, pictures, library_dir)
    first_objects = _read_objects(first.library_path)
    _remove_objects(first_objects)

    second = assets.write_assets(models[:1], pictures[:1], library_dir)
    objects = _read_objects(second.library_path)
    try:
        assert second.asset_count == 1
        assert [obj.name for obj in objects] == [models[0].name]
    finally:
        _remove_objects(objects)


def test_asset_library_preference_is_added_once():
    folder = helpers.temp_dir() / "asset-library-preferences-test"
    models, pictures = _samples(folder / "inputs")
    library_dir = folder / "library"
    assets.write_assets(models, pictures, library_dir)
    assets.write_assets(models, pictures, library_dir)

    entries = [
        item for item in bpy.context.preferences.filepaths.asset_libraries
        if item.name == assets.ASSET_LIBRARY_NAME and Path(item.path).resolve() == library_dir.resolve()
    ]
    assert len(entries) == 1


def test_right_click_and_the_button_read_the_written_path():
    """KIT-29 reads the path through the asset's metadata; the written asset must carry it there."""
    browser_open = importlib.import_module("kittens.ui.browser_open")
    assert browser_open.ASSET_PATH_PROP == assets.MODEL_PATH_PROPERTY
    folder = helpers.temp_dir() / "asset-library-kit29-test"
    models, pictures = _samples(folder / "inputs")
    result = assets.write_assets(models, pictures, folder / "library")
    objects = _read_objects(result.library_path)
    try:
        for obj in objects:
            item = types.SimpleNamespace(name=obj.name, metadata=obj.asset_data)  # as the Asset Browser gives it
            model = next(model for model in models if model.name == obj.name)
            assert browser_open._asset_model_path(item) == str(model.glb_path.resolve())
    finally:
        _remove_objects(objects)


def test_a_model_without_a_picture_is_listed_and_the_rest_written():
    folder = helpers.temp_dir() / "asset-library-missing-picture"
    models, pictures = _samples(folder / "inputs")
    pictures[1] = previews.Preview(models[1].glb_path, error="animation clip with no mesh of its own")
    result = assets.write_assets(models, pictures, folder / "library")
    assert result.asset_count == 1, result
    assert len(result.errors) == 1 and "animation clip" in result.errors[0], result.errors
    objects = _read_objects(result.library_path)
    try:
        assert [obj.name for obj in objects] == [models[0].name]
    finally:
        _remove_objects(objects)


def test_the_library_is_refused_inside_the_game_project():
    folder = helpers.temp_dir() / "asset-library-in-game"
    models, pictures = _samples(folder / "inputs")
    game = folder / "game"
    game.mkdir()
    settings = settings_module.Settings(game_project=str(game))
    try:
        assets.write_assets(models, pictures, game / "assets", settings=settings)
    except assets.AssetError as error:
        assert "game project" in str(error), error
    else:
        raise AssertionError("an asset library inside the game project must be refused")
    assert not (game / "assets").exists(), "nothing may be written into the game project"


def test_default_library_is_next_to_preview_cache():
    original = assets.previews_module.default_cache_dir
    cache = helpers.temp_dir() / "cache" / "previews"
    assets.previews_module.default_cache_dir = lambda: cache
    try:
        assert assets.default_library_dir() == cache.parent / "asset-library"
    finally:
        assets.previews_module.default_cache_dir = original


if __name__ == "__main__":
    helpers.run(globals())