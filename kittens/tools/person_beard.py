# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Facial hair" (KIT-72): choose the person's beard or moustache from a grid of pictures.

The panel's "Facial hair" box lists every beard and moustache MPFB has installed (its bodyparts pack) as a tile with
MPFB's own ``.thumb`` picture, and a "None" tile. :func:`draw_facial_hair` draws the box; the panel calls it through
``TOOL["draw"]`` (KIT-32), so the tool file needs no change in the panel – like every other tool.

A click puts that facial hair on the person through ``core/people.py`` (KIT-68): ``swap_asset`` makes the new mesh
with MPFB, takes the old facial hair off in the same step, binds the new one to the person's armature and records
the choice on the body. MPFB files beards and moustaches under ``clothes`` and tells them apart from other clothes
by the bodyparts pack's own record or by a word of their name (``beard``, ``moustache``, ``viking_beard`` …). One box
holds both, so a moustache replaces a beard and the other way round: a person wears one piece of facial hair.

MPFB fits and weights the mesh, and its weights can leave a part of a long beard on the neck. The Mixamo skeleton
has no jaw bone, so "moves with the jaw" means the head (decision 2026-12-13), and :func:`put_on_facial_hair` makes
that exact: every vertex of the new piece goes on the person's ``mixamorig:Head`` bone with weight 1, and its other
groups are removed. A beard is a mesh of its own, so nothing tears at the neck, and the facial hair turns with the
head (within 1 mm after a 30 degree turn). A rig without that bone keeps MPFB's weights; the armature is never
changed.

The choice is saved with the ``.blend``; after a reload the box shows the same facial hair, and its tile is drawn
pressed (the tile of the "None" choice when the person has none).

The button the panel draws under the grid is :data:`NAME` ("Refresh facial hair list"). It reads MPFB's folder
again, so a beard installed while Blender runs appears on the next click.

MPFB's folder is read once, not on every panel redraw: the list and its pictures are kept in :data:`_cache`, keyed
by MPFB's data folder (a box that scanned the folder on every redraw would cost tens of milliseconds per hover).

An asset without a ``.thumb`` has no picture and is shown by its name. A picture that cannot be read is named in
the box and the other assets keep their pictures. Without a person, without MPFB, or without the bodyparts pack (no
facial hair in MPFB's clothes folder) the box says so instead of drawing the grid.

The pictures live in the preview collection of ``core/person_previews.py``. This tool loads them but does not free
the collection, because the Hair box (KIT-70) shows pictures too.
"""

from __future__ import annotations

import textwrap

import bpy

from ..core import people as people_module
from ..core import person_previews

KIND = "beard"  # ``core/people.py`` files a moustache as facial hair too
HEAD_BONE = "mixamorig:Head"  # the bone the facial hair is put on, so it turns with the head
NAME = "Refresh facial hair list"
SECTION = "Facial hair"
BL_IDNAME = "kittens.person_beard"  # a grid tile: put this facial hair on, or take it off
REFRESH_IDNAME = "kittens.refresh_facial_hair"  # the panel's button: read MPFB's folder again
CLEAR_TEXT = "None"
CLEAR_ICON = "X"
COLUMNS = 4  # tiles per row: four small pictures fit the side panel
HOW_TO_WIDTH = 30  # characters per line for a message in the box (the sidebar's narrow width)
PACK_HINT = "Beards and moustaches come with MPFB's bodyparts pack; install it from MPFB's asset library."
HOW_TO = (
    "Click a picture to put that beard or moustache on the person; the old one goes away and the new one turns "
    "with the head. None takes it off. Refresh facial hair list reads MPFB's folder again."
)

_cache: dict[tuple, tuple] = {}  # MPFB's data folder and its message -> (AssetList, icons, problems)


def put_on_facial_hair(person, name: str | None) -> bpy.types.Object | None:
    """Put the facial hair ``name`` on the person (None takes it off); returns the new mesh.

    :func:`core.people.swap_asset` makes the piece with MPFB, removes the old one and records the choice; this
    function then puts every vertex of the new mesh on the person's ``mixamorig:Head`` bone (see
    :func:`_put_on_head`). A failure of MPFB is a :class:`core.people.PeopleError`, as before.
    """
    added = people_module.swap_asset(person, KIND, name)
    if added is not None and added.type == "MESH":
        _put_on_head(person.armature, added)
    return added


def _put_on_head(armature, obj) -> bool:
    """Weight every vertex of ``obj`` to the armature's Head bone and remove its other groups.

    MPFB's weights leave the lowest strands of a beard on the neck; the head bone turns, the neck bone does not, so
    such a beard would lag behind the chin (up to tens of millimetres after a 30 degree turn). A beard is a mesh of
    its own, so putting all of it on the head tears nothing. False, and the weights left as MPFB made them, when the
    armature has no Head bone (a rig that is not Mixamo's).
    """
    if armature is None or HEAD_BONE not in armature.data.bones:
        return False
    obj.vertex_groups.clear()
    group = obj.vertex_groups.new(name=HEAD_BONE)
    group.add(list(range(len(obj.data.vertices))), 1.0, "REPLACE")
    return True


def list_facial_hair():
    """The beards and moustaches MPFB has installed with their pictures, and why there are none.

    The first call reads MPFB's folder and its pictures; later calls answer from :data:`_cache`, so a panel redraw
    costs nothing. :func:`clear_cache` makes the next call read the folder again.
    """
    data_dir, message = people_module.mpfb_data()
    key = (str(data_dir) if data_dir is not None else "", message)
    cached = _cache.get(key)
    if cached is None:
        assets = people_module.list_assets(KIND, data_dir=data_dir)
        icons, problems = load_icons(assets.assets)
        cached = _cache[key] = (assets, icons, problems)
    return cached


def clear_cache() -> None:
    """Forget the list and its pictures, so the next :func:`list_facial_hair` reads MPFB's folder again."""
    _cache.clear()


def load_icons(assets) -> tuple[dict[str, int], list[str]]:
    """Load the picture of every asset and return ``({key: icon id}, [problems])``.

    One asset with a broken picture must not cost the others their pictures: its problem is returned and the box
    shows that asset by its name (``core/person_previews.py`` says which file is broken).
    """
    icons: dict[str, int] = {}
    problems: list[str] = []
    for asset in assets:
        try:
            icons.update(person_previews.load([asset]))
        except person_previews.PersonPreviewError as error:
            problems.append(str(error))
    return icons, problems


def draw_facial_hair(layout) -> None:
    """Draw the Facial hair box (``TOOL["draw"]``): the beards as pictures, "None", or why there is no grid."""
    person, message = people_module.find_person()
    if person is None:
        _draw_message(layout, message)
        return
    assets, icons, problems = list_facial_hair()
    if not assets.assets:
        _draw_message(layout, assets.message)
        if people_module.NO_MPFB not in assets.message:
            _draw_message(layout, PACK_HINT, icon="NONE")
        return
    for problem in problems:
        _draw_message(layout, problem, icon="ERROR")
    current = person.current(KIND)
    layout.label(text=f"Facial hair now: {current}" if current else "Facial hair now: none")
    grid = layout.grid_flow(row_major=True, columns=COLUMNS, even_columns=True, even_rows=True, align=True)
    _draw_tile(grid, "", CLEAR_TEXT, active=not current, icon=CLEAR_ICON)
    for asset in assets.assets:
        key = person_previews.key(KIND, asset.name)
        if key in icons:  # the tile shows MPFB's picture instead of the name
            _draw_tile(grid, asset.name, "", active=asset.name == current, icon_value=icons[key])
        else:
            _draw_tile(grid, asset.name, asset.name, active=asset.name == current)


def _draw_tile(layout, facial_hair: str, text: str, active: bool = False, **options) -> None:
    """Draw one button of the grid; it applies ``facial_hair`` (empty takes the facial hair off)."""
    button = layout.operator(BL_IDNAME, text=text, depress=active, **options)
    button.facial_hair = facial_hair


def _draw_message(layout, message: str, icon: str = "INFO") -> None:
    """Draw an explanation in place of the grid, wrapped to the sidebar's width."""
    lines = textwrap.wrap(message, width=HOW_TO_WIDTH) or [message]
    for index, line in enumerate(lines):
        layout.label(text=line, icon=icon if index == 0 else "NONE")


class KITTENS_OT_person_beard(bpy.types.Operator):
    """Put MPFB's beard or moustache on the person, or take the facial hair off"""

    bl_idname = BL_IDNAME
    bl_label = "Choose facial hair"  # the grid tiles' label in the search menu and the undo tooltip
    bl_description = "Put the chosen beard or moustache on the person; without a choice, take the facial hair off"
    bl_options = {"REGISTER", "UNDO"}

    # The tile sets it: the MPFB asset's name, or empty for the "None" tile.
    facial_hair: bpy.props.StringProperty(
        name="Facial hair",
        description="The MPFB beard or moustache to put on the person; empty takes the facial hair off",
        default="",
        options={"HIDDEN"},
    )

    def execute(self, context):
        person, message = people_module.find_person()
        if person is None:
            self.report({"ERROR"}, message)
            return {"CANCELLED"}
        try:
            put_on_facial_hair(person, self.facial_hair or None)
        except people_module.PeopleError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        if self.facial_hair:
            self.report({"INFO"}, f"'{self.facial_hair}' is on the person now.")
        else:
            self.report({"INFO"}, "The facial hair is off the person.")
        return {"FINISHED"}


class KITTENS_OT_refresh_facial_hair(bpy.types.Operator):
    """Read MPFB's clothes folder and its pictures again"""

    bl_idname = REFRESH_IDNAME
    bl_label = NAME
    bl_description = "Read MPFB's folder again, so a beard installed while Blender runs appears"
    bl_options = {"REGISTER"}

    def execute(self, context):
        clear_cache()
        assets, _icons, _problems = list_facial_hair()
        if assets.assets:
            self.report({"INFO"}, f"{len(assets.assets)} beards and moustaches are installed.")
        else:
            self.report({"INFO"}, assets.message)
        return {"FINISHED"}


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_refresh_facial_hair,
    "how_to": HOW_TO,
    "draw": draw_facial_hair,
}


def register():
    """Register the grid's own operator; the registry registers the box's button (:data:`TOOL`)."""
    bpy.utils.register_class(KITTENS_OT_person_beard)


def unregister():
    """Forget the cached list and remove the grid's operator again."""
    clear_cache()
    try:
        bpy.utils.unregister_class(KITTENS_OT_person_beard)
    except (RuntimeError, ValueError):
        pass  # already gone after a reload; nothing to remove
