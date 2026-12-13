# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Hair" (KIT-70): choose the person's hairstyle from a grid of pictures.

The panel's "Hair" box lists every hairstyle MPFB has installed as a tile with MPFB's own ``.thumb`` picture, and a
"None" tile. :func:`draw_hair` draws the box; the panel calls it through ``TOOL["draw"]`` (KIT-32), so the tool
file needs no change in the panel – like every other tool.

A click puts that hairstyle on the person through ``core/people.py`` (KIT-68): ``swap_asset`` makes the new hair
with MPFB, takes the old hair off in the same step, binds the new one to the person's armature and records the
choice on the body. MPFB fits and weights the mesh, so the hair moves with the ``mixamorig:Head`` bone. The choice
is saved with the ``.blend``; after a reload the box shows the same hairstyle, and its tile is drawn pressed (the
tile of the "None" choice when the person has no hair).

The button the panel draws under the grid is :data:`NAME` ("Refresh hair list"). It reads MPFB's folder again, so
a hairstyle installed while Blender runs appears on the next click.

MPFB's folder is read once, not on every panel redraw: the list and its pictures are kept in :data:`_cache`, keyed
by MPFB's data folder (a box that scanned the folder on every redraw would cost tens of milliseconds per hover).

An asset without a ``.thumb`` has no picture and is shown by its name. A picture that cannot be read is named in
the box and the other assets keep their pictures. Without a person, or without MPFB, the box says so instead of
drawing the grid.

The pictures live in the preview collection of ``core/person_previews.py``. This tool loads them but does not free
the collection, because another tool may show them too.
"""

from __future__ import annotations

import textwrap

import bpy

from ..core import people as people_module
from ..core import person_previews

KIND = "hair"
NAME = "Refresh hair list"
SECTION = "Hair"
BL_IDNAME = "kittens.person_hair"  # a grid tile: put this hairstyle on, or take the hair off
REFRESH_IDNAME = "kittens.refresh_hair"  # the panel's button: read MPFB's folder again
CLEAR_TEXT = "None"
CLEAR_ICON = "X"
COLUMNS = 4  # tiles per row: four small pictures fit the side panel
HOW_TO_WIDTH = 30  # characters per line for a message in the box (the sidebar's narrow width)
HOW_TO = (
    "Click a picture to put that hairstyle on the person; the old hair goes away. None takes the hair off. "
    "Refresh hair list reads MPFB's folder again."
)

_cache: dict[tuple, tuple] = {}  # MPFB's data folder and its message -> (AssetList, icons, problems)


def list_hair():
    """The hairstyles MPFB has installed with their pictures, and why there are none.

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
    """Forget the list and its pictures, so the next :func:`list_hair` reads MPFB's folder again."""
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


def draw_hair(layout) -> None:
    """Draw the Hair box (``TOOL["draw"]``): the styles as pictures, "None", or why there is no grid."""
    person, message = people_module.find_person()
    if person is None:
        _draw_message(layout, message)
        return
    assets, icons, problems = list_hair()
    if not assets.assets:
        _draw_message(layout, assets.message)
        return
    for problem in problems:
        _draw_message(layout, problem, icon="ERROR")
    current = person.current(KIND)
    layout.label(text=f"Hair now: {current}" if current else "Hair now: none")
    grid = layout.grid_flow(row_major=True, columns=COLUMNS, even_columns=True, even_rows=True, align=True)
    _draw_tile(grid, "", CLEAR_TEXT, active=not current, icon=CLEAR_ICON)
    for asset in assets.assets:
        key = person_previews.key(KIND, asset.name)
        if key in icons:  # the tile shows MPFB's picture instead of the name
            _draw_tile(grid, asset.name, "", active=asset.name == current, icon_value=icons[key])
        else:
            _draw_tile(grid, asset.name, asset.name, active=asset.name == current)


def _draw_tile(layout, hairstyle: str, text: str, active: bool = False, **options) -> None:
    """Draw one button of the grid; it applies ``hairstyle`` (empty takes the hair off)."""
    button = layout.operator(BL_IDNAME, text=text, depress=active, **options)
    button.hairstyle = hairstyle


def _draw_message(layout, message: str, icon: str = "INFO") -> None:
    """Draw an explanation in place of the grid, wrapped to the sidebar's width."""
    lines = textwrap.wrap(message, width=HOW_TO_WIDTH) or [message]
    for index, line in enumerate(lines):
        layout.label(text=line, icon=icon if index == 0 else "NONE")


class KITTENS_OT_person_hair(bpy.types.Operator):
    """Put an MPFB hairstyle on the person, or take the hair off"""

    bl_idname = BL_IDNAME
    bl_label = "Choose hair"  # the grid tiles' label in the search menu and the undo tooltip
    bl_description = "Put the chosen hairstyle on the person; without a choice, take the hair off"
    bl_options = {"REGISTER", "UNDO"}

    # The tile sets it: the MPFB asset's name, or empty for the "None" tile.
    hairstyle: bpy.props.StringProperty(
        name="Hairstyle",
        description="The MPFB hairstyle to put on the person; empty takes the hair off",
        default="",
        options={"HIDDEN"},
    )

    def execute(self, context):
        person, message = people_module.find_person()
        if person is None:
            self.report({"ERROR"}, message)
            return {"CANCELLED"}
        try:
            people_module.swap_asset(person, KIND, self.hairstyle or None)
        except people_module.PeopleError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        if self.hairstyle:
            self.report({"INFO"}, f"'{self.hairstyle}' is on the person now.")
        else:
            self.report({"INFO"}, "The hair is off the person.")
        return {"FINISHED"}


class KITTENS_OT_refresh_hair(bpy.types.Operator):
    """Read MPFB's hairstyle folder and its pictures again"""

    bl_idname = REFRESH_IDNAME
    bl_label = NAME
    bl_description = "Read MPFB's hairstyle folder again, so a hairstyle installed while Blender runs appears"
    bl_options = {"REGISTER"}

    def execute(self, context):
        clear_cache()
        assets, _icons, _problems = list_hair()
        if assets.assets:
            self.report({"INFO"}, f"{len(assets.assets)} hairstyles are installed.")
        else:
            self.report({"INFO"}, assets.message)
        return {"FINISHED"}


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_refresh_hair,
    "how_to": HOW_TO,
    "draw": draw_hair,
}


def register():
    """Register the grid's own operator; the registry registers the box's button (:data:`TOOL`)."""
    bpy.utils.register_class(KITTENS_OT_person_hair)


def unregister():
    """Forget the cached list and remove the grid's operator again."""
    clear_cache()
    try:
        bpy.utils.unregister_class(KITTENS_OT_person_hair)
    except (RuntimeError, ValueError):
        pass  # already gone after a reload; nothing to remove
