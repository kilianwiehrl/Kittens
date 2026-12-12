# SPDX-License-Identifier: GPL-2.0-or-later
"""St. Operators fit hooks (KIT-31): run the game's own fit scripts in ``tools/models/`` without changing the game.

``profile.json`` names this file for ``fit_stage``, ``fit_motion`` and ``fit_apply``. Each function takes the core's
``FitRequest`` (``kittens/core/hooks.py``) and returns its result; this file imports nothing from Kittens. The game's
scripts and their options are described in the game's ``tools/models/README.md`` and ``tools/FIT_GUIDE.md``.

- ``fit_stage``: ``target`` is "guns" or "armour"; options ``person`` (a person ``.blend``) and ``frame``. Runs
  ``fit_stage.py``; the stage it would save in ``tools/models/fit/`` goes into the request's temp folder instead.
- ``fit_motion``: ``target`` is a piece name or a list (gear without ``gear_``, e.g. "rig_poncho"); option
  ``person``. Runs ``fit_motion.py`` with ``--out`` set to the temp folder.
- ``fit_apply``: ``target`` is a stage ``.blend``. Runs ``fit_apply.py`` on it, which writes into the game (gun or
  person sources, their ``.glb`` and icons, ``weapons.json``, ``hand_edited.txt``, ``gear_fit.json``) – so only
  when the user saves (``request.save``); otherwise it is refused.
"""

from pathlib import Path

SCRIPTS = Path("tools") / "models"
STAGE_KINDS = ("guns", "armour")
LOG_TAIL = 4000  # characters of Blender output kept in a result


def _game_script(request, name):
    """The game's script ``tools/models/<name>``, or a result saying why it cannot run."""
    game = request.game
    if game is None:
        return None, request.failed('No game project is set: set "game_project" in modeler.local.json.')
    script = Path(game) / SCRIPTS / name
    if not script.is_file():
        return None, request.not_supported(f"This St. Operators checkout has no {(SCRIPTS / name).as_posix()}.")
    return script, None


def _person(request, args):
    if request.options.get("person"):
        args += ["--person", str(request.options["person"])]
    return args


def _log(process) -> str:
    return (process.stdout + "\n" + process.stderr)[-LOG_TAIL:]


def _failed(request, process, what):
    lines = [line for line in (process.stdout + process.stderr).splitlines() if line.strip()]
    reason = next(
        (line for line in reversed(lines) if "Error" in line or "error:" in line or line.startswith("no such")),
        lines[-1] if lines else "no output",
    )
    return request.failed(f"{what} failed (Blender exit code {process.returncode}): {reason.strip()}", _log(process))


def fit_stage(request):
    """Build the guns or armour fitting stage with the game's ``fit_stage.py``, into the temp folder."""
    kind = str(request.target or "")
    if kind not in STAGE_KINDS:
        return request.refused(f"A St. Operators fitting stage is one of {', '.join(STAGE_KINDS)}, not '{kind}'.")
    script, problem = _game_script(request, "fit_stage.py")
    if problem:
        return problem
    args = _person(request, [kind])
    if request.options.get("frame") is not None:
        args += ["--frame", str(int(request.options["frame"]))]
    process = request.run_blender(script, args, redirect={script.parent / "fit": request.out_dir})
    if process.returncode != 0:
        return _failed(request, process, "Building the fitting stage")
    stage = request.out_dir / f"{kind}_fit.blend"
    if not stage.is_file():
        return request.failed(f"fit_stage.py finished but wrote no {stage.name}.", _log(process))
    return request.done(f"Fitting stage {stage.name} built in {request.out_dir}.", [stage], _log(process))


def fit_motion(request):
    """Render the pieces on the moving person with the game's ``fit_motion.py``, into the temp folder."""
    pieces = [request.target] if isinstance(request.target, str) else list(request.target or [])
    script, problem = _game_script(request, "fit_motion.py")
    if problem:
        return problem
    process = request.run_blender(script, _person(request, [*pieces, "--out", str(request.out_dir)]))
    if process.returncode != 0:
        return _failed(request, process, "Showing the fit in motion")
    pictures = sorted(request.out_dir.glob("motion_*.png"))
    if not pictures:
        return request.failed("fit_motion.py finished but wrote no picture.", _log(process))
    return request.done(f"{len(pictures)} picture(s) in {request.out_dir}.", pictures, _log(process))


def fit_apply(request):
    """Carry a stage's fixes into the game with the game's ``fit_apply.py`` – only when the user saves."""
    if not request.save:
        return request.refused(
            "Applying a fit writes into the game project (sources, .glb, icons, weapons.json, hand_edited.txt, "
            "gear_fit.json). It runs only when you save."
        )
    stage = Path(str(request.target or ""))
    if stage.suffix.lower() != ".blend" or not stage.is_file():
        return request.refused(f"Applying needs a fitting stage .blend, not '{request.target}'.")
    script, problem = _game_script(request, "fit_apply.py")
    if problem:
        return problem
    # Saving: the game is meant to change here, so nothing is read-only.
    process = request.run_blender(script, [], blend=stage, read_only=[])
    if process.returncode != 0:
        return _failed(request, process, "Applying the fit")
    changed = [
        line.strip()
        for line in process.stdout.splitlines()
        if line.startswith(("GUN", "PIECE", "WROTE", "LENGTH", "NOTHING MOVED"))
    ]
    summary = "; ".join(changed[:6]) if changed else "see the log"
    return request.done(f"Fit applied from {stage.name}: {summary}", [], _log(process))
