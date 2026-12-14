# SPDX-License-Identifier: GPL-2.0-or-later
"""Poke-through (KIT-77): find where an armour piece pokes through the body or another gear piece.

The check works on the **current frame**: the piece, the person's body and the other gear pieces are read as Blender
shows them now (posed by their Armature modifiers), all in world space. A vertex of the piece pokes through when it
lies inside one of them:

- the **body** is the person's skin (``core/weights.py``'s :func:`~kittens.core.weights.body_of`; with MPFB's
  ``body`` group only the skin, not the helper meshes);
- **another gear piece** is a visible mesh ``gear_<slot>`` on the same person. Hidden pieces do not count, so an
  alternative piece (two helmets in one file) can be hidden and is not reported.

"Inside" is decided at the nearest point of the other surface: the vertex is inside when it lies behind that
surface's face (against its normal) by more than :data:`TOLERANCE`. The body is a solid, so any depth counts. A gear
piece is a thin shell worn in layers, so only a vertex at most :data:`GEAR_DEPTH` behind its face counts: deeper, the
vertex belongs to a layer worn under that piece (a shirt under a vest), which is not poking through.

:func:`show` marks the result on the piece: a colour attribute :data:`ATTRIBUTE` (red where it pokes through, white
elsewhere) that becomes the mesh's active colour, so the 3D view shows it in Solid mode with "Attribute" colours.
:func:`clear` removes the attribute again and restores the mesh's earlier active colour, so a saved ``.glb`` carries
no marks. The armature, the body and the other pieces are never changed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import bmesh
import bpy
from mathutils.bvhtree import BVHTree

from . import weights

ATTRIBUTE = "kittens_poke_through"  # the colour attribute holding the marks
PREVIOUS_KEY = "kittens_poke_previous_colour"  # the mesh's active colour before the marks (custom property)
RED = (1.0, 0.0, 0.0, 1.0)
WHITE = (1.0, 1.0, 1.0, 1.0)
TOLERANCE = 0.001  # 1 mm: a vertex this close to the surface (inside or out) only touches it
GEAR_DEPTH = 0.01  # 1 cm: deeper behind a gear piece's face is a layer worn under it, not poking through


class ClippingError(Exception):
    """The check cannot run; the message says what is missing."""


@dataclass
class Result:
    """What :func:`find` found: the piece's vertices inside the body and inside each other gear piece."""

    piece: bpy.types.Object
    body: str = ""  # the body's name ("" when the person has none)
    in_body: list[int] = field(default_factory=list)
    in_gear: dict[str, list[int]] = field(default_factory=dict)  # gear piece name -> vertex indices
    checked: list[str] = field(default_factory=list)  # the names of the objects checked against

    @property
    def inside(self) -> list[int]:
        """Every vertex that pokes through something, each once, in index order."""
        found = set(self.in_body)
        for indices in self.in_gear.values():
            found.update(indices)
        return sorted(found)

    @property
    def count(self) -> int:
        return len(self.inside)


def describe(count: int) -> str:
    """The count in words: "Nothing pokes through", "1 place pokes through", "12 places poke through"."""
    if count <= 0:
        return "Nothing pokes through"
    if count == 1:
        return "1 place pokes through"
    return f"{count} places poke through"


# --- what the piece is checked against ---------------------------------------------------------------------------


def others_of(piece, rig) -> list[bpy.types.Object]:
    """The other gear pieces the piece can poke into: visible meshes ``gear_<slot>`` on the same person."""
    if rig is None:
        return []
    return sorted(
        (
            obj
            for obj in bpy.data.objects
            if obj is not piece
            and obj.type == "MESH"
            and obj.name.startswith(weights.GEAR_PREFIX)
            and weights._belongs(obj, rig)
            and _visible(obj)
        ),
        key=lambda obj: obj.name,
    )


def find(piece, depsgraph=None, body=None, others=None) -> Result:
    """Check ``piece`` in the current frame; return which of its vertices are inside the body or other gear.

    ``body`` and ``others`` skip the search for the person's body and the other pieces. Raises
    :class:`ClippingError` when the piece is not a usable mesh or no person is found.
    """
    if body is None:
        _rig, body, problem = weights.person_of(piece)
        if problem:
            raise ClippingError(problem)
        if others is None:
            others = others_of(piece, _rig)
    problem = weights.piece_problem(piece, body)
    if problem:
        raise ClippingError(problem)
    others = list(others or [])
    depsgraph = depsgraph if depsgraph is not None else bpy.context.evaluated_depsgraph_get()
    points = posed_points(piece, depsgraph)
    result = Result(piece, body=body.name, checked=[body.name] + [obj.name for obj in others])
    result.in_body = _inside(points, _tree(body, depsgraph, skin_only=True), depth=None)
    for other in others:
        hits = _inside(points, _tree(other, depsgraph), depth=GEAR_DEPTH)
        if hits:
            result.in_gear[other.name] = hits
    return result


def posed_points(obj, depsgraph) -> list:
    """The object's vertices as shown now (modifiers and pose applied), in world space.

    A modifier that changes the vertex count (e.g. Subdivision) makes the posed vertices no longer match the
    piece's own; then the piece's own (rest) vertices are used, so every mark still lands on a real vertex.
    """
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        if len(mesh.vertices) == len(obj.data.vertices):
            matrix = evaluated.matrix_world
            return [matrix @ vertex.co for vertex in mesh.vertices]
    finally:
        evaluated.to_mesh_clear()
    return [obj.matrix_world @ vertex.co for vertex in obj.data.vertices]


def _tree(obj, depsgraph, skin_only: bool = False):
    """A BVH tree of ``obj`` as shown now, in world space; ``None`` when it has no faces.

    ``skin_only``: with MPFB's ``body`` group, only the skin (the group's vertices) is kept, as KIT-76 does.
    """
    bm = bmesh.new()
    try:
        bm.from_object(obj, depsgraph)
        if skin_only:
            deform = bm.verts.layers.deform.active
            skin = obj.vertex_groups.get(weights.people.BODY_GROUP)
            if skin is not None and deform is not None:
                gone = [vert for vert in bm.verts if vert[deform].get(skin.index, 0.0) <= weights.SKIN_LIMIT]
                bmesh.ops.delete(bm, geom=gone, context="VERTS")
        bm.transform(obj.evaluated_get(depsgraph).matrix_world)
        bm.normal_update()
        if not bm.faces:
            return None
        return BVHTree.FromBMesh(bm)
    finally:
        bm.free()


def _inside(points, tree, depth) -> list[int]:
    """The indices of ``points`` behind the tree's nearest face by more than :data:`TOLERANCE` (up to ``depth``)."""
    if tree is None:
        return []
    found = []
    for index, point in enumerate(points):
        location, normal, _face, distance = tree.find_nearest(point)
        if location is None or distance <= TOLERANCE:
            continue
        if depth is not None and distance > depth:
            continue
        if (point - location).dot(normal) < 0.0:
            found.append(index)
    return found


def _visible(obj) -> bool:
    try:
        return obj.visible_get()
    except RuntimeError:
        return False  # not in the view layer: not shown, so not worn


# --- the marks ---------------------------------------------------------------------------------------------------


def mark(piece, inside) -> int:
    """Colour the piece's vertices: red for ``inside``, white for the rest; return how many are red.

    The attribute :data:`ATTRIBUTE` is made (or reused) and becomes the mesh's active colour; the earlier active
    colour is remembered so :func:`clear` can give it back.
    """
    mesh = piece.data
    colours = mesh.color_attributes
    attribute = colours.get(ATTRIBUTE)
    if attribute is not None and (attribute.domain != "POINT" or attribute.data_type != "FLOAT_COLOR"):
        colours.remove(attribute)
        attribute = None
    if attribute is None:
        previous = colours.active_color_name if colours.active_color is not None else ""
        mesh[PREVIOUS_KEY] = previous
        attribute = colours.new(ATTRIBUTE, "FLOAT_COLOR", "POINT")
    red = set(int(index) for index in inside)
    flat = []
    for index in range(len(mesh.vertices)):
        flat.extend(RED if index in red else WHITE)
    attribute.data.foreach_set("color", flat)
    colours.active_color = attribute
    mesh.update()
    return len(red)


def marked(piece) -> int | None:
    """How many vertices the piece's marks show red; ``None`` when the piece has no marks."""
    mesh = getattr(piece, "data", None)
    colours = getattr(mesh, "color_attributes", None)
    attribute = colours.get(ATTRIBUTE) if colours is not None else None
    if attribute is None:
        return None
    flat = [0.0] * (len(attribute.data) * 4)
    attribute.data.foreach_get("color", flat)
    return sum(1 for index in range(0, len(flat), 4) if flat[index + 1] < 0.5)  # red: no green


def show(piece, depsgraph=None, body=None, others=None) -> Result:
    """Check ``piece`` (:func:`find`) and mark the result on it (:func:`mark`)."""
    result = find(piece, depsgraph, body=body, others=others)
    mark(piece, result.inside)
    return result


def clear(piece) -> bool:
    """Remove the marks of ``piece`` and give back its earlier active colour; ``True`` when there were marks."""
    mesh = getattr(piece, "data", None)
    colours = getattr(mesh, "color_attributes", None)
    if colours is None:
        return False
    attribute = colours.get(ATTRIBUTE)
    previous = mesh.get(PREVIOUS_KEY, "")
    if PREVIOUS_KEY in mesh:
        del mesh[PREVIOUS_KEY]
    if attribute is None:
        return False
    colours.remove(attribute)
    earlier = colours.get(previous) if previous else None
    if earlier is not None:
        colours.active_color = earlier
    mesh.update()
    return True


def clear_all() -> list[str]:
    """Remove the marks from every mesh in the file; return the names of the objects that had marks."""
    cleared = []
    for obj in bpy.data.objects:
        if obj.type == "MESH" and clear(obj):
            cleared.append(obj.name)
    return cleared
