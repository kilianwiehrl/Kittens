# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-11: the skeleton imports and registers, the stubs keep their signatures, the settings file is read."""

import importlib
import inspect
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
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
