# SPDX-License-Identifier: GPL-2.0-or-later
"""Measure a model and turn two measurements into report rows (KIT-19).

The model check opens every model of the active profile, saves it into a temp folder and compares the saved
``.blend`` and ``.glb`` with the original. This module measures a model and compares two measurements;
``run_check.py`` opens and saves, ``check.ps1`` starts Blender.

The measurement follows what the save writes: visible objects only (the glTF export uses visible objects only),
modifiers applied, every armature in its **rest pose** (an imported glTF may otherwise sit in an animation's
first frame), and only geometry the glTF exporter keeps. glTF splits vertices at normal/UV seams and drops loose
vertices, so a raw vertex count does not survive the ``.glb`` round trip; :attr:`Measurement.surface_vertices`
counts the distinct vertex positions used by faces instead. It is compared with a small tolerance, while
triangles, materials, markers, bones and animations are exact.

Rows are the check's report list: ``(model, check, expected, found)`` plus ``passed``. ``check`` names the
artifact and the measured thing, for example ``saved glb.size`` or ``game.markers``. ``base.*`` rows compare a
model that has no source of its own with the base model it was exported from.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

import bpy

SIZE_TOLERANCE = 0.001  # metres per axis; export/import float32 noise is far below 1 mm
VERTEX_TOLERANCE = 0.002  # 0.2 % of the expected surface vertices, at least 2
POSITION_DIGITS = 4  # 0.1 mm; welds the copies glTF makes at normal/UV seams
_BONE_PATH = re.compile(r'pose\.bones\["([^"]+)"\]')  # an F-curve target in a pose


@dataclass(frozen=True)
class Measurement:
    """What the check compares: the shape and content of the file that is open now."""

    vertices: int  # all evaluated vertices, including loose ones
    surface_vertices: int  # distinct vertex positions used by at least one face
    triangles: int
    size: tuple[float, float, float] | None  # world-space bounds of the surface, in metres
    materials: tuple[str, ...]
    markers: tuple[str, ...]  # visible empties
    bones: tuple[str, ...]
    animation_bones: tuple[str, ...]  # bones the exported animations key
    actions: int  # every action in the file
    animations: int  # actions the glTF exporter writes (keys plus an object or shape-key target)


@dataclass(frozen=True)
class CheckResult:
    """One line of the model check report."""

    model: str
    check: str
    expected: str
    found: str
    passed: bool


@dataclass(frozen=True)
class SavedModel:
    """A model copy the save wrote; the Godot step (KIT-21) imports its ``.glb``."""

    model: str
    glb_path: Path


def measure() -> Measurement:
    """Measure the current file in its rest pose, leaving the file as it was.

    Only visible objects count (the glTF export uses visible objects only): visible meshes contribute geometry,
    visible empties markers and visible armatures bones. Modifiers are evaluated and armatures are switched to
    their rest pose while measuring. The pose is restored afterwards, so the caller can save the file unchanged.
    """
    scene = bpy.context.scene
    armatures = [obj for obj in scene.objects if obj.type == "ARMATURE"]
    switched = [obj for obj in armatures if obj.data.pose_position != "REST"]
    for obj in switched:
        obj.data.pose_position = "REST"
    if switched:
        bpy.context.view_layer.update()
    try:
        return _measure_scene(scene)
    finally:
        for obj in switched:
            obj.data.pose_position = "POSE"
        if switched:
            bpy.context.view_layer.update()


def compare_game(model: str, original: Measurement, game: Measurement) -> list[CheckResult]:
    """Rows for the game's ``.glb`` against the opened original (normally its ``.blend`` source).

    Only what a baked or optimized game artifact must keep is compared: the bounds, the markers and the bones.
    St. Operators' gun build joins the source's parts and bakes their materials into one texture, so the game's
    vertices, triangles and materials may legitimately differ from the editable source; the saved-copy comparison
    below checks those exactly on the source itself. Animations are left out for the same reason: character clips
    live in separate ``.glb`` files, so a base model's game file may have none while its source has all of them.
    The blind spot is deliberate: a game artifact with the same bounds, markers and bones but wrong baked
    materials or topology passes; this row set is for a stale or accidentally scaled copy, not a source diff.
    """
    return [
        _size_row(model, "game", original.size, game.size),
        _names_row(model, "game", "markers", original.markers, game.markers),
        _names_row(model, "game", "bones", original.bones, game.bones),
    ]


def compare_base(model: str, base: Measurement, clip: Measurement) -> list[CheckResult]:
    """Rows for a model without a source of its own: it must agree with its base model's source.

    St. Operators' monster clips are exported from their base model's ``.blend``: a clip carries the base armature
    and one of its actions but no mesh, so it has no bounds to compare and the same empty marker list as its base.
    What an animation-only export can get wrong is the rig and the bones its animation drives, so the clip is
    compared with the base source instead of only with its own copy: a clip built from a different rig, or one whose
    animation no longer keys it, fails even though nothing inside the clip's file changed. The base's actions count
    together and the glTF exporter samples every bone of the armature, so a clip normally keys more bones than the
    base's actions do; it must key at least them. Which bones are driven is compared, not the motion itself: a clip
    whose motion was swapped for another one of the same rig passes.
    """
    return [
        _bone_row(model, "base.bones", base.bones, clip.bones),
        _bone_row(model, "base.animation bones", base.animation_bones, clip.animation_bones, subset=True),
    ]


def compare_saved_blend(model: str, original: Measurement, saved: Measurement) -> list[CheckResult]:
    """Rows for the saved ``.blend``: a copy of the open file, so its counts must be exact."""
    return [
        _size_row(model, "saved blend", original.size, saved.size),
        _count_row(model, "saved blend", "vertices", original.vertices, saved.vertices),
        _count_row(model, "saved blend", "triangles", original.triangles, saved.triangles),
        _names_row(model, "saved blend", "materials", original.materials, saved.materials),
        _names_row(model, "saved blend", "markers", original.markers, saved.markers),
        _names_row(model, "saved blend", "bones", original.bones, saved.bones),
        _count_row(model, "saved blend", "actions", original.actions, saved.actions),
    ]


def compare_saved_glb(model: str, original: Measurement, saved: Measurement) -> list[CheckResult]:
    """Rows for the saved ``.glb``: the game artifact, with glTF's welding and animation changes allowed for.

    ``saved.actions`` is the number of animations the glTF reader made from the file; it is compared with the
    original's :attr:`Measurement.animations`, the actions the exporter can write.
    """
    return [
        _size_row(model, "saved glb", original.size, saved.size),
        _surface_vertices_row(model, "saved glb", original.surface_vertices, saved.surface_vertices),
        _count_row(model, "saved glb", "triangles", original.triangles, saved.triangles),
        _names_row(model, "saved glb", "materials", original.materials, saved.materials),
        _names_row(model, "saved glb", "markers", original.markers, saved.markers),
        _names_row(model, "saved glb", "bones", original.bones, saved.bones),
        _count_row(model, "saved glb", "animations", original.animations, saved.actions),
    ]


def failure(model: str, check: str, expected: str, found: str) -> CheckResult:
    """A failed row for a step that could not run (open, save, a temp copy)."""
    return CheckResult(model=model, check=check, expected=expected, found=found, passed=False)


def _measure_scene(scene) -> Measurement:
    depsgraph = bpy.context.evaluated_depsgraph_get()
    low = [math.inf, math.inf, math.inf]
    high = [-math.inf, -math.inf, -math.inf]
    vertices = 0
    surface_vertices = 0
    triangles = 0
    has_surface = False
    materials: set[str] = set()
    markers: set[str] = set()
    bones: set[str] = set()

    for obj in scene.objects:
        if obj.type == "EMPTY":
            if _visible(obj):
                markers.add(obj.name)
            continue
        if obj.type == "ARMATURE":
            if _visible(obj):
                bones.update(bone.name for bone in obj.data.bones)
            continue
        if obj.type != "MESH" or not _visible(obj):
            continue
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        try:
            mesh.calc_loop_triangles()
            vertices += len(mesh.vertices)
            triangles += len(mesh.loop_triangles)
            used: set[int] = set()
            for polygon in mesh.polygons:
                used.update(polygon.vertices)
            positions = {
                (
                    round(mesh.vertices[index].co.x, POSITION_DIGITS),
                    round(mesh.vertices[index].co.y, POSITION_DIGITS),
                    round(mesh.vertices[index].co.z, POSITION_DIGITS),
                )
                for index in used
            }
            surface_vertices += len(positions)
            for index in used:
                point = evaluated.matrix_world @ mesh.vertices[index].co
                for axis in range(3):
                    low[axis] = min(low[axis], point[axis])
                    high[axis] = max(high[axis], point[axis])
                has_surface = True
        finally:
            evaluated.to_mesh_clear()
        for material in obj.data.materials:
            if material is not None:
                materials.add(material.name)

    size = tuple(high[axis] - low[axis] for axis in range(3)) if has_surface else None
    actions = list(bpy.data.actions)
    animated = _animated_action_names(scene)
    targets = _scene_target_names(scene)
    animations = 0
    animation_bones: set[str] = set()
    for action in actions:
        if not _is_exportable(action, animated, targets):
            continue
        animations += 1
        animation_bones.update(_action_bones(action))
    return Measurement(
        vertices=vertices,
        surface_vertices=surface_vertices,
        triangles=triangles,
        size=size,
        materials=tuple(sorted(materials)),
        markers=tuple(sorted(markers)),
        bones=tuple(sorted(bones)),
        animation_bones=tuple(sorted(animation_bones)),
        actions=len(actions),
        animations=animations,
    )


def _visible(obj) -> bool:
    try:
        return bool(obj.visible_get())
    except RuntimeError:
        return False


def _exportable_owners(scene):
    """The active scene's owners the export writes: visible meshes, empties, armatures, data and shape keys.

    Other scenes' objects are left out because the save exports the active scene only (``use_active_scene``), so
    their actions are not animations of this file. A hidden armature is left out too: the exporter writes neither
    its bones nor its action, even when a skinned mesh stays visible.
    """
    for obj in scene.objects:
        if obj.type not in ("MESH", "ARMATURE", "EMPTY") or not _visible(obj):
            continue
        yield obj
        if obj.data is not None:
            yield obj.data
            shape_keys = getattr(obj.data, "shape_keys", None)
            if shape_keys is not None:
                yield shape_keys


def _animated_action_names(scene) -> set[str]:
    """Actions assigned to data the exporter writes: visible meshes, empties, armatures and shape keys.

    NLA strips on a muted track or a muted strip are skipped, matching what the exporter leaves out. Cameras,
    lights and the world are skipped too: the save's export does not write their animation.
    """
    names: set[str] = set()
    for owner in _exportable_owners(scene):
        animation = getattr(owner, "animation_data", None)
        if animation is None:
            continue
        if animation.action is not None:
            names.add(animation.action.name)
        for track in animation.nla_tracks:
            if getattr(track, "mute", False):
                continue
            for strip in track.strips:
                if getattr(strip, "mute", False):
                    continue
                if strip.action is not None:
                    names.add(strip.action.name)
    return names


def _scene_target_names(scene) -> set[str]:
    """Names a slotted action can target: the active scene's exportable objects, data and shape keys."""
    return {owner.name for owner in _exportable_owners(scene)}


def _is_exportable(action, animated: set[str], targets: set[str]) -> bool:
    """Whether the glTF exporter writes this action as an animation.

    The exporter writes assigned actions and actions whose slot names an object or shape key it writes (Blender
    5's slotted actions, e.g. ``OBgiant_scorpion_rig`` or ``KEBlob``). An action that only has a fake user and no
    matching slot is skipped; St. Operators' ``enemy_soldier_base`` has such a leftover Mixamo action, so counting
    it would report an animation that the ``.glb`` correctly does not have.
    """
    if not _has_keyframes(action):
        return False
    if action.name in animated:
        return True
    for slot in getattr(action, "slots", []):
        identifier = getattr(slot, "identifier", "")
        if len(identifier) > 2 and identifier[2:] in targets:
            return True
    return False


def _action_bones(action) -> set[str]:
    """The bones the action's F-curves target (Blender 5 layers or the legacy list)."""
    bones: set[str] = set()
    layers = getattr(action, "layers", None)
    if layers is not None:
        for layer in layers:
            for strip in layer.strips:
                if getattr(strip, "type", "") != "KEYFRAME":
                    continue
                for slot in getattr(action, "slots", []):
                    bag = strip.channelbag(slot)
                    if bag is not None:
                        _collect_bones(bag.fcurves, bones)
    _collect_bones(getattr(action, "fcurves", None) or [], bones)
    return bones


def _collect_bones(fcurves, bones: set[str]) -> None:
    for fcurve in fcurves:
        match = _BONE_PATH.search(fcurve.data_path)
        if match:
            bones.add(match.group(1))


def _has_keyframes(action) -> bool:
    """True when the action has at least one F-curve (Blender 5 layers or the legacy list)."""
    layers = getattr(action, "layers", None)
    if layers is not None:
        for layer in layers:
            for strip in layer.strips:
                if getattr(strip, "type", "") != "KEYFRAME":
                    continue
                for slot in getattr(action, "slots", []):
                    bag = strip.channelbag(slot)
                    if bag is not None and len(bag.fcurves) > 0:
                        return True
    fcurves = getattr(action, "fcurves", None)
    return bool(fcurves)


def _size_row(
    model: str,
    prefix: str,
    expected: tuple[float, float, float] | None,
    found: tuple[float, float, float] | None,
) -> CheckResult:
    if expected is None or found is None:
        passed = expected is None and found is None
    else:
        passed = all(abs(after - before) <= SIZE_TOLERANCE for before, after in zip(expected, found))
    return _row(model, f"{prefix}.size", _format_size(expected), _format_size(found), passed)


def _surface_vertices_row(model: str, prefix: str, expected: int, found: int) -> CheckResult:
    allowed = max(2, round(expected * VERTEX_TOLERANCE)) if expected else 0
    return _row(
        model,
        f"{prefix}.surface vertices",
        str(expected),
        str(found),
        abs(found - expected) <= allowed,
    )


def _count_row(model: str, prefix: str, name: str, expected: int, found: int) -> CheckResult:
    return _row(model, f"{prefix}.{name}", str(expected), str(found), found == expected)


def _names_row(
    model: str, prefix: str, name: str, expected: tuple[str, ...], found: tuple[str, ...]
) -> CheckResult:
    return _row(model, f"{prefix}.{name}", _format_names(expected), _format_names(found), found == expected)


def _bone_row(
    model: str,
    check: str,
    expected: tuple[str, ...],
    found: tuple[str, ...],
    subset: bool = False,
) -> CheckResult:
    """A bone row that names only the difference: two full 43-bone lists are unreadable in a report.

    ``subset`` asks for at least ``expected``; an exported animation samples the whole armature, so it may key
    more bones than the base's actions do.
    """
    missing = tuple(bone for bone in expected if bone not in found)
    extra = tuple(bone for bone in found if bone not in expected)
    details = [f"missing: {_format_names(missing)}"] if missing and found else []
    if extra and not subset:
        details.append(f"extra: {_format_names(extra)}")
    found_text = _bones(len(found))
    if details:
        found_text += " (" + "; ".join(details) + ")"
    return _row(model, check, _bones(len(expected)), found_text, not missing and (subset or not extra))


def _bones(count: int) -> str:
    return "1 bone" if count == 1 else f"{count} bones"


def _row(model: str, check: str, expected: str, found: str, passed: bool) -> CheckResult:
    return CheckResult(model=model, check=check, expected=expected, found=found, passed=passed)


def _format_size(size: tuple[float, float, float] | None) -> str:
    if size is None:
        return "(no visible mesh)"
    return " x ".join(f"{value:.4f}" for value in size) + " m"


def _format_names(names: tuple[str, ...]) -> str:
    return ", ".join(names) if names else "(none)"
