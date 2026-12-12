# SPDX-License-Identifier: GPL-2.0-or-later
"""Resize a model (KIT-24): measure it, scale it on all axes or one, set its real length.

Everything is scaled about the **world origin**, where a gun's grip sits, so the grip stays where it is and every
marker (empties such as ``Muzzle``) moves with the model. The scale is **applied**: it goes into the mesh data, and
every object keeps its own rotation and scale (normally 1), so the exported ``.glb`` has the new size with no scale
left on a node.

Lengths are in metres (Blender units; ``open_model`` already turned the profile's units into metres). The three sizes
follow the profile: **length** runs along the profile's ``forward_axis`` (+X: where a gun's muzzle points),
**height** along Blender's Z (up), **width** along the remaining axis.

A rig or animation is scaled on all axes together only: bones and location keys cannot follow a one-axis stretch, so
:func:`scale_model` refuses that with a message instead of breaking the animation.

Guns: a model is a gun when it has the profile's ``muzzle`` marker. A game that keeps a gun's length in its own data
names it with the optional profile key ``item_length``::

    "item_length": {"file": "game/modules/shooter/data/weapons.json", "id": "{name}", "key": "look.length"}

``file`` is relative to the game project, ``id`` is the item id (``{name}`` is the model name), ``key`` the dotted
path to the number inside the item. The file may hold ``//`` and ``/* */`` comments (JSONC); :func:`write_item_length`
changes only that one number and keeps every other character, so comments and layout survive.
"""

from __future__ import annotations

import codecs
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

import bpy
from mathutils import Matrix, Vector

from .profiles import Profile
from .settings import Settings

AXES = ("X", "Y", "Z")
HEIGHT_AXIS = 2  # Blender is Z-up; the glTF export turns Z into +Y
ITEM_LENGTH_KEY = "item_length"
OPENED_MODEL_KEY = "kittens_opened_model"  # written by core/open_model.py for an imported .glb
GEOMETRY_TYPES = {"MESH", "CURVE", "SURFACE", "FONT", "META", "CURVES", "POINTCLOUD"}
SKIPPED_TYPES = {"CAMERA", "LIGHT", "LIGHT_PROBE", "SPEAKER"}  # not part of the model; left where they are
TOLERANCE = 1e-6
MIN_FACTOR = 0.001
MAX_FACTOR = 1000.0


class ResizeError(Exception):
    """The model cannot be measured or scaled like that; the message says why and what to do."""


@dataclass
class Size:
    """A model's size in metres and the Blender axis (0, 1, 2) each size runs along."""

    width: float
    height: float
    length: float
    width_axis: int
    length_axis: int

    def text(self) -> str:
        """``"width 12.0 cm · height 5.0 cm · length 30.0 cm"``"""
        return " · ".join(f"{label} {centimetres(value)}" for label, value in self.named())

    def named(self) -> list[tuple[str, float]]:
        return [("width", self.width), ("height", self.height), ("length", self.length)]

    def scaled(self, factors) -> "Size":
        """The size after scaling by ``factors`` (x, y, z)."""
        return Size(
            width=self.width * factors[self.width_axis],
            height=self.height * factors[HEIGHT_AXIS],
            length=self.length * factors[self.length_axis],
            width_axis=self.width_axis,
            length_axis=self.length_axis,
        )


@dataclass
class ItemLength:
    """Where the game keeps a gun's length, and the number there now (None when the item is not in the file)."""

    file: Path
    relative: str  # the file as the profile names it
    item_id: str
    key: str
    current: float | None
    problem: str = ""  # why ``current`` is None

    @property
    def file_name(self) -> str:
        """Just the file's name (``weapons.json``), short enough for a line in the Size window."""
        return Path(self.relative).name


# --- measuring ---------------------------------------------------------------------------------------------------


def centimetres(metres: float) -> str:
    return f"{metres * 100:.1f} cm"


def metres_text(metres: float) -> str:
    """A length the way a data file keeps it: at most three decimals, no trailing zeros (``0.216``, ``1``)."""
    text = f"{metres:.3f}".rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


def axis_roles(profile: Profile | None = None) -> tuple[int, int]:
    """Return ``(length_axis, width_axis)``: length along the profile's forward axis (default X), width the other
    horizontal axis. A forward axis of Z (up) makes no sense for a length and falls back to X."""
    forward = (profile.forward_axis if profile is not None else "+X") or "+X"
    letter = forward.strip().lstrip("+-").upper()
    length_axis = AXES.index(letter) if letter in ("X", "Y") else 0
    width_axis = 1 if length_axis == 0 else 0
    return length_axis, width_axis


def bounds(scene=None) -> tuple[Vector, Vector]:
    """Return the world-space ``(lowest, highest)`` corner of the model's visible geometry, modifiers included.

    Mesh vertices are measured exactly (a turned part is not counted by its bounding box); other geometry by its
    bounding box. Raises :class:`ResizeError` when nothing visible has geometry.
    """
    scene = scene or bpy.context.scene
    depsgraph = bpy.context.evaluated_depsgraph_get()
    low = Vector((math.inf,) * 3)
    high = Vector((-math.inf,) * 3)
    found = False
    for obj in scene.objects:
        if obj.type not in GEOMETRY_TYPES or not obj.visible_get():
            continue
        evaluated = obj.evaluated_get(depsgraph)
        matrix = evaluated.matrix_world
        for point in _points(evaluated):
            world = matrix @ point
            for index in range(3):
                low[index] = min(low[index], world[index])
                high[index] = max(high[index], world[index])
            found = True
    if not found:
        raise ResizeError("Nothing to measure: the model has no visible mesh. Open a model first.")
    return low, high


def model_size(profile: Profile | None = None, scene=None) -> Size:
    """The model's width, height and length in metres (see the module docstring for which axis is which)."""
    low, high = bounds(scene)
    extent = high - low
    length_axis, width_axis = axis_roles(profile)
    return Size(
        width=extent[width_axis],
        height=extent[HEIGHT_AXIS],
        length=extent[length_axis],
        width_axis=width_axis,
        length_axis=length_axis,
    )


def _points(evaluated) -> list[Vector]:
    if evaluated.type == "MESH":
        mesh = evaluated.to_mesh()
        try:
            return [vertex.co.copy() for vertex in mesh.vertices]
        finally:
            evaluated.to_mesh_clear()
    return [Vector(corner) for corner in evaluated.bound_box]


# --- scaling -----------------------------------------------------------------------------------------------------


def uniform_factors(percent: float) -> tuple[float, float, float]:
    """The factors for scaling by ``percent`` on all axes (100 keeps the size)."""
    factor = _factor(percent)
    return (factor, factor, factor)


def axis_factors(axis: int | str, percent: float) -> tuple[float, float, float]:
    """The factors for scaling by ``percent`` along one axis (0/1/2 or "X"/"Y"/"Z") only."""
    factors = [1.0, 1.0, 1.0]
    factors[_axis_index(axis)] = _factor(percent)
    return tuple(factors)


def length_factors(metres: float, profile: Profile | None = None, scene=None) -> tuple[float, float, float]:
    """The factors (the same on all axes) that give the model a length of ``metres`` along its length axis."""
    if not math.isfinite(metres) or metres <= 0:
        raise ResizeError("The new length must be more than 0 m.")
    current = model_size(profile, scene).length
    if current <= TOLERANCE:
        raise ResizeError("The model has no length to scale (it is flat along its length axis).")
    factor = metres / current
    _check_factor(factor)
    return (factor, factor, factor)


def scale_uniform(percent: float, scene=None) -> tuple[float, float, float]:
    """Scale the whole model by ``percent`` on all axes; returns the factors used."""
    factors = uniform_factors(percent)
    scale_model(factors, scene)
    return factors


def scale_axis(axis: int | str, percent: float, scene=None) -> tuple[float, float, float]:
    """Scale the model by ``percent`` along one axis only; returns the factors used."""
    factors = axis_factors(axis, percent)
    scale_model(factors, scene)
    return factors


def set_length(metres: float, profile: Profile | None = None, scene=None) -> tuple[float, float, float]:
    """Scale the model on all axes so its length is ``metres``; returns the factors used."""
    factors = length_factors(metres, profile, scene)
    scale_model(factors, scene)
    return factors


def scale_model(factors, scene=None) -> None:
    """Scale every object of the model by ``factors`` (x, y, z) about the world origin and apply it.

    Each object keeps its rotation and scale; the stretch goes into its data (mesh, curve, armature, …) and its
    position moves with the scale, so children, markers and the grip at the origin stay where they belong. Shared
    data is made single-user first, so scaling one object never scales another one twice. Location keys of an
    animation are scaled with a uniform factor; a rig or animation refuses a one-axis scale.
    """
    factors = tuple(float(value) for value in factors)
    if len(factors) != 3:
        raise ResizeError("Give three factors: x, y, z.")
    for factor in factors:
        _check_factor(factor)
    context = bpy.context
    if getattr(context, "mode", "OBJECT") != "OBJECT":
        raise ResizeError("Switch to Object Mode first (press Tab in the 3D view), then resize.")
    scene = scene or context.scene
    objects = [obj for obj in scene.objects if obj.type not in SKIPPED_TYPES]
    if not objects:
        raise ResizeError("Nothing to resize: the scene is empty. Open a model first.")
    uniform = max(factors) - min(factors) <= TOLERANCE
    curves = _location_curves(objects)
    if not uniform:
        rigged = [obj.name for obj in objects if obj.type == "ARMATURE"]
        if rigged or curves:
            what = f"the rig {rigged[0]}" if rigged else "its animation"
            raise ResizeError(
                f"This model can only be scaled on all axes together: {what} cannot follow a one-axis stretch."
            )
    for obj in objects:
        if obj.data is not None and not hasattr(obj.data, "transform"):
            raise ResizeError(f"{obj.name} ({obj.type.lower()}) cannot be resized by Kittens yet.")
        if obj.data is not None and _is_singular(obj.matrix_world):
            raise ResizeError(f"{obj.name} has a scale of 0 on one axis; fix its scale first.")

    stretch = Matrix.Diagonal(factors)
    worlds = {obj: obj.matrix_world.copy() for obj in objects}
    for obj in objects:
        if obj.data is not None and obj.data.users > 1:
            obj.data = obj.data.copy()
    for obj in sorted(objects, key=_depth):
        world = worlds[obj]
        linear = world.to_3x3()
        if obj.data is not None:
            local = (linear.inverted() @ stretch @ linear).to_4x4()
            if isinstance(obj.data, bpy.types.Mesh):
                obj.data.transform(local, shape_keys=True)
            else:
                obj.data.transform(local)
            if hasattr(obj.data, "update_tag"):
                obj.data.update_tag()
        moved = linear.to_4x4()
        moved.translation = stretch @ world.translation
        obj.matrix_world = moved
        context.view_layer.update()  # children read their parent's new matrix
    if curves:
        _scale_curves(curves, factors[0])
    context.view_layer.update()


def _is_singular(matrix) -> bool:
    return abs(matrix.to_3x3().determinant()) < 1e-12


def _factor(percent: float) -> float:
    if not math.isfinite(percent) or percent <= 0:
        raise ResizeError("The percentage must be more than 0 %.")
    factor = percent / 100.0
    _check_factor(factor)
    return factor


def _check_factor(factor: float) -> None:
    if not math.isfinite(factor) or not MIN_FACTOR <= factor <= MAX_FACTOR:
        raise ResizeError(
            f"A scale of {factor * 100:g} % is out of range ({MIN_FACTOR * 100:g} % to {MAX_FACTOR * 100:g} %)."
        )


def _axis_index(axis) -> int:
    if isinstance(axis, str) and axis.strip().upper() in AXES:
        return AXES.index(axis.strip().upper())
    if isinstance(axis, int) and not isinstance(axis, bool) and 0 <= axis < 3:
        return axis
    raise ResizeError(f"Unknown axis {axis!r}: use X, Y or Z.")


def _depth(obj) -> int:
    depth = 0
    parent = obj.parent
    while parent is not None:
        depth += 1
        parent = parent.parent
    return depth


def _location_curves(objects) -> list:
    """The F-curves that key a location of these objects or their bones (Blender 5 layered actions)."""
    actions = []
    for obj in objects:
        animation = obj.animation_data
        if animation is None:
            continue
        if animation.action is not None:
            actions.append(animation.action)
        for track in animation.nla_tracks:
            actions.extend(strip.action for strip in track.strips if strip.action is not None)
    curves = []
    seen = set()
    for action in actions:
        if action.name in seen:
            continue
        seen.add(action.name)
        for layer in getattr(action, "layers", ()):
            for strip in layer.strips:
                for bag in getattr(strip, "channelbags", ()):
                    curves.extend(curve for curve in bag.fcurves if curve.data_path.endswith("location"))
    return curves


def _scale_curves(curves, factor: float) -> None:
    for curve in curves:
        for point in curve.keyframe_points:
            point.co.y *= factor
            point.handle_left.y *= factor
            point.handle_right.y *= factor
        curve.update()


# --- the gun's length in the game's data -------------------------------------------------------------------------


def muzzle_marker(profile: Profile | None, scene=None):
    """The model's muzzle marker (the profile's ``markers["muzzle"]`` empty), or None: then it is not a gun."""
    if profile is None:
        return None
    name = profile.markers.get("muzzle", "")
    if not name:
        return None
    scene = scene or bpy.context.scene
    obj = scene.objects.get(name)
    return obj if obj is not None and obj.type == "EMPTY" else None


def model_name() -> str:
    """The open model's name: the saved ``.blend``'s name, else the imported ``.glb``'s (open_model records it)."""
    if bpy.data.filepath:
        return Path(bpy.data.filepath).stem
    scene = getattr(bpy.context, "scene", None)
    opened = scene.get(OPENED_MODEL_KEY, "") if scene is not None else ""
    return Path(str(opened)).stem if opened else ""


def item_length(profile: Profile | None, settings: Settings | None, name: str | None = None) -> ItemLength | None:
    """Where the game keeps this gun's length, read from the profile's ``item_length``; None when it names none.

    Raises :class:`ResizeError` when the profile entry is broken, the game project is not set or the model has no
    name. An item or number that is not in the file is not an error: ``current`` is None and ``problem`` says why.
    """
    if profile is None:
        return None
    entry = profile.extra.get(ITEM_LENGTH_KEY)
    if entry is None:
        return None
    file_pattern, id_pattern, key = _item_entry(entry, profile)
    game = settings.game_project_path if settings is not None else None
    if game is None:
        raise ResizeError(f'Set "game_project" in modeler.local.json to find {file_pattern}.')
    name = name if name is not None else model_name()
    if not name:
        raise ResizeError("Save or open the model first: Kittens needs its name to find it in the game data.")
    item_id = id_pattern.replace("{name}", name)
    path = Path(game) / file_pattern
    target = ItemLength(file=path, relative=file_pattern, item_id=item_id, key=key, current=None)
    if not path.is_file():
        target.problem = f"{target.file_name} is not in the game project ({file_pattern})."
        return target
    try:
        found = _find_number(_read_text(path)[0], item_id, key)
    except ResizeError as error:
        target.problem = str(error)
        return target
    if found is None:
        target.problem = f"{item_id} is not in {target.file_name}."
        return target
    target.current = found[2]
    return target


def write_item_length(target: ItemLength, metres: float) -> str:
    """Write ``metres`` as the item's length into the game's file; returns the number as written.

    Only that one number changes; comments, layout, line endings and a byte-order mark are kept. The text is written
    to a temp file next to it first and then swapped in, so an error never leaves half a file behind.
    """
    if not math.isfinite(metres) or metres <= 0:
        raise ResizeError("The length must be more than 0 m.")
    text, bom = _read_text(target.file)
    found = _find_number(text, target.item_id, target.key)
    if found is None:
        raise ResizeError(f"{target.item_id} is not in {target.relative}; nothing was written.")
    start, end, _old = found
    written = metres_text(metres)
    changed = text[:start] + written + text[end:]
    temp = target.file.with_name(target.file.name + ".kittens-tmp")
    try:
        temp.write_bytes((codecs.BOM_UTF8 if bom else b"") + changed.encode("utf-8"))
        os.replace(temp, target.file)
    except OSError as error:
        temp.unlink(missing_ok=True)
        raise ResizeError(f"Cannot write {target.relative}: {error}") from error
    target.current = float(written)
    return written


def _item_entry(entry, profile: Profile) -> tuple[str, str, str]:
    where = f"profile '{profile.id}': '{ITEM_LENGTH_KEY}'"
    if not isinstance(entry, dict):
        raise ResizeError(f"{where} must be an object with 'file', 'id' and 'key'.")
    file_pattern = entry.get("file")
    id_pattern = entry.get("id", "{name}")
    key = entry.get("key", "look.length")
    for label, value in (("file", file_pattern), ("id", id_pattern), ("key", key)):
        if not isinstance(value, str) or not value.strip():
            raise ResizeError(f"{where} needs '{label}' as non-empty text.")
    path = file_pattern.strip().replace("\\", "/")
    if PureWindowsPath(path).drive or path.startswith("/") or ".." in path.split("/"):
        raise ResizeError(f"{where}: 'file' must be a path inside the game project, not {file_pattern}.")
    return path, id_pattern.strip(), key.strip()


def _read_text(path: Path) -> tuple[str, bool]:
    try:
        data = path.read_bytes()
    except OSError as error:
        raise ResizeError(f"Cannot read {path.name}: {error}") from error
    bom = data.startswith(codecs.BOM_UTF8)
    try:
        return data[3 if bom else 0 :].decode("utf-8"), bom
    except UnicodeDecodeError as error:
        raise ResizeError(f"{path.name} is not UTF-8 text: {error}") from error


# A small JSONC reader that keeps where every value is in the text, so one number can be replaced in place.


def _find_number(text: str, item_id: str, key: str) -> tuple[int, int, float] | None:
    """``(start, end, value)`` of ``key`` (dotted) in the one object whose ``"id"`` is ``item_id``.

    None when no object has that id; :class:`ResizeError` when it is there twice, has no such key, or the value is
    not a number.
    """
    plain = _blank_comments(text)
    try:
        root, end = _parse(plain, _skip_space(plain, 0))
        if _skip_space(plain, end) != len(plain):
            raise ValueError("text after the end of the JSON")
    except (ValueError, IndexError) as error:
        raise ResizeError(f"cannot read the game data: {error}") from error
    items = [node for node in _objects(root) if _member_value(node, "id") == item_id]
    if not items:
        return None
    if len(items) > 1:
        raise ResizeError(f"{item_id} is in the game data {len(items)} times; change its length by hand.")
    node = items[0]
    for part in key.split("."):
        node = _member(node, part)
        if node is None:
            raise ResizeError(f"{item_id} has no {key}.")
    kind, start, stop, value = node
    if kind != "value" or isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ResizeError(f"{item_id}: {key} is not a number.")
    return start, stop, float(value)


def _blank_comments(text: str) -> str:
    """The text with ``//`` and ``/* */`` comments (outside strings) turned into spaces; same length, same lines."""
    out = list(text)
    index, length = 0, len(text)
    while index < length:
        if text[index] == '"':
            index = _string_end(text, index)
            continue
        if text.startswith("//", index):
            while index < length and text[index] not in "\r\n":
                out[index] = " "
                index += 1
            continue
        if text.startswith("/*", index):
            close = text.find("*/", index + 2)
            close = length if close < 0 else close + 2
            for position in range(index, close):
                if text[position] not in "\r\n":
                    out[position] = " "
            index = close
            continue
        index += 1
    return "".join(out)


def _string_end(text: str, index: int) -> int:
    """Index just after the string that starts at ``index`` (a ``"``)."""
    position = index + 1
    while position < len(text):
        if text[position] == "\\":
            position += 2
            continue
        if text[position] == '"':
            return position + 1
        position += 1
    raise ValueError(f"unclosed string at character {index}")


def _skip_space(text: str, index: int) -> int:
    while index < len(text) and text[index] in " \t\r\n":
        index += 1
    return index


def _parse(text: str, index: int):
    """Parse one value at ``index``; returns ``(node, end)``. Nodes: ``("object", start, end, [(key, node)])``,
    ``("array", start, end, [node])``, ``("value", start, end, python_value)``. Trailing commas are allowed."""
    char = text[index]
    if char == "{":
        members, position = [], _skip_space(text, index + 1)
        while text[position] != "}":
            if text[position] != '"':
                raise ValueError(f"expected a key at character {position}")
            key_end = _string_end(text, position)
            key = json.loads(text[position:key_end])
            position = _skip_space(text, key_end)
            if text[position] != ":":
                raise ValueError(f"expected ':' at character {position}")
            value, position = _parse(text, _skip_space(text, position + 1))
            members.append((key, value))
            position = _skip_space(text, position)
            if text[position] == ",":
                position = _skip_space(text, position + 1)
            elif text[position] != "}":
                raise ValueError(f"expected ',' or '}}' at character {position}")
        return ("object", index, position + 1, members), position + 1
    if char == "[":
        values, position = [], _skip_space(text, index + 1)
        while text[position] != "]":
            value, position = _parse(text, position)
            values.append(value)
            position = _skip_space(text, position)
            if text[position] == ",":
                position = _skip_space(text, position + 1)
            elif text[position] != "]":
                raise ValueError(f"expected ',' or ']' at character {position}")
        return ("array", index, position + 1, values), position + 1
    if char == '"':
        end = _string_end(text, index)
        return ("value", index, end, json.loads(text[index:end])), end
    end = index
    while end < len(text) and text[end] not in ",}] \t\r\n":
        end += 1
    if end == index:
        raise ValueError(f"unexpected '{char}' at character {index}")
    return ("value", index, end, json.loads(text[index:end])), end


def _objects(node):
    if node[0] == "object":
        yield node
        for _key, child in node[3]:
            yield from _objects(child)
    elif node[0] == "array":
        for child in node[3]:
            yield from _objects(child)


def _member(node, key: str):
    if node[0] != "object":
        return None
    for name, child in node[3]:
        if name == key:
            return child
    return None


def _member_value(node, key: str):
    child = _member(node, key)
    return child[3] if child is not None and child[0] == "value" else None
