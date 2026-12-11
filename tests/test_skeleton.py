# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-11: the skeleton imports and registers, the stubs keep their signatures, the settings file is read.

KIT-57: the settings and profile JSON files load with or without a UTF-8 byte-order mark; broken JSON still errors.
"""

import codecs
import importlib
import inspect
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_private  # noqa: E402
import helpers  # noqa: E402

# The plug points other issues fill in. Their parameter names are the contract: a later issue replaces the body,
# never the signature. Module -> {function: [parameter names]}.
SIGNATURES = {
    "kittens.core.settings": {"find_file": ["path"], "load": ["path"]},
    "kittens.core.profiles": {"list_ids": ["profiles_dir"], "load": ["profile_id", "profiles_dir"]},
    "kittens.core.registry": {"discover": ["tools_dir"], "tools": [], "sections": []},
    "kittens.core.open_model": {
        "find_source": ["model_path", "profile", "settings"],
        "open_model": ["path", "profile", "settings"],
        "start_folder": ["settings"],
    },
    "kittens.core.save_model": {
        "is_protected": ["name", "profile", "settings"],
        "save_model": ["target_dir", "name", "hand_edited", "profile", "settings"],
    },
    "kittens.ui.workspace": {"ensure_workspace": ["context"]},
    "kittens.ui.panel": {"draw_sections": ["layout", "sections"]},
}


def test_every_module_imports_with_signatures_and_docstrings():
    for module_name, functions in SIGNATURES.items():
        module = importlib.import_module(module_name)
        doc = module.__doc__ or ""
        assert "KIT-" in doc, f"{module_name}: module docstring must name the issue that fills it"
        for name in [*functions, "register", "unregister"]:
            function = getattr(module, name, None)
            assert callable(function), f"{module_name}.{name} is missing"
        for name, expected in functions.items():
            function = getattr(module, name)
            assert function.__doc__, f"{module_name}.{name} needs a docstring"
            actual = list(inspect.signature(function).parameters)
            assert actual == expected, f"{module_name}.{name}{tuple(actual)} – expected {tuple(expected)}"


def test_addon_registers_and_unregisters_from_source():
    kittens = helpers.kittens()
    kittens.register()
    kittens.unregister()
    kittens.register()  # twice in a row must work (Blender does this on reload)
    kittens.unregister()


def _write(name, data):
    path = helpers.temp_dir() / name
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def _write_bom(name, data):
    """Write ``data`` as UTF-8 with a byte-order mark (what Windows PowerShell 5.1 and some editors write)."""
    path = helpers.temp_dir() / name
    text = data if isinstance(data, str) else json.dumps(data)
    path.write_bytes(codecs.BOM_UTF8 + text.encode("utf-8"))
    return path


def _values(loaded):
    return (loaded.blender, loaded.godot, loaded.game_project, loaded.profile, loaded.extra)


def test_settings_read_from_given_file():
    settings = importlib.import_module("kittens.core.settings")
    path = _write("good.json", {"blender": "b.exe", "game_project": "game", "profile": "st_operators", "new": 1})
    loaded = settings.load(path)
    assert loaded.blender == "b.exe" and loaded.profile == "st_operators" and loaded.godot == ""
    assert loaded.game_project_path == Path("game")
    assert loaded.extra == {"new": 1} and loaded.source == path


def test_settings_from_environment_variable():
    settings = importlib.import_module("kittens.core.settings")
    path = _write("env.json", {"profile": "from_env"})
    old = os.environ.get(settings.ENV_VAR)
    os.environ[settings.ENV_VAR] = str(path)
    try:
        assert settings.load().profile == "from_env"
    finally:
        if old is None:
            del os.environ[settings.ENV_VAR]
        else:
            os.environ[settings.ENV_VAR] = old


def test_settings_load_the_same_with_and_without_a_bom():
    settings = importlib.import_module("kittens.core.settings")
    values = {"blender": "b.exe", "godot": "g.exe", "game_project": "game", "profile": "st_operators", "new": 1}
    plain = settings.load(_write("bom_plain.json", values))
    bom_file = _write_bom("bom.json", values)
    with_bom = settings.load(bom_file)
    assert _values(with_bom) == _values(plain), (with_bom, plain)
    assert with_bom.source == bom_file


def test_settings_with_a_bom_and_broken_json_still_error():
    settings = importlib.import_module("kittens.core.settings")
    path = _write_bom("bom_bad.json", "{ not json")
    try:
        settings.load(path)
    except settings.SettingsError as error:
        assert path.name in str(error), error
        assert str(error).startswith("Cannot read settings file"), error
        assert "BOM" not in str(error), error  # the BOM is skipped; the JSON itself is the error
    else:
        raise AssertionError("a BOM must not hide broken JSON")


def test_private_check_reads_a_bom_settings_file():
    root = helpers.temp_dir() / "bom_private"
    root.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"game_project": "C:/path/to/game"})
    (root / "modeler.local.json").write_bytes(codecs.BOM_UTF8 + text.encode("utf-8"))
    values = [value.replace("\\", "/").casefold() for value in check_private._local_paths(root)]
    assert "c:/path/to/game" in values, values


def test_private_check_unpacks_binary_files():
    """KIT-65 review: a compressed .blend kept a user's home folder that the plain byte scan could not see."""
    import zstandard  # Blender's Python has it; plain Python may not

    # Another user's home folder, built from parts so this file holds no path itself.
    home = "/".join(["C:", "Users", "someone", "Documents"])
    root = helpers.temp_dir() / "binary_private"
    root.mkdir(parents=True, exist_ok=True)
    payload = b"BLENDER-v405" + b"\0" * 8 + home.encode("ascii") + b"\0" + bytes(range(1, 3)) * 64
    (root / "packed.blend").write_bytes(zstandard.ZstdCompressor().compress(payload))
    (root / "plain.glb").write_bytes(b"glTF\0\0\0" + b"made by Testy Person\0")
    (root / "clean.blend").write_bytes(zstandard.ZstdCompressor().compress(b"BLENDER-v405\0clean data\0"))

    skipped = []
    findings = check_private._scan(
        root, ["packed.blend", "plain.glb", "clean.blend"], "Testy Person", "", skipped
    )
    by_file = {}
    for name, _line, reason in findings:
        by_file.setdefault(name, set()).add(reason)
    assert by_file.get("packed.blend") == {"local path in a binary file"}, findings
    assert by_file.get("plain.glb") == {"user name in a binary file"}, findings
    assert "clean.blend" not in by_file and skipped == [], (findings, skipped)


def test_private_check_reads_every_tracked_binary_in_blender():
    """Inside Blender every tracked compressed file is unpacked, so none is left unchecked."""
    tracked = check_private._tracked_files(helpers.REPO_ROOT)
    assert tracked is not None
    for relative in tracked:
        data = (helpers.REPO_ROOT / relative).read_bytes()
        if data.startswith(check_private.ZSTD_MAGIC):
            assert check_private.binary_strings(data) is not None, relative
    assert check_private.main(["--root", str(helpers.REPO_ROOT)]) == 0


def test_profile_loads_through_a_bom():
    profiles = importlib.import_module("kittens.core.profiles")
    base = helpers.temp_dir() / "bom_profiles"
    folder = base / "bom_profile"
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"name": "Bom", "model_folders": ["models/*"]})
    (folder / profiles.PROFILE_FILE).write_bytes(codecs.BOM_UTF8 + text.encode("utf-8"))
    profile = profiles.load("bom_profile", base)
    assert (profile.name, profile.model_folders) == ("Bom", ["models/*"])


def test_settings_errors_are_clear():
    settings = importlib.import_module("kittens.core.settings")
    cases = {
        "missing": helpers.temp_dir() / "does_not_exist.json",
        "bad json": _write("bad.json", "{ not json"),
        "not an object": _write("list.json", [1, 2]),
        "wrong type": _write("type.json", {"blender": 5}),
    }
    for case, path in cases.items():
        try:
            settings.load(path)
        except settings.SettingsError as error:
            assert str(path.name) in str(error), f"{case}: message should name the file: {error}"
        else:
            raise AssertionError(f"{case}: no SettingsError")


if __name__ == "__main__":
    helpers.run(globals())
