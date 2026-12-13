# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Head" (KIT-69): give a person another head shape on the same body.

A head is **the head and face shape on the same MPFB body**: no separate head mesh, so there is no neck seam and
the skeleton stays as it is. A person made with ``--match-rig`` has no live MPFB shape keys left (the game's builder
bakes them into the mesh), so Kittens brings its own head shapes instead of MPFB's targets.

A head preset (``kittens/data/heads/heads.json``, with one picture each, both made in this repository by
``kittens/data/heads/make_pictures.py``) is a few numbers – width, depth, height, jaw, chin, crown. They describe a
smooth change in the frame of the person's ``mixamorig:Head`` bone (its rest place):

- ``width``, ``depth`` and ``height`` scale the head about its centre (0.1 = 10 % more);
- ``jaw`` widens (or narrows) the lower face, ``chin`` pushes the chin forward (or back), ``crown`` raises (or
  lowers) the top of the head.

The change fades to nothing at the **neck border**. The border is tilted: it runs below the chin at the front and
higher at the back of the neck, because the chin hangs lower than the Head bone starts. Everything below the border
does not move at all; the vertices right at the border move by a tiny fraction of a millimetre (the fade is a
smootherstep, flat at both ends).

The shape goes on as one shape key (``Kittens head``, value 1) on the body and, with the very same change, on every
other mesh of the person that it reaches (eyes, eyebrows, eyelashes, hair, beard, a helmet), so they stay on the
face. A mesh the change does not reach gets no key. The shape key keeps the body's own shape as its basis, so
**Standard head** – the tool's big button – takes the head off again and the mesh is exactly as before. The
armature is never touched: the bone count and every bone's rest matrix stay as they are.

The choice is stored with the person (``core/people.py``: ``store_choice(person, "head", …)``), so it is saved
with the ``.blend``. The operator is an undo step, so Ctrl+Z takes a head back.
"""

from __future__ import annotations

import json
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

import bpy
from mathutils import Vector

from ..core import people as people_module

NAME = "Standard head"
SECTION = "Head"
BL_IDNAME = "kittens.person_head"
HOW_TO = (
    "Click a picture to give the person that head. Only the head and face change; the neck and the skeleton stay. "
    "Standard head takes the person's own head back. Ctrl+Z undoes it."
)
HOW_TO_WIDTH = 30  # characters per line for a message in the panel (the sidebar's narrow width)

HEADS_DIR = Path(__file__).resolve().parent.parent / "data" / "heads"
PRESETS_FILE = HEADS_DIR / "heads.json"
HEAD_BONE = "mixamorig:Head"
SHAPE_KEY = "Kittens head"
BASIS_KEY = "Basis"
ADDED_BASIS_PROP = "kittens_head_added_basis"  # on a mesh: Kittens added its basis key, so it removes it again
SHAPE_NAMES = ("width", "depth", "height", "jaw", "chin", "crown")
SHAPE_LIMIT = 0.3  # each number is kept within -0.3 .. 0.3, so no preset can turn a head inside out
PICTURE_COLUMNS = 2
PICTURE_SCALE = 4.0

# The head's frame, in lengths of the Head bone (head to tail, about 20 cm on an MPFB adult). The person looks along
# the armature's -Y, as MPFB and Mixamo characters do.
FORWARD = Vector((0.0, -1.0, 0.0))
CENTRE_UP = 0.45  # the head's centre: this far up the bone ...
CENTRE_FORWARD = 0.2  # ... and this far in front of it (the face sits in front of the neck)
BORDER = -0.075  # the neck border: where the fade starts (a point's tilted height, see :func:`border_height`)
BORDER_TILT = 0.5  # the border runs this much lower per unit forward: below the chin at the front
FADE = 0.25  # the change grows from nothing at the border to full over this length
LOWER_FACE = 0.35  # the jaw part: from the centre down over this length
UPPER_HEAD = 0.5  # the crown part: from the centre up over this length
CHIN_REACH = 0.25  # how far "chin 1.0" pushes the chin forward
CROWN_REACH = 0.5  # how far "crown 1.0" raises the top of the head
FRONT = 0.4  # the chin push grows from the centre to this far forward


class HeadError(Exception):
    """A head cannot be put on: no person, no Head bone, or an unknown or broken preset; the message says which."""


@dataclass(frozen=True)
class HeadPreset:
    """One head shape of ``heads.json``: its id, its name in the panel, its picture and its numbers."""

    id: str
    name: str
    picture: Path | None
    shape: dict[str, float] = field(default_factory=dict)
    description: str = ""


@dataclass(frozen=True)
class HeadFrame:
    """The head's rest frame in world space: the Head bone's start, its length and three directions."""

    origin: Vector
    length: float
    up: Vector
    forward: Vector
    side: Vector
    neck: float = float("-inf")  # where the neck starts (the Neck bone's start), as a height along ``up``


# ---- presets --------------------------------------------------------------------------------------------------


def load_presets(path: Path | None = None) -> list[HeadPreset]:
    """Read the head presets (default :data:`PRESETS_FILE`), in the file's order.

    Raises :class:`HeadError` for a missing or broken file, a preset without an id or name, a number that is not a
    number, an unknown shape name, or the same id twice. A missing picture is allowed (the panel shows the name).
    """
    path = Path(path) if path is not None else PRESETS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise HeadError(f"Cannot read the head presets {path.name}: {error}") from error
    except ValueError as error:
        raise HeadError(f"The head presets {path.name} are not valid JSON: {error}") from error
    entries = data.get("heads") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise HeadError(f'The head presets {path.name} need a "heads" list.')
    presets: list[HeadPreset] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        where = f"{path.name}, head {index + 1}"
        if not isinstance(entry, dict):
            raise HeadError(f"{where}: must be an object")
        preset_id, name = entry.get("id"), entry.get("name")
        if not isinstance(preset_id, str) or not preset_id.strip() or not isinstance(name, str) or not name.strip():
            raise HeadError(f'{where}: needs an "id" and a "name"')
        if preset_id.casefold() in seen:
            raise HeadError(f"{where}: the id '{preset_id}' is used twice")
        seen.add(preset_id.casefold())
        shape = entry.get("shape", {})
        if not isinstance(shape, dict):
            raise HeadError(f'{where}: "shape" must be an object')
        unknown = sorted(set(shape) - set(SHAPE_NAMES))
        if unknown:
            raise HeadError(f"{where}: unknown shape {', '.join(unknown)} (use {', '.join(SHAPE_NAMES)})")
        numbers = {}
        for key, value in shape.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise HeadError(f"{where}: {key} must be a number")
            numbers[key] = max(-SHAPE_LIMIT, min(SHAPE_LIMIT, float(value)))
        picture = entry.get("picture")
        picture_path = path.parent / picture if isinstance(picture, str) and picture else None
        presets.append(
            HeadPreset(
                id=preset_id.strip(),
                name=name.strip(),
                picture=picture_path if picture_path is not None and picture_path.is_file() else None,
                shape=numbers,
                description=str(entry.get("description", "")),
            )
        )
    return presets


def find_preset(preset_id: str, presets: list[HeadPreset] | None = None) -> HeadPreset | None:
    """The preset with this id (case ignored), or None."""
    for preset in presets if presets is not None else load_presets():
        if preset.id.casefold() == str(preset_id).casefold():
            return preset
    return None


# ---- the shape ------------------------------------------------------------------------------------------------


def head_frame(armature) -> HeadFrame:
    """The rest frame of the armature's ``mixamorig:Head`` bone in world space; :class:`HeadError` without one."""
    bone = armature.data.bones.get(HEAD_BONE) if armature is not None else None
    if bone is None:
        raise HeadError(f"The person has no {HEAD_BONE} bone, so Kittens cannot tell where the head is.")
    matrix = armature.matrix_world
    origin = matrix @ bone.head_local
    tail = matrix @ bone.tail_local
    length = (tail - origin).length
    if length < 1e-6:
        raise HeadError(f"The {HEAD_BONE} bone has no length, so Kittens cannot tell how big the head is.")
    up = (tail - origin) / length
    forward = matrix.to_3x3() @ FORWARD
    forward = (forward - up * forward.dot(up)).normalized()
    side = up.cross(forward).normalized()
    neck = float("-inf")
    if bone.parent is not None:
        neck = (matrix @ bone.parent.head_local - origin).dot(up)
    return HeadFrame(origin=origin, length=length, up=up, forward=forward, side=side, neck=neck)


def border_height(frame: HeadFrame, point: Vector) -> float:
    """A point's height above the neck border, in metres; 0 or less is the neck (it does not move).

    The border is tilted: a point further forward counts as higher, so the chin is part of the head while the
    throat below it and the back of the neck are not. It never goes below the start of the neck (the Neck bone's
    start), so nothing below the neck moves however far forward it is.
    """
    offset = point - frame.origin
    height = offset.dot(frame.up)
    tilted = height + BORDER_TILT * offset.dot(frame.forward)
    return min(tilted - BORDER * frame.length, height - frame.neck)


def fade(frame: HeadFrame, point: Vector) -> float:
    """How much of the head change a point gets: 0 on and below the neck border, 1 in the head, smooth between."""
    t = border_height(frame, point) / (FADE * frame.length)
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)  # smootherstep: flat at both ends


def displacement(frame: HeadFrame, shape: dict[str, float], point: Vector) -> Vector:
    """How far a point (world space, rest pose) moves for a head shape; a zero vector below the neck border."""
    weight = fade(frame, point)
    if weight == 0.0:
        return Vector((0.0, 0.0, 0.0))
    length = frame.length
    offset = point - frame.origin
    x = offset.dot(frame.side)
    y = offset.dot(frame.forward) - CENTRE_FORWARD * length
    z = offset.dot(frame.up) - CENTRE_UP * length
    lower = _clamp(-z / (LOWER_FACE * length))
    upper = _clamp(z / (UPPER_HEAD * length))
    front = _smooth(_clamp(y / (FRONT * length)))
    dx = shape.get("width", 0.0) * x + shape.get("jaw", 0.0) * x * lower
    dy = shape.get("depth", 0.0) * y + shape.get("chin", 0.0) * CHIN_REACH * length * lower * front
    dz = shape.get("height", 0.0) * z + shape.get("crown", 0.0) * CROWN_REACH * length * upper * upper
    return (frame.side * dx + frame.forward * dy + frame.up * dz) * weight


def _clamp(value: float) -> float:
    return 0.0 if value < 0.0 else 1.0 if value > 1.0 else value


def _smooth(value: float) -> float:
    return value * value * (3.0 - 2.0 * value)


# ---- the person -----------------------------------------------------------------------------------------------


def person_meshes(person) -> list[bpy.types.Object]:
    """The body first, then every other mesh of the person (bound to its armature or a child of its body)."""
    body, rig = person.body, person.armature
    found = [body]
    for obj in sorted(bpy.data.objects, key=lambda item: item.name.casefold()):
        if obj.type != "MESH" or obj is body:
            continue
        bound = rig is not None and (
            obj.parent is rig or any(mod.type == "ARMATURE" and mod.object is rig for mod in obj.modifiers)
        )
        if bound or obj.parent is body:
            found.append(obj)
    return found


def current_head(person) -> str:
    """The id of the head the person has now, or "" for its own (standard) head."""
    return person.choices.get("head", "")


def put_on_head(person, preset: HeadPreset | None) -> list[bpy.types.Object]:
    """Give the person the head ``preset``; ``None`` takes it back to its own head. Returns the meshes changed.

    A mesh the person shares with objects of other people (a fitting stage holds copies of one person) gets its
    own copy first, so only this person changes. The armature is not touched. The choice is stored with the person
    (``core/people.py``).
    """
    frame = head_frame(person.armature)
    meshes = person_meshes(person)
    own = set(meshes)
    changed = []
    for obj in meshes:
        if shape_reaches(obj, frame, preset) or _has_head_key(obj):
            _own_mesh(obj, own)
        if _set_head_key(obj, frame, preset.shape if preset is not None else None):
            changed.append(obj)
    people_module.store_choice(person, "head", preset.id if preset is not None else None)
    return changed


def shape_reaches(obj, frame: HeadFrame, preset: HeadPreset | None) -> bool:
    """True when the preset moves at least one vertex of this mesh (it reaches above the neck border)."""
    if preset is None or not any(preset.shape.values()):
        return False
    to_world = obj.matrix_world
    return any(border_height(frame, to_world @ vertex.co) > 0.0 for vertex in obj.data.vertices)


def _has_head_key(obj) -> bool:
    keys = obj.data.shape_keys
    return keys is not None and SHAPE_KEY in keys.key_blocks


def _own_mesh(obj, own) -> None:
    """Give ``obj`` a mesh of its own when other objects than the person's own (``own``) use the same mesh."""
    mesh = obj.data
    if mesh.users <= 1:
        return
    sharers = [other for other in bpy.data.objects if other.data is mesh and other not in own]
    if sharers:
        obj.data = mesh.copy()


def _set_head_key(obj, frame: HeadFrame, shape: dict[str, float] | None) -> bool:
    """Write (or, for ``shape=None``, remove) the head shape key of one mesh; True when the mesh changed."""
    mesh = obj.data
    had_key = _has_head_key(obj)
    if shape is None or not any(shape.values()):
        if had_key:
            _remove_head_key(obj)
        return had_key

    if mesh.shape_keys is not None:
        base = [Vector(point.co) for point in mesh.shape_keys.reference_key.data]
    else:
        base = [Vector(vertex.co) for vertex in mesh.vertices]
    to_world = obj.matrix_world
    to_local = to_world.inverted_safe().to_3x3()
    moves = [to_local @ displacement(frame, shape, to_world @ co) for co in base]
    if not any(move.length_squared > 0.0 for move in moves):
        if had_key:
            _remove_head_key(obj)
        return had_key

    if mesh.shape_keys is None:
        obj.shape_key_add(name=BASIS_KEY, from_mix=False)
        mesh[ADDED_BASIS_PROP] = True
    key = mesh.shape_keys.key_blocks.get(SHAPE_KEY)
    if key is None:
        key = obj.shape_key_add(name=SHAPE_KEY, from_mix=False)
    key.relative_key = mesh.shape_keys.reference_key
    key.slider_min, key.slider_max = 0.0, 1.0
    flat = [component for co, move in zip(base, moves) for component in (co + move)]
    key.data.foreach_set("co", flat)
    key.value = 1.0
    mesh.update()
    return True


def _remove_head_key(obj) -> None:
    """Remove the head shape key, and the basis too when Kittens added it and nothing else uses it."""
    mesh = obj.data
    keys = mesh.shape_keys
    key = keys.key_blocks.get(SHAPE_KEY)
    if key is not None:
        obj.shape_key_remove(key)
    keys = mesh.shape_keys
    if keys is not None and len(keys.key_blocks) == 1 and mesh.get(ADDED_BASIS_PROP):
        obj.shape_key_remove(keys.key_blocks[0])  # the last key: the mesh keeps its coordinates
    if mesh.shape_keys is None and ADDED_BASIS_PROP in mesh.keys():
        del mesh[ADDED_BASIS_PROP]
    mesh.update()


# ---- the panel ------------------------------------------------------------------------------------------------

_pictures = None  # this tool's own preview collection (bpy.utils.previews), made when the list is first drawn


def picture_icon(preset: HeadPreset) -> int:
    """The icon id of a preset's picture (0 without a picture or without a window to show it in)."""
    if preset.picture is None:
        return 0
    global _pictures
    import bpy.utils.previews  # noqa: PLC0415 – a submodule, imported where it is needed

    if _pictures is None:
        _pictures = bpy.utils.previews.new()
    if preset.id not in _pictures:
        try:
            _pictures.load(preset.id, str(preset.picture), "IMAGE")
        except (RuntimeError, KeyError):
            return 0
    return _pictures[preset.id].icon_id


def draw_heads(layout) -> None:
    """Draw the head list above the tool's button (``TOOL["draw"]``): one picture and button per head preset.

    Without a person in the file the box says so instead of a list.
    """
    person, message = people_module.find_person()
    if person is None:
        _draw_message(layout, message or "No person in this file.")
        return
    try:
        presets = load_presets()
    except HeadError as error:
        _draw_message(layout, str(error))
        return
    if not presets:
        _draw_message(layout, "No head presets found.")
        return
    current = current_head(person)
    grid = layout.grid_flow(row_major=True, columns=PICTURE_COLUMNS, even_columns=True, align=False)
    for preset in presets:
        cell = grid.column(align=True)
        icon = picture_icon(preset)
        if icon:
            cell.template_icon(icon_value=icon, scale=PICTURE_SCALE)
        button = cell.operator(BL_IDNAME, text=preset.name, depress=preset.id == current)
        if button is not None:
            button.preset = preset.id
    shown = find_preset(current, presets)
    layout.label(text=f"Now: {shown.name if shown is not None else 'standard head'}")


def _draw_message(layout, message: str) -> None:
    lines = textwrap.wrap(message, width=HOW_TO_WIDTH) or [message]
    for index, line in enumerate(lines):
        layout.label(text=line, icon="INFO" if index == 0 else "NONE")


class KITTENS_OT_person_head(bpy.types.Operator):
    """Give the person another head shape on the same body (or its own head back)"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Change the head and face shape of the person; the neck and the skeleton stay as they are"
    bl_options = {"REGISTER", "UNDO"}

    preset: bpy.props.StringProperty(
        name="Head",
        description="The head preset to put on; empty takes the person's own head back",
        default="",
        options={"SKIP_SAVE"},
    )

    def execute(self, context):
        person, message = people_module.find_person()
        if person is None:
            self.report({"ERROR"}, message or "No person in this file.")
            return {"CANCELLED"}
        try:
            preset = None
            if self.preset:
                preset = find_preset(self.preset)
                if preset is None:
                    raise HeadError(f"No head preset named '{self.preset}'.")
            changed = put_on_head(person, preset)
        except (HeadError, people_module.PeopleError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        what = f"the head '{preset.name}'" if preset is not None else "its own head back"
        self.report({"INFO"}, f"The person has {what} ({len(changed)} meshes changed). Ctrl+Z undoes it.")
        return {"FINISHED"}


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_person_head,
    "how_to": HOW_TO,
    "draw": draw_heads,
}


def register():
    pass  # the operator is registered by the registry; the pictures load when the list is first drawn


def unregister():
    """Free the head pictures again (a reloaded add-on must not keep a second set)."""
    global _pictures
    if _pictures is not None:
        import bpy.utils.previews  # noqa: PLC0415

        bpy.utils.previews.remove(_pictures)
        _pictures = None


__all__ = [
    "HeadError",
    "HeadFrame",
    "HeadPreset",
    "KITTENS_OT_person_head",
    "border_height",
    "current_head",
    "displacement",
    "draw_heads",
    "fade",
    "find_preset",
    "head_frame",
    "load_presets",
    "person_meshes",
    "put_on_head",
]
