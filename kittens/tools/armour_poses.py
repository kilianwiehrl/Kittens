# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Poses" (KIT-80): play the game's motions on the person, to see an armour piece move with it.

The panel's **Poses** box lists the clips the profile names (key ``clips``, see ``core/clips.py``) – for
St. Operators run, aim, reload and the rest of its soldier clips – as one button each:

- **a clip's button** puts that motion on the person in the open file and plays it in the 3D view;
- **One frame back / forwards** step through it (playing stops), **Play / Pause** starts and stops it again;
- **Back to rest pose** takes the clip off: the person stands in its rest pose again, and its own actions and its
  skeleton are as they were.

A profile without clips says "No clips in this profile."; a file without a person says so too. Each click is one
undo step (Ctrl+Z).
"""

from __future__ import annotations

import textwrap

import bpy

from ..core import clips as clips_module
from ..core import people as people_module
from ..core import profiles as profiles_module
from ..core import settings as settings_module

NAME = "Back to rest pose"
SECTION = "Poses"
BL_IDNAME = "kittens.armour_poses_rest"
PLAY_ID = "kittens.armour_poses_play"
STEP_ID = "kittens.armour_poses_step"
TOGGLE_ID = "kittens.armour_poses_toggle"
TEXT_WIDTH = 30  # characters per line in the sidebar (its narrow width)
HOW_TO = (
    "Click a motion: the person plays it, so you see the armour move. Use the arrows for single frames. "
    "Back to rest pose takes the motion off again."
)


def active_clips() -> tuple[list[clips_module.Clip], str]:
    """``(clips, message)`` for the active profile and game project; the message says why there are none."""
    try:
        settings = settings_module.load()
    except settings_module.SettingsError as error:
        return [], str(error)
    try:
        profile = profiles_module.load_active(settings, required=False)
    except profiles_module.ProfileError as error:
        return [], str(error)
    if profile is None:
        return [], 'No profile is active: set "game_project" and "profile" in modeler.local.json.'
    return clips_module.list_clips(profile, settings.game_project_path)


def person_rig() -> tuple[object, str]:
    """``(armature, problem)`` of the person in the open file; ``problem`` says why there is none."""
    person, problem = people_module.find_person()
    if person is None:
        return None, problem
    return person.armature, ""


def draw_armour_poses(layout) -> None:
    """Draw the clip buttons and the frame buttons (``TOOL["draw"]``, called by the panel)."""
    clips, message = active_clips()
    if message:
        _labels(layout, message, "INFO")
        return
    rig, problem = person_rig()
    if problem:
        _labels(layout, problem, "INFO")
    now = clips_module.playing(rig)
    # Only column / label / operator: the panel's other tests draw every box into a small stand-in layout.
    column = layout.column(align=True)
    for clip in clips:
        _set(column.operator(PLAY_ID, text=clip.name, depress=clip.name == now), clip=clip.name)
    if now:
        scene = bpy.context.scene
        _labels(layout, f"Playing '{now}', frame {scene.frame_current} of {scene.frame_start}–{scene.frame_end}.")
        column = layout.column(align=True)
        _set(column.operator(STEP_ID, text="One frame back", icon="FRAME_PREV"), frames=-1)
        column.operator(TOGGLE_ID, text="Play / Pause", icon="PLAY")
        _set(column.operator(STEP_ID, text="One frame forwards", icon="FRAME_NEXT"), frames=1)


def _set(button, **values) -> None:
    """Set a drawn button's operator properties (a stand-in layout may give no button back)."""
    for name, value in values.items():
        if button is not None:
            setattr(button, name, value)


def _stop_playing(context) -> None:
    screen = getattr(context, "screen", None)
    if screen is not None and screen.is_animation_playing:
        bpy.ops.screen.animation_cancel(restore_frame=False)


class KITTENS_OT_armour_poses_play(bpy.types.Operator):
    """Play one of the game's motions on the person"""

    bl_idname = PLAY_ID
    bl_label = "Play motion"
    bl_description = "Put this motion of the game on the person and play it"
    bl_options = {"REGISTER", "UNDO"}

    clip: bpy.props.StringProperty(name="Clip", description="Name of the clip to play")

    def execute(self, context):
        clips, message = active_clips()
        if message:
            self.report({"WARNING"}, message)
            return {"CANCELLED"}
        clip = clips_module.find_clip(clips, self.clip)
        if clip is None:
            self.report({"WARNING"}, f"No clip '{self.clip}' in this profile.")
            return {"CANCELLED"}
        rig, problem = person_rig()
        if problem:
            self.report({"WARNING"}, problem)
            return {"CANCELLED"}
        _stop_playing(context)
        try:
            played = clips_module.play(rig, clip, context.scene)
        except clips_module.ClipsError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        screen = getattr(context, "screen", None)
        if screen is not None and not screen.is_animation_playing:
            bpy.ops.screen.animation_play()
        self.report(
            {"INFO"},
            f"'{played.clip}' on {rig.name}: frames {played.frame_start}–{played.frame_end}, "
            f"{len(played.bones)} bones move.",
        )
        return {"FINISHED"}


class KITTENS_OT_armour_poses_step(bpy.types.Operator):
    """Go one frame back or forwards in the motion"""

    bl_idname = STEP_ID
    bl_label = "Step one frame"
    bl_description = "Stop playing and show the motion one frame back or forwards"
    bl_options = {"REGISTER", "UNDO"}

    frames: bpy.props.IntProperty(name="Frames", default=1)

    def execute(self, context):
        _stop_playing(context)
        frame = clips_module.step(context.scene, self.frames)
        self.report({"INFO"}, f"Frame {frame}.")
        return {"FINISHED"}


class KITTENS_OT_armour_poses_toggle(bpy.types.Operator):
    """Start or stop playing the motion"""

    bl_idname = TOGGLE_ID
    bl_label = "Play / Pause"
    bl_description = "Start or stop playing the motion in the 3D view"

    @classmethod
    def poll(cls, context):
        return getattr(context, "screen", None) is not None

    def execute(self, context):
        if context.screen.is_animation_playing:
            bpy.ops.screen.animation_cancel(restore_frame=False)
        else:
            bpy.ops.screen.animation_play()
        return {"FINISHED"}


class KITTENS_OT_armour_poses_rest(bpy.types.Operator):
    """Take the motion off and put the person back into its rest pose"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Take the motion off the person: rest pose, its own actions and frame range as before"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        rig, problem = person_rig()
        if problem:
            self.report({"WARNING"}, problem)
            return {"CANCELLED"}
        _stop_playing(context)
        had_clip = clips_module.rest(rig, context.scene)
        self.report({"INFO"}, f"{rig.name} is in its rest pose{' again' if had_clip else ''}.")
        return {"FINISHED"}


EXTRA_CLASSES = (KITTENS_OT_armour_poses_play, KITTENS_OT_armour_poses_step, KITTENS_OT_armour_poses_toggle)

TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_armour_poses_rest,
    "how_to": HOW_TO,
    "draw": draw_armour_poses,
}


def register():
    """Register the clip, step and play buttons (the registry registers Back to rest pose)."""
    for cls in EXTRA_CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    """Remove the clip, step and play buttons again."""
    for cls in reversed(EXTRA_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except (RuntimeError, ValueError):
            pass  # already gone


def _labels(layout, text: str, icon: str = "NONE") -> None:
    """Draw ``text`` as one label per wrapped line (one long label would be cut off in the panel)."""
    for line in textwrap.wrap(text, width=TEXT_WIDTH) or [text]:
        layout.label(text=line, icon=icon)
        icon = "NONE"  # the icon marks the first line only
