# SPDX-License-Identifier: GPL-2.0-or-later
"""St. Operators hooks: run the game's own fit scripts in ``tools/models/`` without changing the game (KIT-31), and
save a person into the game (KIT-74).

``profile.json`` names this file for ``fit_stage``, ``fit_motion``, ``fit_apply`` and ``person_save``. Each function
takes the core's ``FitRequest`` (``kittens/core/hooks.py``) and returns its result; this file imports nothing from
Kittens. The game's scripts and their options are described in the game's ``tools/models/README.md`` and
``tools/FIT_GUIDE.md``.

- ``fit_stage``: ``target`` is "guns" or "armour"; options ``person`` (a person ``.blend``) and ``frame``. Runs
  ``fit_stage.py``; the stage it would save in ``tools/models/fit/`` goes into the request's temp folder instead.
- ``fit_motion``: ``target`` is a piece name or a list (gear without ``gear_``, e.g. "rig_poncho"), or the gun's
  name when option ``stage`` brings a fit copy (KIT-33); option ``person``. With ``stage`` the game also gets the
  gun and the clips (option ``clips``, the motion the tool asks for: walking and reloading), so the pictures show
  the person in those clips with the gun in the hands. Runs
  ``fit_motion.py`` with ``--out`` set to the temp folder.
- ``fit_apply``: ``target`` is a stage ``.blend``. Runs ``fit_apply.py`` on it, which writes into the game (gun or
  person sources, their ``.glb`` and icons, ``weapons.json``, ``hand_edited.txt``, ``gear_fit.json``) – so only
  when the user saves (``request.save``); otherwise it is refused.
- ``person_save``: ``target`` is a ``.blend`` copy of the person; options ``name`` (the person's model name, e.g.
  ``person_test``) and ``choices`` (kind -> name or None). It writes the person where the game and its rebuild find
  it – only when the user saves; without ``save`` it writes nothing and lists the files it would write:

  - the editable source ``tools/models/blend/<name>.blend`` (the profile's ``source_rules`` for ``people``),
    with its pictures packed, so it opens on any machine;
  - the model ``game/modules/<module>/models/people/<name>.glb`` – where the person's ``.glb`` already is, else
    the first people model folder – exported the way ``fit_gear.py`` exports a person (+Y up, modifiers applied,
    skins, no animations, WEBP pictures);
  - the choices in ``tools/models/person_choices.json``: ``{"<name>": {"head": …, "hair": …, "beard": …,
    "skin": …}}`` (null = none / the standard head), one entry per person, the others kept. The game's rebuild
    (``build_person_test.ps1``) does not read it yet: that is a change in the game.

  The export runs in a background Blender (this file run as a script, see the end) with the game read-only and its
  output in the request's temp folder; only then are the files copied into the game, so a failed export changes
  nothing there.
"""

import json
import re
import shutil
import sys
from pathlib import Path

SCRIPTS = Path("tools") / "models"
STAGE_KINDS = ("guns", "armour")
LOG_TAIL = 4000  # characters of Blender output kept in a result

PERSON_KIND = "people"
PERSON_SOURCE = "tools/models/blend/{name}.blend"  # when the profile has no source rule for people
PERSON_CHOICES = SCRIPTS / "person_choices.json"
PERSON_CHOICE_KINDS = ("head", "hair", "beard", "skin")  # always written, null when there is none
PERSON_NAME = re.compile(r"^[A-Za-z0-9_-]+$")
EXPORT_FLAG = "--export-person"  # this file run as a script in Blender: export a person copy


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
    """Render the pieces, or the fit copy's gun, on the moving person with the game's ``fit_motion.py``.

    Without option ``stage`` the target names are gear pieces on the person, as the game script always did. With
    ``stage`` – the fit copy of the fitting stage, made by the "Show walking / reloading" tool (KIT-33) – the game
    gets that copy, the gun's name and the clips, and renders the person in those clips with the stage's gun in the
    hands. The files the script writes go into the request's temp folder.
    """
    pieces = [request.target] if isinstance(request.target, str) else list(request.target or [])
    pieces = [str(piece) for piece in pieces]
    script, problem = _game_script(request, "fit_motion.py")
    if problem:
        return problem
    if request.options.get("stage"):
        arguments, problem = _fit_copy(request, pieces)
        if problem:
            return problem
    else:
        arguments = pieces
    process = request.run_blender(script, _person(request, [*arguments, "--out", str(request.out_dir)]))
    if process.returncode != 0:
        return _failed(request, process, "Showing the fit in motion")
    pictures = sorted(request.out_dir.glob("motion_*.png"))
    if not pictures:
        return request.failed("fit_motion.py finished but wrote no picture.", _log(process))
    return request.done(f"{len(pictures)} picture(s) in {request.out_dir}.", pictures, _log(process))


def _fit_copy(request, pieces):
    """The ``--stage/--gun/--clips`` arguments for a fit copy, or a result saying what is wrong with the request."""
    stage = Path(str(request.options["stage"]))
    if stage.suffix.lower() != ".blend" or not stage.is_file():
        return None, request.refused(f"Showing a fit in motion needs the fitting stage .blend, not '{stage}'.")
    if not pieces:
        return None, request.refused("Showing a fit in motion needs the gun's name.")
    arguments = ["--stage", str(stage), "--gun", pieces[0]]
    clips = [str(clip).strip() for clip in request.options.get("clips") or [] if str(clip).strip()]
    if clips:
        arguments += ["--clips", ",".join(clips)]
    return arguments, None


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


# --- saving a person (KIT-74) -------------------------------------------------------------------------------------


def person_files(request, name):
    """Return ``(source, model, choices)``: where the person ``name`` goes in the game, or a result saying why not."""
    game = request.game
    if game is None:
        return None, request.failed('No game project is set: set "game_project" in modeler.local.json.')
    game = Path(game)
    source = game / _person_source_pattern(request.profile).replace("{name}", name)
    folders = _people_folders(request.profile, game)
    model = next((folder / f"{name}.glb" for folder in folders if (folder / f"{name}.glb").is_file()), None)
    if model is None:
        if not folders:
            return None, request.failed(
                f"The game has no people model folder (game/modules/<module>/models/{PERSON_KIND}) for {name}.glb."
            )
        model = folders[0] / f"{name}.glb"
    return (source, model, game / PERSON_CHOICES), None


def _person_source_pattern(profile):
    """The profile's source folder pattern for people (``source_rules``), else :data:`PERSON_SOURCE`."""
    for rule in getattr(profile, "source_rules", None) or []:
        kinds = rule.get("kinds") or []
        folder = rule.get("folder")
        if isinstance(folder, str) and folder and (not kinds or PERSON_KIND in kinds):
            return folder
    return PERSON_SOURCE


def _people_folders(profile, game):
    """The game's people model folders (the profile's ``model_folders`` whose last part is ``people``), sorted."""
    folders = set()
    for pattern in getattr(profile, "model_folders", None) or []:
        for folder in game.glob(pattern):
            if folder.is_dir() and folder.name == PERSON_KIND:
                folders.add(folder)
    # shooter first: the module every unit's look comes from; then by name, so the choice is always the same
    return sorted(folders, key=lambda folder: (folder.parent.parent.name != "shooter", str(folder).casefold()))


def person_choices(choices):
    """The record written for one person: every kind of :data:`PERSON_CHOICE_KINDS`, plus other known ones set."""
    record = {kind: None for kind in PERSON_CHOICE_KINDS}
    for kind, value in (choices or {}).items():
        record[str(kind)] = str(value) if value else None
    return {kind: record[kind] for kind in sorted(record)}


def _write_choices(path, name, choices):
    """Put ``name``'s choices into the choices file, keeping every other person's entry."""
    data = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as error:
            raise ValueError(f"{path.name} in the game is not valid JSON ({error}); fix or delete it first.") from error
        if not isinstance(data, dict):
            raise ValueError(f"{path.name} in the game holds no JSON object; fix or delete it first.")
    data[name] = person_choices(choices)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _relative(path, game):
    try:
        return Path(path).relative_to(Path(game)).as_posix()
    except ValueError:
        return Path(path).as_posix()


def person_save(request):
    """Write the person's source, ``.glb`` and choices into the game – only when the user saves."""
    name = str(request.options.get("name") or "").strip()
    if not PERSON_NAME.match(name):
        return request.refused(f"A person's model name is letters, digits, '_' and '-', not '{name}'.")
    files, problem = person_files(request, name)
    if problem:
        return problem
    source, model, choices_file = files
    game = Path(request.game)
    listed = ", ".join(_relative(path, game) for path in files)
    if not request.save:
        return request.done(f"Saving {name} would write: {listed}", files)

    person = Path(str(request.target or ""))
    if person.suffix.lower() != ".blend" or not person.is_file():
        return request.refused(f"Saving a person needs the person's .blend copy, not '{request.target}'.")
    out_blend = request.out_dir / f"{name}.blend"
    out_glb = request.out_dir / f"{name}.glb"
    # The export runs with the game read-only (the default): only the copies below write into the game.
    process = request.run_blender(Path(__file__), [EXPORT_FLAG, out_blend, out_glb], blend=person)
    if process.returncode != 0:
        return _failed(request, process, "Exporting the person")
    if not out_blend.is_file() or not out_glb.is_file():
        return request.failed("The person export finished but wrote no .blend or .glb.", _log(process))
    try:
        for made, place in ((out_blend, source), (out_glb, model)):
            place.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(made, place)
        _write_choices(choices_file, name, request.options.get("choices"))
    except (OSError, ValueError) as error:
        return request.failed(f"Writing {name} into the game failed: {error}", _log(process))
    return request.done(f"Saved {name} into the game: {listed}", files, _log(process))


def _export_person(out_blend, out_glb):
    """Run inside Blender with the person copy open: pack its pictures, save the source, export the ``.glb``."""
    import bpy

    for image in bpy.data.images:
        if image.packed_file or image.source not in {"FILE", "TILED"} or not image.size[0]:
            continue
        try:
            image.pack()
        except RuntimeError as error:  # a picture whose file is gone stays unpacked; the model still saves
            print(f"NOT PACKED {image.name}: {error}")
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend), compress=True)
    # The same export as the game's fit_gear.py, so a saved person loads like a rebuilt one.
    bpy.ops.export_scene.gltf(filepath=str(out_glb), export_format="GLB", export_yup=True, export_apply=True,
                              export_skins=True, export_animations=False, export_image_format="WEBP")
    print("WROTE", out_blend, out_glb)


if __name__ == "__main__" and EXPORT_FLAG in sys.argv:
    _arguments = sys.argv[sys.argv.index(EXPORT_FLAG) + 1:]
    _export_person(_arguments[0], _arguments[1])
