# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-74: save a person into the game through the profile hook ``person_save``.

The core part uses profiles written into temp folders. The St. Operators hook runs against a **temp copy of the game
layout** (a temp folder with ``game/modules/shooter/models/people`` and ``tools/models``), never the real game; when
``modeler.local.json`` names the real game project, its people models, sources and model data are checked to be
unchanged afterwards.
"""

import importlib
import json
import sys
import textwrap
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

helpers.kittens()
hooks = importlib.import_module("kittens.core.hooks")
people = importlib.import_module("kittens.core.people")
profiles = importlib.import_module("kittens.core.profiles")
settings_module = importlib.import_module("kittens.core.settings")
open_model = importlib.import_module("kittens.core.open_model")
tool = importlib.import_module("kittens.tools.person_save")
registry = importlib.import_module("kittens.core.registry")

NAME = "person_test"


def _folder(name: str) -> Path:
    folder = helpers.temp_dir() / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _settings(game=None):
    return settings_module.Settings(game_project=str(game) if game else "")


def _st_operators():
    return profiles.load("st_operators")


def _snapshot(folder: Path, patterns=("**/*",)) -> dict:
    """Every file under ``folder`` (matching ``patterns``) with its size and time, to prove nothing was written."""
    files = {}
    for pattern in patterns:
        for path in folder.glob(pattern):
            if path.is_file() and "__pycache__" not in path.parts:
                files[str(path.relative_to(folder))] = (path.stat().st_size, path.stat().st_mtime_ns)
    return files


def _real_game():
    """The real game project from ``modeler.local.json``, or None (then the "untouched" check is skipped)."""
    try:
        local = settings_module.load()
    except settings_module.SettingsError:
        return None
    game = local.game_project_path
    return game if game is not None and game.is_dir() else None


REAL_GAME_PARTS = ("game/modules/*/models/people/*", "tools/models/blend/*", "tools/models/*.json")


def _game_layout(name: str, with_model=True) -> Path:
    """A temp copy of the St. Operators layout: the people model folder (with the person's .glb) and tools/models."""
    game = _folder(name)
    people_dir = game / "game" / "modules" / "shooter" / "models" / "people"
    people_dir.mkdir(parents=True, exist_ok=True)
    (game / "game" / "modules" / "shooter" / "models" / "weapons").mkdir(parents=True, exist_ok=True)
    (game / "tools" / "models" / "blend").mkdir(parents=True, exist_ok=True)
    if with_model:
        (people_dir / f"{NAME}.glb").write_bytes(b"old model")
    return game


def _person():
    """A small person like MPFB's: a basemesh skinned to an armature with Mixamo bones, wearing one hairstyle."""
    bpy.ops.wm.read_homefile(use_empty=True)
    rig_data = bpy.data.armatures.new("BodyRig")
    rig = bpy.data.objects.new("Rig", rig_data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    hips = rig_data.edit_bones.new("mixamorig:Hips")
    hips.head, hips.tail = (0.0, 0.0, 0.9), (0.0, 0.0, 1.2)
    head = rig_data.edit_bones.new("mixamorig:Head")
    head.head, head.tail, head.parent = (0.0, 0.0, 1.5), (0.0, 0.0, 1.7), hips
    bpy.ops.object.mode_set(mode="OBJECT")

    body = _box("Body", (0.0, 0.0, 0.85), 0.2, rig)
    body["MPFB_GEN_object_type"] = "Basemesh"
    body.vertex_groups.new(name="body")
    hair = _box("Body.short02", (0.0, 0.0, 1.65), 0.1, rig)
    hair["MPFB_GEN_object_type"] = "Hair"
    hair["MPFB_GEN_asset_source"] = "short02/short02.mhclo"
    hair.parent = body
    return body, rig


def _box(name, centre, size, rig):
    """A box mesh skinned to the rig's Hips bone."""
    x, y, z = centre
    corners = [(x + dx * size, y + dy * size, z + dz * size) for dx in (-1, 1) for dy in (-1, 1) for dz in (-1, 1)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(corners, [], faces)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = rig
    group = obj.vertex_groups.new(name="mixamorig:Hips")
    group.add(list(range(len(corners))), 1.0, "REPLACE")
    obj.modifiers.new("Armature", "ARMATURE").object = rig
    return obj


def _profile_with(name: str, hook_text: str) -> profiles.Profile:
    root = _folder(name)
    (root / "hooks.py").write_text(textwrap.dedent(hook_text), encoding="utf-8")
    return profiles.Profile(
        id=name, name=name, root=root, model_folders=["models/*"], hooks={"person_save": "hooks.py"}
    )


# --- the core hook ----------------------------------------------------------------------------------------------


def test_the_core_knows_the_person_save_hook():
    assert "person_save" in hooks.HOOKS and "person_save" not in hooks.FIT_HOOKS
    assert callable(hooks.person_save) and hooks.person_save.__doc__
    assert _st_operators().hooks.get("person_save") == "hooks.py"
    assert hooks.supported(_st_operators(), "person_save")


def test_a_profile_without_the_hook_gives_not_supported():
    example = profiles.load("example")
    result = hooks.person_save(example, None, settings=_settings())
    assert result.status == hooks.NOT_SUPPORTED and not result.ok, result
    assert "does not support saving a person" in result.message, result.message
    assert hooks.person_save(None, None).status == hooks.NOT_SUPPORTED


def test_a_broken_hook_gives_failed_never_an_exception():
    raising = _profile_with("raising", "def person_save(request):\n    raise RuntimeError('boom')\n")
    result = hooks.person_save(raising, None, settings=_settings(), out_dir=_folder("raising_out"))
    assert result.status == hooks.FAILED and "boom" in result.message, result

    broken = _profile_with("broken", "def person_save(request:\n")
    result = hooks.person_save(broken, None, settings=_settings(), out_dir=_folder("broken_out"))
    assert result.status == hooks.FAILED and "Cannot load" in result.message, result

    missing = _profile_with("missing", "def fit_stage(request):\n    pass\n")
    result = hooks.person_save(missing, None, settings=_settings(), out_dir=_folder("missing_out"))
    assert result.status == hooks.NOT_SUPPORTED and "no person_save function" in result.message, result

    wrong = _profile_with("wrong", "def person_save(request):\n    return 42\n")
    result = hooks.person_save(wrong, None, settings=_settings(), out_dir=_folder("wrong_out"))
    assert result.status == hooks.FAILED, result


def test_the_hook_gets_the_target_options_and_save_flag():
    echo = _profile_with(
        "echo",
        """
        def person_save(request):
            return request.done(f"{request.hook}|{request.target}|{request.save}|{request.options['name']}")
        """,
    )
    result = hooks.person_save(echo, "copy.blend", settings=_settings(), save=True, out_dir=_folder("echo"), name="x")
    assert result.ok and result.message == "person_save|copy.blend|True|x", result


# --- the St. Operators hook, on a temp copy of the game layout --------------------------------------------------


def test_st_operators_without_save_only_lists_the_files():
    game = _game_layout("dry_game")
    before = _snapshot(game)
    result = hooks.person_save(
        _st_operators(), None, settings=_settings(game), out_dir=_folder("dry_out"), name=NAME, choices={}
    )
    assert result.ok, result.message
    expected = [
        game / "tools" / "models" / "blend" / f"{NAME}.blend",
        game / "game" / "modules" / "shooter" / "models" / "people" / f"{NAME}.glb",
        game / "tools" / "models" / "person_choices.json",
    ]
    assert result.outputs == expected, result.outputs
    assert "would write" in result.message and "tools/models/person_choices.json" in result.message, result.message
    assert _snapshot(game) == before, "a save without save=True wrote into the game"


def test_st_operators_refuses_a_bad_name_and_a_missing_copy():
    game = _game_layout("refuse_game")
    before = _snapshot(game)
    bad = hooks.person_save(_st_operators(), None, settings=_settings(game), out_dir=_folder("bad"), name="../x")
    assert bad.status == hooks.REFUSED, bad
    no_copy = hooks.person_save(
        _st_operators(), "nothing.blend", settings=_settings(game), save=True, out_dir=_folder("no_copy"), name=NAME
    )
    assert no_copy.status == hooks.REFUSED and ".blend copy" in no_copy.message, no_copy
    assert _snapshot(game) == before


def test_st_operators_without_a_people_folder_fails_with_a_reason():
    game = _folder("no_people_game")
    result = hooks.person_save(_st_operators(), None, settings=_settings(game), out_dir=_folder("np"), name=NAME)
    assert result.status == hooks.FAILED and "people model folder" in result.message, result


def test_st_operators_writes_source_model_and_choices_and_leaves_the_real_game():
    real = _real_game()
    real_before = _snapshot(real, REAL_GAME_PARTS) if real else None

    game = _game_layout("save_game")
    choices_file = game / "tools" / "models" / "person_choices.json"
    choices_file.write_text(json.dumps({"other_person": {"hair": "long01"}}), encoding="utf-8")
    body, rig = _person()
    person, _message = people.find_person()
    people.store_choice(person, "head", "square_jaw")
    people.store_choice(person, "skin", "young_lightskinned_female")
    out = _folder("save_out")
    copy = out / "copy.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(copy), copy=True)

    choices = tool.person_choices(people.find_person()[0])
    result = hooks.person_save(
        _st_operators(), copy, settings=_settings(game), save=True, out_dir=out, name=NAME, choices=choices
    )
    assert result.ok, f"{result.message}\n{result.log}"
    source, model, written = result.outputs
    assert source == game / "tools" / "models" / "blend" / f"{NAME}.blend" and source.is_file()
    assert model == game / "game" / "modules" / "shooter" / "models" / "people" / f"{NAME}.glb"
    assert model.read_bytes()[:4] == b"glTF", "the old model was not replaced by a .glb"
    data = json.loads(written.read_text(encoding="utf-8"))
    assert data["other_person"] == {"hair": "long01"}, "another person's choices were lost"
    assert data[NAME] == {
        "beard": None, "eyebrow": None, "hair": "short02", "head": "square_jaw", "skin": "young_lightskinned_female",
    }, data[NAME]

    # The saved .glb is the person: its skeleton and its body come back on import.
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(model))
    rigs = [obj for obj in bpy.data.objects if obj.type == "ARMATURE"]
    assert rigs and "mixamorig:Hips" in rigs[0].data.bones, [obj.name for obj in bpy.data.objects]
    meshes = {obj.name for obj in bpy.data.objects if obj.type == "MESH" and obj.find_armature() is not None}
    assert meshes == {"Body", "Body.short02"}, meshes  # the importer's own bone shape is not skinned
    # The source opens as the same person, with the choices on the body.
    bpy.ops.wm.open_mainfile(filepath=str(source))
    reopened, message = people.find_person()
    assert reopened is not None, message
    assert reopened.choices.get("head") == "square_jaw", reopened.choices

    if real is not None:
        assert _snapshot(real, REAL_GAME_PARTS) == real_before, "the real game project changed"


# --- the tool ---------------------------------------------------------------------------------------------------


def test_the_tool_is_a_button_in_the_person_box():
    assert tool.TOOL["name"] == "Save person into game" and tool.TOOL["section"] == "Person"
    found, problems = registry.discover()
    assert any(entry.module == "person_save" and entry.section == "Person" for entry in found), problems


def test_the_tool_names_the_person_from_the_opened_model():
    _person()
    scene = bpy.context.scene
    assert tool.person_name(scene) == ""
    scene[open_model.OPENED_MODEL_KEY] = str(Path("game") / "people" / f"{NAME}.glb")
    assert tool.person_name(scene) == NAME
    try:
        tool.current_person(bpy.context.scene)
    except tool.PersonSaveError as error:
        raise AssertionError(f"the person was not found: {error}") from error


def test_the_tool_explains_a_file_without_a_person():
    bpy.ops.wm.read_homefile(use_empty=True)
    try:
        tool.current_person()
    except tool.PersonSaveError as error:
        assert "No person" in str(error), error
    else:
        raise AssertionError("a file without a person was saved")


def test_the_tool_with_a_profile_without_the_hook_says_not_supported():
    _person()
    bpy.context.scene[open_model.OPENED_MODEL_KEY] = f"{NAME}.glb"
    try:
        tool.save_person(profiles.load("example"), _settings(), out_dir=_folder("tool_example"))
    except tool.PersonSaveError as error:
        assert "does not support saving a person" in str(error), error
    else:
        raise AssertionError("a profile without person_save saved a person")


def test_the_button_asks_first_then_saves_and_reports():
    game = _game_layout("button_game")
    _person()
    bpy.context.scene[open_model.OPENED_MODEL_KEY] = str(game / "game" / "modules" / "shooter" / "models" / "people"
                                                         / f"{NAME}.glb")
    profile, settings = _st_operators(), _settings(game)
    before = _snapshot(game)
    lines = tool.plan(profile, settings)
    assert lines[0] == f"Save the person '{NAME}' into the game?", lines
    assert f"- tools/models/blend/{NAME}.blend" in lines and "- tools/models/person_choices.json" in lines, lines
    assert any(line.startswith("Choices kept for the rebuild: hair short02") for line in lines), lines
    assert _snapshot(game) == before, "asking wrote into the game"

    original = tool.active_setup
    tool.active_setup = lambda: (profile, settings, "")
    bpy.utils.register_class(tool.KITTENS_OT_person_save)
    try:
        assert bpy.ops.kittens.person_save("EXEC_DEFAULT") == {"FINISHED"}
    finally:
        bpy.utils.unregister_class(tool.KITTENS_OT_person_save)
        tool.active_setup = original
    assert (game / "tools" / "models" / "blend" / f"{NAME}.blend").is_file()
    assert json.loads((game / "tools" / "models" / "person_choices.json").read_text(encoding="utf-8"))[NAME]["hair"] \
        == "short02"
    assert bpy.data.filepath == "", "the save renamed the open file instead of writing a copy"


if __name__ == "__main__":
    helpers.run(globals())
