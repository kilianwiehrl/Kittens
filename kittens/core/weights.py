# SPDX-License-Identifier: GPL-2.0-or-later
"""Armour weights (KIT-76): copy the bone weights of the person's skin onto an armour piece.

An armour piece follows the person's skeleton the way the game's ``tools/models/fit_gear.py`` skins its gear: every
vertex of the piece takes the bone weights of the **nearest point of the skin** (interpolated inside the skin's
triangle), and the piece gets an Armature modifier on the person's armature. Two presets say what happens next:

- **Stiff plate** (:data:`STIFF`): every connected part of the piece hangs on one bone – the bone that carries the
  most weight in that part. A part then moves as one, so a plate never bends or stretches.
- **Soft cloth** (:data:`SOFT`): the copied weights are smoothed over the piece's edges (as the game does), so
  cloth bends gently between bones instead of tearing at the seams.

Both end the way glTF and the game's skinning need it: at most :data:`MAX_BONES` bones a vertex, tiny weights
dropped, and every vertex's weights summing to 1. A vertex near skin without weights takes the nearest bone.

The skin is the person's body mesh in its rest shape; the piece is read in its rest shape too (its own mesh, not
the posed one), so the click gives the same weights in any pose. Only the vertex groups named after the armature's
bones are replaced; other groups of the piece stay. The armature is never changed.

Everything here is plain data work on ``bpy.data`` – no operator, no selection – so the tool's button is one undo
step and the tests can call it in a headless Blender.
"""

from __future__ import annotations

from dataclasses import dataclass

import bmesh
import bpy
import numpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.interpolate import poly_3d_calc

from . import people

STIFF = "STIFF"
SOFT = "SOFT"
PRESETS = (
    (STIFF, "Stiff plate", "Every connected part of the piece moves as one, on the bone it sits on most"),
    (SOFT, "Soft cloth", "Weights are smoothed over the piece, so it bends gently with the body"),
)
MAX_BONES = 4  # bones per vertex: the glTF limit and what the game's skinning takes
MIN_WEIGHT = 0.01  # weights below this are dropped before the sum is made 1 (as fit_gear.py does)
SMOOTH_PASSES = 4  # Soft cloth: smoothing passes over the piece's edges (fit_gear.py's default --smooth)
SKIN_LIMIT = 0.5  # a body vertex is skin when its "body" group weight is above this (MPFB's helper meshes are not)
MODIFIER_NAME = "Armature"
GEAR_PREFIX = "gear_"


class WeightsError(Exception):
    """The weights cannot be copied; the message says what is missing."""


@dataclass
class Result:
    """What :func:`copy_weights` did: the bones the piece uses now and how many connected parts it has."""

    piece: bpy.types.Object
    armature: bpy.types.Object
    preset: str
    bones: list[str]
    parts: int


# --- finding the person of a piece -----------------------------------------------------------------------------


def person_of(piece) -> tuple[bpy.types.Object | None, bpy.types.Object | None, str]:
    """Return ``(armature, body, problem)`` for ``piece``: the person whose skin it copies.

    The person is the one the piece already hangs on (a parent with a ``mixamorig:Hips`` bone, or an Armature
    modifier) – the armour stage holds one person per piece – else the person of the file (:func:`people.find_person`).
    """
    rig = _own_rig(piece)
    if rig is None:
        person, problem = people.find_person()
        if person is None:
            return None, None, problem
        rig = person.armature
    body = body_of(rig, exclude=piece)
    if body is None:
        return rig, None, f"No person in this file: the armature {rig.name} has no body mesh bound to it."
    return rig, body, ""


def body_of(rig, exclude=None) -> bpy.types.Object | None:
    """The body mesh bound to ``rig``: the one with MPFB's ``body`` group first, then the one with most vertices.

    ``exclude`` (the piece) and every gear piece are never the body, even when they hang on the same armature.
    """
    meshes = [
        obj
        for obj in bpy.data.objects
        if obj.type == "MESH"
        and obj is not exclude
        and not obj.name.startswith(GEAR_PREFIX)
        and _belongs(obj, rig)
    ]
    if not meshes:
        return None
    return min(
        meshes,
        key=lambda obj: (0 if people.BODY_GROUP in obj.vertex_groups else 1, -len(obj.data.vertices), obj.name),
    )


def piece_problem(piece, body=None) -> str:
    """Why ``piece`` cannot get weights ("" when it can): nothing selected, not a mesh, the body itself, empty."""
    if piece is None:
        return "Select the armour piece first: click it in the 3D view."
    if piece.type != "MESH":
        return f"'{piece.name}' is not a mesh. Select the armour piece (a mesh) first."
    if body is not None and piece is body:
        return f"'{piece.name}' is the person's body. Select the armour piece instead."
    if not piece.data.vertices:
        return f"'{piece.name}' has no vertices."
    return ""


# --- the weights -------------------------------------------------------------------------------------------------


def copy_weights(piece, preset: str = STIFF, rig=None, body=None) -> Result:
    """Give ``piece`` the bone weights of the person's skin and an Armature modifier on the person's armature.

    ``preset`` is :data:`STIFF` or :data:`SOFT`. ``rig`` and ``body`` skip the search for the person. Raises
    :class:`WeightsError` when there is no person or the piece cannot be weighted.
    """
    if preset not in (STIFF, SOFT):
        raise WeightsError(f"Unknown preset '{preset}': use {STIFF} or {SOFT}.")
    if rig is None or body is None:
        found_rig, found_body, problem = person_of(piece)
        if problem:
            raise WeightsError(problem)
        rig, body = rig or found_rig, body or found_body
    problem = piece_problem(piece, body)
    if problem:
        raise WeightsError(problem)
    bones = deform_bones(rig)
    if not bones:
        raise WeightsError(f"The armature {rig.name} has no bones to hang the piece on.")
    weights = sample_weights(piece, body, rig, bones)
    edges = _edges(piece)
    parts = _parts(len(piece.data.vertices), edges)
    if preset == STIFF:
        weights = stiffen(weights, parts)
    else:
        weights = smooth(weights, edges)
    weights = limit(weights)
    used = write_groups(piece, bones, weights)
    hang(piece, rig)
    return Result(piece, rig, preset, used, int(parts.max()) + 1 if len(parts) else 0)


def deform_bones(rig) -> list[str]:
    """The armature's deforming bones, in the armature's order."""
    return [bone.name for bone in rig.data.bones if bone.use_deform]


def sample_weights(piece, body, rig, bones) -> numpy.ndarray:
    """The raw copy: per piece vertex, the bone weights of the nearest point of the skin (rows: vertices).

    The weights of the skin triangle's corners are mixed by where the nearest point lies in it. A vertex whose
    skin has no weights at all takes the bone nearest to it.
    """
    skin_points, triangles, skin_weights = _skin(body, bones)
    piece_points = _world_points(piece)
    result = numpy.zeros((len(piece_points), len(bones)))
    tree = BVHTree.FromPolygons(skin_points, triangles, all_triangles=True) if triangles else None
    for index, point in enumerate(piece_points):
        if tree is not None:
            location, _normal, face, _distance = tree.find_nearest(point)
            if face is not None:
                corners = triangles[face]
                mix = poly_3d_calc([skin_points[corner] for corner in corners], location)
                for corner, share in zip(corners, mix):
                    result[index] += share * skin_weights[corner]
        if result[index].sum() <= 0.0:
            result[index, _nearest_bone(rig, bones, point)] = 1.0
    return result


def stiffen(weights: numpy.ndarray, parts: numpy.ndarray) -> numpy.ndarray:
    """Stiff plate: every vertex of a connected part gets weight 1 on the bone that carries most of the part."""
    stiff = numpy.zeros_like(weights)
    for part in numpy.unique(parts):
        members = parts == part
        bone = int(numpy.argmax(weights[members].sum(axis=0)))
        stiff[members, bone] = 1.0
    return stiff


def smooth(weights: numpy.ndarray, edges: numpy.ndarray, passes: int = SMOOTH_PASSES) -> numpy.ndarray:
    """Soft cloth: each pass mixes a vertex's weights half and half with its neighbours' mean (as fit_gear.py)."""
    if not len(edges):
        return weights
    count = numpy.bincount(edges.ravel(), minlength=len(weights)).astype(float)[:, None]
    for _ in range(passes):
        total = numpy.zeros_like(weights)
        numpy.add.at(total, edges[:, 0], weights[edges[:, 1]])
        numpy.add.at(total, edges[:, 1], weights[edges[:, 0]])
        weights = numpy.where(count > 0, 0.5 * weights + 0.5 * total / numpy.maximum(count, 1.0), weights)
    return weights


def limit(weights: numpy.ndarray) -> numpy.ndarray:
    """At most :data:`MAX_BONES` bones a vertex, tiny weights dropped, every row summing to 1."""
    weights = weights.copy()
    if weights.shape[1] > MAX_BONES:
        weakest = numpy.argsort(weights, axis=1)[:, :-MAX_BONES]
        numpy.put_along_axis(weights, weakest, 0.0, axis=1)
    strongest = numpy.argmax(weights, axis=1)
    weights[weights < MIN_WEIGHT] = 0.0
    rows = numpy.arange(len(weights))
    empty = weights.sum(axis=1) <= 0.0
    weights[rows[empty], strongest[empty]] = 1.0  # a vertex keeps at least its strongest bone
    return weights / weights.sum(axis=1, keepdims=True)


def write_groups(piece, bones, weights: numpy.ndarray) -> list[str]:
    """Replace the piece's bone groups with one group per bone it uses; return those bones' names."""
    bone_set = set(bones)
    for group in [group for group in piece.vertex_groups if group.name in bone_set]:
        piece.vertex_groups.remove(group)
    used = []
    for column, name in enumerate(bones):
        members = numpy.nonzero(weights[:, column])[0]
        if not len(members):
            continue
        group = piece.vertex_groups.new(name=name)
        for vertex in members:
            group.add([int(vertex)], float(weights[vertex, column]), "REPLACE")
        used.append(name)
    return used


def hang(piece, rig) -> None:
    """Put one Armature modifier on ``piece`` that uses ``rig``; another armature's modifier is taken off.

    A piece parented to a bone of the rig would move twice (by the bone and by the modifier), so it is parented to
    the rig object instead, keeping where it is.
    """
    armature_modifiers = [modifier for modifier in piece.modifiers if modifier.type == "ARMATURE"]
    keep = next((modifier for modifier in armature_modifiers if modifier.object is rig), None)
    if keep is None and armature_modifiers:
        keep = armature_modifiers[0]
    for modifier in armature_modifiers:
        if modifier is not keep:
            piece.modifiers.remove(modifier)
    if keep is None:
        keep = piece.modifiers.new(MODIFIER_NAME, "ARMATURE")
    keep.object = rig
    keep.use_vertex_groups = True
    keep.use_bone_envelopes = False
    if piece.parent is rig and piece.parent_type != "OBJECT":
        world = piece.matrix_world.copy()
        piece.parent_type = "OBJECT"
        piece.matrix_world = world


# --- reading the meshes ----------------------------------------------------------------------------------------


def _skin(body, bones):
    """The skin in world space: points, triangles and each point's bone weights (one row per point).

    Only the body's skin counts: with MPFB's ``body`` group, vertices outside it (helper meshes) are left out.
    """
    bm = bmesh.new()
    try:
        bm.from_mesh(body.data)
        deform = bm.verts.layers.deform.active
        skin_group = body.vertex_groups.get(people.BODY_GROUP)
        if skin_group is not None and deform is not None:
            gone = [vert for vert in bm.verts if vert[deform].get(skin_group.index, 0.0) <= SKIN_LIMIT]
            bmesh.ops.delete(bm, geom=gone, context="VERTS")
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
        bm.verts.index_update()
        columns = {
            group.index: bones.index(group.name) for group in body.vertex_groups if group.name in bones
        }
        matrix = body.matrix_world
        points = [matrix @ vert.co for vert in bm.verts]
        weights = numpy.zeros((len(points), len(bones)))
        if deform is not None:
            for vert in bm.verts:
                for group, weight in vert[deform].items():
                    column = columns.get(group)
                    if column is not None:
                        weights[vert.index, column] = weight
        triangles = [tuple(vert.index for vert in face.verts) for face in bm.faces]
    finally:
        bm.free()
    return points, triangles, weights


def _world_points(obj) -> list[Vector]:
    """The object's own (rest) vertices in world space."""
    matrix = obj.matrix_world
    return [matrix @ vertex.co for vertex in obj.data.vertices]


def _edges(obj) -> numpy.ndarray:
    """The mesh's edges as an ``(n, 2)`` array of vertex indices."""
    edges = numpy.empty(len(obj.data.edges) * 2, dtype=numpy.int64)
    obj.data.edges.foreach_get("vertices", edges)
    return edges.reshape(-1, 2)


def _parts(count: int, edges: numpy.ndarray) -> numpy.ndarray:
    """The connected part of each vertex (0, 1, …), found over the edges."""
    parent = list(range(count))

    def root(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for a, b in edges:
        ra, rb = root(int(a)), root(int(b))
        if ra != rb:
            parent[rb] = ra
    roots = [root(index) for index in range(count)]
    numbers: dict[int, int] = {}
    return numpy.array([numbers.setdefault(r, len(numbers)) for r in roots], dtype=numpy.int64)


def _nearest_bone(rig, bones, point) -> int:
    """The column of the bone whose rest segment is nearest to ``point`` (world space)."""
    local = rig.matrix_world.inverted() @ point
    best, best_distance = 0, float("inf")
    for column, name in enumerate(bones):
        bone = rig.data.bones[name]
        head, tail = bone.head_local, bone.tail_local
        segment = tail - head
        length = segment.length_squared
        share = 0.0 if length == 0.0 else max(0.0, min(1.0, (local - head).dot(segment) / length))
        distance = (local - (head + segment * share)).length
        if distance < best_distance:
            best, best_distance = column, distance
    return best


def _belongs(obj, rig) -> bool:
    """True when ``obj`` is the rig's child or is skinned to it."""
    if obj.parent is rig:
        return True
    return any(modifier.type == "ARMATURE" and modifier.object is rig for modifier in obj.modifiers)


def _own_rig(piece):
    """The person armature the piece already hangs on: its Armature modifier's, else a parent's up the chain."""
    if piece is None:
        return None
    for modifier in getattr(piece, "modifiers", ()):
        rig = modifier.object if modifier.type == "ARMATURE" else None
        if rig is not None and people.HIPS_BONE in rig.data.bones:
            return rig
    parent = piece.parent
    while parent is not None:
        if parent.type == "ARMATURE" and people.HIPS_BONE in parent.data.bones:
            return parent
        parent = parent.parent
    return None
