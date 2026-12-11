# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-28: render preview pictures once and keep them in a cache."""

import importlib
import json
import os
import struct
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

previews = importlib.import_module("kittens.core.previews")

REPO_ROOT = Path(__file__).resolve().parent.parent


def _glb(path, size=1.0, name="cube"):
    """Write a self-made model (one cube) as a `.glb` and return its path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=size)
    bpy.context.object.name = name
    result = bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=False)
    assert "FINISHED" in result, result
    return path


def _png_size(path):
    """Width and height from the PNG header, without decoding the picture."""
    header = path.read_bytes()[:24]
    assert header[:8] == b"\x89PNG\r\n\x1a\n", header[:8]
    return struct.unpack(">II", header[16:24])


def _alpha_range(path):
    """Smallest and largest alpha of the picture (0 = transparent, 1 = the model)."""
    image = bpy.data.images.load(str(path))
    try:
        channels = image.channels
        pixels = image.pixels[:]
    finally:
        bpy.data.images.remove(image)
    assert channels == 4, channels
    alphas = pixels[3::channels]
    return min(alphas), max(alphas)


def _raises_preview_error(call, words):
    try:
        call()
    except previews.PreviewError as error:
        assert words in str(error), error
        return
    raise AssertionError(f"no PreviewError (expected one about {words!r})")


def test_render_makes_one_picture_per_model():
    root = helpers.temp_dir() / "one_each"
    models = [_glb(root / f"{name}.glb", name=name) for name in ("pistol", "crate", "soldier")]
    cache = helpers.temp_dir() / "one_each_cache"

    results = previews.render(models, cache_dir=cache)
    assert len(results) == 3, results
    for result, model in zip(results, models):
        assert result.model_path == model, (result, model)
        assert result.ok, result.error
        assert result.rendered, "the first call must render the picture"
        assert result.image_path.is_file(), result.image_path
    assert len(list(cache.glob("*.png"))) == 3, list(cache.iterdir())


def test_the_picture_shows_the_model():
    model = _glb(helpers.temp_dir() / "shows" / "cube.glb")
    result = previews.render([model], cache_dir=helpers.temp_dir() / "shows_cache")[0]
    low, high = _alpha_range(result.image_path)
    assert high > 0.9, f"the model is not opaque in the picture (alpha {high})"
    assert low < 0.1, f"the background is not transparent (alpha {low})"


def test_the_picture_has_the_preview_size():
    model = _glb(helpers.temp_dir() / "size" / "cube.glb")
    result = previews.render([model], cache_dir=helpers.temp_dir() / "size_cache")[0]
    assert _png_size(result.image_path) == (previews.SIZE, previews.SIZE), _png_size(result.image_path)


def test_a_second_render_reuses_the_pictures():
    root = helpers.temp_dir() / "again"
    models = [_glb(root / f"{name}.glb", name=name) for name in ("a", "b")]
    cache = helpers.temp_dir() / "again_cache"

    first = previews.render(models, cache_dir=cache)
    assert all(result.rendered for result in first), first
    stamps = {result.image_path: result.image_path.stat().st_mtime_ns for result in first}

    second = previews.render(models, cache_dir=cache)
    assert [result.rendered for result in second] == [False, False], second
    for result in second:
        assert result.ok, result.error
        assert result.image_path.stat().st_mtime_ns == stamps[result.image_path], "the picture was written again"


def test_a_changed_model_is_rendered_again():
    root = helpers.temp_dir() / "changed"
    model = _glb(root / "cube.glb", size=1.0)
    other = _glb(root / "other.glb", name="other")
    cache = helpers.temp_dir() / "changed_cache"

    first = previews.render([model, other], cache_dir=cache)
    assert [result.rendered for result in first] == [True, True], first
    stamp = first[0].image_path.stat().st_mtime_ns

    _glb(model, size=3.0)  # the same file, different model
    second = previews.render([model, other], cache_dir=cache)
    assert second[0].rendered, "a changed model must get a new picture"
    assert second[0].image_path == first[0].image_path, "the picture keeps its name"
    assert second[0].image_path.stat().st_mtime_ns > stamp, "the picture was not written again"
    assert not second[1].rendered, "an unchanged model must keep its picture"


def test_a_broken_model_is_listed_and_the_rest_still_render():
    root = helpers.temp_dir() / "broken"
    good_first = _glb(root / "first.glb", name="first")
    broken = root / "broken.glb"
    broken.write_bytes(b"not a model")
    good_last = _glb(root / "last.glb", name="last")

    results = previews.render([good_first, broken, good_last], cache_dir=helpers.temp_dir() / "broken_cache")
    assert [result.ok for result in results] == [True, False, True], results
    assert "broken.glb" in results[1].error, results[1].error
    assert results[1].image_path is None, results[1]
    assert results[0].image_path.is_file() and results[2].image_path.is_file()


def test_a_model_with_an_armature_is_rendered():
    """The glTF importer links an armature through the active scene (KIT-28: the first run failed on rigged models)."""
    path = helpers.temp_dir() / "rigged" / "rigged.glb"
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.object.armature_add()
    bpy.ops.mesh.primitive_cube_add(size=1.0)
    result = bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=False)
    assert "FINISHED" in result, result

    preview = previews.render([path], cache_dir=helpers.temp_dir() / "rigged_cache")[0]
    assert preview.ok, preview.error
    assert preview.image_path.is_file(), preview.image_path


def test_a_missing_model_is_listed():
    missing = helpers.temp_dir() / "missing" / "gone.glb"
    result = previews.render([missing], cache_dir=helpers.temp_dir() / "missing_cache")[0]
    assert not result.ok
    assert "Model not found" in result.error, result.error
    assert "gone.glb" in result.error, result.error


def test_a_file_that_is_not_a_model_is_listed():
    root = helpers.temp_dir() / "not_a_model"
    root.mkdir(parents=True, exist_ok=True)
    other = root / "notes.txt"
    other.write_text("hello", encoding="utf-8")
    result = previews.render([other], cache_dir=helpers.temp_dir() / "not_a_model_cache")[0]
    assert not result.ok
    assert ".glb" in result.error, result.error


def test_the_default_cache_is_outside_the_repository():
    cache = previews.default_cache_dir()
    assert cache.is_absolute(), cache
    assert not cache.is_relative_to(REPO_ROOT), cache


def test_a_cache_inside_the_repository_is_refused():
    model = _glb(helpers.temp_dir() / "refused" / "cube.glb")
    inside = REPO_ROOT / "previews"
    _raises_preview_error(lambda: previews.render([model], cache_dir=inside), "outside the repository")
    assert not inside.exists(), "the refused folder must not be made"


def test_a_cache_inside_the_game_project_is_refused():
    model = _glb(helpers.temp_dir() / "in_game" / "cube.glb")
    game = helpers.temp_dir() / "fake_game"
    game.mkdir(parents=True, exist_ok=True)
    settings_file = helpers.temp_dir() / "in_game_settings.json"
    settings_file.write_text(json.dumps({"game_project": str(game)}), encoding="utf-8")

    previous = os.environ.get("KITTENS_SETTINGS")
    os.environ["KITTENS_SETTINGS"] = str(settings_file)
    try:
        _raises_preview_error(
            lambda: previews.render([model], cache_dir=game / "previews"), "outside the game project"
        )
    finally:
        if previous is None:
            os.environ.pop("KITTENS_SETTINGS", None)
        else:
            os.environ["KITTENS_SETTINGS"] = previous
    assert not (game / "previews").exists()


def test_rendering_leaves_the_open_file_alone():
    model = _glb(helpers.temp_dir() / "open_file" / "cube.glb")
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=2.0)
    bpy.context.object.name = "keep_me"
    scenes = [scene.name for scene in bpy.data.scenes]

    result = previews.render([model], cache_dir=helpers.temp_dir() / "open_file_cache")[0]
    assert result.ok, result.error
    assert [scene.name for scene in bpy.data.scenes] == scenes, "the preview must remove its own scene"
    assert "keep_me" in bpy.context.scene.objects, "the open file lost its object"
    assert [obj.name for obj in bpy.data.objects] == ["keep_me"], [obj.name for obj in bpy.data.objects]


def test_no_models_do_no_work():
    cache = helpers.temp_dir() / "nothing_cache"
    assert previews.render([], cache_dir=cache) == []
    assert not cache.exists(), cache


if __name__ == "__main__":
    helpers.run(globals())
