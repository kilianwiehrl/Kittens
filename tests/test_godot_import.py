# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-21: ``check.ps1 -Godot`` imports the saved copies in a temporary Godot project.

The tests export small self-made ``.glb`` models with Blender (the same kind of file the save writes) and let the
Godot console from ``modeler.local.json`` import them. Without a Godot path in that file the tests that need Godot
are skipped with a message; the row logic and the temp-project rules run either way.
"""

from __future__ import annotations

import importlib
import shutil
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

CHECK_DIR = helpers.REPO_ROOT / "check"
sys.path.insert(0, str(CHECK_DIR))

compare = importlib.import_module("compare")
godot_import = importlib.import_module("godot_import")
settings_module = importlib.import_module("kittens.core.settings")

# The lines Godot 4.7 prints for a copy whose glTF data is corrupt, colour codes included.
CAPTURED = (
    "[  33% ] \x1b[90m\x1b[1mreimport\x1b[22m | 002-test_props_broken.glb\x1b[39m\x1b[0m\n"
    "[   0% ] import | Started Import Scene (104 steps)\n"
    'ERROR: Condition "len != chunk_length" is true. Returning: ERR_FILE_CORRUPT\n'
    "   at: _parse_glb (modules/gltf/gltf_document.cpp:283)\n"
    'ERROR: Condition "err != OK" is true. Returning: err\n'
    "   at: append_from_file (modules/gltf/gltf_document.cpp:7355)\n"
    "\x1b[92m[ DONE ]\x1b[39m \x1b[1mimport\x1b[22m\n"
    "\x1b[0m\n"
    "ERROR: Error importing 'res://models/002-test_props_broken.glb'.\n"
    "   at: _reimport_file (editor/file_system/editor_file_system.cpp:3093)\n"
    "[  50% ] reimport | Finalizing Asset Import...\n"
)


def _godot_settings():
    """This machine's settings, or a skip when no Godot console is configured."""
    local = helpers.settings()
    if not local.godot:
        helpers.skip('No Godot path in modeler.local.json; set "godot" to run the real import.')
    assert Path(local.godot).is_file(), "the Godot path in modeler.local.json does not exist"
    return local


def _glb(path: Path, name: str = "Prop") -> Path:
    """Export a 1 m cube with a material as a self-made model copy."""
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=1)
    bpy.context.object.name = name
    bpy.context.object.data.materials.append(bpy.data.materials.new(f"{name}Paint"))
    path.parent.mkdir(parents=True, exist_ok=True)
    result = bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=False)
    assert "FINISHED" in result, result
    return path


def _painted_glb(path: Path, name: str = "Painted") -> Path:
    """A cube with an embedded PNG whose PNG signature is then destroyed (Godot still writes the scene)."""
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=1)
    body = bpy.context.object
    body.name = name
    material = bpy.data.materials.new(f"{name}Paint")
    material.use_nodes = True
    image = bpy.data.images.new(f"{name}Image", width=4, height=4)
    image.pixels = [0.2, 0.4, 0.6, 1.0] * 16
    texture = material.node_tree.nodes.new("ShaderNodeTexImage")
    texture.image = image
    shader = material.node_tree.nodes["Principled BSDF"]
    material.node_tree.links.new(texture.outputs["Color"], shader.inputs["Base Color"])
    body.data.materials.append(material)
    path.parent.mkdir(parents=True, exist_ok=True)
    result = bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=False)
    assert "FINISHED" in result, result

    signature = b"\x89PNG\r\n\x1a\n"
    data = path.read_bytes()
    at = data.find(signature)
    assert at > 0, "the exported .glb must carry an embedded PNG"
    path.write_bytes(data[:at] + b"\x00" * len(signature) + data[at + len(signature) :])
    return path


def _saved(model: str, path: Path) -> compare.SavedModel:
    return compare.SavedModel(model=model, glb_path=path)


def test_no_models_no_rows():
    rows = godot_import.check([], settings_module.Settings(), helpers.temp_dir() / "none")
    assert rows == [], rows


def test_without_a_godot_path_the_step_fails_with_a_message():
    copy = _glb(helpers.temp_dir() / "no_path" / "saved" / "001-prop.glb")
    rows = godot_import.check(
        [_saved("test/props/prop", copy)], settings_module.Settings(), helpers.temp_dir() / "no_path"
    )

    assert len(rows) == 1, rows
    row = rows[0]
    assert row.model == "*" and row.check == "godot" and not row.passed, row
    assert "modeler.local.json" in row.found and '"godot"' in row.found, row


def test_a_missing_godot_console_fails_and_names_it():
    copy = _glb(helpers.temp_dir() / "missing" / "saved" / "001-prop.glb")
    missing = helpers.temp_dir() / "missing" / "godot" / "godot.exe"
    rows = godot_import.check(
        [_saved("test/props/prop", copy)],
        settings_module.Settings(godot=str(missing)),
        helpers.temp_dir() / "missing" / "work",
    )

    assert len(rows) == 1 and not rows[0].passed and rows[0].model == "*", rows
    assert "does not exist" in rows[0].found and str(missing) in rows[0].found, rows[0]


def test_the_godot_project_is_never_inside_the_game_project():
    root = helpers.temp_dir() / "inside_game"
    copy = _glb(root / "saved" / "001-prop.glb")
    fake = root / "godot.exe"
    fake.write_text("", encoding="utf-8")
    work = root / "work"

    rows = godot_import.check(
        [_saved("test/props/prop", copy)],
        settings_module.Settings(godot=str(fake), game_project=str(root)),
        work,
    )

    assert len(rows) == 1 and not rows[0].passed and rows[0].model == "*", rows
    assert "game project" in rows[0].found, rows[0]
    assert not work.exists(), "a refused project must not create anything"


def test_godots_error_lines_and_import_file_are_read():
    """The verdict and the message without starting Godot: the files and log lines Godot writes."""
    errors = godot_import._errors(CAPTURED)
    assert any("ERR_FILE_CORRUPT" in error for error in errors), errors
    assert any("Error importing 'res://models/002-test_props_broken.glb'." in error for error in errors), errors
    assert not any("\x1b" in error for error in errors), errors

    project = helpers.temp_dir() / "captured" / "godot"
    target = project / "models" / "002-test_props_broken.glb"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"glTF")
    import_file = target.with_name(target.name + ".import")
    import_file.write_text('importer="scene"\nvalid=false\n', encoding="utf-8")

    passed, reason = godot_import._verdict(target, project)
    assert not passed and "valid=false" in reason, reason


def test_the_godot_console_imports_a_saved_copy():
    local = _godot_settings()
    copy = _glb(helpers.temp_dir() / "real" / "saved" / "001-prop.glb")
    work = helpers.temp_dir() / "real" / "work"

    rows = godot_import.check([_saved("test/props/prop", copy)], local, work)

    assert len(rows) == 1 and rows[0].passed, rows
    assert rows[0].model == "test/props/prop" and rows[0].check == "godot.import", rows[0]
    assert "Godot" in rows[0].found, rows[0]

    project = work / "godot"
    imports = sorted((project / "models").glob("*.glb.import"))
    assert len(imports) == 1, imports
    assert "valid=false" not in imports[0].read_text(encoding="utf-8"), imports[0]
    scenes = sorted((project / ".godot" / "imported").glob("*.scn"))
    assert scenes and scenes[0].stat().st_size > 0, scenes


def test_each_failed_copy_gets_only_its_own_godot_message():
    local = _godot_settings()
    folder = helpers.temp_dir() / "three_copies"
    good = _glb(folder / "saved" / "001-good.glb", "GoodProp")
    broken = []
    for name in ("002-alpha", "003-beta"):
        path = folder / "saved" / f"{name}.glb"
        shutil.copyfile(good, path)
        with path.open("r+b") as stream:
            stream.truncate(1000)
        broken.append(path)

    work = folder / "work"
    rows = godot_import.check(
        [
            _saved("test/props/good", good),
            _saved("test/props/alpha", broken[0]),
            _saved("test/props/beta", broken[1]),
        ],
        local,
        work,
    )

    assert len(rows) == 3, rows
    assert rows[0].passed, rows[0]
    assert "res://models/002-test_props_alpha.glb" in rows[1].found, rows[1]
    assert "003-test_props_beta.glb" not in rows[1].found, rows[1]
    assert "res://models/003-test_props_beta.glb" in rows[2].found, rows[2]
    assert "002-test_props_alpha.glb" not in rows[2].found, rows[2]
    assert len(list((work / "single").iterdir())) == 3, "each copy is imported alone after a shared error"


def test_a_texture_error_fails_the_copy_even_when_godot_writes_the_scene():
    local = _godot_settings()
    copy = _painted_glb(helpers.temp_dir() / "texture" / "saved" / "001-painted.glb")
    work = helpers.temp_dir() / "texture" / "work"

    rows = godot_import.check([_saved("test/props/painted", copy)], local, work)

    assert len(rows) == 1 and not rows[0].passed, rows
    assert "Couldn't load image" in rows[0].found, rows[0]
    import_file = next((work / "godot" / "models").glob("*.glb.import"))
    assert "valid=false" not in import_file.read_text(encoding="utf-8"), "the scene imported; its errors decide"


if __name__ == "__main__":
    helpers.run(globals())
