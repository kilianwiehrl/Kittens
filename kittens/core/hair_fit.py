# SPDX-License-Identifier: GPL-2.0-or-later
"""Hair under helmets (KIT-71): trim the person's hair for good so it fits under its helmets.

Hair must never poke through the game's helmets and masks. The decision of 2026-12-13 is that the hair is
**trimmed**, not hidden per helmet: hiding a hairstyle under a helmet needs a game change, a trim only moves the
vertices the person saves. :func:`fit` moves every hair vertex that sticks out of the helmet pieces to a point
inside **every** one of them, so the hair fits under the tightest helmet the person wears. A vertex that is
already inside all of them is not touched, and the hair keeps its bone weights and the armature, so it still
follows ``mixamorig:Head``.

**Which pieces are helmets.** The game's ``tools/models/fit_gear.py`` puts every gear piece into the person's file
as a mesh named ``gear_<name>`` and hangs it on one bone of the slot: the ``helmet`` and ``mask_helmet`` slots are
its ``RIGID_SLOTS``, so a helmet is a ``gear_`` mesh whose vertices hang on ``mixamorig:Head`` alone, at weight
1.0. The ``.blend`` does not keep the slot itself; the weights are what tells a helmet from a hood of the ``head``
slot, which is skinned like the body. The weights are read on points spread over the mesh, because an imported
``.glb`` gives a piece a group for many bones whether it uses them or not. :func:`find` reports the pieces it uses
by name, so the user sees exactly which helmets and masks the hair is fitted under.

**How the hair is moved.** Each helmet's mesh is a closed shell (``fit_gear.py`` remeshes it into one). A hair
vertex is inside a shell when a line from the vertex crosses its surface an odd number of times
(``mathutils.bvhtree``). A vertex outside a shell goes along the line to an **anchor** – a point inside all shells,
normally the middle of the person's Head bone, else the nearest such point found on a grid over the space the
shells share – until it is inside every shell, found by bisection and pushed a little deeper so rounding cannot
leave it outside. Shells without a common inside (helmets that do not overlap)
are refused with a message: there is no point where the hair fits under all of them.

:func:`find` never raises for a file without a person, hair or helmets: it returns the reason in ``message``, which
the tool shows and uses to grey out its button. :func:`fit` raises :class:`HairFitError` with the same text.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from . import people as people_module

HEAD_BONE = "mixamorig:Head"  # the bone helmets and masks hang on (the game's RIGID_SLOTS)
BONE_PREFIX = "mixamorig:"  # every bone group of the Mixamo skeleton starts like this
GEAR_PREFIX = "gear_"  # the game's fit_gear.py names every gear piece gear_<name>
RIGID_WEIGHT = 0.999  # a rigid piece's one bone group has weight 1.0 on its vertices
SAMPLE_POINTS = 32  # how many points of a piece are read to show its bone group is used
RAY = Vector((0.5773, 0.5917, 0.5627))  # a line no helmet face is likely to lie along
RAY_STEPS = 64  # a shell has fewer crossings than this
BISECT_STEPS = 24  # about 6e-8 of the way to the anchor: well under a tenth of a millimetre
DEEPER_STEPS = (0.02, 0.1, 0.3)  # how much further than the surface to go, before a vertex counts as inside
GRID_STEPS = (9, 19)  # points per side of the search for an anchor: coarse first, finer when the coarse box misses
GRID_REFINEMENTS = 2  # how often the search narrows down to the cell around its best point

NO_PERSON = f"No person in this file: no armature with a {people_module.HIPS_BONE} bone."
NO_HAIR = "No hair on this person: pick a hairstyle first (Hair box)."
NO_HELMETS = (
    "No helmet or mask piece on this person: the gear pieces of the helmet and mask_helmet slots are missing."
)


class HairFitError(Exception):
    """The hair cannot be fitted under the helmets; the message says what is missing."""


@dataclass
class Helmets:
    """What the open file offers for the trim: the person's rig, its hair and its helmet/mask pieces."""

    rig: bpy.types.Object | None = None
    hair: list = field(default_factory=list)  # the hair meshes the person wears now
    pieces: list = field(default_factory=list)  # the helmet and mask_helmet pieces (gears rigid on the Head)
    message: str = ""  # why the trim cannot run ("" when it can)

    @property
    def ready(self) -> bool:
        """True when there is a person with hair and at least one helmet/mask piece."""
        return self.message == ""

    @property
    def names(self) -> list[str]:
        """The names of the helmet/mask pieces, in the order the box shows them."""
        return [piece.name for piece in self.pieces]

    @property
    def hair_names(self) -> list[str]:
        """The names of the hair meshes the trim changes."""
        return [obj.name for obj in self.hair]


@dataclass(frozen=True)
class TrimResult:
    """What one trim did: the hair meshes, the pieces and how many vertices moved."""

    moved: int
    kept: int
    hair: tuple[str, ...]
    pieces: tuple[str, ...]

    @property
    def summary(self) -> str:
        """A short line for the button, e.g. "42 hair vertices trimmed under 4 helmet/mask pieces"."""
        pieces = len(self.pieces)
        return (
            f"{self.moved} hair vertices trimmed under {pieces} "
            f"{'helmet/mask piece' if pieces == 1 else 'helmet/mask pieces'}"
        )


@dataclass(frozen=True)
class Shell:
    """One helmet's closed shell, in the file's world space, with its vertices for the anchor search."""

    name: str
    bvh: BVHTree
    points: list


def find(rig=None) -> Helmets:
    """Return the person's rig, hair and helmet pieces, or the reason why there is nothing to trim.

    Nothing is changed and no exception is raised for a file without a person, hair or helmets – the message says
    which is missing. ``rig`` skips the search for the person (the tests pass the rig they made).
    """
    rig = rig if rig is not None else head_rig()
    if rig is None:
        return Helmets(message=NO_PERSON)
    hair = hair_objects(rig)
    if not hair:
        return Helmets(rig=rig, message=NO_HAIR)
    pieces = helmet_objects(rig)
    if not pieces:
        return Helmets(rig=rig, hair=hair, message=NO_HELMETS)
    return Helmets(rig=rig, hair=hair, pieces=pieces)


def head_rig():
    """The person's armature: the first (by name) armature with a ``mixamorig:Hips`` bone, or None."""
    rigs = sorted(
        (obj for obj in bpy.data.objects if obj.type == "ARMATURE" and people_module.HIPS_BONE in obj.data.bones),
        key=lambda obj: obj.name.casefold(),
    )
    return rigs[0] if rigs else None


def hair_objects(rig) -> list:
    """The hair meshes the person wears now: meshes of the rig that MPFB (or Kittens) marks as hair."""
    found = [
        obj
        for obj in bpy.data.objects
        if obj.type == "MESH" and _belongs(obj, rig) and _is_hair(obj)
    ]
    return sorted(found, key=lambda obj: obj.name.casefold())


def helmet_objects(rig) -> list:
    """The gear pieces of the ``helmet`` and ``mask_helmet`` slots: ``gear_`` meshes rigid on the Head bone."""
    found = [
        obj
        for obj in bpy.data.objects
        if obj.type == "MESH"
        and obj.name.casefold().startswith(GEAR_PREFIX)
        and _belongs(obj, rig)
        and _rigid_bone(obj) == HEAD_BONE
    ]
    return sorted(found, key=lambda obj: obj.name.casefold())


def fit(rig=None) -> TrimResult:
    """Trim the person's hair into every helmet/mask shell and return what moved.

    A hair vertex that is already inside every shell is not touched; every other one is moved to the nearest point
    on the line to the anchor that is inside all shells, a little deeper. The hair keeps its vertex groups and the
    armature modifier, so it still follows the Head bone. Raises :class:`HairFitError` when there is no person,
    hair or helmet piece, or when the pieces have no common inside.
    """
    found = find(rig)
    if not found.ready:
        raise HairFitError(found.message)
    shells = [_shell(piece) for piece in found.pieces]
    anchor = _anchor(found, shells)
    if anchor is None:
        raise HairFitError(
            "The helmet and mask pieces have no space inside all of them, so no hair fits under all of them."
        )

    moved = 0
    kept = 0
    for obj in found.hair:
        matrix = obj.matrix_world.copy()
        inverse = matrix.inverted()
        for vertex in obj.data.vertices:
            world = matrix @ vertex.co
            if _inside_all(world, shells):
                kept += 1
                continue
            vertex.co = inverse @ _point_inside(world, anchor, shells)
            moved += 1
        obj.data.update()
    return TrimResult(moved=moved, kept=kept, hair=tuple(found.hair_names), pieces=tuple(found.names))


def contains(shell: Shell, point) -> bool:
    """True when ``point`` (world space) is inside ``shell``: a ray from it crosses the surface an odd number of times."""
    crossings = 0
    start = Vector(point)
    for _ in range(RAY_STEPS):
        hit = shell.bvh.ray_cast(start, RAY)
        if hit[0] is None:
            break
        crossings += 1
        start = hit[0] + RAY * 1e-6  # past the surface, so the same face is not met twice
    return crossings % 2 == 1


def _shell(piece) -> Shell:
    """The piece's mesh as a closed shell in world space (its rest shape: the trim runs on rest positions)."""
    matrix = piece.matrix_world.copy()
    points = [matrix @ vertex.co for vertex in piece.data.vertices]
    polygons = [tuple(polygon.vertices) for polygon in piece.data.polygons]
    return Shell(name=piece.name, bvh=BVHTree.FromPolygons(points, polygons, all_triangles=False), points=points)


def _anchor(found: Helmets, shells) -> Vector | None:
    """A point inside every shell, as near the Head bone's middle as the search finds (None when there is none).

    The cheap points come first – the Head bone, the hair's middle, a shell's middle. A real person often has none
    of them inside all of its helmets (they sit high, with the neck open), so :func:`_search_anchor` then looks
    over the space the shells share.
    """
    for candidate in _anchor_candidates(found, shells):
        if candidate is not None and _inside_all(candidate, shells):
            return candidate
    return _search_anchor(_bone_middle(found.rig) or _box_middle(_common_box(shells)), shells)


def _search_anchor(middle, shells) -> Vector | None:
    """The point inside all shells nearest to ``middle``, from a grid over the box the shells share.

    A coarse grid over the common box is tried first, then a finer one; the best hit is narrowed down to the cell
    around it, so the anchor is close to the head's middle and far enough inside every shell. None when the shells
    share no point (helmets that do not overlap) – then no hair fits under all of them.
    """
    box = _common_box(shells)
    if box is None or middle is None:
        return None
    best = None
    for steps in GRID_STEPS:
        best, step = _grid_best(box[0], box[1], middle, shells, steps)
        if best is not None:
            break
    if best is None:
        return None
    for _ in range(GRID_REFINEMENTS):
        refined, step = _grid_best(best - step, best + step, middle, shells, 4)
        if refined is not None:
            best = refined
    return best


def _grid_best(start, end, middle, shells, steps):
    """The point of a ``steps`` grid over the box ``start``..``end`` inside all shells nearest ``middle``.

    Returns ``(point, cell size)``; the point is None when no grid point is inside all shells.
    """
    size = Vector(end) - Vector(start)
    best = None
    best_distance = None
    for index_x in range(steps + 1):
        for index_y in range(steps + 1):
            for index_z in range(steps + 1):
                point = Vector(
                    (
                        start[0] + size.x * index_x / steps,
                        start[1] + size.y * index_y / steps,
                        start[2] + size.z * index_z / steps,
                    )
                )
                if not _inside_all(point, shells):
                    continue
                distance = (point - middle).length
                if best_distance is None or distance < best_distance:
                    best, best_distance = point, distance
    return best, size / steps


def _common_box(shells):
    """The box every shell shares (``(start, end)``), or None when their boxes do not overlap."""
    boxes = [(_min(shell.points), _max(shell.points)) for shell in shells if shell.points]
    if not boxes:
        return None
    start = Vector([max(box[0][axis] for box in boxes) for axis in range(3)])
    end = Vector([min(box[1][axis] for box in boxes) for axis in range(3)])
    if any(start[axis] > end[axis] for axis in range(3)):
        return None
    return start, end


def _box_middle(box):
    """The middle of a box from :func:`_common_box`, or None."""
    if box is None:
        return None
    return (box[0] + box[1]) / 2


def _min(points):
    """The lowest corner of a list of points (a vector with each axis' smallest value)."""
    return Vector([min(point[axis] for point in points) for axis in range(3)])


def _max(points):
    """The highest corner of a list of points (a vector with each axis' largest value)."""
    return Vector([max(point[axis] for point in points) for axis in range(3)])


def _anchor_candidates(found: Helmets, shells):
    """The points tried for the anchor, cheapest first (None entries are skipped)."""
    yield _bone_middle(found.rig)
    for name in ("head_local", "tail_local"):
        yield _bone_point(found.rig, name)
    yield _mean(
        [obj.matrix_world @ vertex.co for obj in found.hair for vertex in obj.data.vertices]
    )
    for shell in shells:
        yield _mean(shell.points)


def _bone_middle(rig):
    """The middle of the Head bone in world space (the middle of the head, where the hair may go)."""
    points = [_bone_point(rig, "head_local"), _bone_point(rig, "tail_local")]
    if any(point is None for point in points):
        return None
    return (points[0] + points[1]) / 2


def _bone_point(rig, attribute: str):
    """One end of the person's Head bone in world space, or None when the rig has no such bone."""
    bone = rig.data.bones.get(HEAD_BONE) if rig is not None else None
    if bone is None:
        return None
    return rig.matrix_world @ Vector(getattr(bone, attribute))


def _mean(points):
    """The middle of a list of points, or None for an empty list."""
    if not points:
        return None
    total = Vector((0.0, 0.0, 0.0))
    for point in points:
        total += point
    return total / len(points)


def _inside_all(point, shells) -> bool:
    """True when ``point`` is inside every shell (the hair must fit under the tightest helmet)."""
    return all(contains(shell, point) for shell in shells)


def _point_inside(point, anchor, shells) -> Vector:
    """The first point on the line from ``point`` to ``anchor`` that is inside every shell, a little deeper."""
    low, high = 0.0, 1.0  # low is outside, high (the anchor) is inside
    for _ in range(BISECT_STEPS):
        middle = (low + high) / 2
        if _inside_all(point.lerp(anchor, middle), shells):
            high = middle
        else:
            low = middle
    for step in DEEPER_STEPS:
        deeper = point.lerp(anchor, min(high + (1 - high) * step, 1.0))
        if _inside_all(deeper, shells):
            return deeper
    return point.lerp(anchor, high)


def _is_hair(obj) -> bool:
    """True for a hair mesh: Kittens' own marker, else MPFB's object type (both kept on the object)."""
    if _marker(obj, people_module.KIND_PROP).casefold() == "hair":
        return True
    kind = _marker(obj, people_module.OBJECT_TYPE_PROP) or _marker(obj, people_module.OBJECT_TYPE_ALIAS)
    return kind.casefold() == "hair"


def _rigid_bone(obj) -> str:
    """The one bone a piece is rigidly weighted to, or "" for a skinned piece or an unweighted one.

    ``fit_gear.py`` weights a rigid piece to one bone at 1.0 (``weigh``) and skins the others with the body's own
    weights (``skin``), which blend several bones. :data:`SAMPLE_POINTS` points spread over the whole mesh tell the
    two apart; the panel asks this on every redraw, so reading every point of every gear mesh would be too slow.
    The group list alone does not settle it: an imported ``.glb`` gives a piece a group for many bones whether it
    uses them or not.
    """
    vertices = obj.data.vertices
    if not len(vertices):
        return ""
    groups = obj.vertex_groups
    used = set()
    step = max(len(vertices) // SAMPLE_POINTS, 1)
    for index in range(0, len(vertices), step):
        for item in vertices[index].groups:
            if item.weight <= 0.0:
                continue
            name = groups[item.group].name
            if not name.startswith(BONE_PREFIX):
                continue
            if item.weight < RIGID_WEIGHT:
                return ""  # blended with another bone: a skinned piece
            used.add(name)
    return HEAD_BONE if used == {HEAD_BONE} else ""


def _belongs(obj, rig) -> bool:
    """True when ``obj`` is the rig's child (at any depth) or is skinned to it."""
    parent = obj.parent
    while parent is not None:
        if parent is rig:
            return True
        parent = parent.parent
    return any(
        modifier.type == "ARMATURE" and modifier.object is rig for modifier in obj.modifiers
    )


def _marker(obj, name: str) -> str:
    """One of MPFB's markers as text ("" when it has none).

    MPFB 2 registers its markers as properties of ``bpy.types.Object``, which ``obj.get`` does not see in Blender 5;
    a file from MPFB 1.x or without MPFB keeps them as plain ID properties, which are read too.
    """
    try:
        value = getattr(obj, name, "")
    except (AttributeError, TypeError):
        value = ""
    if isinstance(value, str) and value:
        return value
    try:
        value = obj.get(name)
    except (AttributeError, TypeError):
        return ""
    return value if isinstance(value, str) else ""


def register():
    pass  # nothing to register: this module provides functions for the tools


def unregister():
    pass
