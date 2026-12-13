# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Skin" (KIT-73): give a person another skin, and make it darker or lighter.

The panel's "Skin" box lists every skin MPFB has installed (``skins/*.mhmat`` with MPFB's own ``.thumb`` picture) as
a tile with its picture, and above the box's button it draws one slider: **Darker / lighter** – 0 is the skin as it
comes, negative is darker, positive is lighter. :func:`draw_skin` draws the box; the panel calls it through
``TOOL["draw"]`` (KIT-32), so the tool file needs no change in the panel.

**A click** puts that skin on the person through ``core/people.py`` (KIT-68): ``swap_asset`` calls MPFB's
``set_character_skin`` with ``GAMEENGINE`` – the way the game's own ``mpfb_human.py`` makes a person – takes the old
skin off, and records the choice on the body, so a reloaded file shows the same skin and its tile is drawn pressed.

**The tone** is written into the skin's picture, not into the shader: the tool keeps the skin's own picture and writes
a toned copy of it (``<picture>.kittens_tone``, packed into the ``.blend``), which the body's material uses. A glTF
export carries that copy, so the game shows the new tone; a base colour *factor* above 1 would be dropped on export,
and darkening alone would give no way back to a lighter tone. A skin without a picture (a plain base colour) changes
that colour instead – also a factor the export keeps. The darkening/lightening itself is the game's own recipe for
dyeing clothes (``tools/models/mpfb_human.py``: the colour texture times a colour, in the texture itself).

Body, head and hands are **one material**: MPFB's basemesh has its head and hands in the same mesh, and after a change
every face of the body uses that one skin material – a second skin material the file still holds is removed, so no
face can keep an older tone.

The tone is kept in ``Object.kittens_skin`` (a number, drawn by the slider), so it is saved with the ``.blend`` and
survives a reload; each move of the slider puts the tone on the person at once (no Apply button). Setting the slider
back to 0 gives the skin's own picture and colour back. The tile click is an ``UNDO`` operator, so Ctrl+Z takes the
skin back.

MPFB's folder is read once, not on every panel redraw: the list and its pictures are kept in :data:`_cache`, keyed by
MPFB's data folder. The button the panel draws under the grid ("Refresh skin list") reads the folder again. Without
a person, or without MPFB, the box says so instead of drawing the grid.

The pictures live in the preview collection of ``core/person_previews.py``. This tool loads them but does not free
the collection, because another tool may show them too.
"""

from __future__ import annotations

import textwrap

import bpy

from ..core import people as people_module
from ..core import person_previews

KIND = "skin"
NAME = "Refresh skin list"
SECTION = "Skin"
BL_IDNAME = "kittens.person_skin"  # a grid tile: put this skin on, with the tone the slider holds
REFRESH_IDNAME = "kittens.refresh_skins"  # the panel's button: read MPFB's folder again
COLUMNS = 4  # tiles per row: four small pictures fit the side panel
HOW_TO_WIDTH = 30  # characters per line for a message in the box (the sidebar's narrow width)
HOW_TO = (
    "Click a picture to put that skin on the person. The slider makes the skin darker or lighter; 0 is the skin as "
    "it comes. Ctrl+Z undoes a skin. Refresh skin list reads MPFB's folder again."
)

TONE_GROUP = "kittens_skin"  # the property group the panel keeps on a body: its tone
TONE_RANGE = 0.6  # the slider's full move: 60 % darker at -1, 60 % towards white at +1
SKIN_IMAGE_PROP = "kittens_skin_image"  # on the material: the skin's own picture, before the tone
SKIN_TONE_PROP = "kittens_skin_tone_image"  # on the material: the name of the toned copy of that picture
SKIN_COLOUR_PROP = "kittens_skin_colour"  # on the material: the base colour, before the tone (no picture)
TONE_SUFFIX = ".kittens_tone"  # the toned copy of a skin picture

_cache: dict[tuple, tuple] = {}  # MPFB's data folder and its message -> (AssetList, icons, problems)


class SkinError(Exception):
    """A skin or its tone cannot be changed: no person, no skin material, a material without a shader, or a broken
    skin picture; the message says which."""


def _on_tone_changed(settings, context=None) -> None:
    """Put the slider's tone on the person at once; a person that cannot take it leaves the file as it is."""
    person, _message = people_module.find_person()
    if person is None:
        return
    try:
        apply_tone(person, settings.tone)
    except SkinError as error:
        print(f"Kittens: the skin tone was not applied: {error}")


class KittensSkinSettings(bpy.types.PropertyGroup):
    """What the Skin box keeps on a person's body: the tone (0 = as the skin comes)."""

    tone: bpy.props.FloatProperty(
        name="Darker / lighter",
        description="0 keeps the skin as it comes; below 0 is darker, above 0 is lighter",
        default=0.0,
        min=-1.0,
        max=1.0,
        update=_on_tone_changed,
    )


# ---- the list of installed skins --------------------------------------------------------------------------------


def list_skins():
    """The skins MPFB has installed with their pictures, and why there are none.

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
    """Forget the list and its pictures, so the next :func:`list_skins` reads MPFB's folder again."""
    _cache.clear()


def load_icons(assets) -> tuple[dict[str, int], list[str]]:
    """Load the picture of every skin and return ``({key: icon id}, [problems])``.

    One skin with a broken picture must not cost the others their pictures: its problem is returned and the box
    shows that skin by its name (``core/person_previews.py`` says which file is broken).
    """
    icons: dict[str, int] = {}
    problems: list[str] = []
    for asset in assets:
        try:
            icons.update(person_previews.load([asset]))
        except person_previews.PersonPreviewError as error:
            problems.append(str(error))
    return icons, problems


# ---- the person's skin material ----------------------------------------------------------------------------------


def skin_material(person):
    """The material the person's skin is painted with, or None when the body has no material.

    MPFB names the basemesh's skin after the body (``<name>.body``); a file from another source keeps the material
    most of the body's faces use.
    """
    body = person.body
    materials = [slot.material for slot in body.material_slots if slot.material is not None]
    if not materials:
        return None
    wanted = (body.name.split(".")[0] + ".body").casefold()
    for material in materials:
        if material.name.casefold().startswith(wanted):
            return material
    counts: dict[int, int] = {}
    for polygon in body.data.polygons:
        counts[polygon.material_index] = counts.get(polygon.material_index, 0) + 1
    if counts:
        index = max(counts, key=counts.get)
        if 0 <= index < len(body.material_slots) and body.material_slots[index].material is not None:
            return body.material_slots[index].material
    return materials[0]


def use_one_skin_material(person, keep):
    """Make every face of the person's body use ``keep``; drop the other skin materials it still holds.

    MPFB keeps the head and the hands in the same basemesh, so one material for the body is one material for the
    head and the hands too. A second skin material left in the file (an older tone) would let a face keep it, so it
    is removed; nothing else (clothes, gear) shares a skin material.
    """
    body = person.body
    mesh = body.data
    index = next((i for i, slot in enumerate(body.material_slots) if slot.material is keep), None)
    if index is None:
        mesh.materials.append(keep)
        index = len(mesh.materials) - 1
    for polygon in mesh.polygons:
        polygon.material_index = index
    wanted = (body.name.split(".")[0] + ".body").casefold()
    for slot_index in reversed(range(len(mesh.materials))):
        material = mesh.materials[slot_index]
        if slot_index == index or material is None:
            continue
        if material.name.casefold().startswith(wanted):  # only another skin material goes, never clothes
            mesh.materials.pop(index=slot_index)
            if slot_index < index:
                index -= 1
    for polygon in mesh.polygons:  # popping a slot moves the other indices; the skin stays on every face
        polygon.material_index = index


# ---- the tone ----------------------------------------------------------------------------------------------------


def tone_settings(person):
    """The tone settings the panel keeps on the person's body, or None when Kittens is not registered."""
    settings = getattr(person.body, TONE_GROUP, None)
    # Without the add-on the saved values come back as plain property data, which the panel cannot draw a slider for.
    return settings if isinstance(settings, bpy.types.PropertyGroup) else None


def tone_of(person) -> float:
    """The tone the person's slider holds (0 when Kittens is not registered or the body has none)."""
    settings = tone_settings(person)
    return float(getattr(settings, "tone", 0.0)) if settings is not None else 0.0


def tone_text(tone: float) -> str:
    """How the box names a tone: ``as it comes``, ``30 % darker`` or ``45 % lighter``."""
    if abs(tone) < 0.005:
        return "as it comes"
    return f"{round(abs(tone) * 100)} % {'darker' if tone < 0 else 'lighter'}"


def tone_amount(tone: float) -> tuple[float, float]:
    """``(darken, lighten)`` for a tone: one of the two is 0, the other is how far to go (0 .. :data:`TONE_RANGE`)."""
    tone = max(-1.0, min(1.0, float(tone)))
    return (-TONE_RANGE * tone, 0.0) if tone < 0 else (0.0, TONE_RANGE * tone)


def tone_colour(colour, tone: float):
    """One colour made darker (times a factor) or lighter (a step towards white) by ``tone``."""
    darken, lighten = tone_amount(tone)
    out = []
    for channel in tuple(colour)[:3]:
        value = channel * (1.0 - darken) if darken else channel + (1.0 - channel) * lighten
        out.append(max(0.0, min(1.0, value)))
    return out


def apply_tone(person, tone: float):
    """Make the person's skin darker (``tone`` < 0) or lighter (> 0); returns the material.

    The tone goes into the skin's picture (a toned copy of it, packed into the ``.blend``) or, for a skin without a
    picture, into its base colour – both survive a glTF export. A tone of 0 gives the skin's own picture and colour
    back. Everything the person's body shows uses the one skin material afterwards. Raises :class:`SkinError` when
    the body has no skin material or that material has no shader.
    """
    material = skin_material(person)
    if material is None:
        raise SkinError("The person has no skin material, so Kittens cannot change its tone.")
    node = _base_colour_texture(material)
    if node is not None and node.image is not None:
        _bake_tone(material, node, tone)
    else:
        _tint_colour(material, tone)
    use_one_skin_material(person, material)
    return material


def _bsdf(material):
    """The material's Principled BSDF node; :class:`SkinError` when it has none."""
    tree = material.node_tree
    for node in tree.nodes if tree is not None else []:
        if node.type == "BSDF_PRINCIPLED":
            return node
    raise SkinError(f"The skin material '{material.name}' has no Principled BSDF, so Kittens cannot change its tone.")


def _base_colour_texture(material):
    """The picture node that paints the material's base colour, or None for a plain colour.

    The picture can sit behind other nodes (a mix, a hue), so the nodes before the Base Color input are searched.
    """
    socket = _bsdf(material).inputs.get("Base Color")
    if socket is None or not socket.is_linked:
        return None
    tree = material.node_tree
    seen, queue = set(), [link.from_node for link in socket.links]
    while queue:
        node = queue.pop(0)
        if node in seen:
            continue
        seen.add(node)
        if node.type == "TEX_IMAGE" and node.image is not None:
            return node
        for input_socket in node.inputs:
            queue.extend(link.from_node for link in input_socket.links)
    return None


def _bake_tone(material, node, tone: float) -> None:
    """Write ``tone`` into a copy of the skin's picture (or give the skin's own picture back at 0)."""
    remembered = material.get(SKIN_IMAGE_PROP, "") or ""
    original = bpy.data.images.get(remembered) if remembered else None
    if original is None:  # the skin's own picture is the one in use, unless the material lost its record
        original = node.image
    copy_name = material.get(SKIN_TONE_PROP, "") or original.name + TONE_SUFFIX  # Blender may shorten it
    if abs(tone) < 0.005:
        node.image = original
        copy = bpy.data.images.get(copy_name)
        if copy is not None:
            bpy.data.images.remove(copy)
        for name in (SKIN_IMAGE_PROP, SKIN_TONE_PROP):
            if name in material.keys():
                del material[name]
        if original.users == 0:
            original.use_fake_user = False  # Kittens only kept it for the tone; nothing else uses it
        return
    # The skin's own picture is kept in the file while the toned copy is in use (a reload must still find it).
    original.use_fake_user = True
    material[SKIN_IMAGE_PROP] = original.name
    copy = bpy.data.images.get(copy_name)
    if copy is None:
        copy = original.copy()
        copy.name = copy_name
        material[SKIN_TONE_PROP] = copy.name  # the name Blender really gave it
    _write_tone_pixels(original, copy, tone)
    copy.pack()  # the toned pixels go into the .blend, so the tone survives a save and a reopen
    node.image = copy


def _write_tone_pixels(original, copy, tone: float) -> None:
    """Copy the skin picture's pixels into ``copy`` with the tone applied (the alpha is kept as it is)."""
    count = len(original.pixels)
    darken, lighten = tone_amount(tone)
    try:
        import numpy  # noqa: PLC0415 – part of Blender's Python; a picture of 4 million pixels needs a fast loop
    except ImportError:  # a Blender built without numpy still gets the tone, only slower
        pixels = list(original.pixels)
        for index in range(0, count, 4):
            for channel in range(3):
                value = pixels[index + channel]
                pixels[index + channel] = value * (1.0 - darken) if darken else value + (1.0 - value) * lighten
        copy.pixels = pixels
    else:
        pixels = numpy.empty(count, dtype=numpy.float32)
        original.pixels.foreach_get(pixels)
        colours = pixels.reshape(-1, 4)[:, :3]
        if darken:
            colours *= 1.0 - darken
        else:
            colours += (1.0 - colours) * lighten
        copy.pixels.foreach_set(pixels)
    copy.update()


def _tint_colour(material, tone: float) -> None:
    """Write ``tone`` into the base colour of a skin without a picture (at 0: the colour it came with)."""
    socket = _bsdf(material).inputs["Base Color"]
    stored = material.get(SKIN_COLOUR_PROP)
    original = tuple(stored) if stored is not None and len(stored) == 4 else tuple(socket.default_value)
    if abs(tone) < 0.005:
        socket.default_value = original
        if SKIN_COLOUR_PROP in material.keys():
            del material[SKIN_COLOUR_PROP]
        return
    if SKIN_COLOUR_PROP not in material.keys():
        material[SKIN_COLOUR_PROP] = list(original)
    socket.default_value = (*tone_colour(original, tone), original[3])


# ---- putting a skin on -------------------------------------------------------------------------------------------


def put_on_skin(person, name: str):
    """Put the MPFB skin ``name`` on the person, with the tone the person's slider holds; returns the material.

    MPFB makes the skin (``core/people.py``: ``set_character_skin`` with ``GAMEENGINE``), then every face of the
    body uses that one material and the tone is written into it. Raises :class:`SkinError` for an empty name or a
    skin without a material, and ``people.PeopleError`` when MPFB has no such skin.
    """
    if not name:
        raise SkinError("Pick a skin from the list.")
    people_module.swap_asset(person, KIND, name)
    material = skin_material(person)
    if material is None:
        raise SkinError("The new skin has no material Kittens can use.")
    use_one_skin_material(person, material)
    tone = tone_of(person)
    if tone:
        apply_tone(person, tone)
    return material


# ---- the box -----------------------------------------------------------------------------------------------------


def draw_skin(layout) -> None:
    """Draw the Skin box (``TOOL["draw"]``): the skins as pictures, the tone slider, or why there is no grid."""
    person, message = people_module.find_person()
    if person is None:
        _draw_message(layout, message or "No person in this file.")
        return
    assets, icons, problems = list_skins()
    if not assets.assets:
        _draw_message(layout, assets.message)
        return
    for problem in problems:
        _draw_message(layout, problem, icon="ERROR")
    current = person.current(KIND)
    layout.label(text=f"Skin now: {current}" if current else "Skin now: not known")
    grid = layout.grid_flow(row_major=True, columns=COLUMNS, even_columns=True, even_rows=True, align=True)
    for asset in assets.assets:
        key = person_previews.key(KIND, asset.name)
        options = {"icon_value": icons[key]} if key in icons else {}
        button = grid.operator(
            BL_IDNAME,
            text="" if key in icons else asset.name,
            depress=asset.name == current,
            **options,
        )
        button.skin = asset.name
    _draw_tone(layout, person)


def _draw_tone(layout, person) -> None:
    """Draw the darker/lighter slider and say which tone it holds now."""
    settings = tone_settings(person)
    tone = tone_of(person)
    if settings is None:
        layout.label(text=f"Tone: {tone_text(tone)} (reload Kittens to change it)", icon="INFO")
        return
    layout.prop(settings, "tone", text="Darker / lighter", slider=True)
    layout.label(text=f"Tone: {tone_text(tone)}")


def _draw_message(layout, message: str, icon: str = "INFO") -> None:
    """Draw an explanation in place of the grid, wrapped to the sidebar's width."""
    lines = textwrap.wrap(message, width=HOW_TO_WIDTH) or [message]
    for index, line in enumerate(lines):
        layout.label(text=line, icon=icon if index == 0 else "NONE")


class KITTENS_OT_person_skin(bpy.types.Operator):
    """Put an MPFB skin on the person, with the tone the slider holds"""

    bl_idname = BL_IDNAME
    bl_label = "Choose skin"  # the grid tiles' label in the search menu and the undo tooltip
    bl_description = "Put the chosen skin on the person; the slider's tone goes into the new skin too"
    bl_options = {"REGISTER", "UNDO"}

    # The tile sets it: the MPFB skin's name.
    skin: bpy.props.StringProperty(
        name="Skin",
        description="The MPFB skin to put on the person",
        default="",
        options={"HIDDEN"},
    )

    def execute(self, context):
        person, message = people_module.find_person()
        if person is None:
            self.report({"ERROR"}, message or "No person in this file.")
            return {"CANCELLED"}
        try:
            put_on_skin(person, self.skin)
        except (SkinError, people_module.PeopleError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        tone = tone_text(tone_of(person))
        self.report({"INFO"}, f"'{self.skin}' is on the person now (tone: {tone}). Ctrl+Z undoes it.")
        return {"FINISHED"}


class KITTENS_OT_refresh_skins(bpy.types.Operator):
    """Read MPFB's skin folder and its pictures again"""

    bl_idname = REFRESH_IDNAME
    bl_label = NAME
    bl_description = "Read MPFB's skin folder again, so a skin installed while Blender runs appears"
    bl_options = {"REGISTER"}

    def execute(self, context):
        clear_cache()
        assets, _icons, _problems = list_skins()
        if assets.assets:
            self.report({"INFO"}, f"{len(assets.assets)} skins are installed.")
        else:
            self.report({"INFO"}, assets.message)
        return {"FINISHED"}


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_refresh_skins,
    "how_to": HOW_TO,
    "draw": draw_skin,
}


def register():
    """Register the tone the panel keeps on a body and the grid's own operator."""
    bpy.utils.register_class(KittensSkinSettings)
    bpy.types.Object.kittens_skin = bpy.props.PointerProperty(type=KittensSkinSettings)
    bpy.utils.register_class(KITTENS_OT_person_skin)


def unregister():
    """Forget the cached list, the tone property and the grid's operator again."""
    clear_cache()
    try:
        bpy.utils.unregister_class(KITTENS_OT_person_skin)
    except (RuntimeError, ValueError):
        pass  # already gone after a reload; nothing to remove
    if hasattr(bpy.types.Object, TONE_GROUP):
        delattr(bpy.types.Object, TONE_GROUP)
    try:
        bpy.utils.unregister_class(KittensSkinSettings)
    except (RuntimeError, ValueError):
        pass


__all__ = [
    "KITTENS_OT_person_skin",
    "KITTENS_OT_refresh_skins",
    "KittensSkinSettings",
    "SkinError",
    "apply_tone",
    "clear_cache",
    "draw_skin",
    "list_skins",
    "put_on_skin",
    "skin_material",
    "tone_of",
    "tone_text",
    "use_one_skin_material",
]
