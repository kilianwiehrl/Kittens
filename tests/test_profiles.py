# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-12: project profiles are listed, loaded with every field, checked, and St. Operators ships with them."""

import importlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

profiles = importlib.import_module("kittens.core.profiles")

MINIMAL = {"name": "Minimal", "model_folders": ["models/*"]}


def _write(folder, data, base=None):
    """Write a profile folder ``<base>/<folder>/profile.json`` and return ``base``."""
    base = base or (helpers.temp_dir() / "profiles")
    root = base / folder
    root.mkdir(parents=True, exist_ok=True)
    (root / profiles.PROFILE_FILE).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return base


def test_list_ids_is_sorted_and_ignores_non_profiles():
    base = helpers.temp_dir() / "listing"
    _write("b_second", MINIMAL, base)
    _write("a_first", MINIMAL, base)
    _write("_scratch", MINIMAL, base)
    (base / "no_profile_json").mkdir(parents=True)
    (base / "notes.txt").write_text("x", encoding="utf-8")
    assert profiles.list_ids(base) == ["a_first", "b_second"]
    assert profiles.list_ids(helpers.temp_dir() / "missing") == []


def test_load_fills_every_field():
    base = _write(
        "test_game",
        {
            "name": " Test Game ",
            "model_folders": ["assets/models/*", " assets/extra/* "],
            "source_rules": [{"kinds": ["weapons"], "folder": "src/{name}.blend"}],
            "base_rules": [{"kinds": ["monsters"], "suffixes": ["_run", "_idle"]}],
            "icon_folder": "icons/{id}.png",
            "units": "CENTIMETERS",
            "up_axis": "+Z",
            "forward_axis": "-X",
            "markers": {"muzzle": "Muzzle"},
            "protected_list": "hand_edited.txt",
            "hooks": {"fit_gear": "tools/fit_gear.py"},
            "future_key": {"a": 1},
        },
    )
    profile = profiles.load("test_game", base)
    assert (profile.id, profile.name) == ("test_game", "Test Game")
    assert profile.root == base / "test_game"
    assert profile.model_folders == ["assets/models/*", "assets/extra/*"]
    assert profile.source_rules == [{"kinds": ["weapons"], "folder": "src/{name}.blend"}]
    assert profile.base_rules == [{"kinds": ["monsters"], "suffixes": ["_run", "_idle"]}]
    assert profile.icon_folder == "icons/{id}.png"
    assert (profile.units, profile.up_axis, profile.forward_axis) == ("CENTIMETERS", "+Z", "-X")
    assert profile.markers == {"muzzle": "Muzzle"}
    assert profile.protected_list == "hand_edited.txt"
    assert profile.hooks == {"fit_gear": "tools/fit_gear.py"}
    assert profile.extra == {"future_key": {"a": 1}}, profile.extra


def test_minimal_profile_gets_defaults():
    base = _write("minimal", MINIMAL)
    profile = profiles.load("minimal", base)
    assert profile.name == "Minimal" and profile.model_folders == ["models/*"]
    assert (profile.units, profile.up_axis, profile.forward_axis) == ("METERS", "+Y", "+X")
    assert profile.source_rules == [] and profile.base_rules == []
    assert profile.icon_folder == "" and profile.markers == {}
    assert profile.protected_list == "" and profile.hooks == {} and profile.extra == {}
    rule = profiles.load("with_rule", _write("with_rule", {**MINIMAL, "source_rules": [{"folder": "a.blend"}]}))
    assert rule.source_rules == [{"folder": "a.blend", "kinds": []}]
    clip = profiles.load("with_clip", _write("with_clip", {**MINIMAL, "base_rules": [{"suffixes": ["_run"]}]}))
    assert clip.base_rules == [{"suffixes": ["_run"], "kinds": []}]


def test_broken_profiles_raise_clear_errors():
    base = helpers.temp_dir() / "broken"
    cases = {
        "bad json": ("bad_json", "{ not json"),
        "not an object": ("not_an_object", [1, 2]),
        "no name": ("no_name", {"model_folders": ["m"]}),
        "no folders": ("no_folders", {"name": "X"}),
        "empty folders": ("empty_folders", {"name": "X", "model_folders": []}),
        "name is a number": ("name_number", {"name": 5, "model_folders": ["m"]}),
        "folders is text": ("folders_text", {"name": "X", "model_folders": "m"}),
        "markers is a list": ("markers_list", {**MINIMAL, "markers": ["Muzzle"]}),
        "rule without folder": ("rule_no_folder", {**MINIMAL, "source_rules": [{"kinds": ["weapons"]}]}),
        "rule kinds is text": ("rule_kinds", {**MINIMAL, "source_rules": [{"folder": "a.blend", "kinds": "weapons"}]}),
        "base rule without suffixes": ("base_no_suffixes", {**MINIMAL, "base_rules": [{"kinds": ["monsters"]}]}),
        "base rule suffixes is text": ("base_suffix_text", {**MINIMAL, "base_rules": [{"suffixes": "_run"}]}),
        "base rule empty suffixes": ("base_suffix_empty", {**MINIMAL, "base_rules": [{"suffixes": []}]}),
        "axis without sign": ("bad_axis", {**MINIMAL, "up_axis": "Y"}),
        "machine path": ("machine_path", {**MINIMAL, "model_folders": ["C:/somewhere/models"]}),
        "absolute path": ("absolute_path", {**MINIMAL, "protected_list": "/home/me/list.txt"}),
        "hook machine path": ("hook_path", {**MINIMAL, "hooks": {"fit": "D:/game/fit.py"}}),
    }
    for label, (folder, data) in cases.items():
        _write(folder, data, base)
        try:
            profiles.load(folder, base)
        except profiles.ProfileError as error:
            message = str(error)
            assert folder in message or profiles.PROFILE_FILE in message, f"{label}: unclear message: {message}"
        else:
            raise AssertionError(f"{label}: no ProfileError")

    for label, profile_id in {"missing": "nope", "traversal": "../escape", "separator": "a/b", "empty": ""}.items():
        try:
            profiles.load(profile_id, base)
        except profiles.ProfileError as error:
            assert str(error), f"{label}: empty message"
        else:
            raise AssertionError(f"{label}: no ProfileError")


def test_st_operators_profile_ships_and_follows_the_contract():
    assert "st_operators" in profiles.list_ids(), f"shipped profiles: {profiles.list_ids()}"
    profile = profiles.load("st_operators")
    assert profile.name == "St. Operators"
    assert profile.model_folders == ["game/modules/*/models/*"]
    assert profile.icon_folder == "game/modules/{module}/icons/{kind}/{id}.png"
    # tools/models/README.md step 4 and ai_gun.py: the barrel points along Blender +X, up is +Z (the export makes +Y).
    assert (profile.units, profile.up_axis, profile.forward_axis) == ("METERS", "+Y", "+X")
    # Every kind's editable source is tools/models/blend/<name>.blend – there is no tools/models/people folder.
    assert profile.source_rules == [{"kinds": [], "folder": "tools/models/blend/{name}.blend"}]
    assert profile.base_rules == [
        {
            "kinds": ["monsters"],
            "suffixes": ["_aim", "_attack", "_death", "_hit", "_idle", "_melee", "_run"],
        }
    ], profile.base_rules
    assert profile.markers == {"muzzle": "Muzzle", "grip": "Grip", "support": "Support", "magazine": "Magazine"}
    assert profile.protected_list == "tools/models/hand_edited.txt"
    assert profile.hooks == {}
    patterns = [*profile.model_folders, profile.icon_folder, *(rule["folder"] for rule in profile.source_rules)]
    for pattern in patterns:
        assert not Path(pattern).is_absolute() and ":" not in pattern, f"profile holds a machine path: {pattern}"
        assert "<" not in pattern and ">" not in pattern, f"use {{ }} placeholders, not < >: {pattern}"


def test_example_profile_ships_and_fits_the_sample_game():
    """KIT-65: new users, tests and CI use the example profile and the sample game, never a real game."""
    assert "example" in profiles.list_ids(), f"shipped profiles: {profiles.list_ids()}"
    profile = profiles.load("example")
    assert profile.name == "Example Game"
    assert profile.model_folders == ["game/*/models/*"]
    assert profile.source_rules == [{"kinds": [], "folder": "sources/{name}.blend"}]
    assert profile.base_rules == [{"kinds": ["monsters"], "suffixes": ["_walk"]}]
    assert (profile.units, profile.up_axis, profile.forward_axis) == ("METERS", "+Y", "+X")
    assert profile.markers == {"muzzle": "Muzzle", "grip": "Grip"}
    assert profile.protected_list == "hand_edited.txt"
    assert profile.hooks == {}
    text = (profile.root / profiles.PROFILE_FILE).read_text(encoding="utf-8")
    assert json.loads(text)["format"] == 1
    for name in ("St. Operators", "st_operators", "pistol_45", "giant_scorpion", "inugami"):
        assert name not in text, f"the example profile must not name St. Operators: {name}"

    game = helpers.REPO_ROOT / "samples" / "example_game"
    kinds = {path.parent.name for path in game.glob("game/*/models/*/*.glb")}
    assert {"buildings", "monsters", "people", "weapons"} <= kinds, kinds
    assert (game / profile.protected_list).is_file(), profile.protected_list


if __name__ == "__main__":
    helpers.run(globals())
