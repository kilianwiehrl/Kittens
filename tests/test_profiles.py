# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-12: project profiles are listed, loaded with every field, checked, and St. Operators ships with them.

KIT-64: the game project's own profile wins, `format` says which Kittens a profile needs, and a game profile's
hook scripts wait until the user allows that game.
"""

import importlib
import json
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

profiles = importlib.import_module("kittens.core.profiles")
settings_module = importlib.import_module("kittens.core.settings")

MINIMAL = {"name": "Minimal", "model_folders": ["models/*"]}


def _write(folder, data, base=None):
    """Write a profile folder ``<base>/<folder>/profile.json`` and return ``base``."""
    base = base or (helpers.temp_dir() / "profiles")
    root = base / folder
    root.mkdir(parents=True, exist_ok=True)
    (root / profiles.PROFILE_FILE).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return base


def _game_profile(root, data):
    """Write ``<root>/kittens/profile.json`` and return its path."""
    path = Path(root) / profiles.GAME_PROFILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def _settings(game=None, profile=""):
    return settings_module.Settings(game_project=str(game) if game is not None else "", profile=profile)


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


def test_the_game_profile_wins_over_the_built_in_one():
    root = helpers.temp_dir() / "game_profile_wins"
    file = _game_profile(root, {**MINIMAL, "name": "Game Wins", "model_folders": ["assets/models/*"]})

    profile = profiles.load_active(_settings(root, "st_operators"))

    assert (profile.id, profile.name) == (profiles.GAME_PROFILE_ID, "Game Wins")
    assert (profile.from_game, profile.origin) == (True, "from the game project")
    assert profile.source == file
    assert profile.model_folders == ["assets/models/*"], profile.model_folders
    # The built-in profile stays reachable by its own id for tools and tests.
    builtin = profiles.load("st_operators")
    assert (builtin.name, builtin.from_game, builtin.origin) == ("St. Operators", False, "built-in")


def test_the_built_in_profile_is_the_fallback():
    root = helpers.temp_dir() / "no_game_profile"
    root.mkdir(parents=True, exist_ok=True)

    profile = profiles.load_active(_settings(root, "st_operators"))
    assert (profile.name, profile.from_game) == ("St. Operators", False)

    # Without a game project the settings alone decide.
    assert profiles.load_active(_settings(None, "st_operators")).name == "St. Operators"


def test_a_broken_game_profile_names_its_file():
    root = helpers.temp_dir() / "broken_game_profile"
    file = _game_profile(root, "{ not json")
    for data in ("{ not json", {**MINIMAL, "name": 5}):
        _game_profile(root, data)
        try:
            profiles.load_active(_settings(root, "st_operators"))
        except profiles.ProfileError as error:
            assert str(file) in str(error), error
        else:
            raise AssertionError("a broken game profile must raise, not fall back to the built-in one")


def test_a_newer_profile_format_is_refused():
    base = helpers.temp_dir() / "formats"
    _write("future", {**MINIMAL, "format": 2}, base)
    try:
        profiles.load("future", base)
    except profiles.ProfileError as error:
        assert "needs a newer Kittens" in str(error), error
    else:
        raise AssertionError("format 2 must be refused")

    assert profiles.load("minimal", _write("minimal_format", MINIMAL)).format == profiles.FORMAT
    assert profiles.load("st_operators").format == 1

    for number, value in enumerate((0, -1, "1", True, 1.5)):
        folder = f"bad_format_{number}"
        _write(folder, {**MINIMAL, "format": value}, base)
        try:
            profiles.load(folder, base)
        except profiles.ProfileError:
            pass
        else:
            raise AssertionError(f"format {value!r} must be refused")

    future_game = helpers.temp_dir() / "future_game"
    _game_profile(future_game, {**MINIMAL, "format": 2})
    try:
        profiles.load_active(_settings(future_game))
    except profiles.ProfileError as error:
        assert "needs a newer Kittens" in str(error), error
    else:
        raise AssertionError("a game profile with a newer format must be refused")


def test_game_profile_hooks_wait_for_the_user_to_allow_them():
    root = helpers.temp_dir() / "game_hooks"
    _game_profile(root, {**MINIMAL, "hooks": {"fit": "tools/fit_gear.py"}})
    local = _settings(root)  # no built-in id: the game's own profile alone is enough

    skipped = profiles.load_active(local, hooks_allowed=False)
    assert skipped.hooks == {} and skipped.hooks_skipped is True

    allowed = profiles.load_active(local, hooks_allowed=True)
    assert allowed.hooks == {"fit": "tools/fit_gear.py"} and allowed.hooks_skipped is False

    # A built-in profile is not game code: its hooks load, and nothing is skipped.
    builtin = profiles.load("builtin_hooks", _write("builtin_hooks", {**MINIMAL, "hooks": {"fit": "tools/fit_gear.py"}}))
    assert builtin.hooks == {"fit": "tools/fit_gear.py"} and builtin.hooks_skipped is False


def test_hooks_stay_off_until_allowed_per_game():
    kittens = helpers.kittens()
    kittens.register()
    try:
        property_info = kittens.KittensPreferences.bl_rna.properties["game_hooks_game"]
        assert property_info.default == "", "no game's hooks may be allowed by default"
    finally:
        kittens.unregister()

    class Preferences:
        game_hooks_game = ""

    preferences = Preferences()
    mine = helpers.temp_dir() / "allowed_game"
    other = helpers.temp_dir() / "other_game"
    assert profiles.game_hooks_allowed(mine, preferences) is False

    preferences.game_hooks_game = str(mine)
    assert profiles.game_hooks_allowed(mine, preferences) is True
    assert profiles.game_hooks_allowed(other, preferences) is False, "allowing one game must not allow another"


def test_the_panel_says_which_profile_is_used():
    panel = importlib.import_module("kittens.ui.panel")

    class Layout:
        """Records labels; the profile line draws no button."""

        def __init__(self, record):
            self.record = record

        def column(self, align=False):
            return self

        def label(self, text="", **options):
            self.record.append(text)

    game = helpers.temp_dir() / "panel_game"
    _game_profile(game, {**MINIMAL, "name": "Game Wins"})
    record = []
    panel.draw_profile_line(Layout(record), _settings(game, "st_operators"))
    assert " ".join(record) == "Profile: Game Wins (from the game project)", record

    record = []
    panel.draw_profile_line(Layout(record), _settings(None, "st_operators"))
    assert " ".join(record) == "Profile: St. Operators (built-in)", record

    hooked = helpers.temp_dir() / "panel_hooked_game"
    _game_profile(hooked, {**MINIMAL, "name": "Hooked", "hooks": {"fit": "tools/fit.py"}})
    record = []
    panel.draw_profile_line(Layout(record), _settings(hooked))
    shown = " ".join(record)
    assert "skipped" in shown and "preferences" in shown, record

    # KIT-64 review: a broken game profile is shown as such, not taken for "no profile".
    broken = helpers.temp_dir() / "panel_broken_game"
    (broken / "kittens").mkdir(parents=True)
    (broken / "kittens" / "profile.json").write_text("{ not json", encoding="utf-8")
    record = []
    panel.draw_profile_line(Layout(record), _settings(broken, "st_operators"))
    shown = " ".join(record)
    assert record[0] == "Profile: cannot be read", record
    assert "profile.json" in shown and "Profile: none" not in shown, record

    record = []
    panel.draw_profile_line(Layout(record), _settings(None, ""))
    assert record == ["Profile: none"], record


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
    # KIT-31: the fit hooks are the built-in hooks.py next to profile.json; it calls the game's own fit scripts.
    # KIT-74: the same file saves a person into the game.
    assert profile.hooks == {name: "hooks.py" for name in ("fit_stage", "fit_motion", "fit_apply", "person_save")}
    assert profile.format == 1
    assert profile.source == profiles.PROFILES_DIR / "st_operators" / profiles.PROFILE_FILE
    assert (profile.from_game, profile.origin) == (False, "built-in")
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
