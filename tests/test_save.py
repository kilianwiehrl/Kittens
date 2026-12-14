# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-16: save writes the .blend source and exports the .glb with markers, units and protection."""

import importlib
import json
import os
import struct
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

save_model_module = importlib.import_module("kittens.core.save_model")
open_model_module = importlib.import_module("kittens.core.open_model")
clipping_module = importlib.import_module("kittens.core.clipping")
profiles_module = importlib.import_module("kittens.core.profiles")
settings_module = importlib.import_module("kittens.core.settings")

TOLERANCE = 0.001


def _profile(**overrides):
    values = {
        "id": "test_game",
        "name": "Test Game",
        "root": helpers.temp_dir(),
        "model_folders": ["game/modules/*/models/*"],
        "source_rules": [],
    }
    values.update(overrides)
    return profiles_module.Profile(**values)


def _settings(game=None):
    return settings_module.Settings(game_project=str(game) if game is not None else "")


def _fresh():
    bpy.ops.wm.read_homefile(use_empty=True)


def _model():
    """A 1 x 1 x 2 m box away from the origin, a child Muzzle 0.5 m along +X, and a hidden helper."""
    _fresh()
    bpy.ops.mesh.primitive_cube_add(size=1)
    body = bpy.context.object
    body.name = "Body"
    body.scale = (1, 1, 2)
    body.location = (2, 0, 0)
    bpy.ops.object.empty_add(type="PLAIN_AXES")
    muzzle = bpy.context.object
    muzzle.name = "Muzzle"
    muzzle.parent = body
    muzzle.location = (0.5, 0, 0)
    bpy.ops.object.empty_add(type="PLAIN_AXES")
    hidden = bpy.context.object
    hidden.name = "HiddenHelper"
    hidden.hide_set(True)
    bpy.context.view_layer.update()
    return body, muzzle


def _mesh():
    bpy.context.view_layer.update()
    return next(obj for obj in bpy.context.scene.objects if obj.type == "MESH")


def _assert_size(expected):
    actual = tuple(_mesh().dimensions)
    assert all(abs(got - want) <= TOLERANCE for got, want in zip(actual, expected)), (actual, expected)


def _glb_document(path):
    """Return the JSON chunk of a GLB, without importing the model."""
    data = Path(path).read_bytes()
    magic, _version, length = struct.unpack_from("<4sII", data, 0)
    assert magic == b"glTF", magic
    offset = 12
    while offset < length:
        chunk_length, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        if chunk_type == 0x4E4F534A:
            return json.loads(data[offset : offset + chunk_length])
        offset += chunk_length
    raise AssertionError("no JSON chunk in the GLB")


def _glb_nodes(path):
    """Return the node names in a GLB's JSON chunk, without importing the model."""
    return [node.get("name", "") for node in _glb_document(path).get("nodes", [])]


def _glb_colour_attributes(path):
    """Return the ``COLOR_n`` attribute names the GLB's meshes carry."""
    names = set()
    for mesh in _glb_document(path).get("meshes", []):
        for primitive in mesh.get("primitives", []):
            names.update(key for key in primitive.get("attributes", {}) if key.startswith("COLOR_"))
    return names


def test_save_writes_both_files_and_a_round_trip_keeps_size_and_markers():
    _model()
    target = helpers.temp_dir() / "roundtrip"
    profile = _profile()
    settings = _settings()
    result = save_model_module.save_model(target, "pistol_test", profile=profile, settings=settings)

    assert result.blend_path == target / "pistol_test.blend"
    assert result.glb_path == target / "pistol_test.glb"
    assert result.blend_path.is_file() and result.blend_path.stat().st_size > 0
    assert result.glb_path.is_file() and result.glb_path.stat().st_size > 0

    nodes = _glb_nodes(result.glb_path)
    assert "Body" in nodes and "Muzzle" in nodes, nodes
    assert "HiddenHelper" not in nodes, f"hidden helper was exported: {nodes}"

    bpy.ops.wm.open_mainfile(filepath=str(result.blend_path))
    _assert_size((1, 1, 2))
    assert bpy.data.objects["Muzzle"].parent == bpy.data.objects["Body"]

    _fresh()
    open_model_module.open_model(result.glb_path, profile, settings)
    _assert_size((1, 1, 2))
    muzzle = bpy.data.objects.get("Muzzle")
    assert muzzle is not None and muzzle.type == "EMPTY"
    assert abs(muzzle.matrix_world.translation.x - 2.5) <= TOLERANCE, muzzle.matrix_world.translation


def test_saving_twice_replaces_the_existing_files():
    _model()
    bpy.ops.mesh.primitive_cube_add(size=1)
    first_only = bpy.context.object
    first_only.name = "FirstOnly"
    first_only.location = (-5, 0, 0)
    target = helpers.temp_dir() / "overwrite"
    profile = _profile()
    settings = _settings()
    first = save_model_module.save_model(target, "reused", profile=profile, settings=settings)
    assert "FirstOnly" in _glb_nodes(first.glb_path)

    bpy.data.objects.remove(first_only, do_unlink=True)
    bpy.ops.mesh.primitive_cube_add(size=1)
    second_mesh = bpy.context.object
    second_mesh.name = "Second"
    second_mesh.location = (5, 0, 0)
    second = save_model_module.save_model(target, "reused", profile=profile, settings=settings)

    assert first.blend_path == second.blend_path == target / "reused.blend"
    assert first.glb_path == second.glb_path == target / "reused.glb"
    nodes = _glb_nodes(second.glb_path)
    assert "Second" in nodes, f"the overwritten .glb is stale: {nodes}"
    assert "FirstOnly" not in nodes, f"the overwritten .glb kept an old node: {nodes}"
    bpy.ops.wm.open_mainfile(filepath=str(second.blend_path))
    assert bpy.data.objects.get("Second") is not None, "the overwritten .blend is stale"
    assert bpy.data.objects.get("FirstOnly") is None, "the overwritten .blend kept an old object"


def test_a_saved_glb_has_no_poke_through_colours_with_and_without_a_material():
    """KIT-85: marks are a view aid only; no saved .glb may carry them, and the open file keeps them."""
    for material in (False, True):
        _model()
        piece = _mesh()
        if material:
            piece.data.materials.append(bpy.data.materials.new("Armour"))
        clipping_module.mark(piece, [0, 1])
        assert clipping_module.marked(piece) == 2
        target = helpers.temp_dir() / ("marks_material" if material else "marks_plain")
        result = save_model_module.save_model(target, "marked_piece", profile=_profile(), settings=_settings())
        attributes = _glb_colour_attributes(result.glb_path)
        assert attributes == set(), f"the saved .glb carries the marks (material={material}): {attributes}"
        assert clipping_module.marked(bpy.data.objects["Body"]) == 2, "the open file lost its marks"


def test_units_follow_the_profile():
    _model()
    target = helpers.temp_dir() / "centimetres"
    profile = _profile(units="CENTIMETERS")
    result = save_model_module.save_model(target, "pistol_cm", profile=profile, settings=_settings())
    _assert_size((1, 1, 2))  # the temporary export scale must be undone
    assert abs(bpy.data.objects["Body"].location.x - 2.0) <= TOLERANCE

    _fresh()
    bpy.ops.import_scene.gltf(filepath=str(result.glb_path))
    _assert_size((100, 100, 200))  # the profile's own units

    _fresh()
    open_model_module.open_model(result.glb_path, profile, _settings())
    _assert_size((1, 1, 2))  # open_model converts the profile units back to Blender metres


def test_protected_model_needs_the_hand_edited_checkbox():
    game = helpers.temp_dir() / "protected_game"
    protected = game / "tools/models/hand_edited.txt"
    protected.parent.mkdir(parents=True)
    protected.write_text("# guns\n\npistol_test\nUPPER\n", encoding="utf-8")
    profile = _profile(protected_list="tools/models/hand_edited.txt")
    settings = _settings(game)

    assert save_model_module.is_protected("pistol_test", profile, settings)
    assert save_model_module.is_protected("PISTOL_TEST", profile, settings)
    assert save_model_module.is_protected("pistol_test.blend", profile, settings)
    assert save_model_module.is_protected("upper", profile, settings)
    assert not save_model_module.is_protected("other", profile, settings)

    _model()
    target = helpers.temp_dir() / "protected_out"
    try:
        save_model_module.save_model(target, "pistol_test", profile=profile, settings=settings)
    except save_model_module.ProtectedModelError as error:
        assert "I edited this by hand" in str(error), error
    else:
        raise AssertionError("protected model was saved without the checkbox")
    assert not target.exists(), "a refused save must not create the folder or write anything"

    result = save_model_module.save_model(
        target, "pistol_test", hand_edited=True, profile=profile, settings=settings
    )
    assert result.blend_path.is_file() and result.glb_path.is_file()


def test_missing_or_unreadable_protected_list():
    profile = _profile(protected_list="tools/models/hand_edited.txt")
    game = helpers.temp_dir() / "no_list"
    assert not save_model_module.is_protected("pistol_test", profile, _settings(game))
    assert not save_model_module.is_protected("pistol_test", None, _settings(game))
    assert not save_model_module.is_protected("pistol_test", profile, _settings())

    broken = game / "tools/models/hand_edited.txt"
    broken.mkdir(parents=True)
    try:
        save_model_module.is_protected("pistol_test", profile, _settings(game))
    except save_model_module.SaveError as error:
        assert "not a file" in str(error), error
    else:
        raise AssertionError("a directory used as the protected list must be refused")


def test_name_defaults_to_the_open_file_and_rejects_unsafe_names():
    _model()
    source = helpers.temp_dir() / "source_model.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    target = helpers.temp_dir() / "default_name"
    result = save_model_module.save_model(target, profile=None)
    assert result.blend_path.name == "source_model.blend"
    assert result.glb_path.name == "source_model.glb"

    _fresh()
    for bad in ("../escape", "a/b", "a\\b", "C:name", "a*b", "name.", "..", "name.glb", "name.blend"):
        try:
            save_model_module.save_model(target, bad)
        except save_model_module.SaveError:
            pass
        else:
            raise AssertionError(f"unsafe name was accepted: {bad}")


def test_unsupported_axes_or_units_are_refused_before_writing():
    _model()
    target = helpers.temp_dir() / "bad_profile"

    for profile, expected in (
        (_profile(up_axis="+Z"), "+Z"),
        (_profile(units="FEET"), "FEET"),
    ):
        try:
            save_model_module.save_model(target, "model", profile=profile)
        except save_model_module.SaveError as error:
            assert expected in str(error), error
        else:
            raise AssertionError(f"profile was not refused: {profile}")
        assert not target.exists(), "a refused profile must not create the folder"


def test_operator_uses_the_hand_edited_checkbox():
    profile = profiles_module.load("example")
    game = helpers.temp_dir() / "operator_game"
    protected = game / profile.protected_list
    protected.parent.mkdir(parents=True)
    protected.write_text("training_pistol\n", encoding="utf-8")
    settings_file = helpers.temp_dir() / "operator_settings.json"
    settings_file.write_text(
        json.dumps({"game_project": str(game), "profile": profile.id}), encoding="utf-8"
    )
    old = os.environ.get(settings_module.ENV_VAR)
    os.environ[settings_module.ENV_VAR] = str(settings_file)
    _model()
    target = helpers.temp_dir() / "operator_out"
    kittens = helpers.kittens()
    kittens.register()
    try:
        try:
            refused = bpy.ops.kittens.save_model(target_dir=str(target), name="training_pistol")
        except RuntimeError as error:
            # Blender turns an operator's ERROR report into a RuntimeError for Python callers.
            assert "I edited this by hand" in str(error), error
        else:
            assert refused == {"CANCELLED"}, refused
        assert not target.exists(), "a refused save must not create the folder"

        allowed = bpy.ops.kittens.save_model(
            target_dir=str(target), name="training_pistol", hand_edited=True
        )
        assert allowed == {"FINISHED"}, allowed
        assert (target / "training_pistol.blend").is_file()
        assert (target / "training_pistol.glb").is_file()
    finally:
        kittens.unregister()
        if old is None:
            os.environ.pop(settings_module.ENV_VAR, None)
        else:
            os.environ[settings_module.ENV_VAR] = old


if __name__ == "__main__":
    helpers.run(globals())
