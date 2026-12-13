# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Show walking / reloading" (KIT-33): show the current gun fit on the moving person.

The panel's "Fit in hands" box gets a second button beside "Show on person" (KIT-32). It takes the fit as it is
now – the fitting stage that "Show on person" opened, with the gun moved into place, saved or not – and asks the
profile's **``fit_motion``** hook (KIT-31) to show it on the person walking and reloading:

- the gun is the one in the Gun list (``kittens_fit_gun``, ``tools/fit_pick.py``); with no list value the tool takes
  the stage's only visible gun, so a stage opened from disk works too;
- a **copy** of the current file goes into a temp folder (``save_as_mainfile(copy=True)``): the copy has the unsaved
  move, while the open file, the stage on disk and the game project stay as they are;
- the hook gets the gun's name as its target, the copy as option ``stage`` and the motion (``walking``,
  ``reloading``) as option ``clips``; everything it writes goes to its temp folder, and the core's hook runner stops
  it if it writes into the game;
- the pictures the hook returns are opened where the user sees them (the computer's picture viewer; a folder when
  there are several). A background Blender only reports their folder.

A profile without a ``fit_motion`` hook (the shipped ``example``) says so with the core's own message, and no copy
is written. Saving the fit into the game is KIT-34; dragging the gun and its markers is KIT-35.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

import bpy

from ..core import hooks as hooks_module
from ..core import profiles as profiles_module
from ..core import settings as settings_module
from . import fit_drag

NAME = "Show walking / reloading"
SECTION = "Fit in hands"
BL_IDNAME = "kittens.fit_motion"
HOOK = "fit_motion"
GUN_PROPERTY = "kittens_fit_gun"  # the Gun list of tools/fit_pick.py; both tools share this scene property
PICK_GUN = "(pick a gun)"
NO_GUN = "(no gun)"
CLIPS = ("walking", "reloading")  # the motion the button asks for
STAGE_COPY = "fit.blend"  # name of the fit copy in the hook's temp folder
PICTURES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".exr")  # what counts as a picture the user can look at
HOW_TO = (
    "Pick a gun above and move it into place, then click: Kittens shows the person walking and reloading with your "
    "fit. Nothing is saved and your stage stays as it is."
)


class FitMotionError(Exception):
    """The fit cannot be shown in motion; the message says what is missing or wrong."""


@dataclass
class MotionView:
    """What one motion preview did: the fit copy the hook read, its pictures and whether they were opened."""

    stage: Path
    out_dir: Path
    pictures: tuple
    message: str
    opened: bool


def active_setup():
    """Return ``(profile, settings, problem)`` for the active project; a missing or broken setup gives a reason.

    The same lookup as the "Show on person" tool, written out here so a tool file stays a plug-in that needs no
    other tool.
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


# --- the gun the fit belongs to -----------------------------------------------------------------------------------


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
    """Return ``(name, object, problem)``: the gun whose fit the button shows, or why there is none.

    The Gun list decides when it has a value. Without one (a stage opened from disk, or a profile without guns in
    its catalog) the stage's only visible gun is used, so the button works after a restart too. Several visible guns
    need the list, and a file that is no fitting stage is named as such.
    """
    scene = scene if scene is not None else bpy.context.scene
    chosen = getattr(scene, GUN_PROPERTY, "") if hasattr(scene, GUN_PROPERTY) else ""
    if chosen and chosen not in (PICK_GUN, NO_GUN):
        gun = stage_gun(scene, chosen)
        if gun is not None:
            return chosen, gun, ""
        return "", None, f"'{chosen}' is not a gun of this file. Open a gun with Show on person first."
    stage = stage_guns(scene)
    guns = [gun for gun in stage if _visible(gun)]
    if len(guns) == 1:
        return stage_gun_name(guns[0]), guns[0], ""
    if not stage:
        return "", None, "This file is no fitting stage. Open a gun with Show on person first."
    if not guns:
        return "", None, "All guns of this stage are hidden. Show one with Show on person first."
    return "", None, "This stage has several guns. Pick one in the Gun list first."


def _visible(obj) -> bool:
    """Whether ``obj`` shows in the viewport (hidden objects are the ones the stage keeps out of the way)."""
    try:
        return not obj.hide_get() and not obj.hide_viewport
    except RuntimeError:  # not in a view layer (e.g. a library object): the flag is all there is
        return not obj.hide_viewport


# --- the preview --------------------------------------------------------------------------------------------------


def save_fit_copy(out_dir) -> Path:
    """Write the current file, unsaved changes included, as a ``.blend`` copy into ``out_dir`` and return its path.

    ``copy=True`` leaves the open file as it is, so the user's stage file and the game stay untouched; the copy is
    what the hook reads, so a gun moved but not saved is in it. The hands that Drag into place makes follow the markers
    are **let go** in the copy (:func:`kittens.tools.fit_drag.hands_let_go`): the game's script takes the fit from where
    the gun sits against the holding fist, so the fist must stay where the stage's pose has it, as Save into game reads
    it (KIT-66). The open stage keeps its hands following.
    """
    copy = Path(out_dir) / STAGE_COPY
    copy.parent.mkdir(parents=True, exist_ok=True)
    with fit_drag.hands_let_go(bpy.context.scene):
        result = bpy.ops.wm.save_as_mainfile(filepath=str(copy), copy=True, compress=True)
    if "FINISHED" not in (result or {}) or not copy.is_file():
        raise FitMotionError(f"Blender cannot write the fit copy {copy}.")
    return copy


def show_fit(gun_name, profile, settings, *, out_dir=None, clips=CLIPS, opener=None) -> MotionView:
    """Show the current fit of ``gun_name`` in motion through the profile's ``fit_motion`` hook.

    The hook gets the gun's name as its target, a copy of the current file (``stage``) and the motion (``clips``);
    everything it writes lands in a temp folder (``out_dir``, or a new one). Raises :class:`FitMotionError` with the
    hook's own message when the profile cannot show a motion or the hook fails. Nothing is written into the game: the
    copy is the only file this function makes. ``opener`` replaces :func:`open_picture` (the tests pass a recorder).
    """
    out = Path(out_dir) if out_dir is not None else Path(tempfile.mkdtemp(prefix="kittens_fit_motion_"))
    out.mkdir(parents=True, exist_ok=True)
    if not hooks_module.supported(profile, HOOK):
        # Ask the core for its message, so a profile without the hook says why in the core's own words.
        raise FitMotionError(hooks_module.fit_motion(profile, [gun_name], settings=settings, out_dir=out).message)
    stage = save_fit_copy(out)
    result = hooks_module.fit_motion(
        profile, [gun_name], settings=settings, out_dir=out, stage=stage, clips=list(clips)
    )
    if not result.ok:
        raise FitMotionError(result.message)
    pictures = tuple(
        path for path in result.outputs if Path(path).suffix.lower() in PICTURES and Path(path).is_file()
    )
    return MotionView(stage, out, pictures, result.message, show_pictures(pictures, opener))


def show_pictures(pictures, opener=None) -> bool:
    """Open the result where the user sees it: the picture itself, or its folder when the hook made several."""
    pictures = list(pictures)
    if not pictures:
        return False
    target = pictures[0] if len(pictures) == 1 else Path(pictures[0]).parent
    return (opener or open_picture)(target)


def open_picture(path) -> bool:
    """Open ``path`` with the computer's own viewer; False in a background Blender or when nothing can open it."""
    if bpy.app.background:
        return False
    try:
        return "FINISHED" in (bpy.ops.wm.path_open(filepath=str(path)) or {})
    except RuntimeError:
        return False


class KITTENS_OT_fit_motion(bpy.types.Operator):
    """Show the current fit on the person walking and reloading"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Show the person walking and reloading with the gun fit as it is now"
    bl_options = {"REGISTER"}

    def execute(self, context):
        profile, settings, problem = active_setup()
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}
        gun_name, _gun, problem = current_gun(context.scene)
        if problem:
            self.report({"WARNING"}, problem)
            return {"CANCELLED"}
        try:
            view = show_fit(gun_name, profile, settings)
        except FitMotionError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        count = len(view.pictures)
        message = f"'{gun_name}' walking and reloading: {count} picture(s) in {view.out_dir}."
        if count and not view.opened:
            message += " Open that folder to see them."
        self.report({"INFO"}, message)
        return {"FINISHED"}


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_fit_motion,
    "how_to": HOW_TO,
}
