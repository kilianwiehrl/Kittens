# SPDX-License-Identifier: GPL-2.0-or-later
"""The game's animation clips on the person (KIT-80): list them, play one, go back to the rest pose.

A profile names where its game keeps the clips with the key ``clips``::

    "clips": {"files": "game/modules/shooter/models/soldier/*.fbx", "skip": ["ybot"]}

``files`` is a pattern relative to the game project (``*`` and ``?`` as in a folder search); every ``.fbx``,
``.glb`` or ``.gltf`` it matches is a clip named after its file (``run.fbx`` -> "run"). ``skip`` lists file names
that match but are no clip (St. Operators keeps its ``ybot.fbx`` model beside the clips). A profile without the key
lists no clips and says :data:`NO_CLIPS`.

:func:`play` puts one clip on the person: it imports the clip's file, **retargets** its motion onto the person's
skeleton and removes everything the import brought in again. The clip's skeleton and the person's are both
Mixamo skeletons (``mixamorig:*``) in a T-pose, but their bones point and roll differently and the clip is a
hundred times smaller, so copying a bone's turn as it is would twist the person. Each bone instead turns **by as
much as the clip's bone turns away from its own rest pose**, in world space, and the hips move up and down by the
clip's hips (scaled to the person's height; not forwards or sideways, so a running person stays in view). The
result is a new action ("Kittens clip: run") on the person, so Blender's timeline plays it and any single frame can
be shown. The scene's frame range is set to the clip's.

:func:`rest` takes the clip off again: it removes that action, gives the person back the action it had before
(its own actions are never changed; while the clip plays, the own action has a fake user so a save keeps it), puts
every bone back into the rest pose and restores the scene's frame range, frame and frame rate. The person's rest
pose (its bones) is never touched. What was there before is kept on the armature (``kittens_clip_state``, JSON), so
it is restored even after the file was saved and opened again.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion, Vector

PROFILE_KEY = "clips"
FILE_TYPES = (".fbx", ".glb", ".gltf")
NO_CLIPS = "No clips in this profile."
ACTION_PREFIX = "Kittens clip: "
STATE_PROP = "kittens_clip_state"  # on the person's armature: what to restore, as JSON
HIPS_BONE = "mixamorig:Hips"
BONE_PREFIX = "mixamorig:"
# Data a clip import may bring along; whatever is new after the import is removed again.
IMPORTED_DATA = ("objects", "armatures", "meshes", "materials", "images", "textures", "actions", "collections")


class ClipsError(Exception):
    """A clip cannot be listed or played; the message says why."""


@dataclass(frozen=True)
class Clip:
    """One clip of the game: its name (the file name without extension) and its file."""

    name: str
    path: Path


def source_of(profile) -> tuple[str, list[str]]:
    """Return the profile's ``(files pattern, skipped names)``; ``("", [])`` when it names no clips.

    A broken ``clips`` key raises :class:`ClipsError` that names the profile and what is wrong.
    """
    extra = getattr(profile, "extra", None) or {}
    if PROFILE_KEY not in extra:
        return "", []
    name = getattr(profile, "name", "?")
    value = extra[PROFILE_KEY]
    if not isinstance(value, dict):
        raise ClipsError(f"Profile '{name}': 'clips' must be an object like {{\"files\": \"<folder>/*.fbx\"}}")
    files = value.get("files")
    if not isinstance(files, str) or not files.strip():
        raise ClipsError(f"Profile '{name}': 'clips.files' must be non-empty text, e.g. \"<folder>/*.fbx\"")
    files = files.strip().replace("\\", "/")
    if ":" in files or files.startswith("/") or ".." in files.split("/"):
        raise ClipsError(f"Profile '{name}': 'clips.files' must be relative to the game project, not '{files}'")
    skip = value.get("skip", [])
    if not isinstance(skip, list) or not all(isinstance(item, str) and item.strip() for item in skip):
        raise ClipsError(f"Profile '{name}': 'clips.skip' must be a list of file names")
    return files, [item.strip() for item in skip]


def list_clips(profile, game_project) -> tuple[list[Clip], str]:
    """Return ``(clips, message)``: the profile's clips in the game project, sorted by name.

    The message says why the list is empty (no ``clips`` key: :data:`NO_CLIPS`; no game project; no file found) and
    is empty when clips were found. A broken key gives its :class:`ClipsError` text, never an exception.
    """
    try:
        pattern, skip = source_of(profile)
    except ClipsError as error:
        return [], str(error)
    if not pattern:
        return [], NO_CLIPS
    if game_project is None or not Path(game_project).is_dir():
        return [], 'No game project: set "game_project" in modeler.local.json to see its clips.'
    skipped = {name.casefold() for name in skip}
    clips = {}
    for path in Path(game_project).glob(pattern):
        if not path.is_file() or path.suffix.lower() not in FILE_TYPES:
            continue
        if path.stem.casefold() in skipped or path.name.casefold() in skipped:
            continue
        clips.setdefault(path.stem, Clip(path.stem, path))
    if not clips:
        return [], f"No clip files match '{pattern}' in the game project."
    return [clips[name] for name in sorted(clips, key=str.casefold)], ""


def find_clip(clips: list[Clip], name: str) -> Clip | None:
    """The clip called ``name`` (case does not matter), or None."""
    return next((clip for clip in clips if clip.name.casefold() == name.casefold()), None)


def playing(rig) -> str:
    """The name of the clip on ``rig`` now, or "" when it shows none."""
    return _state(rig).get("clip", "") if rig is not None else ""


@dataclass
class Played:
    """What :func:`play` did: the clip, the new action, its first and last frame, the bones it moves."""

    clip: str
    action: bpy.types.Action
    frame_start: int
    frame_end: int
    bones: list[str]


def play(rig, clip: Clip, scene=None) -> Played:
    """Put ``clip`` on the person's armature ``rig`` and go to its first frame.

    A clip already on the person is replaced (what was there before the first clip is still what :func:`rest`
    restores). Raises :class:`ClipsError` when the file cannot be read, holds no armature with motion, or shares no
    bone with the person. Nothing of the clip's file stays in the open file but the new action.
    """
    scene = scene if scene is not None else bpy.context.scene
    if rig is None or rig.type != "ARMATURE":
        raise ClipsError("No person: there is no armature to play the clip on.")
    if not Path(clip.path).is_file():
        raise ClipsError(f"Clip '{clip.name}': {clip.path} does not exist.")
    state = _state(rig) or _remember(rig, scene)
    fps = scene.render.fps, scene.render.fps_base
    try:
        source, cleanup = _import(clip, scene)  # the person is not touched until the clip is read
        try:
            frames, keys, bones = _retarget(rig, source)
        finally:
            cleanup()
        if not bones:
            raise ClipsError(
                f"Clip '{clip.name}' moves no bone the person has (the person's bones are {BONE_PREFIX}*)."
            )
    except ClipsError:
        scene.render.fps, scene.render.fps_base = fps  # an import may set the file's frame rate
        raise

    _remove_clip_action(rig)
    own = bpy.data.actions.get(state.get("action", "")) if state.get("action") else None
    if own is not None and "fake_user" not in state:
        state["fake_user"] = own.use_fake_user
        own.use_fake_user = True  # unassigned while the clip plays; a save must not drop it
    action = _write_action(rig, clip.name, frames, keys)
    state["clip"] = clip.name
    rig[STATE_PROP] = json.dumps(state)
    scene.frame_start, scene.frame_end = frames[0], max(frames[-1], frames[0] + 1)
    scene.frame_set(frames[0])
    return Played(clip.name, action, frames[0], frames[-1], bones)


def step(scene, frames: int) -> int:
    """Go ``frames`` forwards (negative: back) within the scene's frame range, wrapping at its ends."""
    start, end = scene.frame_start, scene.frame_end
    length = end - start + 1
    frame = start + (scene.frame_current - start + frames) % length
    scene.frame_set(frame)
    return frame


def rest(rig, scene=None) -> bool:
    """Take the clip off ``rig`` and put the person back into its rest pose; return True when a clip was on.

    The person gets back the action it had before (or none), its bones' rotation, place and size go back to rest,
    and the scene gets back its frame range, frame and frame rate. Without a clip only the bones go back to rest.
    """
    scene = scene if scene is not None else bpy.context.scene
    if rig is None:
        return False
    state = _state(rig)
    if state:
        _remove_clip_action(rig)
        _restore_action(rig, state)
        scene.frame_start = state.get("frame_start", scene.frame_start)
        scene.frame_end = state.get("frame_end", scene.frame_end)
        scene.render.fps = state.get("fps", scene.render.fps)
        scene.render.fps_base = state.get("fps_base", scene.render.fps_base)
        del rig[STATE_PROP]
    for bone in rig.pose.bones:
        bone.location = (0.0, 0.0, 0.0)
        bone.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        bone.rotation_euler = (0.0, 0.0, 0.0)
        bone.rotation_axis_angle = (0.0, 0.0, 1.0, 0.0)
        bone.scale = (1.0, 1.0, 1.0)
    if state:
        scene.frame_set(state.get("frame_current", scene.frame_current))
    else:
        scene.frame_set(scene.frame_current)
    return bool(state)


# --- what was there before ---------------------------------------------------------------------------------------


def _state(rig) -> dict:
    text = rig.get(STATE_PROP) if rig is not None else None
    if not text:
        return {}
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _remember(rig, scene) -> dict:
    """What :func:`rest` gives back: the person's action and slot, the scene's frame range, frame and frame rate."""
    data = rig.animation_data
    action = data.action if data is not None else None
    slot = getattr(data, "action_slot", None) if data is not None else None
    return {
        "action": action.name if action is not None else "",
        "slot": slot.identifier if slot is not None else "",
        "frame_start": scene.frame_start,
        "frame_end": scene.frame_end,
        "frame_current": scene.frame_current,
        "fps": scene.render.fps,
        "fps_base": scene.render.fps_base,
    }


def _restore_action(rig, state: dict) -> None:
    name = state.get("action", "")
    data = rig.animation_data
    if not name:
        if data is not None:
            data.action = None
        return
    action = bpy.data.actions.get(name)
    if action is None:
        return  # the person's own action was deleted meanwhile; nothing to give back
    if "fake_user" in state:
        action.use_fake_user = state["fake_user"]
    data = data if data is not None else rig.animation_data_create()
    data.action = action
    identifier = state.get("slot", "")
    slot = next((slot for slot in getattr(action, "slots", ()) if slot.identifier == identifier), None)
    if slot is not None:
        data.action_slot = slot


def _remove_clip_action(rig) -> None:
    data = rig.animation_data
    action = data.action if data is not None else None
    if action is not None and action.name.startswith(ACTION_PREFIX):
        data.action = None
        if action.users == 0:
            bpy.data.actions.remove(action)


# --- reading the clip ----------------------------------------------------------------------------------------------


def _import(clip: Clip, scene):
    """Import the clip's file; return its armature and a function that removes everything the import added."""
    before = {kind: set(getattr(bpy.data, kind)) for kind in IMPORTED_DATA}
    view_layer = bpy.context.view_layer
    active = view_layer.objects.active
    selected = [obj for obj in view_layer.objects if obj.select_get()]
    if active is not None and active.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    path = str(clip.path)
    try:
        if Path(path).suffix.lower() == ".fbx":
            result = bpy.ops.import_scene.fbx(filepath=path, automatic_bone_orientation=False)
        else:
            result = bpy.ops.import_scene.gltf(filepath=path)
    except RuntimeError as error:
        result = {"CANCELLED"}
        reason = str(error).strip()
    else:
        reason = ""

    def cleanup():
        for kind in IMPORTED_DATA:
            collection = getattr(bpy.data, kind)
            for item in [item for item in collection if item not in before[kind]]:
                if kind == "actions" and item.name.startswith(ACTION_PREFIX):
                    continue
                try:
                    collection.remove(item)
                except (ReferenceError, RuntimeError):
                    pass  # already gone with its owner
        for obj in view_layer.objects:
            obj.select_set(obj in selected)
        view_layer.objects.active = active

    if "FINISHED" not in result:
        cleanup()
        raise ClipsError(f"Clip '{clip.name}': Blender cannot read {path}{': ' + reason if reason else ''}.")
    armatures = [
        obj
        for obj in bpy.data.objects
        if obj not in before["objects"] and obj.type == "ARMATURE" and _clip_action(obj) is not None
    ]
    if not armatures:
        cleanup()
        raise ClipsError(f"Clip '{clip.name}': {path} holds no armature with motion.")
    return armatures[0], cleanup


def _clip_action(obj):
    data = obj.animation_data
    return data.action if data is not None else None


def _channels(obj):
    """The clip's F-curves, keyed by ``(data path, index)``."""
    action = _clip_action(obj)
    curves = None
    try:
        from bpy_extras import anim_utils

        bag = anim_utils.action_get_channelbag_for_slot(action, obj.animation_data.action_slot)
        curves = bag.fcurves if bag is not None else None
    except (ImportError, AttributeError):
        curves = None
    if curves is None:
        curves = getattr(action, "fcurves", ())  # actions before slots
    return {(curve.data_path, curve.array_index): curve for curve in curves}


def _frame_range(obj) -> list[int]:
    start, end = _clip_action(obj).frame_range
    start, end = int(round(start)), int(round(end))
    return list(range(start, max(end, start) + 1))


def _basis(bone, channels, frame) -> Matrix:
    """The clip bone's own (local) transform at ``frame``, read from its F-curves."""
    path = f'pose.bones["{bpy.utils.escape_identifier(bone.name)}"]'

    def values(prop, defaults):
        return [
            channels[(f"{path}.{prop}", index)].evaluate(frame) if (f"{path}.{prop}", index) in channels else default
            for index, default in enumerate(defaults)
        ]

    location = Vector(values("location", bone.location[:]))
    if bone.rotation_mode == "QUATERNION":
        rotation = Quaternion(values("rotation_quaternion", bone.rotation_quaternion[:])).normalized()
    elif bone.rotation_mode == "AXIS_ANGLE":
        angle, *axis = values("rotation_axis_angle", bone.rotation_axis_angle[:])
        rotation = Quaternion(Vector(axis), angle)
    else:
        euler = bone.rotation_euler.copy()
        euler[:] = values("rotation_euler", bone.rotation_euler[:])
        rotation = euler.to_quaternion()
    scale = Vector(values("scale", bone.scale[:]))
    return Matrix.LocRotScale(location, rotation, scale)


def _walk(bones):
    """Every bone of a skeleton, parents before their children."""
    order = []

    def visit(bone):
        order.append(bone)
        for child in bone.children:
            visit(child)

    for bone in bones:
        if bone.parent is None:
            visit(bone)
    return order


def _rotation(matrix: Matrix) -> Quaternion:
    return matrix.to_3x3().normalized().to_quaternion()


# --- putting it on the person ------------------------------------------------------------------------------------


def _retarget(rig, source):
    """Return ``(frames, keys, bones)``: per person bone, its local transform at each frame of the clip.

    ``keys`` maps a person bone's name to a list of local matrices (one per frame); ``bones`` lists the person's
    bones the clip moves (those it has too).
    """
    channels = _channels(source)
    frames = _frame_range(source)
    clip_bones = _walk(source.data.bones)
    clip_world = source.matrix_world
    clip_rest_world = {bone.name: _rotation(clip_world @ bone.matrix_local) for bone in clip_bones}
    rig_world = rig.matrix_world
    rig_turn = _rotation(rig_world)
    person_bones = _walk(rig.data.bones)
    moved = [bone.name for bone in person_bones if bone.name in clip_rest_world]

    hips_clip = source.data.bones.get(HIPS_BONE)
    hips_person = rig.data.bones.get(HIPS_BONE)
    height = 0.0
    if hips_clip is not None and hips_person is not None:
        clip_height = (clip_world @ hips_clip.head_local).z - clip_world.translation.z
        person_height = (rig_world @ hips_person.head_local).z - rig_world.translation.z
        height = person_height / clip_height if abs(clip_height) > 1e-6 else 0.0
    up = rig_world.inverted().to_3x3() @ Vector((0.0, 0.0, 1.0))  # world "up" in the person's armature space

    keys = {name: [] for name in moved}
    for frame in frames:
        clip_pose = {}
        for bone in clip_bones:
            local = bone.matrix_local
            if bone.parent is not None:
                local = bone.parent.matrix_local.inverted() @ bone.matrix_local
            parent = clip_pose.get(bone.parent.name) if bone.parent is not None else Matrix.Identity(4)
            clip_pose[bone.name] = parent @ local @ _basis(source.pose.bones[bone.name], channels, frame)
        person_pose = {}
        for bone in person_bones:
            if bone.parent is None:
                rest_place = bone.matrix_local.copy()
            else:
                rest_place = person_pose[bone.parent.name] @ (bone.parent.matrix_local.inverted() @ bone.matrix_local)
            if bone.name not in clip_rest_world:
                person_pose[bone.name] = rest_place
                continue
            # The clip bone's turn away from its rest pose, in world space, applied to the person's bone.
            turn = _rotation(clip_world @ clip_pose[bone.name]) @ clip_rest_world[bone.name].inverted()
            rest_turn = _rotation(rig_world @ bone.matrix_local)
            target = rig_turn.inverted() @ turn @ rest_turn
            place = rest_place.translation.copy()
            if bone.name == HIPS_BONE and height:
                clip_rest = (clip_world @ source.data.bones[HIPS_BONE].head_local).z
                clip_now = (clip_world @ clip_pose[HIPS_BONE].translation).z
                place += up * ((clip_now - clip_rest) * height)
            pose = Matrix.LocRotScale(place, target, rest_place.to_scale())
            person_pose[bone.name] = pose
            keys[bone.name].append(rest_place.inverted() @ pose)
    return frames, keys, moved


def _write_action(rig, clip_name: str, frames: list[int], keys: dict) -> bpy.types.Action:
    """Make the action "Kittens clip: <name>" from ``keys`` and give it to the person."""
    action = bpy.data.actions.new(ACTION_PREFIX + clip_name)
    data = rig.animation_data if rig.animation_data is not None else rig.animation_data_create()
    data.action = action
    curves = _new_curves(rig, action)
    for name, matrices in keys.items():
        bone = rig.pose.bones[name]
        path = f'pose.bones["{bpy.utils.escape_identifier(name)}"]'
        mode = bone.rotation_mode
        rows = {"location": [], "rotation": []}
        previous = None
        for matrix in matrices:
            location, rotation, _scale = matrix.decompose()
            rows["location"].append(location[:])
            if mode == "QUATERNION":
                if previous is not None and previous.dot(rotation) < 0:
                    rotation = -rotation  # the short way round, so frames in between do not spin
                previous = rotation
                rows["rotation"].append(rotation[:])
            elif mode == "AXIS_ANGLE":
                axis, angle = rotation.to_axis_angle()
                rows["rotation"].append((angle, *axis))
            else:
                euler = rotation.to_euler(mode, previous) if previous is not None else rotation.to_euler(mode)
                previous = euler
                rows["rotation"].append(euler[:])
        rotation_path = {"QUATERNION": "rotation_quaternion", "AXIS_ANGLE": "rotation_axis_angle"}.get(
            mode, "rotation_euler"
        )
        props = [(rotation_path, rows["rotation"])]
        if name == HIPS_BONE:
            props.append(("location", rows["location"]))
        for prop, values in props:
            for index in range(len(values[0])):
                curve = curves.new(f"{path}.{prop}", index=index, group_name=name)
                curve.keyframe_points.add(len(frames))
                flat = [number for frame, value in zip(frames, values) for number in (frame, value[index])]
                curve.keyframe_points.foreach_set("co", flat)
                for point in curve.keyframe_points:
                    point.interpolation = "LINEAR"
                curve.update()
    return action


def _new_curves(rig, action):
    """The F-curve collection of ``action`` for the person (a slot of its own in Blender's slotted actions)."""
    slots = getattr(action, "slots", None)
    if slots is None:
        return action.fcurves  # actions before slots
    from bpy_extras import anim_utils

    slot = rig.animation_data.action_slot
    if slot is None:
        slot = slots.new(id_type="OBJECT", name=rig.name)
        rig.animation_data.action_slot = slot
    return anim_utils.action_ensure_channelbag_for_slot(action, slot).fcurves
