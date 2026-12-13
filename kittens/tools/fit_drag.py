# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Drag into place" (KIT-35): move the gun and its markers with the mouse, and the hands follow.

The panel's "Fit in hands" box gets a third button beside "Show on person" (KIT-32) and "Show walking / reloading"
(KIT-33). It takes the fitting stage as it is open and makes the chosen gun and its marker empties draggable:

1. the gun and the markers the profile names (``Grip``, ``Support``, ``Muzzle``, ``Magazine`` – the profile's
   ``markers``) become visible, selectable and selected, and the 3D view's **move and rotate gizmos** are switched on;
2. **turning about the barrel is locked**: the gun is always held top up in the game, so a roll about the gun's
   forward axis (the profile's ``forward_axis``, +X for guns) is removed again as soon as it happens. The lock shows
   on the objects (``lock_rotation``) and a depsgraph handler removes a roll that comes from anywhere else, e.g. a
   script or an add-on, so the file never keeps one;
3. **the hands follow the markers live**: the hand of the gun's own person nearest a held marker (the profile's
   ``grip`` and ``support`` roles) gets an IK constraint that holds its tail on an empty, and that empty follows the
   marker with a Child Of constraint. Moving the gun or one of those markers bends the arm, the hand stays on it,
   and the fist turns with the gun (the empty carries the hand's own turn). The hand keeps its place at the moment
   it is linked, so nothing jumps. An IK is needed because a hand is connected to its forearm in a Mixamo rig: a
   constraint on the hand alone can turn it, never move it. Hand bones are found by name (``mixamorig:RightHand``,
   ``hand.L``, …: a bone whose name ends in "hand"); a hand farther than :data:`REACH` from a marker is left alone;
4. **Reset** puts the gun and its markers back where the **last saved fit** has them. The fit is remembered when the
   button first sets the stage up and again every time the file is saved (``save_post``), so Reset goes back to
   what is on disk, not to the state of the moment before the last save.

The tool keeps its marks on the objects as properties: ``kittens_fit_drag`` (1: part of the fit),
``kittens_fit_barrel`` (the barrel's axis on the gun whose roll is locked) and ``kittens_fit_saved`` (the fit Reset
returns to, 16 numbers of its matrix). They travel with the stage file, so a reopened stage can be reset at once.
The hands' IK aims at empties named ``Kittens reach <marker>``, which the stage keeps with them. Saving the fit into
the game is KIT-34. The game reads a fit off the fists, so a copy of the stage written for the game is written with
the hands let go (:func:`hands_let_go`, KIT-66): the fists stay where the stage's own pose has them, and a gun moved
against them is a new grip. A copy is no save of the stage: Reset keeps the fit of the stage file.
"""

from __future__ import annotations

import math
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

NAME = "Drag into place"
SECTION = "Fit in hands"
BL_IDNAME = "kittens.fit_drag"
RESET_ID = "kittens.fit_reset"
RESET_TEXT = "Reset to the saved fit"
GUN_PROPERTY = "kittens_fit_gun"  # the Gun list of tools/fit_pick.py; the fit tools share this scene property
DRAG_KEY = "kittens_fit_drag"  # 1 on the gun and the markers that belong to the fit
BARREL_KEY = "kittens_fit_barrel"  # the barrel's axis (0, 1, 2) on the gun whose roll stays locked
SAVED_KEY = "kittens_fit_saved"  # the last saved fit: the object's matrix, 16 numbers
FOLLOW_PREFIX = "Kittens follow "  # name of the IK constraint that bends a hand's arm with its marker
REACH_PREFIX = "Kittens reach "  # name of the empty at a hand's tail that the IK aims at and the marker moves
CARRY_PREFIX = "Kittens carry "  # name of the Child Of on that empty, which carries the hand's place and turn
ARM_CHAIN = 3  # bones the IK may bend: the hand, its forearm and its upper arm (the shoulder stays)
HAND_ROLES = ("grip", "support")  # the markers a hand holds; the muzzle and the magazine take no hand
MARKER_ORDER = ("muzzle", "grip", "support", "magazine")  # the profile's roles, in the order markers are handled
PICK_GUN = "(pick a gun)"
NO_GUN = "(no gun)"
REACH = 0.25  # metres: a hand farther than this from every held marker is left alone
AXES = ("X", "Y", "Z")
UP = Vector((0.0, 0.0, 1.0))  # the game holds guns top up
GIZMO_FLAGS = ("show_gizmo", "show_gizmo_tool", "show_gizmo_object_translate", "show_gizmo_object_rotate")
HOW_TO = (
    "Click with a gun shown on a person: the gun and its markers become draggable, and the arms bend and the fists "
    "turn so the hands stay on the gun. Move with G or the arrows, turn with R. A gun never turns about its "
    "barrel. Reset returns to the saved fit."
)


class FitDragError(Exception):
    """The gun cannot be set up for dragging; the message says what is missing or wrong."""


def active_setup():
    """Return ``(profile, settings, problem)`` for the active project; a missing or broken setup gives a reason.

    The same lookup as the other fit tools, written out here so a tool file stays a plug-in that needs no other tool.
    """
    from ..core import profiles as profiles_module
    from ..core import settings as settings_module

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


# --- the gun of the open stage ------------------------------------------------------------------------------------


def stage_gun_name(obj) -> str:
    """The model name of a stage gun object, or ``""`` for any other object."""
    name = obj.get("fit_gun")
    if name:
        return str(name)
    return obj.name[4:] if obj.name.startswith("gun_") else ""


def stage_gun(scene, name: str):
    """The stage's gun for the model ``name``: the object ``gun_<name>``, else the one whose ``fit_gun`` is it."""
    gun = scene.objects.get(f"gun_{name}")
    if gun is not None:
        return gun
    return next((obj for obj in scene.objects if obj.get("fit_gun") == name), None)


def current_gun(scene=None):
    """Return ``(name, object, problem)``: the gun the buttons work on, or why there is none.

    The Gun list (``kittens_fit_gun``) decides when it has a value. Without one – a stage opened from disk, or a
    profile that lists no guns – the stage's only visible gun is used, so a stage from the game's ``fit_stage.py``
    works after a restart too. Several visible guns need the list.
    """
    scene = scene if scene is not None else bpy.context.scene
    chosen = getattr(scene, GUN_PROPERTY, "") if hasattr(scene, GUN_PROPERTY) else ""
    if chosen and chosen not in (PICK_GUN, NO_GUN):
        gun = stage_gun(scene, chosen)
        if gun is not None:
            return chosen, gun, ""
        return "", None, f"'{chosen}' is not a gun of this file. Show a gun with Show on person first."
    guns = [obj for obj in scene.objects if stage_gun_name(obj)]
    shown = [gun for gun in guns if _visible(gun)]
    if len(shown) == 1:
        return stage_gun_name(shown[0]), shown[0], ""
    if not guns:
        return "", None, "This file is no fitting stage. Show a gun with Show on person first."
    if not shown:
        return "", None, "All guns of this stage are hidden. Show one with Show on person first."
    return "", None, "This stage has several guns. Pick one in the Gun list first."


def _visible(obj) -> bool:
    """Whether ``obj`` shows in the viewport (the stage hides the guns it does not show)."""
    try:
        return not obj.hide_get() and not obj.hide_viewport
    except RuntimeError:  # not in a view layer: the flag is all there is
        return not obj.hide_viewport


# --- the barrel and the markers -----------------------------------------------------------------------------------


def barrel_axis(profile=None) -> int:
    """The axis (0, 1, 2) of the gun's barrel: the profile's ``forward_axis``, X for guns when there is none."""
    forward = getattr(profile, "forward_axis", "") or "+X"
    letter = forward.strip().lstrip("+-").upper()
    return AXES.index(letter) if letter in AXES else 0


def marker_roles(profile) -> list[tuple[str, str]]:
    """``[(role, empty name)]`` of the profile's markers: muzzle, grip, support and magazine first, then others."""
    markers = getattr(profile, "markers", None) or {}
    ordered = [(role, markers[role]) for role in MARKER_ORDER if markers.get(role)]
    ordered += [(role, name) for role, name in sorted(markers.items()) if role not in MARKER_ORDER and name]
    seen: set[str] = set()
    roles = []
    for role, name in ordered:
        if name in seen:
            continue  # one empty that plays two roles is handled once
        seen.add(name)
        roles.append((role, name))
    return roles


def marker_objects(scene, gun, profile) -> list:
    """The gun's marker empties that the profile names, in :func:`marker_roles` order.

    A marker the stage does not have (e.g. ``Magazine``: the game adds it when the gun is applied) is left out; that
    is not an error. A marker that belongs to another gun of the stage is not taken.
    """
    found = []
    for _role, name in marker_roles(profile):
        obj = scene.objects.get(name)
        if obj is None:  # Blender's ".001" suffix after a second import
            obj = next((item for item in scene.objects if item.name.split(".")[0] == name), None)
        if obj is None or obj.type != "EMPTY" or obj in found or not _belongs_to(obj, gun):
            continue
        found.append(obj)
    return found


def held_markers(markers, profile) -> list:
    """The markers a hand holds (the profile's ``grip`` and ``support`` roles), in :func:`marker_roles` order."""
    roles = {name: role for role, name in marker_roles(profile)}
    return [marker for marker in markers if roles.get(marker.name.split(".")[0]) in HAND_ROLES]


def _belongs_to(obj, gun) -> bool:
    """Whether ``obj`` is the gun's part: its child, or not hung under another gun of the stage."""
    parent = obj.parent
    while parent is not None:
        if parent is gun:
            return True
        if stage_gun_name(parent):
            return False
        parent = parent.parent
    return True


# --- setting the stage up for dragging ----------------------------------------------------------------------------


@dataclass
class DragSetup:
    """What :func:`prepare` set up: the gun, its markers, the hands that follow them and the view's gizmos."""

    gun: object
    markers: tuple
    hands: list  # [(armature, pose bone, marker)]
    remembered: int  # parts whose fit was remembered now (0: it already was)
    gizmos: bool  # whether a 3D view was found and its gizmos switched on


def prepare(gun, profile, scene=None, space=None) -> DragSetup:
    """Make the gun and its markers draggable and let the hands follow them; returns what was set up.

    The parts become visible, selectable and selected (the gun is active), the roll about the barrel is locked, the
    fit is remembered as the one Reset returns to (it is not overwritten when it already was remembered) and the
    hands of the gun's person near a held marker start to follow it. Nothing is saved here: the stage file is
    untouched until the user saves it. ``space`` is the 3D view whose gizmos are switched on; it is looked up when
    None.
    """
    scene = scene if scene is not None else bpy.context.scene
    markers = marker_objects(scene, gun, profile)
    axis = barrel_axis(profile)
    parts = [gun, *markers]
    _leave_pose_mode()
    for part in parts:
        part.hide_viewport = False
        part.hide_set(False)
        part.hide_select = False
        part[DRAG_KEY] = 1
        part.lock_rotation[axis] = True  # the move/rotate gizmos offer no roll about the barrel
    gun[BARREL_KEY] = axis
    remembered = remember(parts)
    hands = attach_hands(scene, gun, held_markers(markers, profile))
    _select(parts, gun)
    return DragSetup(gun, tuple(markers), hands, remembered, show_gizmos(space))


def _leave_pose_mode() -> None:
    """Switch back to Object Mode: objects can only be selected there."""
    try:
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
    except RuntimeError:  # no window, or a mode Blender cannot leave now
        pass


def _select(parts, gun) -> None:
    """Select the gun and its markers, with the gun active, and nothing else."""
    for obj in list(bpy.context.selected_objects or ()):
        obj.select_set(False)
    for part in parts:
        part.select_set(True)
    bpy.context.view_layer.objects.active = gun


def show_gizmos(space=None) -> bool:
    """Switch the viewport's move and rotate gizmos on and make Move the active tool; False without a 3D view."""
    space = space if space is not None else target_space()
    if not _is_view_3d(space):
        return False
    for flag in GIZMO_FLAGS:
        if hasattr(space, flag):
            setattr(space, flag, True)
    area = getattr(bpy.context, "area", None)
    if area is not None and area.type == "VIEW_3D":
        try:  # Move as the active tool, so its gizmo is the one the user gets
            with bpy.context.temp_override(space_data=space):
                bpy.ops.wm.tool_set_by_id(name="builtin.move")
        except (RuntimeError, TypeError):  # a space that is no 3D view of this window
            pass
    return True


def target_space(context=None):
    """The 3D view's space the gizmos are switched on in, or None when no 3D view is open."""
    context = context if context is not None else bpy.context
    candidates = [getattr(context, "space_data", None)]
    window = getattr(context, "window", None)
    screen = getattr(window, "screen", None) or getattr(context, "screen", None)
    for area in getattr(screen, "areas", ()) if screen is not None else ():
        if area.type == "VIEW_3D":
            candidates.append(getattr(area.spaces, "active", None))
    return next((space for space in candidates if _is_view_3d(space)), None)


def _is_view_3d(space) -> bool:
    """Whether ``space`` is a real 3D view: only it offers the gizmo switches (``--background`` has none)."""
    return space is not None and getattr(space, "type", "") == "VIEW_3D" and hasattr(space, "show_gizmo")


# --- the hands that follow the markers ----------------------------------------------------------------------------


def attach_hands(scene, gun, markers) -> list:
    """Let the gun's person's hands follow the held markers; returns ``[(armature, bone, marker)]``.

    Only the person that holds the gun takes part (:func:`gun_person`): a hand of another person of the stage never
    follows, whatever its distance. The nearest hand-marker pair is taken first, so the nearer hand wins when both
    are within :data:`REACH` (the right hand of a one-handed gun, not the left one that happens to come first in
    the bone list). A hand with no marker left is left alone. Linking again keeps the existing constraint, so a
    second click never stacks two of them and an already following hand does not jump.
    """
    person = gun_person(scene, gun, markers)
    if person is None or not markers:
        return []
    pairs = []
    for bone in person.pose.bones:
        if not is_hand_bone(bone.name):
            continue
        head = person.matrix_world @ bone.head
        for marker in markers:
            pairs.append(((head - marker.matrix_world.translation).length, bone, marker))
    pairs.sort(key=lambda item: item[0])
    hands = []
    taken_hands = set()
    taken_markers = set()
    for distance, bone, marker in pairs:
        if distance > REACH:
            break  # the pairs are sorted: every pair left is farther
        if bone.name in taken_hands or marker in taken_markers:
            continue
        link_hand(scene, person, bone, marker)
        taken_hands.add(bone.name)
        taken_markers.add(marker)
        hands.append((person, bone, marker))
    return hands


def gun_person(scene, gun, markers):
    """The armature that holds the gun: the gun's ``fit_person``, else the rig with the hand nearest a marker.

    The stage names the person on the gun (``fit_person``, e.g. ``person_rifle_assault``); an empty that parents the
    armature is looked through. Without that mark, the rig whose hand is nearest a held marker is taken, so a stage
    that only shows one person still works.
    """
    name = gun.get("fit_person")
    if name:
        person = scene.objects.get(str(name))
        if person is not None:
            if person.type == "ARMATURE":
                return person
            armature = next((obj for obj in person.children_recursive if obj.type == "ARMATURE"), None)
            if armature is not None:
                return armature
    if not markers:
        return None
    points = [marker.matrix_world.translation for marker in markers]

    def hand_distance(armature) -> float:
        heads = [armature.matrix_world @ bone.head for bone in armature.pose.bones if is_hand_bone(bone.name)]
        return min((head - point).length for head in heads for point in points) if heads else float("inf")

    armatures = [obj for obj in scene.objects if obj.type == "ARMATURE"]
    return min(armatures, key=hand_distance, default=None)


def link_hand(scene, person, bone, marker):
    """Let the arm bend so the hand's tail stays on ``marker``; returns the IK constraint that does it.

    A hand is connected to its forearm in a Mixamo rig, and Blender keeps a connected bone's head on its parent's
    tail: a constraint on the hand alone can turn it but never move it. So the IK aims the hand's tail at an empty
    (:func:`reach_target`), and the empty follows the marker and carries the hand's own turn, so the fist turns with
    the gun. ``ARM_CHAIN`` lets the hand, its forearm and its upper arm bend; the shoulder and the body stay where
    they are.
    """
    target = reach_target(scene, person, bone, marker)
    constraint = _follow_constraint(bone, marker)
    if constraint is not None and constraint.type != "IK":
        bone.constraints.remove(constraint)  # the Child Of of an older version of this tool
        constraint = None
    if constraint is None:
        constraint = bone.constraints.new("IK")
        constraint.name = FOLLOW_PREFIX + marker.name
        constraint.target = target
        constraint.chain_count = ARM_CHAIN
        constraint.use_rotation = True  # the fist keeps its place in the gun's frame as the gun turns
        constraint.use_stretch = False
    return constraint


def reach_target(scene, person, bone, marker):
    """The empty the IK aims at: it sits at the hand's tail, turned like the hand, and a Child Of keeps it on ``marker``.

    Its turn is what makes the IK turn the fist with the gun: the empty keeps the hand's own rotation in the gun's
    frame, so a turn of the gun turns the hand by the same amount.
    """
    name = REACH_PREFIX + marker.name
    target = scene.objects.get(name)
    if target is None:
        target = bpy.data.objects.new(name, None)
        target.empty_display_type = "PLAIN_AXES"
        target.empty_display_size = 0.02
        scene.collection.objects.link(target)
    target.hide_select = True
    target.hide_viewport = False
    try:
        target.hide_set(True)  # seen by the arm, not in the way of the gun
    except RuntimeError:  # not in a view layer
        pass
    hand = person.matrix_world @ bone.matrix
    target.matrix_world = Matrix.Translation(person.matrix_world @ bone.tail) @ hand.to_quaternion().to_matrix().to_4x4()
    follow = next((item for item in target.constraints if item.type == "CHILD_OF" and item.target is marker), None)
    if follow is None:
        follow = target.constraints.new("CHILD_OF")
        follow.target = marker
    follow.name = CARRY_PREFIX + marker.name
    # The inverse keeps the empty where it is now; from then on it moves with the marker.
    follow.inverse_matrix = marker.matrix_world.inverted()
    bpy.context.view_layer.update()  # the IK reads the target's place
    return target


def _follow_constraint(bone, marker):
    """The constraint that already makes ``bone`` follow ``marker``, or None."""
    name = FOLLOW_PREFIX + marker.name
    return next((item for item in bone.constraints if item.name == name), None)


def is_hand_bone(name: str) -> bool:
    """Whether a bone's name is a hand: ``mixamorig:RightHand``, ``Hand.L``, ``hand_r`` – a name ending in "hand".

    Fingers do not count (``HandIndex1``), and neither do bones such as ``Handle``: only the bone a rig moves the
    whole hand with.
    """
    letters = re.sub(r"[^a-z]", "", str(name).rsplit(":", 1)[-1].lower())
    if not letters:
        return False
    if letters.endswith("hand"):
        return True
    return letters[-1] in ("l", "r") and letters[:-1].endswith("hand")  # hand.L / hand.R / hand_l


# --- the last saved fit -------------------------------------------------------------------------------------------


def remember(parts) -> int:
    """Remember the fit of ``parts`` as the one Reset returns to, unless it already was; returns how many got it."""
    remembered = 0
    for part in parts:
        if SAVED_KEY in part:
            continue
        part[SAVED_KEY] = _values(part.matrix_basis)
        remembered += 1
    return remembered


def store_fit(parts) -> int:
    """Overwrite the saved fit of ``parts`` with their place now; returns how many parts were stored."""
    stored = 0
    for part in parts:
        if DRAG_KEY not in part:
            continue
        part[SAVED_KEY] = _values(part.matrix_basis)
        stored += 1
    return stored


def saved_fit(part):
    """The fit :func:`remember` stored for ``part`` as a ``Matrix``, or None when it has none."""
    values = part.get(SAVED_KEY)
    if values is None or len(values) != 16:
        return None
    return Matrix([list(values[row * 4 : row * 4 + 4]) for row in range(4)])


def reset(scene=None) -> int:
    """Put the gun and its markers back to the last saved fit; returns how many parts had moved.

    Raises :class:`FitDragError` when no fit was set up in this file. The hands keep following, so they go back
    with the markers.
    """
    scene = scene if scene is not None else bpy.context.scene
    parts = [obj for obj in scene.objects if obj.get(DRAG_KEY)]
    if not parts:
        raise FitDragError("Nothing to reset here: click Drag into place on a fitting stage first.")
    moved = 0
    for part in parts:
        fit = saved_fit(part)
        if fit is None or _same(part.matrix_basis, fit):
            continue
        part.matrix_basis = fit
        moved += 1
    if moved:
        bpy.context.view_layer.update()
    return moved


# --- the roll lock ------------------------------------------------------------------------------------------------


def top_up(matrix, axis=0):
    """``matrix`` with the roll about the barrel (``axis``) removed, or None when the barrel points straight up.

    The barrel keeps its direction and the parts keep their scale; only the turn about the barrel goes, so the gun
    stays top up as the game holds it.
    """
    linear = matrix.to_3x3()
    forward = linear.col[axis].normalized()
    up = UP - forward * UP.dot(forward)
    if up.length < 1e-4:
        return None  # the barrel stands on end: there is no top to keep
    up.normalize()
    side = up.cross(forward)
    scale = [linear.col[index].length for index in range(3)]
    fixed = Matrix(
        (
            forward * scale[0],
            side * scale[1],
            up * scale[2],
        )
    ).transposed().to_4x4()
    fixed.translation = matrix.translation
    return fixed


def roll_degrees(matrix, axis=0) -> float:
    """How far the top has rolled away from straight up, in degrees (0: no roll about the barrel)."""
    linear = matrix.to_3x3()
    forward = linear.col[axis].normalized()
    up = UP - forward * UP.dot(forward)
    if up.length < 1e-9:
        return 0.0  # the barrel stands on end: there is no top to keep
    return math.degrees(linear.col[2].normalized().angle(up.normalized()))


_busy = False


def keep_top_up(*_args) -> None:
    """Remove the roll from every gun set up for dragging – the depsgraph handler of the roll lock.

    Runs after every change of the scene, so a roll that a gizmo, a script or an add-on made is gone before the
    user sees it or the file is saved. A guard stops the correction's own update from running it again.
    """
    global _busy
    if _busy:
        return
    scene = getattr(bpy.context, "scene", None)
    if scene is None:
        return
    guns = [obj for obj in scene.objects if BARREL_KEY in obj]
    if not guns:
        return
    _busy = True
    try:
        for gun in guns:
            axis = int(gun.get(BARREL_KEY, 0))
            fixed = top_up(gun.matrix_basis, axis)
            if fixed is None or _same(gun.matrix_basis, fixed):
                continue
            gun.matrix_basis = fixed
            bpy.context.view_layer.update()
    finally:
        _busy = False


def _on_saved(filepath="", *_args) -> None:
    """After the file is saved, the fit on disk is the one Reset returns to.

    Blender runs ``save_post`` for a copy too (``save_as_mainfile(copy=True)``, which Save into game and Show walking
    / reloading write into a temp folder). A copy leaves the stage file as it was, so it does not move the saved fit.
    """
    if _is_copy(filepath):
        return
    scene = getattr(bpy.context, "scene", None)
    if scene is not None:
        store_fit([obj for obj in scene.objects if DRAG_KEY in obj])


def _is_copy(filepath) -> bool:
    """Whether ``filepath`` (what ``save_post`` got) is another file than the open one, i.e. a copy was written."""
    if not filepath or not bpy.data.filepath:
        return False
    try:
        return Path(filepath).resolve() != Path(bpy.data.filepath).resolve()
    except OSError:
        return str(filepath) != bpy.data.filepath


def follow_constraints(scene=None) -> list:
    """Every constraint by which Drag into place makes a hand follow a marker (the hands' IK), in ``scene``."""
    scene = scene if scene is not None else bpy.context.scene
    found = []
    for obj in scene.objects:
        if obj.type != "ARMATURE" or obj.pose is None:
            continue
        for bone in obj.pose.bones:
            found.extend(item for item in bone.constraints if item.name.startswith(FOLLOW_PREFIX))
    return found


@contextmanager
def hands_let_go(scene=None):
    """While the block runs, the hands do not follow the markers; afterwards they do again.

    The game reads a fit off where the fists close in the gun's frame. With the hands following the Grip and Support
    markers, a moved gun takes the fists along and the grip never changes – so a copy for the game is written inside
    this block (KIT-66): there the fists stand as the stage's own pose has them. Only constraints that were acting are
    muted, and exactly those act again afterwards, also when the block fails. Yields how many were muted.
    """
    muted = [item for item in follow_constraints(scene) if not item.mute]
    for item in muted:
        item.mute = True
    try:
        yield len(muted)
    finally:
        for item in muted:
            item.mute = False


# --- the buttons --------------------------------------------------------------------------------------------------


class KITTENS_OT_fit_drag(bpy.types.Operator):
    """Make the gun and its markers draggable, with the hands following"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Move the gun and its markers with the mouse; the hands follow and the barrel roll is locked"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        profile, _settings, problem = active_setup()
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}
        gun_name, gun, problem = current_gun(context.scene)
        if problem:
            self.report({"WARNING"}, problem)
            return {"CANCELLED"}
        try:
            setup = prepare(gun, profile, context.scene)
        except FitDragError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        message = f"'{gun_name}' and its {len(setup.markers)} marker(s) are ready."
        message += " Move with G, turn with R; the gun never turns about its barrel."
        if setup.hands:
            count = len(setup.hands)
            message += f" {count} hand{'s' if count != 1 else ''} follow{'s' if count == 1 else ''}."
        else:
            message += " No hand is near Grip or Support, so none follows."
        if not setup.gizmos:
            message += " Open a 3D view to see the gizmos."
        self.report({"INFO"}, message)
        return {"FINISHED"}


class KITTENS_OT_fit_reset(bpy.types.Operator):
    """Put the gun and its markers back to the last saved fit"""

    bl_idname = RESET_ID
    bl_label = RESET_TEXT
    bl_description = "Put the gun and its markers back where the last saved fit has them"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        try:
            moved = reset(context.scene)
        except FitDragError as error:
            self.report({"WARNING"}, str(error))
            return {"CANCELLED"}
        if not moved:
            self.report({"INFO"}, "Everything is already at the saved fit.")
            return {"FINISHED"}
        self.report({"INFO"}, f"{moved} part(s) back at the saved fit.")
        return {"FINISHED"}


def draw_reset(layout) -> None:
    """Draw the Reset button under the tool's controls, once a fit was set up in this file."""
    scene = getattr(bpy.context, "scene", None)
    if scene is None or not any(obj.get(DRAG_KEY) for obj in scene.objects):
        return
    column = layout.column(align=True)
    column.operator(RESET_ID, text=RESET_TEXT, icon="LOOP_BACK")


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_fit_drag,
    "how_to": HOW_TO,
    "draw": draw_reset,
}


# --- helpers ------------------------------------------------------------------------------------------------------


def _values(matrix) -> list[float]:
    """A ``Matrix`` as 16 numbers, row by row (Blender properties keep no matrix)."""
    return [float(value) for row in matrix for value in row]


def _same(first, second) -> bool:
    """Whether two matrices are the same to the eye's precision."""
    return max(abs(first[row][col] - second[row][col]) for row in range(4) for col in range(4)) <= 1e-5


# --- register -----------------------------------------------------------------------------------------------------


def register():
    """Register the Reset button and the handlers that keep the barrel top up and the saved fit up to date."""
    for handler in (keep_top_up, _on_saved):
        bpy.app.handlers.persistent(handler)
    if keep_top_up not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(keep_top_up)
    if _on_saved not in bpy.app.handlers.save_post:
        bpy.app.handlers.save_post.append(_on_saved)
    bpy.utils.register_class(KITTENS_OT_fit_reset)


def unregister():
    """Remove the Reset button and both handlers again."""
    for handler, handlers in (
        (keep_top_up, bpy.app.handlers.depsgraph_update_post),
        (_on_saved, bpy.app.handlers.save_post),
    ):
        if handler in handlers:
            handlers.remove(handler)
    try:
        bpy.utils.unregister_class(KITTENS_OT_fit_reset)
    except (RuntimeError, ValueError):
        pass  # already gone (Blender replaced it during a reload)
