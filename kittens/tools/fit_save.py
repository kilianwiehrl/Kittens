# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Save into game" (KIT-34): one button puts the gun fit into the game.

The panel's **Fit in hands** box gets the saving step after "Show on person" (KIT-32) and "Show walking / reloading"
(KIT-33). It writes the fit into the game the one way the game already knows:

1. the gun is the one in the Gun list (``kittens_fit_gun``, ``tools/fit_pick.py``); with no list value the tool takes
   the stage's only visible gun, so a stage opened from disk works too;
2. **it asks first**: the button opens a small window that names every file Kittens is about to write, with the
   gun's source, its ``.glb``, its icon and the protected list; cancelling writes nothing;
3. a **copy** of the current file goes into a temp folder (``save_as_mainfile(copy=True)``), so the gun move that is
   not saved yet is in it while the open file, the stage on disk and the game stay as they are until the apply. The
   copy is written with **every object visible**, and the stage gets its own hidden objects back right after: the
   stage hides the other guns and people, and the game's script cannot read a hidden person's fists – it then takes
   every gun for moved and rewrites it (found by this ticket's verification, 2026-12-13);
4. the copy goes to the profile's **``fit_apply``** hook (KIT-31) with ``save=True`` – the same path as the game's
   own ``apply_fits`` script. **Only the gun that was moved changes**: its source is shifted so the grip is at the
   origin, ``Support`` is set, the source is saved, the ``.glb`` and the icon are written, the gun goes into
   ``hand_edited.txt`` so the build scripts leave it alone, and ``weapons.json`` gets its length when the gun was
   scaled. A second moved gun in the stage is refused with a hint: the window names one gun's files, so it can never
   promise less than the save writes;
5. afterwards **Godot imports the game's Godot project once**: the folder inside the game project that holds
   ``project.godot`` (St. Operators: ``game/``) is imported with ``settings.godot`` and
   ``--headless --path <project> --import``, so the game sees the new files. Without a Godot path or a
   ``project.godot`` the fit is still saved and the button says what is missing;
6. **the open stage takes the saved fit as its new start** (KIT-67), as the game's own apply does to the stage it
   runs on: the game moves the gun's origin to the new grip and stores the new ``fit_start`` – but only in the copy.
   Kittens reads that ``fit_start`` back from the copy and moves the open gun's origin the same way, without moving
   what the user sees (the mesh, the markers and the hands stay put). So a second click without a new move changes
   nothing, a further move is saved as only that move, and Reset returns to the fit just saved.

A profile without a ``fit_apply`` hook (the shipped ``example``) says so with the core's own message, and no copy is
written. Dragging the gun and its markers is KIT-35.
"""

from __future__ import annotations

import subprocess
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path

import bpy
from mathutils import Matrix

from ..core import hooks as hooks_module
from ..core import open_model as open_model_module
from ..core import profiles as profiles_module
from ..core import save_model as save_model_module
from ..core import settings as settings_module
from . import fit_drag

NAME = "Save into game"
SECTION = "Fit in hands"
BL_IDNAME = "kittens.fit_save"
HOOK = "fit_apply"
GUN_PROPERTY = "kittens_fit_gun"  # the Gun list of tools/fit_pick.py; all fit tools share this scene property
PICK_GUN = "(pick a gun)"
NO_GUN = "(no gun)"
STAGE_COPY = "fit_save.blend"  # the fit copy the hook applies, in the temp folder
DIALOG_WIDTH = 620  # pixels; wide enough for a game path on one line
LINE_WIDTH = 76  # characters per line of the confirming window
GODOT_TIMEOUT = 600  # seconds; a cold Godot start plus the game's files is far below this
GODOT_PROJECT_FILE = "project.godot"  # where Godot's project file sits inside the game project
GODOT_DONE = "Godot imported the game project."
SKIPPED_FOLDERS = (".", "_")  # tool and cache folders; a game copy inside one is not the game's Godot project
MOVE_TOLERANCE = 1e-4  # the game's own threshold for "this gun was moved"
HOW_TO = (
    "Move the gun into place in the stage (Show on person), then click: Kittens asks first, then writes the gun's "
    "source, its model and its icon into the game and adds it to hand_edited.txt. Godot imports it afterwards."
)


class FitSaveError(Exception):
    """The fit cannot be saved; the message says what is missing or wrong."""


@dataclass(frozen=True)
class SavePlan:
    """What saving one gun would write: the gun, the stage it is fitted in, the files and the lines the dialog shows."""

    gun: str
    stage: Path | None
    files: tuple[Path, ...]
    lines: tuple[str, ...]


@dataclass
class SaveResult:
    """What one save did: the gun, the fit copy the hook read, the game's own lines and the Godot note."""

    gun: str
    copy: Path
    moved: bool  # False when the stage had nothing moved and the game stayed as it was
    changed: tuple[str, ...]
    godot: str
    followed: bool = False  # True when the open stage took the saved fit as its new start

    @property
    def imported(self) -> bool:
        """Whether Godot imported the game project after the save."""
        return self.godot == GODOT_DONE

    def summary(self) -> str:
        """The line the button reports: what was written, and whether Godot imported it."""
        if not self.moved:
            return "Nothing was moved in the stage, so the game did not change."
        text = f"Saved the fit of '{self.gun}' into the game"
        if self.changed:
            text += ": " + "; ".join(self.changed[:4])
        return f"{text}. {self.godot}"


def active_setup():
    """Return ``(profile, settings, problem)`` for the active project; a missing or broken setup gives a reason.

    The same lookup as the other fit tools, written out here so a tool file stays a plug-in that needs no other tool.
    """
    try:
        settings = settings_module.load()
    except settings_module.SettingsError as error:
        return None, None, str(error)
    try:
        profile = profiles_module.load_active(settings, required=False)
    except profiles_module.ProfileError as error:
        return None, settings, str(error)
    if profile is None:
        return None, settings, 'No profile is active: set "game_project" and "profile" in modeler.local.json.'
    return profile, settings, ""


# --- the gun whose fit is saved ------------------------------------------------------------------------------------


def stage_gun(scene, name: str):
    """The stage's gun for the model ``name``: the object ``gun_<name>``, else the one whose ``fit_gun`` is it."""
    gun = scene.objects.get(f"gun_{name}")
    if gun is not None:
        return gun
    return next((obj for obj in scene.objects if obj.get("fit_gun") == name), None)


def stage_guns(scene) -> list:
    """The guns of the open fitting stage: ``gun_<name>`` objects and objects with a ``fit_gun`` property."""
    return [obj for obj in scene.objects if stage_gun_name(obj)]


def stage_gun_name(obj) -> str:
    """The model name of a stage gun object, or ``""`` for any other object."""
    name = obj.get("fit_gun")
    if name:
        return str(name)
    return obj.name[4:] if obj.name.startswith("gun_") else ""


def current_gun(scene=None):
    """Return ``(name, object, problem)``: the gun whose fit the button saves, or why there is none.

    The Gun list decides when it has a value. Without one (a stage opened from disk) the stage's only visible gun is
    used. Several visible guns need the list, and a file that is no fitting stage is named as such.
    """
    scene = scene if scene is not None else bpy.context.scene
    chosen = getattr(scene, GUN_PROPERTY, "") if hasattr(scene, GUN_PROPERTY) else ""
    if chosen and chosen not in (PICK_GUN, NO_GUN):
        gun = stage_gun(scene, chosen)
        if gun is not None:
            return chosen, gun, ""
        return "", None, f"'{chosen}' is not a gun of this file. Open a gun with Show on person first."
    guns = [gun for gun in stage_guns(scene) if _visible(gun)]
    if len(guns) == 1:
        return stage_gun_name(guns[0]), guns[0], ""
    if not stage_guns(scene):
        return "", None, "This file is no fitting stage. Open a gun with Show on person first."
    if not guns:
        return "", None, "All guns of this stage are hidden. Show one with Show on person first."
    return "", None, "This stage has several guns. Pick one in the Gun list first."


def _visible(obj) -> bool:
    """Whether ``obj`` shows in the viewport (the stage hides the guns the user did not choose)."""
    try:
        return not obj.hide_get() and not obj.hide_viewport
    except RuntimeError:  # not in a view layer (a library object): the flag is all there is
        return not obj.hide_viewport


def moved_guns(scene) -> list[str]:
    """The names of the stage's visible guns whose place differs from their ``fit_start`` (the game's own rule).

    A gun the stage script made carries ``fit_start``, the matrix it had when the stage was built; the game applies
    only guns that moved away from it. A gun without that matrix says nothing about a move, so it never counts here.
    Hidden guns are left out: they are the ones the user did not choose.
    """
    names = []
    for obj in stage_guns(scene):
        if _visible(obj) and _moved(obj):
            names.append(stage_gun_name(obj))
    return sorted(dict.fromkeys(names))


def _moved(obj) -> bool:
    """Whether ``obj``'s world matrix differs from its stored ``fit_start`` by more than the game allows."""
    raw = list(obj.get("fit_start") or [])
    if len(raw) != 16:
        return False
    start = Matrix([raw[index : index + 4] for index in range(0, 16, 4)])
    return any(
        abs(a - b) > MOVE_TOLERANCE
        for row_now, row_start in zip(obj.matrix_world, start)
        for a, b in zip(row_now, row_start)
    )


def moved_markers(scene, gun: str, profile) -> list[str]:
    """The held markers (Grip, Support) of ``gun`` that were dragged on their own since the last saved fit.

    Drag into place remembers each part's place in the gun (its saved fit). A held marker whose place in the gun
    differs from it was moved alone: the fists followed it, but the game reads the grip off the fists against the gun,
    and in the fit copy the fists stand where the stage's pose has them – so such a move would be lost without a word.
    """
    gun_object = stage_gun(scene, gun)
    if gun_object is None:
        return []
    names = []
    for marker in fit_drag.held_markers(fit_drag.marker_objects(scene, gun_object, profile), profile):
        fit = fit_drag.saved_fit(marker)
        if fit is None:
            continue  # never set up by Drag into place: no place to compare with
        if any(
            abs(now - before) > MOVE_TOLERANCE
            for row_now, row_before in zip(marker.matrix_basis, fit)
            for now, before in zip(row_now, row_before)
        ):
            names.append(marker.name)
    return names


def check_markers(scene, gun: str, profile) -> None:
    """Refuse a save when a Grip or Support marker was dragged on its own (MODELER.md Decisions, KIT-66).

    The game takes the grip from where the hands hold the gun, so a fit is made by moving the gun, not its markers.
    Raises :class:`FitSaveError` with what to do instead.
    """
    names = moved_markers(scene, gun, profile)
    if names:
        raise FitSaveError(
            f"You moved {_and(names)} on {'its' if len(names) == 1 else 'their'} own. The game reads the grip from "
            "where the hands hold the gun, so a fit is made by moving the gun: put the marker back (Ctrl+Z, or Reset "
            "to the saved fit), then move the gun until the hands sit right, and click again."
        )


def _and(names) -> str:
    """``Grip`` / ``Grip and Support``: names for a sentence."""
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def check_one_fit(scene, gun: str) -> None:
    """Refuse a save when another visible gun of the stage was moved too.

    The confirming window names the files of one gun and the game changes every gun that moved, so two moved guns
    would write files the window never named. Raises :class:`FitSaveError` with what to do instead.
    """
    others = [name for name in moved_guns(scene) if name != gun]
    if others:
        raise FitSaveError(
            f"Another gun of this stage was moved too ({', '.join(others)}). Kittens saves one fit at a time: "
            "undo that move (Ctrl+Z) and click again."
        )


# --- what saving would write ---------------------------------------------------------------------------------------


def find_model(gun: str, profile, settings) -> Path | None:
    """The gun's ``.glb`` in the profile's model folders, or None when the game has no model of that name."""
    game = settings.game_project_path
    if game is None or profile is None:
        return None
    wanted = f"{gun}.glb".casefold()
    for pattern in profile.model_folders:
        for folder in sorted(game.glob(pattern)):
            if not folder.is_dir():
                continue
            candidate = next((file for file in folder.glob("*.glb") if file.name.casefold() == wanted), None)
            if candidate is not None:
                return candidate
    return None


def plan_files(gun: str, profile, settings, stage=None) -> SavePlan:
    """Return the plan for saving ``gun``: every file Kittens will write and the lines the dialog shows.

    The paths come from the profile, never from this file: the gun's ``.glb`` from the model folders, its source from
    ``source_rules``, its icon from ``icon_folder``, the protected list from ``protected_list`` and the item data from
    ``item_length``. Raises :class:`FitSaveError` when the game has no model or no source for the gun, because the
    game's own ``fit_apply.py`` cannot apply a fit then.
    """
    game = settings.game_project_path if settings is not None else None
    if game is None:
        raise FitSaveError('No game project is set: set "game_project" in modeler.local.json.')
    model = find_model(gun, profile, settings)
    if model is None:
        raise FitSaveError(f"The game has no model '{gun}.glb' in the profile's model folders.")
    source = open_model_module.find_source(model, profile, settings)
    if source is None:
        raise FitSaveError(
            f"The game has no source .blend for '{gun}', so its fit cannot be saved: the game's fit_apply.py "
            "needs it beside the model."
        )
    parts = open_model_module.model_parts(model, profile, game)
    icon = Path(game) / _filled(profile.icon_folder, {**parts, "id": parts["name"]}) if profile.icon_folder else None
    hand_edited = Path(game) / profile.protected_list if profile.protected_list else None
    length_file = _item_length_file(profile, game)
    files = tuple(path for path in (source, model, icon, hand_edited, length_file) if path is not None)

    lines = [f"Save the fit of '{gun}' into the game?", "Kittens writes these files in the game project:"]
    lines.append(f"- {_relative(source, game)} (the gun's source)")
    lines.append(f"- {_relative(model, game)} (the model the game loads)")
    if icon is not None:
        lines.append(f"- {_relative(icon, game)} (its picture)")
    if hand_edited is not None:
        state = "already listed" if _is_listed(gun, profile, settings) else "the gun is added"
        lines.append(f"- {_relative(hand_edited, game)} ({state})")
    if length_file is not None:
        lines.append(f"- {_relative(length_file, game)} (its length, only when you scaled the gun)")
    lines.append("Only what you moved changes: the other guns, people and files stay as they are.")
    if not (getattr(settings, "godot", "") or "").strip():
        lines.append('Then Godot imports the game project; it needs "godot" in modeler.local.json.')
    else:
        try:
            project = godot_project(game)
        except FitSaveError:
            lines.append("Then Godot imports the game project; Kittens finds no project.godot in it.")
        else:
            lines.append(f"Then Godot imports {_relative(project, game)} once.")
    return SavePlan(gun=gun, stage=Path(stage) if stage else None, files=files, lines=tuple(lines))


def _filled(pattern: str, parts: dict[str, str]) -> str:
    """``icon_folder`` with its ``{name}`` / ``{module}`` / ``{kind}`` / ``{id}`` placeholders filled in."""
    text = pattern
    for key, value in parts.items():
        text = text.replace("{" + key + "}", str(value or ""))
    return text


def _relative(path, game) -> str:
    """``path`` below the game project, with forward slashes; the whole path when it is outside."""
    try:
        return Path(path).resolve().relative_to(Path(game).resolve()).as_posix()
    except (OSError, ValueError):
        return Path(path).as_posix()


def _item_length_file(profile, game) -> Path | None:
    """The game data file that holds a gun's length (the profile's ``item_length``), or None."""
    entry = (getattr(profile, "extra", None) or {}).get("item_length") if profile is not None else None
    if not isinstance(entry, dict):
        return None
    file = entry.get("file")
    if not isinstance(file, str) or not file.strip():
        return None
    return Path(game) / file.strip().replace("\\", "/")


def _is_listed(gun: str, profile, settings) -> bool:
    """Whether the gun is already on the profile's protected list (then saving does not add it again)."""
    try:
        return save_model_module.is_protected(gun, profile, settings)
    except save_model_module.SaveError:
        return False  # an unreadable list is reported by the save itself, not by the plan


# --- saving -------------------------------------------------------------------------------------------------------


def save_fit_copy(out_dir) -> Path:
    """Write the current file, unsaved gun move included, as a ``.blend`` copy into ``out_dir`` and return its path.

    ``copy=True`` leaves the open file as it is, so the user's stage file stays as it was; the copy is what the hook
    applies, so a gun moved but not saved is in it. The copy is written with every object of the scene **visible**:
    the stage hides the guns and people the user did not choose, and the game's script cannot read a hidden person's
    fists – it takes every gun for moved and rewrites it then (KIT-34 verification). The open stage gets exactly its
    own hidden objects back, also when the copy cannot be written. The hands that Drag into place makes follow the
    markers are **let go** in the copy (:func:`kittens.tools.fit_drag.hands_let_go`): the game reads the new grip off
    where the fists close in the gun's frame, so the fists must stay where the stage's pose has them; the open stage
    keeps its hands following.
    """
    copy = Path(out_dir) / STAGE_COPY
    copy.parent.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    hidden = _hidden_state(scene)
    try:
        _show_all(scene)
        # The game reads the grip off the fists: in the copy they stand as the stage's own pose has them, not on the
        # markers Drag into place makes them follow – else a moved gun takes the fists along (KIT-66).
        with fit_drag.hands_let_go(scene):
            try:
                result = bpy.ops.wm.save_as_mainfile(filepath=str(copy), copy=True, compress=True)
            except RuntimeError as error:
                raise FitSaveError(f"Cannot write the fit copy {copy}: {error}") from error
    finally:
        _restore_hidden(hidden)
    if "FINISHED" not in (result or {}) or not copy.is_file():
        raise FitSaveError(f"Blender cannot write the fit copy {copy}.")
    return copy


def _hidden_state(scene) -> list:
    """``(object, hide_viewport, hidden)`` of every object of the scene, so its visibility can be put back."""
    return [(obj, obj.hide_viewport, _is_hidden(obj)) for obj in scene.objects]


def _is_hidden(obj) -> bool:
    """The view layer's own hide flag (``hide_set``); False for an object outside the view layer."""
    try:
        return obj.hide_get()
    except RuntimeError:
        return False


def _show_all(scene) -> None:
    """Make every object of the scene visible in the viewport – the copy must hold nothing hidden."""
    for obj in scene.objects:
        obj.hide_viewport = False
        try:
            obj.hide_set(False)
        except RuntimeError:
            pass  # not in the view layer: there is no per-layer flag to clear


def _restore_hidden(state) -> None:
    """Put the visibility of the open stage back exactly as it was before the copy was written."""
    for obj, hide_viewport, hidden in state:
        obj.hide_viewport = hide_viewport
        try:
            obj.hide_set(hidden)
        except RuntimeError:
            pass


def save_into_game(gun: str, profile, settings, *, out_dir=None, importer=None) -> SaveResult:
    """Save the fit of ``gun`` into the game through the profile's ``fit_apply`` hook, then let Godot import it.

    Raises :class:`FitSaveError` with the hook's own message when the profile cannot apply a fit, the hook fails or
    another gun of the stage was moved too; then nothing in the game changed. ``out_dir`` is the temp folder for the
    fit copy (a new one when None). ``importer`` replaces :func:`godot_import` (the tests pass a recorder).
    """
    stage = Path(bpy.data.filepath) if bpy.data.filepath else None
    if stage is None:
        raise FitSaveError("Save the fitting stage first: Kittens needs a .blend to apply the fit to.")
    if not hooks_module.supported(profile, HOOK):
        # Ask the core for its message, so a profile without the hook says why in the core's own words.
        raise FitSaveError(hooks_module.fit_apply(profile, stage, settings=settings, save=True).message)
    check_one_fit(bpy.context.scene, gun)
    check_markers(bpy.context.scene, gun, profile)
    plan_files(gun, profile, settings, stage)  # fail early when the game has no model or source for this gun
    out = Path(out_dir) if out_dir is not None else Path(tempfile.mkdtemp(prefix="kittens_fit_save_"))
    out.mkdir(parents=True, exist_ok=True)
    copy = save_fit_copy(out)
    result = hooks_module.fit_apply(profile, copy, settings=settings, save=True, out_dir=out)
    if not result.ok:
        raise FitSaveError(result.message)
    changed = changed_lines(result)
    moved = not any(line.startswith("NOTHING MOVED") for line in changed)
    followed = False
    if moved:
        # The game made the copy its new start; the open stage must follow, or the next save repeats the move.
        followed = follow_saved_fit(bpy.context.scene, gun, copy)
        godot = _godot_note(settings, settings.game_project_path, importer)
    else:
        # The game wrote nothing; importing the game project would only cost a Godot start.
        godot = "Nothing was moved in the stage, so Kittens did not import the game."
    return SaveResult(gun=gun, copy=copy, moved=moved, changed=changed, godot=godot, followed=followed)


def follow_saved_fit(scene, gun: str, copy) -> bool:
    """Make the open stage's gun start where the game's apply left it in ``copy``; True when it moved its start.

    The game's apply moves a saved gun's origin to its new grip and stores that place as ``fit_start`` – in the copy
    it was given, not in the open stage. Kittens reads the copy's ``fit_start`` and does the same to the open gun:
    the origin moves there, the mesh is moved back by the same amount and the gun's children (the markers) keep
    their place, so nothing the user sees moves and the hands keep holding the markers. Then the drag parts store
    this fit as the one Reset returns to. A copy without a ``fit_start`` for the gun (a profile whose apply keeps
    none) changes nothing.
    """
    obj = stage_gun(scene, gun)
    if obj is None:
        return False
    start = _copy_start(copy, obj.name)
    if start is None:
        return False
    shift = obj.matrix_world.inverted() @ start  # in the gun's own frame: where the origin goes
    if _same_matrix(shift, Matrix.Identity(4)):
        obj["fit_start"] = _values(start)
        return False
    back = shift.inverted()
    if getattr(obj, "data", None) is not None and hasattr(obj.data, "transform"):
        obj.data.transform(back)  # the mesh stays where it is seen
    for child in obj.children:
        child.matrix_parent_inverse = back @ child.matrix_parent_inverse  # markers keep their place and basis
    obj.matrix_world = start
    obj["fit_start"] = _values(start)
    bpy.context.view_layer.update()
    fit_drag.store_fit([part for part in scene.objects if fit_drag.DRAG_KEY in part])
    return True


def _copy_start(copy, name: str):
    """The ``fit_start`` the applied copy holds for object ``name``, as a Matrix; None when it has none.

    The object is linked from the copy only to read its property, and the link is removed again at once.
    """
    path = Path(copy)
    if not path.is_file():
        return None
    try:
        with bpy.data.libraries.load(str(path), link=True) as (data_from, data_to):
            data_to.objects = [name] if name in data_from.objects else []
        linked = [obj for obj in data_to.objects if obj is not None]
        raw = list(linked[0].get("fit_start") or []) if linked else []
    except (OSError, RuntimeError):
        raw = []  # an unreadable copy: the stage keeps its start, as before this step existed
    finally:
        for library in [item for item in bpy.data.libraries if _same_file(item.filepath, path)]:
            bpy.data.libraries.remove(library)
    if len(raw) != 16:
        return None
    return Matrix([raw[index : index + 4] for index in range(0, 16, 4)])


def _same_matrix(first, second) -> bool:
    """Whether two matrices agree within the game's own tolerance for "moved"."""
    return all(abs(a - b) <= MOVE_TOLERANCE for row_a, row_b in zip(first, second) for a, b in zip(row_a, row_b))


def _same_file(library_path: str, path: Path) -> bool:
    """Whether a library's (possibly ``//``-relative) path is ``path``."""
    try:
        return Path(bpy.path.abspath(library_path)).resolve() == path.resolve()
    except OSError:
        return False


def _values(matrix) -> list[float]:
    """A matrix as the 16 numbers ``fit_start`` holds, row by row."""
    return [value for row in matrix for value in row]


def changed_lines(result) -> tuple[str, ...]:
    """The game's own lines about what it changed (``GUN …``, ``LENGTH …``), from the hook's log.

    The ``WROTE`` lines name the files with their whole paths, which the confirming window already named; they stay
    out of the short report the button shows.
    """
    prefixes = ("GUN", "PIECE", "LENGTH", "NOTHING MOVED")
    return tuple(
        line.strip()
        for line in (getattr(result, "log", "") or "").splitlines()
        if line.startswith(prefixes)
    )


def _godot_note(settings, game, importer=None) -> str:
    """Ask Godot to import the game project; a missing or broken Godot is a note, not a failed save."""
    try:
        return (importer or godot_import)(settings, game)
    except FitSaveError as error:
        return str(error)


def godot_project(game) -> Path:
    """The game's Godot project: the game project itself, or the folder in it that holds ``project.godot``.

    St. Operators keeps its Godot project in ``game/`` inside the game repository, so ``--path`` must point there
    and not at the repository root (KIT-34 verification: the root has no main scene and Godot exits with an error).
    The game project root comes first, then its folders in alphabetical order. Tool and cache folders (``.git``,
    ``_tmp`` …) are skipped: a copy of the game inside one is not the game's Godot project. Raises
    :class:`FitSaveError` saying what to do when there is none.
    """
    if game is None:
        raise FitSaveError("Godot was not started: no game project is set.")
    root = Path(game)
    if (root / GODOT_PROJECT_FILE).is_file():
        return root
    try:
        folders = sorted(
            (
                folder
                for folder in root.iterdir()
                if folder.is_dir()
                and not folder.name.startswith(SKIPPED_FOLDERS)
                and (folder / GODOT_PROJECT_FILE).is_file()
            ),
            key=lambda folder: folder.name.casefold(),
        )
    except OSError as error:
        raise FitSaveError(f"Godot was not started: cannot read the game project {root}: {error}") from error
    if not folders:
        raise FitSaveError(
            f"Godot was not started: no {GODOT_PROJECT_FILE} in {root} nor in one of its folders. "
            "Open the game in Godot once and save again."
        )
    return folders[0]


def godot_command(settings, game) -> list[str]:
    """The command that imports the game's Godot project in the console named by the settings.

    Raises :class:`FitSaveError` when the settings name no Godot, or the game has no Godot project.
    """
    godot = (getattr(settings, "godot", "") or "").strip()
    if not godot:
        raise FitSaveError('Godot was not started: set "godot" in modeler.local.json and save again.')
    return [godot, "--headless", "--path", str(godot_project(game)), "--import"]


def godot_import(settings, game, runner=None) -> str:
    """Import the game project with Godot and return a short note for the user.

    Godot exits with 0 even when an import fails, so this only says that the import ran; a broken file is the game's
    own log to report. ``runner`` replaces :func:`subprocess.run` (the tests pass a recorder), and a Godot that is
    missing, cannot start or does not finish gives a note instead of an exception: the fit is already saved.
    """
    try:
        command = godot_command(settings, game)
    except FitSaveError as error:
        return str(error)  # the fit is saved; a Godot that is not set up is a note, not a lost save
    run = runner or subprocess.run
    try:
        finished = run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GODOT_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return f"Godot did not finish the import within {GODOT_TIMEOUT} s; open the game in Godot once."
    except OSError as error:
        return f"Godot could not be started: {error}. Open the game in Godot once."
    if finished.returncode != 0:
        return f"Godot's import ended with exit code {finished.returncode}; open the game in Godot once."
    return GODOT_DONE


# --- the button and its confirming window -------------------------------------------------------------------------


def current_plan(scene=None):
    """Return the plan for the gun the button would save, or raise :class:`FitSaveError` with what is missing."""
    scene = scene if scene is not None else bpy.context.scene
    profile, settings, problem = active_setup()
    if problem:
        raise FitSaveError(problem)
    gun, _gun_object, problem = current_gun(scene)
    if problem:
        raise FitSaveError(problem)
    check_one_fit(scene, gun)
    check_markers(scene, gun, profile)
    stage = Path(bpy.data.filepath) if bpy.data.filepath else None
    if stage is None:
        raise FitSaveError("Save the fitting stage first: Kittens needs a .blend to apply the fit to.")
    return plan_files(gun, profile, settings, stage)


def draw_confirm(layout, plan) -> None:
    """Draw the confirming window: what is saved, and every file the save writes (the operator's ``draw``)."""
    if plan is None:
        layout.label(text="Kittens cannot read this fit.", icon="ERROR")
        return
    for index, line in enumerate(plan.lines):
        icon = "QUESTION" if index == 0 else "NONE"
        for wrapped in textwrap.wrap(line, width=LINE_WIDTH) or [line]:
            layout.label(text=wrapped, icon=icon)
            icon = "NONE"


class KITTENS_OT_fit_save(bpy.types.Operator):
    """Save the fitted gun into the game"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Ask, then write the fitted gun's source, model and icon into the game and let Godot import it"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        """Ask first: a window names every file the save writes; cancelling writes nothing."""
        try:
            self._plan = current_plan(context.scene)
        except FitSaveError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=DIALOG_WIDTH)

    def draw(self, context):
        """The confirming window's text: the plan the invoke made."""
        draw_confirm(self.layout, getattr(self, "_plan", None))

    def execute(self, context):
        """The OK of the confirming window (and a call from a script): save the fit, then the Godot import."""
        profile, settings, problem = active_setup()
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}
        gun_name, _gun, problem = current_gun(context.scene)
        if problem:
            self.report({"WARNING"}, problem)  # the wrong file is not an error, it is a hint
            return {"CANCELLED"}
        try:
            result = save_into_game(gun_name, profile, settings)
        except FitSaveError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"} if result.imported else {"WARNING"}, result.summary())
        return {"FINISHED"}


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_fit_save,
    "how_to": HOW_TO,
}


def register():
    """Nothing of its own: the gun list's property belongs to tools/fit_pick.py."""


def unregister():
    """Nothing of its own: the gun list's property belongs to tools/fit_pick.py."""
