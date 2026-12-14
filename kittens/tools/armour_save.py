# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Save into game" for armour (KIT-78): one button puts the fitted piece into the game.

The panel's **Armour on person** box gets the saving step after "Show on person" (KIT-75). It writes the fit into the
game the one way the game already knows:

1. the piece is the one the Piece list names (``kittens_armour_piece``, ``tools/armour_pick.py``); with no list the
   tool takes the stage's only visible piece, so a stage opened from disk works too;
2. **it asks first**: the button opens a small window that says what the save does; cancelling writes nothing;
3. a **copy** of the current file goes into a temp folder (``save_as_mainfile(copy=True)``), so the move that is not
   saved yet is in it while the open file, the stage on disk and the game stay as they are until the apply. The copy
   is written with **every object visible**, as the gun save does: the stage hides the other pieces and people, and
   the game's script reads every piece – a hidden one may not be evaluated, and its place would be read wrong;
4. the copy goes to the profile's **``fit_apply``** hook (KIT-31) with ``save=True`` – the same path as the game's
   own ``apply_fits`` script. For St. Operators the game writes the change into the person and into
   ``tools/models/gear_fit.json``, which ``fit_gear.py`` re-applies whenever the person is rebuilt. **Only the piece
   that was moved changes**; another moved piece of the stage is refused, because the game would apply it too without
   the window having named it;
5. **the open stage takes the saved fit as its new start** (KIT-67): the game stores the piece's new place in the
   copy as ``fit_start``; Kittens reads that place back and gives it to the open piece, without moving anything the
   user sees. So a second click without a new move changes nothing, a further move is saved as only that move, and a
   person rebuild puts the piece back where it was fitted.

A profile without a ``fit_apply`` hook (the shipped ``example``) says so with the core's own message, and no copy is
written. Showing the piece on the person is KIT-75.
"""

from __future__ import annotations

import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path

import bpy
from mathutils import Matrix

from ..core import hooks as hooks_module
from ..core import profiles as profiles_module
from ..core import settings as settings_module
from ..core.save_model import without_marks

NAME = "Save into game"
SECTION = "Armour on person"
BL_IDNAME = "kittens.armour_save"
HOOK = "fit_apply"
PIECE_PROPERTY = "kittens_armour_piece"  # the Piece list of tools/armour_pick.py; both tools share this scene property
PICK_PIECE = "(pick a piece)"
NO_PIECE = "(no piece)"
STAGE_COPY = "armour_save.blend"  # the fit copy the hook applies, in the temp folder
DIALOG_WIDTH = 620  # pixels; wide enough for a game path on one line
LINE_WIDTH = 76  # characters per line of the confirming window
MOVE_TOLERANCE = 1e-4  # the game's own threshold for "this piece was moved"
HOW_TO = (
    "Move the piece into place (Show on person), then click: Kittens asks first, then writes the fit into the "
    "game. Every person rebuild puts the piece back at that place."
)


class ArmourSaveError(Exception):
    """The fit cannot be saved; the message says what is missing or wrong."""


@dataclass
class SaveResult:
    """What one save did: the piece, the copy the hook read, the game's own lines and whether the stage followed."""

    piece: str
    copy: Path
    moved: bool  # False when the stage had nothing moved and the game stayed as it was
    changed: tuple[str, ...]
    followed: bool = False  # True when the open stage took the saved fit as its new start

    def summary(self) -> str:
        """The line the button reports: what was written, or that nothing changed."""
        if not self.moved:
            return "Nothing was moved in the stage, so the game did not change."
        text = f"Saved the fit of '{self.piece}' into the game"
        if self.changed:
            text += ": " + "; ".join(self.changed[:4])
        return f"{text}. Open the game in Godot once so it imports the new files."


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


# --- the piece whose fit is saved ----------------------------------------------------------------------------------


def stage_piece(scene, name: str):
    """The stage's piece for the model ``name``: the object ``gear_<slot>``, else the one whose ``fit_piece`` is it."""
    piece = scene.objects.get(name)
    if piece is not None:
        return piece
    return next((obj for obj in scene.objects if obj.get("fit_piece") == name), None)


def stage_pieces(scene) -> list:
    """The armour pieces of the open stage: objects with a ``fit_piece`` property (the game's stage makes them)."""
    return [obj for obj in scene.objects if obj.get("fit_piece")]


def piece_name(obj) -> str:
    """The model name of a stage piece, or ``""`` for any other object."""
    return str(obj.get("fit_piece") or "")


def slot_of(name: str) -> str:
    """The slot a gear piece belongs to: the part of its name after ``gear_`` (the name itself when there is none)."""
    return name[len("gear_"):] if name.startswith("gear_") else name


def current_piece(scene=None):
    """Return ``(name, object, person, problem)``: the piece whose fit the button saves, or why there is none.

    The Piece list decides when it has a value. Without one (a stage opened from disk) the stage's only visible piece
    is used. Several visible pieces need the list, and a file that is no fitting stage is named as such.
    """
    scene = scene if scene is not None else bpy.context.scene
    chosen = getattr(scene, PIECE_PROPERTY, "") if hasattr(scene, PIECE_PROPERTY) else ""
    if chosen and chosen not in (PICK_PIECE, NO_PIECE):
        piece = stage_piece(scene, chosen)
        if piece is not None and piece_name(piece):
            name = piece_name(piece)
            person = _person_of(scene, piece)
            if person is None:
                return "", None, None, f"The stage has no person for the piece '{name}'."
            return name, piece, person, ""
        return "", None, None, f"'{chosen}' is not a piece of this file. Open a piece with Show on person first."
    pieces = stage_pieces(scene)
    visible = [piece for piece in pieces if _visible(piece)]
    if len(visible) == 1:
        name = piece_name(visible[0])
        person = _person_of(scene, visible[0])
        if person is None:
            return "", None, None, f"The stage has no person for the piece '{name}'."
        return name, visible[0], person, ""
    if not pieces:
        return "", None, None, "This file is no armour stage. Open a piece with Show on person first."
    if not visible:
        return "", None, None, "All pieces of this stage are hidden. Show one with Show on person first."
    return "", None, None, "This stage has several pieces. Pick one in the Piece list first."


def _person_of(scene, piece):
    """The piece's person object, from its ``fit_person`` property, or None."""
    name = piece.get("fit_person")
    return scene.objects.get(str(name)) if name else None


def _visible(obj) -> bool:
    """Whether ``obj`` shows in the viewport (the stage hides the pieces the user did not choose)."""
    try:
        return not obj.hide_get() and not obj.hide_viewport
    except RuntimeError:  # not in a view layer (a library object): the flag is all there is
        return not obj.hide_viewport


def start_of(piece):
    """The piece's saved start in its person's space as a Matrix; None when it has none (not a stage piece)."""
    raw = list(piece.get("fit_start") or [])
    if len(raw) != 16:
        return None
    return Matrix([raw[index : index + 4] for index in range(0, 16, 4)])


def local_of(piece, person):
    """Where the piece sits in its person's space now, as the game computes it."""
    return person.matrix_world.inverted() @ piece.matrix_world


def moved(piece, person) -> bool:
    """Whether the piece's place differs from its stored ``fit_start`` by more than the game allows."""
    start = start_of(piece)
    if start is None:
        return False
    return not _same_matrix(local_of(piece, person), start)


def moved_pieces(scene) -> list[str]:
    """The names of the stage's pieces whose place differs from their ``fit_start`` (the game's own rule)."""
    names = []
    for piece in stage_pieces(scene):
        person = _person_of(scene, piece)
        if person is not None and moved(piece, person):
            names.append(piece_name(piece))
    return sorted(dict.fromkeys(names))


def _same_matrix(first, second) -> bool:
    """Whether two matrices agree within the game's own tolerance for "moved"."""
    return all(
        abs(a - b) <= MOVE_TOLERANCE for row_a, row_b in zip(first, second) for a, b in zip(row_a, row_b)
    )


def check_one_fit(scene, name: str) -> None:
    """Refuse a save when another piece of the stage was moved too.

    The game applies every moved piece it finds, and the window names one fit, so a second moved piece would be
    saved without a word. Raises :class:`ArmourSaveError` with what to do instead.
    """
    others = [piece for piece in moved_pieces(scene) if piece != name]
    if others:
        raise ArmourSaveError(
            f"Another piece of this stage was moved too ({', '.join(others)}). Kittens saves one fit at a time: "
            "undo that move (Ctrl+Z) and click again."
        )


# --- saving -------------------------------------------------------------------------------------------------------


def save_fit_copy(out_dir) -> Path:
    """Write the current file, unsaved move included, as a ``.blend`` copy into ``out_dir`` and return its path.

    ``copy=True`` leaves the open file as it is, so the user's stage file stays as it was; the copy is what the hook
    applies, so a piece moved but not saved is in it. The copy is written with every object of the scene **visible**:
    the stage hides the other pieces and people, and the game's script reads every piece – a hidden piece may not be
    evaluated, and its place would be read wrong. Poke-through marks (KIT-77) stay off the copy (KIT-85) but stay on
    the open stage. The open stage gets exactly its own hidden objects back.
    """
    copy = Path(out_dir) / STAGE_COPY
    copy.parent.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    hidden = _hidden_state(scene)
    try:
        _show_all(scene)
        try:
            with without_marks():
                result = bpy.ops.wm.save_as_mainfile(filepath=str(copy), copy=True, compress=True)
        except RuntimeError as error:
            raise ArmourSaveError(f"Cannot write the fit copy {copy}: {error}") from error
    finally:
        _restore_hidden(hidden)
    if "FINISHED" not in (result or {}) or not copy.is_file():
        raise ArmourSaveError(f"Blender cannot write the fit copy {copy}.")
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


def save_into_game(name: str, profile, settings, *, out_dir=None, scene=None) -> SaveResult:
    """Save the fit of the piece ``name`` into the game through the profile's ``fit_apply`` hook.

    Raises :class:`ArmourSaveError` with the hook's own message when the profile cannot apply a fit, the hook fails
    or another piece of the stage was moved too; then nothing in the game changed. ``out_dir`` is the temp folder for
    the fit copy (a new one when None).
    """
    scene = scene if scene is not None else bpy.context.scene
    stage = Path(bpy.data.filepath) if bpy.data.filepath else None
    if stage is None:
        raise ArmourSaveError("Save the fitting stage first: Kittens needs a .blend to apply the fit to.")
    if not hooks_module.supported(profile, HOOK):
        # Ask the core for its message, so a profile without the hook says why in the core's own words.
        raise ArmourSaveError(hooks_module.fit_apply(profile, stage, settings=settings, save=True).message)
    piece = stage_piece(scene, name)
    if piece is None:
        raise ArmourSaveError(f"This file has no piece '{name}'.")
    person = _person_of(scene, piece)
    if person is None:
        raise ArmourSaveError(f"The stage has no person for the piece '{name}'.")
    check_one_fit(scene, name)
    was_moved = moved(piece, person)
    out = Path(out_dir) if out_dir is not None else Path(tempfile.mkdtemp(prefix="kittens_armour_save_"))
    out.mkdir(parents=True, exist_ok=True)
    copy = save_fit_copy(out)
    result = hooks_module.fit_apply(profile, copy, settings=settings, save=True, out_dir=out)
    if not result.ok:
        raise ArmourSaveError(result.message)
    changed = changed_lines(result)
    game_says_nothing = any(line.startswith("NOTHING MOVED") for line in changed)
    moved_now = was_moved and not game_says_nothing
    followed = False
    if moved_now:
        # The game made the copy its new start; the open stage must follow, or the next save repeats the move.
        followed = follow_saved_start(scene, piece, copy)
    return SaveResult(piece=name, copy=copy, moved=moved_now, changed=changed, followed=followed)


def follow_saved_start(scene, piece, copy) -> bool:
    """Give the open piece the ``fit_start`` the applied copy holds; True when the open stage took a new start.

    The game's apply stores the piece's new place relative to its person as ``fit_start`` – in the copy it was given,
    not in the open stage. Kittens reads that place and gives it to the open piece, so a second click without a move
    changes nothing and a further move is saved as only that move. Nothing the user sees moves: the piece keeps its
    matrix and its mesh. A copy without a ``fit_start`` for the piece (a profile whose apply keeps none) changes
    nothing.
    """
    start = _copy_start(copy, piece.name)
    if start is None:
        return False
    before = start_of(piece)
    if before is not None and _same_matrix(before, start):
        return False
    piece["fit_start"] = _values(start)
    bpy.context.view_layer.update()
    return True


def _copy_start(copy, name: str):
    """The ``fit_start`` the applied copy holds for object ``name``, as a Matrix; None when it has none."""
    path = Path(copy)
    if not path.is_file():
        return None
    existing = {library.name for library in bpy.data.libraries}
    try:
        with bpy.data.libraries.load(str(path), link=True) as (data_from, data_to):
            data_to.objects = [name] if name in data_from.objects else []
        linked = [obj for obj in data_to.objects if obj is not None]
        raw = list(linked[0].get("fit_start") or []) if linked else []
    except (OSError, RuntimeError):
        raw = []  # an unreadable copy: the stage keeps its start
    finally:
        # Remove only the link this read made, never one the open file already had to the same file.
        for library in [
            item
            for item in bpy.data.libraries
            if item.name not in existing and _same_file(item.filepath, path)
        ]:
            bpy.data.libraries.remove(library)
    if len(raw) != 16:
        return None
    return Matrix([raw[index : index + 4] for index in range(0, 16, 4)])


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
    """The game's own lines about what it changed (``PIECE …``), from the hook's log.

    The ``WROTE`` lines name files, which the game's own report names too; they stay out of the short line the button
    shows.
    """
    return tuple(
        line.strip()
        for line in (getattr(result, "log", "") or "").splitlines()
        if line.startswith(("PIECE", "NOTHING MOVED"))
    )


# --- the button and its confirming window -------------------------------------------------------------------------


def plan(scene=None) -> list[str]:
    """The lines of the confirming window: which piece is saved and what the game does.

    Raises :class:`ArmourSaveError` with what is missing when the file is no armour stage, no profile is active or
    the profile cannot apply a fit.
    """
    scene = scene if scene is not None else bpy.context.scene
    profile, settings, problem = active_setup()
    if problem:
        raise ArmourSaveError(problem)
    name, _piece, _person, problem = current_piece(scene)
    if problem:
        raise ArmourSaveError(problem)
    stage = Path(bpy.data.filepath) if bpy.data.filepath else None
    if stage is None:
        raise ArmourSaveError("Save the fitting stage first: Kittens needs a .blend to apply the fit to.")
    if not hooks_module.supported(profile, HOOK):
        raise ArmourSaveError(hooks_module.fit_apply(profile, stage, settings=settings, save=True).message)
    check_one_fit(scene, name)
    return [
        f"Save the fit of '{slot_of(name)}' into the game?",
        "Kittens passes a copy of this stage to the profile's fit_apply hook.",
        "The game writes the person and the fit record it keeps; only the piece you moved changes.",
    ]


def draw_confirm(layout, lines) -> None:
    """Draw the confirming window: what is saved and what the game does (the operator's ``draw``)."""
    if not lines:
        layout.label(text="Kittens cannot read this fit.", icon="ERROR")
        return
    for index, line in enumerate(lines):
        icon = "QUESTION" if index == 0 else "NONE"
        for wrapped in textwrap.wrap(line, width=LINE_WIDTH) or [line]:
            layout.label(text=wrapped, icon=icon)
            icon = "NONE"


class KITTENS_OT_armour_save(bpy.types.Operator):
    """Save the fitted armour piece into the game"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Ask, then write the fitted armour piece into the game, so a person rebuild keeps it"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        """Ask first: a window says what the save does; cancelling writes nothing."""
        try:
            self._lines = plan(context.scene)
        except ArmourSaveError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=DIALOG_WIDTH)

    def draw(self, context):
        """The confirming window's text: the lines the invoke made."""
        draw_confirm(self.layout, getattr(self, "_lines", None))

    def execute(self, context):
        """The OK of the confirming window (and a call from a script): save the fit and report what was written."""
        profile, settings, problem = active_setup()
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}
        name, _piece, _person, problem = current_piece(context.scene)
        if problem:
            self.report({"WARNING"}, problem)  # the wrong file is not an error, it is a hint
            return {"CANCELLED"}
        try:
            result = save_into_game(name, profile, settings, scene=context.scene)
        except ArmourSaveError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"} if result.moved else {"WARNING"}, result.summary())
        return {"FINISHED"}


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_armour_save,
    "how_to": HOW_TO,
}


def register():
    """Nothing of its own: the piece list's property belongs to tools/armour_pick.py."""


def unregister():
    """Nothing of its own: the piece list's property belongs to tools/armour_pick.py."""
