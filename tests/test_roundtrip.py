# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-17: the real pistol_45 round trip, its temp Godot import, and the private-data check."""

from __future__ import annotations

import contextlib
import importlib
import io
import shutil
import subprocess
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_private  # noqa: E402
import helpers  # noqa: E402

open_model_module = importlib.import_module("kittens.core.open_model")
profiles_module = importlib.import_module("kittens.core.profiles")
save_model_module = importlib.import_module("kittens.core.save_model")
settings_module = importlib.import_module("kittens.core.settings")

NAME = "pistol_45"
TOLERANCE = 0.001  # 1 mm


def _configured():
    """Load the real profile and locate the game's pistol_45 and its .blend source."""
    try:
        local = helpers.settings()
    except settings_module.SettingsError as error:
        helpers.skip(f"modeler.local.json cannot be read: {error}")
    if not local.game_project:
        helpers.skip("No game_project in modeler.local.json; skipping the real pistol_45 round trip.")
    if not local.profile:
        helpers.skip("No profile in modeler.local.json; skipping the real pistol_45 round trip.")
    game = local.game_project_path
    if not game.is_dir():
        raise AssertionError("The game project from modeler.local.json does not exist.")
    try:
        profile = profiles_module.load(local.profile)
    except profiles_module.ProfileError as error:
        raise AssertionError(f"Cannot load the profile from modeler.local.json: {error}") from error

    model = _find_model(game, profile)
    source = open_model_module.find_source(model, profile, local)
    assert source is not None, f"{NAME}.glb has no editable .blend source by the profile's rules"
    return local, profile, model, source


def _find_model(game: Path, profile) -> Path:
    for pattern in profile.model_folders:
        for folder in game.glob(pattern):
            if not folder.is_dir():
                continue
            candidate = folder / f"{NAME}.glb"
            if candidate.is_file():
                return candidate
    raise AssertionError(f"{NAME}.glb was not found under the profile's model folders")


def _open_game_model(local, profile, model, source):
    opened = open_model_module.open_model(model, profile, local)
    assert opened == source, f"the profile must open the .blend source, not {opened.name}"
    assert Path(bpy.data.filepath) == source


def _measure() -> tuple[int, tuple[float, float, float]]:
    """Visible evaluated mesh bounds, the same objects the glTF export includes."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    low = [float("inf"), float("inf"), float("inf")]
    high = [float("-inf"), float("-inf"), float("-inf")]
    meshes = 0
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH" or not obj.visible_get():
            continue
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        try:
            for vertex in mesh.vertices:
                point = evaluated.matrix_world @ vertex.co
                for axis in range(3):
                    low[axis] = min(low[axis], point[axis])
                    high[axis] = max(high[axis], point[axis])
            meshes += 1
        finally:
            evaluated.to_mesh_clear()
    assert meshes > 0, "the model has no visible mesh"
    return meshes, tuple(high[axis] - low[axis] for axis in range(3))


def _markers(profile) -> dict[str, tuple[float, float, float]]:
    found = {}
    for marker in profile.markers.values():
        obj = bpy.data.objects.get(marker)
        if obj is not None and obj.visible_get():
            found[marker] = tuple(obj.matrix_world.translation)
    return found


def _save_temp_copy(local, profile, model, source):
    _open_game_model(local, profile, model, source)
    # pistol_45 is on the game's protected list. This save goes to a temp folder, never the game,
    # so the test explicitly allows the copy; KIT-16 covers the refusal without the checkbox.
    return save_model_module.save_model(
        helpers.temp_dir() / "pistol_45_roundtrip",
        NAME,
        hand_edited=True,
        profile=profile,
        settings=local,
    )


def _assert_same(label, expected_meshes, expected_size, expected_markers, actual_meshes, actual_size, actual_markers):
    assert actual_meshes == expected_meshes, (label, expected_meshes, actual_meshes)
    for axis, (before, after) in enumerate(zip(expected_size, actual_size)):
        assert abs(after - before) <= TOLERANCE, (label, axis, before, after)
    assert set(actual_markers) == set(expected_markers), (label, expected_markers, actual_markers)
    for marker, position in expected_markers.items():
        after = actual_markers[marker]
        assert all(abs(after[axis] - position[axis]) <= TOLERANCE for axis in range(3)), (label, marker, position, after)


def test_pistol_45_round_trip_keeps_size_and_markers():
    local, profile, model, source = _configured()
    _open_game_model(local, profile, model, source)
    original_meshes, original_size = _measure()
    original_markers = _markers(profile)
    assert {"Muzzle", "Grip"} <= set(original_markers), original_markers

    result = _save_temp_copy(local, profile, model, source)
    assert result.blend_path.is_file() and result.blend_path.parent == helpers.temp_dir() / "pistol_45_roundtrip"
    assert result.glb_path.is_file() and result.glb_path.parent == helpers.temp_dir() / "pistol_45_roundtrip"

    # No game project here: each saved artifact must be measured itself, not resolved to the game's .blend source.
    open_model_module.open_model(result.blend_path, profile, settings_module.Settings())
    _assert_same("saved .blend", original_meshes, original_size, original_markers, *_measure(), _markers(profile))
    open_model_module.open_model(result.glb_path, profile, settings_module.Settings())
    _assert_same("saved .glb", original_meshes, original_size, original_markers, *_measure(), _markers(profile))


def test_saved_pistol_45_imports_in_a_temp_godot_project():
    local, profile, model, source = _configured()
    if not local.godot:
        helpers.skip("No godot in modeler.local.json; skipping the Godot import.")
    godot = Path(local.godot)
    if not godot.is_file():
        raise AssertionError("The Godot console from modeler.local.json does not exist.")

    result = _save_temp_copy(local, profile, model, source)
    project = helpers.temp_dir() / "godot_project"
    shutil.rmtree(project, ignore_errors=True)
    project.mkdir()
    shutil.copyfile(result.glb_path, project / f"{NAME}.glb")
    (project / "project.godot").write_text(
        '; Engine configuration file.\nconfig_version=5\n\n[application]\n\nconfig/name="Kittens Roundtrip Test"\n',
        encoding="utf-8",
    )

    try:
        completed = subprocess.run(
            [str(godot), "--headless", "--path", str(project), "--import"],
            capture_output=True,
            text=True,
            timeout=180,
        )
    except subprocess.TimeoutExpired as error:
        raise AssertionError("Godot did not finish importing the copied .glb") from error
    output = completed.stdout + "\n" + completed.stderr
    assert completed.returncode == 0, output[-4000:]
    assert "ERROR:" not in output, output[-4000:]
    assert "SCRIPT ERROR" not in output, output[-4000:]
    imported = list((project / ".godot" / "imported").glob("*.scn"))
    assert imported, "Godot did not create an imported scene for the copied .glb"


def _temp_git_repo(name: str) -> Path:
    repo = helpers.temp_dir() / name
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Private Person")
    _git(repo, "config", "user.email", "private" + "@" + "example.test")
    return repo


def _git(repo: Path, *arguments: str) -> None:
    subprocess.run(["git", *arguments], cwd=repo, check=True, capture_output=True, text=True)


def _private_result(repo: Path) -> tuple[int, str]:
    output = io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        code = check_private.main(["--root", str(repo)])
    return code, output.getvalue()


def test_private_check_accepts_clean_tracked_files():
    repo = _temp_git_repo("private_clean")
    (repo / "README.md").write_text("A public test fixture.\n", encoding="utf-8")
    _git(repo, "add", "--", "README.md")
    code, output = _private_result(repo)
    assert code == 0, output


def test_private_check_rejects_local_paths_names_and_emails():
    repo = _temp_git_repo("private_bad")
    _git(repo, "config", "user.name", "Private Li")
    (repo / "path.txt").write_text(f"home: {Path.home()}\n", encoding="utf-8")
    (repo / "name.txt").write_text("author: Private Person\n", encoding="utf-8")
    (repo / "email.txt").write_text("mail: private" + "@" + "example.test\n", encoding="utf-8")
    (repo / "generic_path.txt").write_text("game: " + "D:" + "/" + "Projects/secret/game\n", encoding="utf-8")
    (repo / "etc_path.txt").write_text("path: " + "/" + "etc/secret/game\n", encoding="utf-8")
    (repo / "tmp_path.txt").write_text("path: " + "/" + "tmp/secret/game\n", encoding="utf-8")
    (repo / "equals_path.txt").write_text("path=" + "/" + "etc/secret/game\n", encoding="utf-8")
    (repo / "unc_path.txt").write_text(
        "share: " + "\\" * 2 + "server" + "\\" + "share" + "\\" + "secret\n", encoding="utf-8"
    )
    (repo / "rooted_path.txt").write_text(
        "path: " + chr(92) + "Users" + chr(92) + "Private" + chr(92) + "secret\n", encoding="utf-8"
    )
    (repo / "first_name.txt").write_text("author: Private\n", encoding="utf-8")
    (repo / "short_name.txt").write_text("author: Li\n", encoding="utf-8")
    _git(
        repo,
        "add",
        "--",
        "path.txt",
        "name.txt",
        "email.txt",
        "generic_path.txt",
        "etc_path.txt",
        "tmp_path.txt",
        "equals_path.txt",
        "unc_path.txt",
        "rooted_path.txt",
        "first_name.txt",
        "short_name.txt",
    )
    code, output = _private_result(repo)
    assert code == 1, output
    for name in (
        "path.txt",
        "name.txt",
        "email.txt",
        "generic_path.txt",
        "etc_path.txt",
        "tmp_path.txt",
        "equals_path.txt",
        "unc_path.txt",
        "rooted_path.txt",
        "first_name.txt",
        "short_name.txt",
    ):
        assert name in output, output
    for reason in ("local path", "user name", "email"):
        assert reason in output, output


def test_private_check_passes_on_this_repository():
    code, output = _private_result(helpers.REPO_ROOT)
    assert code == 0, output


def test_private_check_ignores_untracked_files():
    repo = _temp_git_repo("private_untracked")
    (repo / "README.md").write_text("A public test fixture.\n", encoding="utf-8")
    _git(repo, "add", "--", "README.md")
    (repo / "untracked.txt").write_text(f"home: {Path.home()}\n", encoding="utf-8")
    code, output = _private_result(repo)
    assert code == 0, output


if __name__ == "__main__":
    helpers.run(globals())
