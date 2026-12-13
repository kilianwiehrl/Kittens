# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-73: the Skin box – MPFB's skins as pictures, a darker/lighter slider, and the tone in the .glb.

MPFB itself is not needed for these tests. A small stand-in module with the two services Kittens calls
(``HumanService.set_character_skin``, ``LocationService.get_user_data``) goes into ``sys.modules`` where MPFB would be
(``_fake_mpfb``), and the skins are a throw-away folder layout in this test's temp folder – the way
``tests/test_person_hair.py`` does it. The stand-in makes the skin the way MPFB's ``GAMEENGINE`` skin type does for
the game's ``mpfb_human.py``: a material named after the body (``Body.body``) with the skin's colour picture on the
Principled BSDF's Base Color, so the export keeps it.

The tone is checked where the game sees it: criterion 3 exports the person to a ``.glb`` and reads the picture of the
material's base colour back (the skin's own picture, toned). A tone stored only in the shader would not do: the
exporter drops a base colour factor above 1, and that is what a lighter skin needs.
"""

import contextlib
import importlib
import json
import struct
import sys
import types
from pathlib import Path

import bmesh
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

people = importlib.import_module("kittens.core.people")
person_previews = importlib.import_module("kittens.core.person_previews")
panel = importlib.import_module("kittens.ui.panel")
registry = importlib.import_module("kittens.core.registry")
skin = importlib.import_module("kittens.tools.person_skin")

FAKE_PACKAGE = "bl_ext.user_default.mpfb"
FAKE_NAMES = ("bl_ext", "bl_ext.user_default", FAKE_PACKAGE, f"{FAKE_PACKAGE}.services")
SKIN_COLOUR = (0.62, 0.47, 0.36)  # a mid tone: darker and lighter both have room
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


# ---- MPFB as a stand-in ----------------------------------------------------------------------------------------


def _skin_picture(name) -> "bpy.types.Image":
    """A packed colour picture like the ``diffuse`` one in a skin's ``.mhmat``, made once per skin name."""
    image = bpy.data.images.get(f"skin_{name}")
    if image is not None:
        return image
    image = bpy.data.images.new(f"skin_{name}", 16, 16)
    image.pixels = [*SKIN_COLOUR, 1.0] * 256
    image.filepath_raw = str(helpers.temp_dir() / f"skin_{name}.png")
    image.file_format = "PNG"
    image.save()
    image.pack()  # the game's own person keeps its pictures packed too
    return image


@contextlib.contextmanager
def _fake_mpfb(data_dir):
    """Be MPFB for one block: the two services Kittens calls, with ``data_dir`` as MPFB's data folder."""
    services = types.ModuleType(f"{FAKE_PACKAGE}.services")

    class LocationService:
        @staticmethod
        def get_user_data(sub_path=None):
            return str(Path(data_dir) / sub_path) if sub_path else str(data_dir)

    class HumanService:
        @staticmethod
        def set_character_skin(mhmat_file, basemesh, skin_type=None):
            """The ``GAMEENGINE`` skin MPFB puts on: one new material with the skin's picture, old skins removed."""
            for index in reversed(range(len(basemesh.data.materials))):
                basemesh.data.materials.pop(index=index)
            name = Path(mhmat_file).stem
            material = bpy.data.materials.new(f"{basemesh.name}.body")
            material.use_nodes = True
            tree = material.node_tree
            node = tree.nodes.new("ShaderNodeTexImage")
            node.image = _skin_picture(name)
            bsdf = next(item for item in tree.nodes if item.type == "BSDF_PRINCIPLED")
            tree.links.new(node.outputs["Color"], bsdf.inputs["Base Color"])
            basemesh.data.materials.append(material)
            basemesh[people.SKIN_PROP] = f"{name}/{Path(mhmat_file).name}"
            return basemesh

    services.LocationService = LocationService
    services.HumanService = HumanService
    previous = {name: sys.modules.get(name) for name in FAKE_NAMES}
    for name in FAKE_NAMES[:-1]:
        package = types.ModuleType(name)
        package.__path__ = []
        sys.modules[name] = package
    sys.modules[FAKE_NAMES[-1]] = services
    try:
        yield services
    finally:
        for name, module in previous.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


@contextlib.contextmanager
def _no_mpfb():
    """Hide MPFB the way a Blender without it has it: no package name Kittens looks for."""
    previous = people.MPFB_MODULES
    people.MPFB_MODULES = ()
    try:
        yield
    finally:
        people.MPFB_MODULES = previous


@contextlib.contextmanager
def _kittens():
    """Register the whole add-on (the registry finds the tool file) for one block, then unregister it again."""
    kittens = helpers.kittens()
    kittens.register()
    try:
        yield kittens
    finally:
        kittens.unregister()


def _mpfb_folder(name, skins=("light", "dark"), thumbs=True):
    """Make a throw-away MPFB data folder with a ``skins`` folder in it and return its root."""
    root = helpers.temp_dir() / name
    for item in skins:
        directory = root / "skins" / item
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{item}.mhmat").write_text("", encoding="utf-8")
        if thumbs:
            (directory / f"{item}.thumb").write_text("", encoding="utf-8")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _png(path):
    """Write a real picture where MPFB keeps the skin's ``.thumb``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    image = bpy.data.images.new("kittens_skin_test", 8, 8)
    image.filepath_raw = str(path)
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)
    return path


# ---- the stand-in person ---------------------------------------------------------------------------------------


def _person(textured=True, slots=1):
    """A person like MPFB's: a basemesh (body, head and hands in one mesh) on an armature with a Mixamo rig."""
    bpy.ops.wm.read_homefile(use_empty=True)
    rig_data = bpy.data.armatures.new("BodyRig")
    rig = bpy.data.objects.new("Rig", rig_data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    hips = rig_data.edit_bones.new("mixamorig:Hips")
    hips.head, hips.tail = (0.0, 0.0, 0.0), (0.0, 0.0, 0.2)
    for name, head, tail in (("mixamorig:Spine", (0.0, 0.0, 0.2), (0.0, 0.0, 0.4)),
                             ("mixamorig:Neck", (0.0, 0.0, 0.38), (0.0, 0.0, 0.4)),
                             ("mixamorig:Head", (0.0, 0.0, 0.4), (0.0, 0.0, 0.5))):
        bone = rig_data.edit_bones.new(name)
        bone.head, bone.tail = head, tail
        bone.parent = rig_data.edit_bones["mixamorig:Hips"] if name == "mixamorig:Spine" else rig_data.edit_bones[
            "mixamorig:Neck" if name == "mixamorig:Head" else "mixamorig:Spine"
        ]
    bpy.ops.object.mode_set(mode="OBJECT")

    mesh = bpy.data.meshes.new("Body")
    builder = bmesh.new()
    bmesh.ops.create_grid(builder, x_segments=2, y_segments=2, size=0.2)  # four faces: body, head and hands
    builder.to_mesh(mesh)
    builder.free()
    body = bpy.data.objects.new("Body", mesh)
    bpy.context.scene.collection.objects.link(body)
    body.vertex_groups.new(name="body")
    body.parent = rig
    body.modifiers.new("Armature", "ARMATURE").object = rig
    for _ in range(slots):
        body.data.materials.append(_skin_material("light", textured))
    return body, rig


def _skin_material(name, textured=True):
    """The skin material MPFB's ``GAMEENGINE`` type makes: the picture on Base Color, else a plain base colour."""
    material = bpy.data.materials.new("Body.body")
    material.use_nodes = True
    tree = material.node_tree
    bsdf = next(node for node in tree.nodes if node.type == "BSDF_PRINCIPLED")
    if textured:
        node = tree.nodes.new("ShaderNodeTexImage")
        node.image = _skin_picture(name)
        tree.links.new(node.outputs["Color"], bsdf.inputs["Base Color"])
    else:
        bsdf.inputs["Base Color"].default_value = (*SKIN_COLOUR, 1.0)
    return material


def _found():
    person, message = people.find_person()
    assert person is not None, message
    return person


def _texture_image(material):
    return skin._base_colour_texture(material).image


def _average(image):
    """The mean of the picture's red, green and blue (0 .. 1): how light the skin is."""
    pixels = list(image.pixels)
    colours = [pixels[index] for index in range(len(pixels)) if index % 4 != 3]
    return sum(colours) / len(colours)


# ---- the tool and its box --------------------------------------------------------------------------------------


def test_the_tool_is_found_as_a_skin_box():
    found, problems = registry.discover()
    assert problems == [], problems
    tool = next((item for item in found if item.module == "person_skin"), None)
    assert tool is not None, sorted(item.module for item in found)
    assert tool.section == "Skin", tool.section
    assert tool.name == "Refresh skin list", tool.name
    assert tool.operator.bl_idname == "kittens.refresh_skins", tool.operator.bl_idname
    assert tool.draw is not None and callable(tool.draw), "the box needs the tool's own draw function"
    assert tool.how_to.strip(), "the box needs a how-to text"
    assert skin.KITTENS_OT_person_skin.bl_idname == "kittens.person_skin", "the grid needs its own operator"
    assert "UNDO" in skin.KITTENS_OT_person_skin.bl_options, "Ctrl+Z must take a skin back"


class Tile:
    """One button a draw made: its operator, its text, its options and the properties it was given."""

    def __init__(self, idname, text, options):
        object.__setattr__(self, "idname", idname)
        object.__setattr__(self, "text", text)
        object.__setattr__(self, "options", options)
        object.__setattr__(self, "properties", {})

    def __setattr__(self, name, value):
        self.properties[name] = value

    def option(self, name, default=None):
        return self.options.get(name, default)


class FakeLayout:
    """Records what the panel draws, without a Blender interface."""

    def __init__(self, record):
        self.record = record
        self.scale_y = 1.0

    def box(self):
        self.record.append(("box",))
        return self

    def column(self, align=False):
        return self

    def grid_flow(self, **options):
        self.record.append(("grid", options))
        return self

    def label(self, text="", **options):
        self.record.append(("label", text))

    def prop(self, owner, name, **options):
        self.record.append(("prop", name, options))

    def operator(self, idname, text="", **options):
        tile = Tile(idname, text, options)
        self.record.append(("tile", tile))
        return tile


def _labels(record):
    return [item[1] for item in record if item[0] == "label"]


def _tiles(record):
    """The grid's tiles, in order: the buttons that carry a skin (the panel's own button carries none)."""
    return [item[1] for item in record if item[0] == "tile" and "skin" in item[1].properties]


def test_the_box_draws_every_skin_with_its_picture_and_the_tone_slider():
    data = _mpfb_folder("grid", skins=("light", "dark", "middle"))
    for name in ("light", "dark", "middle"):
        _png(data / "skins" / name / f"{name}.thumb")
    _person()
    person_previews.clear()
    with _kittens():
        with _fake_mpfb(data):
            record = []
            skin.draw_skin(FakeLayout(record))
    pictures = person_previews.collection()
    assert pictures is not None, "the box must load the pictures"
    for name in ("light", "dark", "middle"):
        picture = pictures.get(person_previews.key("skin", name))
        assert picture is not None, name
        assert tuple(picture.image_size) == (8, 8), (name, picture.image_size)
    tiles = _tiles(record)
    assert [tile.properties["skin"] for tile in tiles] == ["dark", "light", "middle"], (
        [tile.properties["skin"] for tile in tiles]
    )
    for tile in tiles:
        assert tile.text == "", f"a tile with a picture shows no text: {tile.text}"
        assert "icon_value" in tile.options, tile.options
        assert tile.option("depress") is False, "no skin was chosen yet"
    assert _labels(record) == ["Skin now: not known", "Tone: as it comes"], _labels(record)
    sliders = [item for item in record if item[0] == "prop" and item[1] == "tone"]
    assert len(sliders) == 1, "the box needs one darker/lighter slider"
    assert sliders[0][2].get("slider") is True, sliders[0][2]


def test_the_panel_draws_the_skin_box():
    data = _mpfb_folder("panel_box", skins=("light",))
    _png(data / "skins" / "light" / "light.thumb")
    body, rig = _person()
    found, problems = registry.discover()
    assert problems == [], problems
    tool = next(item for item in found if item.module == "person_skin")
    with _kittens():
        with _fake_mpfb(data):
            record = []
            panel.draw_sections(FakeLayout(record), {tool.section: [tool]})
    assert "Skin" in _labels(record), _labels(record)
    tiles = [item[1] for item in record if item[0] == "tile"]
    big = [item for item in tiles if item.idname == skin.REFRESH_IDNAME]
    assert len(big) == 1, [item.text for item in tiles]
    assert big[0].text == skin.NAME, big[0].text
    assert [item.properties.get("skin") for item in tiles if item.idname == skin.BL_IDNAME] == ["light"]


# ---- one skin, one material ------------------------------------------------------------------------------------


def test_a_chosen_skin_is_on_the_body_and_every_face_shares_one_material():
    """Criterion 2: body, head and hands (one basemesh in MPFB) all use the one skin material after a change."""
    data = _mpfb_folder("swap", skins=("light", "dark"))
    body, rig = _person()
    with _kittens():
        with _fake_mpfb(data):
            assert bpy.ops.kittens.person_skin(skin="dark") == {"FINISHED"}
    person = _found()
    material = skin.skin_material(person)
    assert material is not None
    assert {polygon.material_index for polygon in person.body.data.polygons} == {
        person.body.material_slots.find(material.name)
    }, "every face of the body must use the one skin material"
    names = [item.name for item in person.body.data.materials]
    assert sum(name.casefold().startswith("body.body") for name in names) == 1, f"only one skin material: {names}"
    assert person.choices.get("skin") == "dark", person.choices
    assert person.current("skin") == "dark", person.names("skin")


def test_a_second_skin_material_in_the_file_goes_away():
    """A file that still holds an older skin material on some faces: no face may keep it after a tone change."""
    body, rig = _person(slots=2)
    for index, polygon in enumerate(body.data.polygons):
        polygon.material_index = 1 if index % 2 else 0
    assert len({polygon.material_index for polygon in body.data.polygons}) == 2, "the test body needs two materials"
    skin.apply_tone(_found(), -0.3)
    person = _found()
    material = skin.skin_material(person)
    assert {polygon.material_index for polygon in person.body.data.polygons} == {
        person.body.material_slots.find(material.name)
    }, "every face of the body must use the one skin material"
    names = [item.name for item in person.body.data.materials]
    assert sum(name.casefold().startswith("body.body") for name in names) == 1, f"only one skin material: {names}"


def test_the_tone_follows_a_skin_change():
    """A new skin comes with the tone the slider holds, not with the tone the old skin had."""
    data = _mpfb_folder("tone_swap", skins=("light", "dark"))
    body, rig = _person()
    with _kittens():
        with _fake_mpfb(data):
            bpy.ops.kittens.person_skin(skin="light")
        person = _found()
        before = _average(_texture_image(skin.skin_material(person)))
        person.body.kittens_skin.tone = -0.5
        person = _found()
        darker = _average(_texture_image(skin.skin_material(person)))
        assert darker < before, (darker, before)
        with _fake_mpfb(data):
            assert bpy.ops.kittens.person_skin(skin="dark") == {"FINISHED"}
        person = _found()
        material = skin.skin_material(person)
        assert _texture_image(material).name.endswith(skin.TONE_SUFFIX), "the new skin must be toned again"
        again = _average(_texture_image(material))
        untouched = _average(_skin_picture("dark"))
        assert again < untouched, f"the new skin ignored the slider: {again} vs {untouched}"


# ---- the tone --------------------------------------------------------------------------------------------------


def test_the_slider_makes_the_skin_darker_or_lighter_and_back():
    _person()
    person = _found()
    material = skin.skin_material(person)
    original = _texture_image(material)
    before = _average(original)
    skin.apply_tone(person, -0.5)
    person = _found()
    darker = _average(_texture_image(skin.skin_material(person)))
    assert darker < before, f"50 % darker must be darker: {darker} vs {before}"
    skin.apply_tone(person, -0.5)  # the same tone twice must not compound
    person = _found()
    assert abs(_average(_texture_image(skin.skin_material(person))) - darker) < 1e-5, "a second move compounds"
    skin.apply_tone(person, 0.5)
    person = _found()
    lighter = _average(_texture_image(skin.skin_material(person)))
    assert lighter > before, f"50 % lighter must be lighter: {lighter} vs {before}"
    skin.apply_tone(person, 0.0)
    person = _found()
    assert _texture_image(skin.skin_material(person)) is original, "tone 0 must give the skin's own picture back"
    assert _average(original) == before, "the skin's own picture must not change"


def test_a_skin_without_a_picture_changes_its_base_colour():
    _person(textured=False)
    person = _found()
    material = skin.skin_material(person)
    socket = material.node_tree.nodes["Principled BSDF"].inputs["Base Color"]
    before = tuple(socket.default_value)
    skin.apply_tone(person, -0.5)
    darker = tuple(skin.skin_material(_found()).node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value)
    assert darker[0] < before[0], (darker, before)
    skin.apply_tone(_found(), 0.5)
    lighter = tuple(skin.skin_material(_found()).node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value)
    assert lighter[0] > before[0], (lighter, before)
    skin.apply_tone(_found(), 0.0)
    back = tuple(skin.skin_material(_found()).node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value)
    assert back == before, "tone 0 must give the skin's own colour back"


def _export_skin(path):
    """Export the open file and return the glTF's base colour of the skin material and its picture's mean colour."""
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB")
    data = Path(path).read_bytes()
    json_length = struct.unpack("<I", data[12:16])[0]
    document = json.loads(data[20:20 + json_length])
    material = next(item for item in document["materials"] if item["name"].startswith("Body.body"))
    pbr = material["pbrMetallicRoughness"]
    assert "baseColorTexture" in pbr, f"the skin's picture must be in the export: {pbr}"
    image = document["images"][pbr["baseColorTexture"]["index"]]
    view = document["bufferViews"][image["bufferView"]]
    binary_start = 20 + json_length + 8
    raw = data[binary_start + view.get("byteOffset", 0):binary_start + view.get("byteOffset", 0) + view["byteLength"]]
    assert raw.startswith(PNG_MAGIC), image.get("mimeType")
    picture = path.with_name("exported_skin.png")
    picture.write_bytes(raw)
    loaded = bpy.data.images.load(str(picture))
    try:
        return pbr.get("baseColorFactor"), _average(loaded)
    finally:
        bpy.data.images.remove(loaded)


def test_the_exported_glb_carries_the_new_tone():
    """Criterion 3: export, read the base colour, it differs from before in the slider's direction."""
    _person()
    folder = helpers.temp_dir() / "exports"
    folder.mkdir(parents=True, exist_ok=True)
    _factor, before = _export_skin(folder / "before.glb")
    skin.apply_tone(_found(), -0.6)
    _factor, darker = _export_skin(folder / "darker.glb")
    assert darker < before, f"the .glb did not get darker: {darker} vs {before}"
    skin.apply_tone(_found(), 0.6)
    _factor, lighter = _export_skin(folder / "lighter.glb")
    assert lighter > before, f"the .glb did not get lighter: {lighter} vs {before}"


# ---- kept in the file ------------------------------------------------------------------------------------------


def test_the_skin_and_the_tone_survive_save_and_reopen():
    data = _mpfb_folder("saved", skins=("light", "dark"))
    body, rig = _person()
    path = helpers.temp_dir() / "saved_skin" / "person.blend"
    path.parent.mkdir(parents=True, exist_ok=True)
    with _kittens():
        with _fake_mpfb(data):
            assert bpy.ops.kittens.person_skin(skin="dark") == {"FINISHED"}
        person = _found()
        before = _average(_texture_image(skin.skin_material(person)))
        person.body.kittens_skin.tone = -0.5
        darker = _average(_texture_image(skin.skin_material(_found())))
        assert darker < before
        bpy.ops.wm.save_as_mainfile(filepath=str(path), check_existing=False)
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
    with _kittens():
        person = _found()
        assert person.choices.get("skin") == "dark", person.choices
        assert abs(person.body.kittens_skin.tone + 0.5) < 1e-6, person.body.kittens_skin.tone
        reopened = _average(_texture_image(skin.skin_material(person)))
        assert abs(reopened - darker) < 1e-5, f"the tone must be saved in the picture: {reopened} vs {darker}"
        record = []
        with _fake_mpfb(data):
            skin.draw_skin(FakeLayout(record))
    tiles = {tile.properties["skin"]: tile for tile in _tiles(record)}
    assert tiles["dark"].option("depress") is True, "the saved skin must be the pressed tile"
    assert tiles["light"].option("depress") is False, tiles["light"].options
    assert "Skin now: dark" in _labels(record), _labels(record)
    assert "Tone: 50 % darker" in _labels(record), _labels(record)


def test_ctrl_z_undoes_the_tone():
    _person()
    with _kittens():
        person = _found()
        original = _texture_image(skin.skin_material(person)).name
        bpy.ops.ed.undo_push(message="the file")
        bpy.ops.ed.undo_push(message="before the tone")
        bpy.data.objects["Body"].kittens_skin.tone = -0.6
        assert _texture_image(skin.skin_material(_found())).name != original, "the slider must change the skin"
        bpy.ops.ed.undo_push(message="the tone")
        bpy.ops.ed.undo()
        person = _found()  # undo reloads the data: fetch it again
        assert abs(person.body.kittens_skin.tone) < 1e-6, "Ctrl+Z must take the tone back"
        assert _texture_image(skin.skin_material(person)).name == original, "Ctrl+Z must give the skin's picture back"


def test_the_operator_refuses_a_file_without_a_person():
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add()
    with _kittens():
        try:
            bpy.ops.kittens.person_skin(skin="light")
        except RuntimeError as error:
            assert "No person" in str(error), error
        else:
            raise AssertionError("a file without a person must be refused")


# ---- the box says so -------------------------------------------------------------------------------------------


def test_the_box_says_so_without_a_person_or_without_mpfb():
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add()
    record = []
    skin.draw_skin(FakeLayout(record))
    text = " ".join(_labels(record))
    assert "No person" in text, text
    assert _tiles(record) == [], "a file without a person must show no grid"
    assert [item for item in record if item[0] == "prop"] == [], "no slider without a person"

    _person()
    with _no_mpfb():
        record = []
        skin.draw_skin(FakeLayout(record))
    text = " ".join(_labels(record))
    assert "MPFB not installed" in text, text
    assert _tiles(record) == [], "without MPFB the box must show no grid"

    data = _mpfb_folder("without_skins", skins=())
    with _fake_mpfb(data):
        record = []
        skin.draw_skin(FakeLayout(record))
    text = " ".join(_labels(record))
    assert "No skin assets" in text, text
    assert _tiles(record) == [], "an empty skins folder must show no grid"


def test_a_skin_without_or_with_a_broken_picture_is_shown_by_its_name():
    data = _mpfb_folder("pictures", skins=("broken01", "skinned01", "plain01"), thumbs=False)
    _png(data / "skins" / "skinned01" / "skinned01.thumb")
    (data / "skins" / "broken01" / "broken01.thumb").write_text("not a picture", encoding="utf-8")
    _person()
    person_previews.clear()
    with _kittens():
        with _fake_mpfb(data):
            record = []
            skin.draw_skin(FakeLayout(record))
    tiles = {tile.properties["skin"]: tile for tile in _tiles(record)}
    assert tiles["skinned01"].text == "", "a skin with a picture shows the picture"
    assert tiles["plain01"].text == "plain01", "a skin without a picture shows its name"
    assert tiles["broken01"].text == "broken01", "a broken picture falls back to the name"
    text = "".join(_labels(record))  # the message is wrapped; joining the lines gives it back
    assert "broken01.thumb" in text, text


if __name__ == "__main__":
    helpers.run(globals())
