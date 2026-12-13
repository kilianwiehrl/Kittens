# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Show on person" for armour (KIT-75): pick a gear piece and see it on the person.

The panel's "Armour on person" box lists the gear pieces of the person in the open file – a mesh named
``gear_<slot>``, as the game's ``tools/models/fit_gear.py`` names them – with the slot after ``gear_``
(``chest_plate``, ``helmet_bad_faction``, ``rig_poncho``, …). Pick one and click **Show on person**:

1. the profile's ``fit_stage`` hook (KIT-31) gets the target **``armour``** and builds the armour stage in a temp
   folder, so the game project stays read-only;
2. the stage opens in Blender with only that piece and its person visible; every other piece, every other person
   (with its body) and every label is hidden;
3. the piece is selected, the view is framed on it and its person, and the move, turn and scale gizmos are on, so the
   piece can be moved with the mouse and the result shows at once.

The game's ``fit_stage.py -- armour`` makes one copy of the person per gear piece: ``person_gear_<slot>``, the piece
``gear_<slot>`` parented to it, the properties ``fit_piece`` and ``fit_person``, and a label ``label_<slot>``. The
tool reads those names and properties, so it works with every piece the game's script lists.

A profile without a ``fit_stage`` hook (the shipped ``example``) lists the person's pieces and says that it cannot
show them. Nothing is written into the game: the stage goes into the hook's temp folder and this tool only opens it.

The list is read from the open file, so it follows the file: in a person's ``.blend`` it is that person's gear, and
in the armour stage it is the stage's pieces. Showing the piece and saving the fit into the game (KIT-78) are two
things; this tool only shows.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from pathlib import Path

import bpy

from ..core import hooks as hooks_module
from ..core import profiles as profiles_module
from ..core import settings as settings_module

NAME = "Show on person"
SECTION = "Armour on person"
BL_IDNAME = "kittens.armour_pick"
PIECE_PROPERTY = "kittens_armour_piece"
HOOK = "fit_stage"
STAGE_KIND = "armour"
GEAR_PREFIX = "gear_"  # every gear piece of the game is a mesh named gear_<slot>
HIPS_BONE = "mixamorig:Hips"  # the bone every Mixamo person's armature has
PICK_PIECE = "(pick a piece)"  # the first item, so an untouched button never builds a stage for a guessed piece
NO_PIECE = "(no piece)"
HOW_TO = (
    "Pick a piece above, then click: the game's armour stage opens with only that piece and its person. The piece "
    "is selected and its move, turn and scale gizmos are on – drag them with the mouse, or use G, R and S."
)
TEXT_WIDTH = 30  # characters per line in the sidebar (its narrow width)
# The 3D view's gizmos: the whole set on, and the object's move, turn and scale handles on.
GIZMO_FLAGS = ("show_gizmo", "show_gizmo_object_translate", "show_gizmo_object_rotate", "show_gizmo_object_scale")
NO_PERSON = f"No person in this file: no armature with a {HIPS_BONE} bone."
NO_GEAR = "The person wears no gear pieces: no mesh named gear_<slot> is on it."


class FitStageError(Exception):
    """The armour stage could not be built, opened or shown; the message says what is missing or wrong."""


@dataclass(frozen=True)
class Piece:
    """One gear piece of the person: the mesh's name and the slot the game names it by."""

    name: str  # e.g. "gear_chest_plate" – what the list and the stage use
    slot: str  # e.g. "chest_plate" – the part after "gear_", what the list shows

    @property
    def tooltip(self) -> str:
        """The line the Piece list shows under the slot: the mesh's own name."""
        return f"Slot '{self.slot}': {self.name}"


@dataclass
class StageView:
    """What :func:`show_stage` left open: the stage, the piece, its person, and what the view shows."""

    stage: Path
    piece: object
    person: object
    hidden: int  # stage objects that were hidden to show only this fit
    framed: bool
    gizmos: bool  # the move, turn and scale gizmos are on for the piece

    @property
    def visible(self) -> list:
        """The piece, its person and the person's body – what the user came to see."""
        return [self.piece, self.person, *self._body()]

    def _body(self) -> list:
        """The person's body parts: its children without the piece, which hangs on the person too."""
        return [obj for obj in self.person.children_recursive if obj is not self.piece]


def slot_of(name: str) -> str:
    """The slot a gear piece belongs to: the part of its name after ``gear_`` (the name itself when there is none)."""
    return name[len(GEAR_PREFIX):] if name.startswith(GEAR_PREFIX) else name


def active_setup():
    """Return ``(profile, settings, problem)`` for the active project; a missing or broken setup gives a reason."""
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


# --- the person's gear pieces -------------------------------------------------------------------------------------


def person_rigs() -> list:
    """The person armatures of the open file: every armature with a ``mixamorig:Hips`` bone, sorted by name.

    A file may hold several persons (the armour stage holds one per piece), so the pieces of all of them are listed.
    """
    rigs = (
        obj
        for obj in bpy.data.objects
        if obj.type == "ARMATURE" and HIPS_BONE in obj.data.bones
    )
    return sorted(rigs, key=lambda obj: obj.name.casefold())


def list_pieces(rigs=None) -> tuple[list[Piece], str]:
    """Return ``(pieces, problem)``: the person's gear pieces by slot, and why there are none.

    A gear piece is a mesh named ``gear_<slot>`` that belongs to a person armature (a parent, or an armature
    modifier). ``rigs`` skips the search for the persons (the tests pass the ones they made). A file without a
    person, or a person without gear, gives an empty list and the reason, never an exception.
    """
    rigs = list(rigs) if rigs is not None else person_rigs()
    if not rigs:
        return [], NO_PERSON
    found = [
        obj
        for obj in bpy.data.objects
        if obj.type == "MESH"
        and obj.name.startswith(GEAR_PREFIX)
        and any(_belongs(obj, rig) for rig in rigs)
    ]
    if not found:
        return [], NO_GEAR
    pieces = [Piece(obj.name, slot_of(obj.name)) for obj in found]
    pieces.sort(key=lambda piece: (piece.slot.casefold(), piece.name.casefold()))
    return pieces, ""


def _belongs(obj, rig) -> bool:
    """True when ``obj`` is the rig's child or is skinned to it, as the game's gear pieces are."""
    if obj.parent is rig:
        return True
    return any(modifier.type == "ARMATURE" and modifier.object is rig for modifier in obj.modifiers)


def draw_armour_pick(layout) -> None:
    """Draw the Piece list and what the profile can do (``TOOL["draw"]``, called by the panel)."""
    scene = getattr(bpy.context, "scene", None)
    if scene is None or not hasattr(scene, PIECE_PROPERTY):
        return
    pieces, problem = list_pieces()
    if pieces:
        layout.prop(scene, PIECE_PROPERTY, text="Piece")
    else:
        _labels(layout, problem or "No armour pieces found.", "INFO")
    profile, _settings, setup_problem = active_setup()
    if setup_problem:
        _labels(layout, setup_problem, "INFO")
    elif not hooks_module.supported(profile, HOOK):
        # Ask the core for its own words, so the box says why in the same message the button would.
        _labels(layout, hooks_module.fit_stage(profile, STAGE_KIND).message, "INFO")


def piece_items(self, context):
    """The Piece list: a "pick a piece" line, then one item per gear piece of the person."""
    pieces, problem = list_pieces()
    if not pieces:
        return [(NO_PIECE, "No armour pieces", problem or "No gear piece on the person")]
    items = [(PICK_PIECE, "Pick a piece…", "Choose the armour piece to put on the person")]
    items += [(piece.name, piece.slot, piece.tooltip) for piece in pieces]
    return items


# --- the stage ----------------------------------------------------------------------------------------------------


def stage_piece(scene, name: str):
    """The stage's piece for the model ``name``: the object ``gear_<slot>``, else the one whose ``fit_piece`` is it."""
    piece = scene.objects.get(name)
    if piece is not None:
        return piece
    return next((obj for obj in scene.objects if obj.get("fit_piece") == name), None)


def show_on_person(piece_name, profile, settings, out_dir=None) -> StageView:
    """Build the armour stage through the profile's ``fit_stage`` hook and show ``piece_name`` in it.

    The hook writes the stage into a temp folder (``out_dir`` or a new one); nothing in the game project changes.
    Raises :class:`FitStageError` with the hook's own message when the profile cannot build a stage.
    """
    result = hooks_module.fit_stage(profile, STAGE_KIND, settings=settings, out_dir=out_dir)
    if result.status == hooks_module.NOT_SUPPORTED or not result.ok:
        raise FitStageError(result.message)
    stage = next((Path(path) for path in result.outputs if Path(path).suffix.lower() == ".blend"), None)
    if stage is None:
        raise FitStageError(
            f"The fit_stage hook of profile '{profile.name}' built no .blend stage for '{piece_name}'."
        )
    return show_stage(stage, piece_name)


def show_stage(stage_path, piece_name: str) -> StageView:
    """Open the armour stage ``stage_path`` and show ``piece_name`` with its person: visible, selected and framed.

    All other pieces, persons (with their bodies) and labels are hidden, so only the chosen fit stays in view, and
    the move, turn and scale gizmos are turned on for the piece. Raises :class:`FitStageError` when the file cannot
    be opened or the stage has neither that piece nor its person.
    """
    stage = Path(stage_path)
    if not stage.is_file():
        raise FitStageError(f"The fitting stage is missing: {stage}")
    # The open replaces the user's file, so a stage that cannot show the piece is refused before that.
    names = _stage_object_names(stage)
    listed = sorted((name for name in names if name.startswith(GEAR_PREFIX)), key=str.casefold)
    if listed and piece_name not in names:
        raise FitStageError(_missing_piece(piece_name, listed))
    result = bpy.ops.wm.open_mainfile(filepath=str(stage), load_ui=False)
    if "FINISHED" not in (result or {}):
        raise FitStageError(f"Blender cannot open the fitting stage {stage.name}.")
    scene = bpy.context.scene
    piece = stage_piece(scene, piece_name)
    if piece is None:
        raise FitStageError(_missing_piece(piece_name, _stage_piece_names(scene)))
    person_name = piece.get("fit_person") or f"person_{piece.name}"
    person = scene.objects.get(person_name)
    if person is None:
        raise FitStageError(f"The fitting stage has no person '{person_name}' for the piece '{piece_name}'.")
    hidden = _hide_others(scene, piece, person)
    _show_parts(piece, person)
    framed, gizmos = _frame(piece, person)
    if hasattr(bpy.types.Scene, PIECE_PROPERTY):
        try:
            setattr(scene, PIECE_PROPERTY, piece_name)
        except (TypeError, ValueError):
            pass  # a stage piece the list does not have cannot be the list's value
    return StageView(stage, piece, person, hidden, framed, gizmos)


class KITTENS_OT_armour_pick(bpy.types.Operator):
    """Show an armour piece of the project on the person"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Build the armour stage and show the chosen piece on the person"
    bl_options = {"REGISTER"}

    def execute(self, context):
        profile, settings, problem = active_setup()
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}
        scene = context.scene
        piece_name = getattr(scene, PIECE_PROPERTY, "") if hasattr(scene, PIECE_PROPERTY) else ""
        if not piece_name or piece_name in (NO_PIECE, PICK_PIECE):
            self.report({"WARNING"}, "Pick a piece in the Piece list first, then click Show on person.")
            return {"CANCELLED"}
        try:
            view = show_on_person(piece_name, profile, settings)
        except FitStageError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        message = f"'{slot_of(piece_name)}' is on the person."
        message += " The view is framed on it" if view.framed else " Open a 3D view to see it"
        message += "."
        if view.gizmos:
            message += " Move it with the gizmos, or with G, R and S."
        self.report({"INFO"}, message)
        return {"FINISHED"}


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_armour_pick,
    "how_to": HOW_TO,
    "draw": draw_armour_pick,
}


def register():
    """Add the scene's Piece property (the registry registers the operator class)."""
    setattr(
        bpy.types.Scene,
        PIECE_PROPERTY,
        bpy.props.EnumProperty(
            name="Piece",
            description="The armour piece to show on the person",
            items=piece_items,
        ),
    )


def unregister():
    """Remove the scene's Piece property again."""
    if hasattr(bpy.types.Scene, PIECE_PROPERTY):
        delattr(bpy.types.Scene, PIECE_PROPERTY)


# --- the stage's other parts, the gizmos and the view -------------------------------------------------------------


def _hide_others(scene, piece, person) -> int:
    """Hide every other piece, person (with its body) and label of the stage; return how many were hidden."""
    keep = {piece, person, *person.children_recursive}
    hide = set()
    for obj in scene.objects:
        if obj in keep:
            continue
        if obj.name.startswith(("person_", "label_", GEAR_PREFIX)) or obj.get("fit_piece") or obj.get("fit_person"):
            hide.add(obj)
    for root in [obj for obj in scene.objects if obj.name.startswith("person_") and obj not in keep]:
        hide.update(root.children_recursive)
    hidden = 0
    for obj in hide:
        if obj in keep:
            continue
        if not obj.hide_get():
            hidden += 1
        obj.hide_set(True)
        obj.hide_viewport = True
    return hidden


def _show_parts(piece, person) -> None:
    """Make the piece, its person and the person's body visible."""
    for obj in (piece, person, *person.children_recursive):
        obj.hide_viewport = False
        obj.hide_set(False)


def _frame(piece, person) -> tuple[bool, bool]:
    """Select the piece, frame the view on it and its person, and turn the gizmos on; return ``(framed, gizmos)``.

    The person and its body are hidden from selection in the stage, so they are made selectable for the frame and
    taken out of the selection again; the piece stays selected and becomes the active object, which is what the
    gizmos work on. Returns ``(False, False)`` without a 3D view.
    """
    views = _views()
    gizmos = _gizmos(views)
    if not views:
        return False, gizmos
    window, area, region, _space = views[0]
    # The piece hangs on its person too, so it is taken out of the body: it stays selected and selectable.
    body = [obj for obj in person.children_recursive if obj is not piece]
    for obj in list(bpy.context.selected_objects):
        obj.select_set(False)
    for obj in (piece, person, *body):
        obj.hide_select = False
        obj.select_set(True)
    bpy.context.view_layer.objects.active = piece
    framed = False
    try:
        with bpy.context.temp_override(window=window, area=area, region=region):
            result = bpy.ops.view3d.view_selected(use_all_regions=False)
        framed = "FINISHED" in (result or {})
    except RuntimeError:
        framed = False  # the view cannot frame here; the stage is still open with the piece selected
    finally:
        for obj in (person, *body):
            obj.select_set(False)
            obj.hide_select = True
    return framed, gizmos


def _views() -> list:
    """Every 3D view as ``(window, area, region, space)``; empty in a Blender without one (``--background``)."""
    found = []
    for window in getattr(bpy.context.window_manager, "windows", ()):
        screen = getattr(window, "screen", None)
        for area in getattr(screen, "areas", ()) if screen is not None else ():
            if area.type != "VIEW_3D":
                continue
            region = next((item for item in area.regions if item.type == "WINDOW"), None)
            if region is not None:
                found.append((window, area, region, area.spaces.active))
    return found


def _gizmos(views=None) -> bool:
    """Turn the move, turn and scale gizmos on in the 3D views; True when there is a view to turn them on in."""
    views = views if views is not None else _views()
    for _window, _area, _region, space in views:
        for flag in GIZMO_FLAGS:
            if hasattr(space, flag):
                setattr(space, flag, True)
    return bool(views)


def _labels(layout, text: str, icon: str = "NONE") -> None:
    """Draw ``text`` as one label per wrapped line (one long label would be cut off in the panel)."""
    lines = textwrap.wrap(text, width=TEXT_WIDTH) or [text]
    for line in lines:
        layout.label(text=line, icon=icon)
        icon = "NONE"  # the icon marks the first line only


def _missing_piece(piece_name, names) -> str:
    """The message for a piece the stage does not have, with the stage's own piece list."""
    listed = ", ".join(sorted(names, key=str.casefold)[:8]) or "none"
    return (
        f"The armour stage has no piece '{piece_name}'. It has: {listed}. The game's fit stage script decides "
        "which gear pieces it lists."
    )


def _stage_object_names(stage) -> list[str]:
    """The object names of a ``.blend``, read without opening it; empty when the file cannot be read."""
    try:
        with bpy.data.libraries.load(str(stage), link=False) as (data_from, _data_to):
            return list(data_from.objects)
    except Exception:  # noqa: BLE001 – the open below reports a broken file better
        return []


def _stage_piece_names(scene) -> list[str]:
    """The model names of the open stage's gear pieces, for a message about a piece it does not have."""
    names = []
    for obj in scene.objects:
        name = obj.get("fit_piece") or (obj.name if obj.name.startswith(GEAR_PREFIX) else "")
        if name and name not in names:
            names.append(name)
    return names
