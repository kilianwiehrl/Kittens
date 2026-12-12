# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-31: fit hooks – the core asks a profile; St. Operators runs the game's own fit scripts.

The generic part uses profiles written into temp folders. The St. Operators wrappers run against a stand-in game (a
temp folder with tiny ``tools/models/fit_*.py`` scripts) in a background Blender, so they are tested without the
real game. The last test uses the real game project from ``modeler.local.json`` and is skipped without one; it only
checks that the real fitting stage lands in a temp folder and the game stays untouched.
"""

import importlib
import os
import subprocess
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

helpers.kittens()
hooks = importlib.import_module("kittens.core.hooks")
profiles = importlib.import_module("kittens.core.profiles")
settings_module = importlib.import_module("kittens.core.settings")

HOOKS = ("fit_stage", "fit_motion", "fit_apply")


def _folder(name: str) -> Path:
    folder = helpers.temp_dir() / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _settings(game=None):
    return settings_module.Settings(game_project=str(game) if game else "")


def _profile_with(name: str, hook_file: str, hooks_map=None) -> profiles.Profile:
    """A profile in a temp folder whose hooks all point at one ``hooks.py`` with ``hook_file`` as its text."""
    root = _folder(name)
    (root / "hooks.py").write_text(textwrap.dedent(hook_file), encoding="utf-8")
    return profiles.Profile(
        id=name,
        name=name,
        root=root,
        model_folders=["models/*"],
        hooks=hooks_map if hooks_map is not None else {hook: "hooks.py" for hook in HOOKS},
    )


def _snapshot(folder: Path) -> dict:
    """Every file under ``folder`` with its size and time, to prove nothing was written."""
    return {
        str(path.relative_to(folder)): (path.stat().st_size, path.stat().st_mtime_ns)
        for path in folder.rglob("*")
        if path.is_file()
    }


def _stand_in_game(name: str) -> Path:
    """A game folder with tiny stand-ins for the St. Operators fit scripts (same arguments, same output places)."""
    game = _folder(name)
    scripts = game / "tools" / "models"
    scripts.mkdir(parents=True, exist_ok=True)
    (game / "game").mkdir(exist_ok=True)
    (game / "game" / "weapons.json").write_text("{}\n", encoding="utf-8")
    # Like the real fit_stage.py: the stage is saved next to the script, in tools/models/fit/<kind>_fit.blend.
    (scripts / "fit_stage.py").write_text(
        textwrap.dedent(
            """
            import os, sys
            import bpy
            HERE = os.path.dirname(os.path.abspath(__file__))
            ROOT = os.path.dirname(os.path.dirname(HERE))
            argv = sys.argv[sys.argv.index("--") + 1:]
            kind = argv[0]
            if "--sneaky" in argv:  # a script that writes into the game itself must be stopped
                open(os.path.join(ROOT, "game", "weapons.json"), "w").write("changed")
            bpy.data.objects.new("stage_" + kind, None)
            out = os.path.join(HERE, "fit", kind + "_fit.blend")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            bpy.ops.wm.save_as_mainfile(filepath=out)
            print("WROTE", out)
            """
        ),
        encoding="utf-8",
    )
    # Like the real fit_motion.py: a picture motion_<pieces>.png in --out.
    (scripts / "fit_motion.py").write_text(
        textwrap.dedent(
            """
            import os, sys
            argv = sys.argv[sys.argv.index("--") + 1:]
            out = argv[argv.index("--out") + 1]
            pieces = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] != "--out")]
            os.makedirs(out, exist_ok=True)
            open(os.path.join(out, "motion_" + "_".join(pieces) + ".png"), "wb").write(b"png")
            """
        ),
        encoding="utf-8",
    )
    # Like the real fit_apply.py: run with the stage open, writes into the game.
    (scripts / "fit_apply.py").write_text(
        textwrap.dedent(
            """
            import os
            import bpy
            HERE = os.path.dirname(os.path.abspath(__file__))
            assert bpy.data.filepath.endswith("_fit.blend"), bpy.data.filepath
            open(os.path.join(HERE, "applied.txt"), "w").write(os.path.basename(bpy.data.filepath))
            print("GUN stand_in_gun moved")
            """
        ),
        encoding="utf-8",
    )
    return game


def _st_operators():
    return profiles.load("st_operators")


def test_core_interface_has_the_three_hooks_with_docstrings():
    assert hooks.FIT_HOOKS == HOOKS
    for name in HOOKS:
        function = getattr(hooks, name)
        assert callable(function) and function.__doc__ and len(function.__doc__) > 60, name


def test_a_profile_without_hooks_reports_not_supported():
    example = profiles.load("example")
    assert example.hooks == {} and hooks.has_hooks(example) is False
    for name in HOOKS:
        result = getattr(hooks, name)(example, "guns", settings=_settings(), out_dir=_folder("unused"))
        assert result.status == hooks.NOT_SUPPORTED and not result.ok and not result.supported, result
        assert "does not support" in result.message and "Example Game" in result.message, result.message
    nothing = hooks.fit_stage(None, "guns", settings=_settings())
    assert nothing.status == hooks.NOT_SUPPORTED and "No profile" in nothing.message


def test_skipped_game_hooks_say_how_to_allow_them():
    profile = profiles.Profile(id="game", name="Skipped", root=_folder("skipped"), hooks={}, hooks_skipped=True)
    result = hooks.fit_motion(profile, "poncho", settings=_settings())
    assert result.status == hooks.NOT_SUPPORTED and "add-on preferences" in result.message, result.message


def test_the_hook_gets_a_request_and_its_result_comes_back():
    profile = _profile_with(
        "echo_profile",
        """
        def fit_stage(request):
            request.out_dir.joinpath("stage.blend").write_text("x")
            return request.done(f"{request.hook} {request.target} {request.save} {request.options}",
                                [request.out_dir / "stage.blend"])

        def fit_apply(request):
            return request.done(f"save={request.save} game={request.game.name}")
        """,
    )
    assert hooks.has_hooks(profile) and hooks.supported(profile, "fit_motion")
    result = hooks.fit_stage(profile, "guns", settings=_settings(), frame=12)
    assert result.ok and result.message == "fit_stage guns False {'frame': 12}", result.message
    assert result.outputs[0].is_file() and "kittens_fit_stage_" in str(result.outputs[0]), "a new temp folder"
    applied = hooks.fit_apply(profile, "stage.blend", settings=_settings(_folder("echo_game")), save=True)
    assert applied.ok and applied.message == "save=True game=echo_game", applied.message
    # The file names the hook, but has no fit_motion function.
    missing = hooks.fit_motion(profile, ["a"], settings=_settings())
    assert missing.status == hooks.NOT_SUPPORTED and "has no fit_motion" in missing.message, missing.message


def test_broken_hooks_come_back_as_failed_results():
    raising = _profile_with("raising_profile", "def fit_stage(request):\n    raise ValueError('boom')\n")
    result = hooks.fit_stage(raising, "guns", settings=_settings())
    assert result.status == hooks.FAILED and "boom" in result.message and "ValueError" in result.log, result
    broken = _profile_with("broken_profile", "def fit_stage(request:\n")
    result = hooks.fit_stage(broken, "guns", settings=_settings())
    assert result.status == hooks.FAILED and "Cannot load hooks.py" in result.message, result.message
    wrong = _profile_with("wrong_profile", "def fit_stage(request):\n    return 'fine'\n")
    result = hooks.fit_stage(wrong, "guns", settings=_settings())
    assert result.status == hooks.FAILED and "not a result" in result.message, result.message
    gone = _profile_with("gone_profile", "", hooks_map={"fit_stage": "missing.py"})
    assert hooks.supported(gone, "fit_stage") is False
    result = hooks.fit_stage(gone, "guns", settings=_settings())
    assert result.status == hooks.FAILED and "missing.py" in result.message, result.message


def test_st_operators_stage_goes_to_temp_and_the_game_stays_untouched():
    game = _stand_in_game("stand_in_stage")
    before = _snapshot(game)
    out = _folder("stage_out")
    result = hooks.fit_stage(_st_operators(), "guns", settings=_settings(game), out_dir=out)
    assert result.ok, f"{result.message}\n{result.log}"
    assert result.outputs == [out / "guns_fit.blend"] and result.outputs[0].is_file(), result.outputs
    assert "KITTENS-REDIRECT" in result.log, result.log
    assert _snapshot(game) == before, "the stand-in game changed"
    assert not (game / "tools" / "models" / "fit").exists()


def test_a_script_that_writes_into_the_game_is_stopped():
    game = _stand_in_game("stand_in_sneaky")
    before = _snapshot(game)
    request = hooks.FitRequest("fit_stage", _st_operators(), _settings(game), "guns", _folder("sneaky_out"))
    script = game / "tools" / "models" / "fit_stage.py"
    process = request.run_blender(script, ["guns", "--sneaky"], redirect={script.parent / "fit": request.out_dir})
    assert process.returncode != 0, "writing into the game must fail"
    assert "read-only" in process.stdout + process.stderr, process.stdout + process.stderr
    assert (game / "game" / "weapons.json").read_text(encoding="utf-8") == "{}\n"
    assert _snapshot(game) == before


def test_st_operators_motion_pictures_go_to_temp():
    game = _stand_in_game("stand_in_motion")
    before = _snapshot(game)
    out = _folder("motion_out")
    result = hooks.fit_motion(_st_operators(), ["tc_armor_medium", "rig_poncho"], settings=_settings(game), out_dir=out)
    assert result.ok, f"{result.message}\n{result.log}"
    assert [path.name for path in result.outputs] == ["motion_tc_armor_medium_rig_poncho.png"], result.outputs
    assert _snapshot(game) == before


def test_st_operators_applies_only_when_saving():
    game = _stand_in_game("stand_in_apply")
    stage = hooks.fit_stage(_st_operators(), "guns", settings=_settings(game), out_dir=_folder("apply_stage"))
    assert stage.ok, stage.message
    refused = hooks.fit_apply(_st_operators(), stage.outputs[0], settings=_settings(game))
    assert refused.status == hooks.REFUSED and "only when you save" in refused.message, refused.message
    assert not (game / "tools" / "models" / "applied.txt").exists()
    applied = hooks.fit_apply(_st_operators(), stage.outputs[0], settings=_settings(game), save=True)
    assert applied.ok and "GUN stand_in_gun moved" in applied.message, f"{applied.message}\n{applied.log}"
    assert (game / "tools" / "models" / "applied.txt").read_text(encoding="utf-8") == "guns_fit.blend"


def test_st_operators_explains_what_is_missing():
    profile = _st_operators()
    assert hooks.has_hooks(profile)
    no_game = hooks.fit_stage(profile, "guns", settings=_settings())
    assert no_game.status == hooks.FAILED and "game_project" in no_game.message, no_game.message
    empty_game = _folder("empty_game")
    no_script = hooks.fit_motion(profile, "rig_poncho", settings=_settings(empty_game))
    assert no_script.status == hooks.NOT_SUPPORTED and "tools/models/fit_motion.py" in no_script.message
    wrong_kind = hooks.fit_stage(profile, "hats", settings=_settings(_stand_in_game("stand_in_kind")))
    assert wrong_kind.status == hooks.REFUSED and "guns, armour" in wrong_kind.message, wrong_kind.message
    no_stage = hooks.fit_apply(profile, "notes.txt", settings=_settings(empty_game), save=True)
    assert no_stage.status == hooks.REFUSED and ".blend" in no_stage.message, no_stage.message


def _git_status(game: Path) -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(game), "status", "--porcelain"], capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return "no git"


def test_real_game_stage_lands_in_temp():
    """Game-dependent: the real fit_stage.py builds the guns stage into a temp folder; the game is not touched."""
    try:
        local = helpers.settings()
    except Exception as error:  # noqa: BLE001
        helpers.skip(f"no local settings: {error}")
    game = local.game_project_path
    if game is None or not (game / "tools" / "models" / "fit_stage.py").is_file():
        helpers.skip("no St. Operators game project in modeler.local.json")
    fit_folder = game / "tools" / "models" / "fit"
    before = _snapshot(fit_folder) if fit_folder.is_dir() else {}
    status_before = _git_status(game)
    out = _folder("real_stage")
    result = hooks.fit_stage(_st_operators(), "guns", settings=local, out_dir=out)
    if result.status == hooks.FAILED and "person" in result.log.lower() and "No such file" in result.log:
        helpers.skip("the game's test person .blend is not on this machine")
    assert result.ok, f"{result.message}\n{result.log}"
    assert result.outputs == [out / "guns_fit.blend"] and os.path.getsize(result.outputs[0]) > 0
    assert (_snapshot(fit_folder) if fit_folder.is_dir() else {}) == before, "the game's fit folder changed"
    assert _git_status(game) == status_before, "the game repository changed"


if __name__ == "__main__":
    helpers.run(globals())
