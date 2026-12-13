# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-70: the Hair box – pick an MPFB hairstyle from a grid of pictures, or take the hair off.

MPFB itself is not needed for these tests. A small stand-in module with the two services Kittens calls
(``HumanService.add_mhclo_asset``, ``LocationService.get_user_data``) goes into ``sys.modules`` where MPFB would be
(``_fake_mpfb``), and the assets are a throw-away folder layout in this test's temp folder - the way KIT-68's
``tests/test_people.py`` does it. MPFB 2 registers its markers as RNA properties of ``bpy.types.Object``; Blender 5
does not show those in ``obj.get()``, so the stand-in registers them too (``_register_mpfb_properties``).

MPFB weights a fitted asset to several bones: on real hair the ``mixamorig:Head`` share of a vertex measured
between 0.25 and 0.9 in this ticket's verification, the rest follows ``mixamorig:Neck`` and ``mixamorig:Spine2``.
The stand-in gives each vertex a head share like that (0.25 to 0.9, the rest on a neck bone; real MPFB also uses
``mixamorig:Spine2``) and hands the fitted mesh back unbound, so the test of criterion 3 checks the object the
add-on produced - bound to the person's armature by ``core/people.py``'s ``_bind``, with weights on
``mixamorig:Head``, moved more than 10 mm by a 30 degree turn - and not an exactness that only a full weight of the
stand-in's own making could give (owner decision 2026-12-13).
"""

import contextlib
import importlib
import math
import sys
import types
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

people = importlib.import_module("kittens.core.people")
person_previews = importlib.import_module("kittens.core.person_previews")
panel = importlib.import_module("kittens.ui.panel")
registry = importlib.import_module("kittens.core.registry")
hair = importlib.import_module("kittens.tools.person_hair")

FAKE_PACKAGE = "bl_ext.user_default.mpfb"
FAKE_NAMES = ("bl_ext", "bl_ext.user_default", FAKE_PACKAGE, f"{FAKE_PACKAGE}.services")
MPFB_PROPERTIES = (people.OBJECT_TYPE_PROP, people.ASSET_SOURCE_PROP, people.SKIN_PROP)
HEAD_BONE = "mixamorig:Head"
NECK_BONE = "mixamorig:Neck"
# Four vertices of a hair cap just above the head bone's head, so a turned head moves all of them.
HAIR_VERTICES = ((0.08, 0.0, 0.46), (0.0, 0.08, 0.46), (-0.08, 0.0, 0.46), (0.0, -0.08, 0.46))
# The head bone's share of each of those vertices in MPFB's weighting: about 0.25 at the lowest vertex to 0.9 at the
# top (measured on real hair in this ticket's verification). The rest follows the neck, as MPFB does it.
HEAD_SHARES = (0.25, 0.5, 0.5, 0.9)


def _register_mpfb_properties():
    """Register MPFB's markers on every object the way MPFB 2 does (RNA string properties, not ID properties)."""
    for name in MPFB_PROPERTIES:
        setattr(bpy.types.Object, name, bpy.props.StringProperty(name=name, default=""))


def _mark(obj, name, value):
    """Write one of MPFB's markers the way MPFB does: through the registered property."""
    setattr(obj, name, value)


_register_mpfb_properties()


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
        def add_mhclo_asset(mhclo_file, basemesh, asset_type="Clothes", subdiv_levels=1, material_type="MAKESKIN"):
            """A fitted mesh as MPFB makes it, named after the basemesh and weighted to head and neck, not bound."""
            name = Path(mhclo_file).stem
            mesh = bpy.data.meshes.new(f"{basemesh.name}.{name}")
            mesh.from_pydata(HAIR_VERTICES, [], [])
            obj = bpy.data.objects.new(f"{basemesh.name}.{name}", mesh)
            bpy.context.scene.collection.objects.link(obj)
            _mark(obj, people.OBJECT_TYPE_PROP, asset_type)
            _mark(obj, people.ASSET_SOURCE_PROP, f"{Path(mhclo_file).parent.name}/{Path(mhclo_file).name}")
            neck = obj.vertex_groups.new(name=NECK_BONE)
            head = obj.vertex_groups.new(name=HEAD_BONE)
            for index, share in enumerate(HEAD_SHARES):
                head.add([index], share, "REPLACE")
                neck.add([index], 1.0 - share, "REPLACE")
            obj.parent = basemesh
            # Unbound: the add-on binds the new asset to the person's armature (``core/people.py``'s ``_bind``),
            # so the test of criterion 3 sees that the add-on did it, not the stand-in.
            return obj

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


def _mpfb_folder(name, hair=(), clothes=(), thumbs=True):
    """Make a throw-away MPFB data folder layout and return its root."""
    root = helpers.temp_dir() / name
    for folder, suffix, items in (("hair", ".mhclo", hair), ("clothes", ".mhclo", clothes)):
        for item in items:
            directory = root / folder / item
            directory.mkdir(parents=True, exist_ok=True)
            (directory / f"{item}{suffix}").write_text("", encoding="utf-8")
            if thumbs:
                (directory / f"{item}.thumb").write_text("", encoding="utf-8")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _png(path):
    """Write a real picture where MPFB keeps the asset's ``.thumb`` and return it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    image = bpy.data.images.new("kittens_hair_test", 8, 8)
    image.filepath_raw = str(path)
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)
    return path


def _person(assets=(("hair", "short01"),)):
    """Make a person like MPFB's: a basemesh on an armature with the Mixamo bones, with the assets it wears."""
    bpy.ops.wm.read_homefile(use_empty=True)
    rig_data = bpy.data.armatures.new("BodyRig")
    rig = bpy.data.objects.new("Rig", rig_data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    hips = rig_data.edit_bones.new("mixamorig:Hips")
    hips.head, hips.tail = (0.0, 0.0, 0.0), (0.0, 0.0, 0.2)
    spine = rig_data.edit_bones.new("mixamorig:Spine")
    spine.head, spine.tail, spine.parent = (0.0, 0.0, 0.2), (0.0, 0.0, 0.4), hips
    neck = rig_data.edit_bones.new(NECK_BONE)
    neck.head, neck.tail, neck.parent = (0.0, 0.0, 0.38), (0.0, 0.0, 0.4), spine
    head = rig_data.edit_bones.new(HEAD_BONE)
    head.head, head.tail, head.parent = (0.0, 0.0, 0.4), (0.0, 0.0, 0.5), neck
    bpy.ops.object.mode_set(mode="OBJECT")

    body = bpy.data.objects.new("Body", bpy.data.meshes.new("Body"))
    bpy.context.scene.collection.objects.link(body)
    _mark(body, people.OBJECT_TYPE_PROP, "Basemesh")
    body.vertex_groups.new(name="body")
    body.parent = rig
    body.modifiers.new("Armature", "ARMATURE").object = rig
    for kind, name in assets:
        _worn_asset(body, rig, kind, name)
    return body, rig


def _worn_asset(body, rig, kind, name):
    """One asset object as MPFB leaves it in the file: named after the basemesh, with MPFB's markers and the rig."""
    obj = bpy.data.objects.new(f"{body.name}.{name}", bpy.data.meshes.new(f"{body.name}.{name}"))
    bpy.context.scene.collection.objects.link(obj)
    _mark(obj, people.OBJECT_TYPE_PROP, people.MPFB_OBJECT_TYPES[kind])
    _mark(obj, people.ASSET_SOURCE_PROP, f"{name}/{name}{people.FOLDERS[kind][1]}")
    obj.parent = body
    obj.modifiers.new("Armature", "ARMATURE").object = rig
    return obj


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

    def operator(self, idname, text="", **options):
        tile = Tile(idname, text, options)
        self.record.append(("tile", tile))
        return tile


def _labels(record):
    return [item[1] for item in record if item[0] == "label"]


def _tiles(record):
    """The grid's tiles, in order: the buttons that carry a hairstyle (the panel's own button carries none)."""
    return [item[1] for item in record if item[0] == "tile" and "hairstyle" in item[1].properties]


def test_the_tool_is_found_as_a_hair_box():
    found, problems = registry.discover()
    assert problems == [], problems
    tool = next((item for item in found if item.module == "person_hair"), None)
    assert tool is not None, sorted(item.module for item in found)
    assert tool.section == "Hair", tool.section
    assert tool.name == "Refresh hair list", tool.name
    assert tool.operator.bl_idname == "kittens.refresh_hair", tool.operator.bl_idname
    assert tool.draw is not None and callable(tool.draw), "the box needs the tool's own draw function"
    assert tool.how_to.strip(), "the box needs a how-to text"
    assert hair.KITTENS_OT_person_hair.bl_idname == "kittens.person_hair", "the grid needs its own operator"


def test_the_box_draws_every_hairstyle_with_its_picture_and_none():
    data = _mpfb_folder("grid", hair=("long01", "short01", "afro01"))
    for name in ("long01", "short01", "afro01"):
        _png(data / "hair" / name / f"{name}.thumb")
    _person(assets=())
    person_previews.clear()
    with _fake_mpfb(data):
        record = []
        hair.draw_hair(FakeLayout(record))
        pictures = person_previews.collection()
        assert pictures is not None, "the box must load the pictures"
        for name in ("long01", "short01", "afro01"):
            picture = pictures.get(person_previews.key("hair", name))
            assert picture is not None, name
            assert tuple(picture.image_size) == (8, 8), (name, picture.image_size)
    tiles = _tiles(record)
    assert [tile.properties["hairstyle"] for tile in tiles] == ["", "afro01", "long01", "short01"], [
        tile.properties["hairstyle"] for tile in tiles
    ]
    assert tiles[0].text == hair.CLEAR_TEXT, tiles[0].text
    assert tiles[0].option("depress") is True, "None is the choice while the person has no hair"
    for tile in tiles[1:]:
        assert tile.text == "", f"a tile with a picture shows no text: {tile.text}"
        assert "icon_value" in tile.options, tile.options
        assert tile.option("depress") is False, "no hairstyle is on the person yet"
    assert _labels(record) == ["Hair now: none"], _labels(record)


def test_the_panel_draws_the_grid_in_a_hair_box():
    data = _mpfb_folder("panel_box", hair=("long01",))
    _png(data / "hair" / "long01" / "long01.thumb")
    _person(assets=())
    found, problems = registry.discover()
    assert problems == [], problems
    tool = next(item for item in found if item.module == "person_hair")
    with _fake_mpfb(data):
        record = []
        panel.draw_sections(FakeLayout(record), {tool.section: [tool]})
    assert "Hair" in _labels(record), _labels(record)
    tiles = [item[1] for item in record if item[0] == "tile"]
    big = [item for item in tiles if item.idname == hair.REFRESH_IDNAME]
    assert len(big) == 1, [item.text for item in tiles]
    assert big[0].text == hair.NAME, big[0].text
    assert [item.properties.get("hairstyle") for item in tiles if item.idname == hair.BL_IDNAME] == ["", "long01"]


def test_clicking_a_picture_puts_that_hair_on_the_person_and_removes_the_old():
    data = _mpfb_folder("swap", hair=("short01", "long01"))
    _person(assets=(("hair", "short01"),))
    with _kittens():
        with _fake_mpfb(data):
            assert bpy.ops.kittens.person_hair(hairstyle="long01") == {"FINISHED"}
        assert "Body.short01" not in bpy.data.objects, "the old hair must be gone"
        new = bpy.data.objects.get("Body.long01")
        assert new is not None, [obj.name for obj in bpy.data.objects if obj.type == "MESH"]
        person, message = people.find_person()
        assert person is not None, message
        assert person.names("hair") == ["long01"], person.names("hair")
        assert person.choices.get("hair") == "long01", person.choices
        assert any(mod.type == "ARMATURE" and mod.object is person.armature for mod in new.modifiers), (
            "the new hair is not bound to the person's armature"
        )

        with _fake_mpfb(data):
            assert bpy.ops.kittens.person_hair() == {"FINISHED"}, "the None tile takes the hair off"
        assert "Body.long01" not in bpy.data.objects, "the hair must be gone"
        person, message = people.find_person()
        assert person is not None, message
        assert person.names("hair") == [], person.names("hair")
        assert "hair" not in person.choices, person.choices

        _worn_asset(person.body, person.armature, "hair", "short01")
        with _fake_mpfb(data):
            try:
                bpy.ops.kittens.person_hair(hairstyle="no_such_hair")
            except RuntimeError as error:
                assert "no_such_hair" in str(error), error
            else:
                raise AssertionError("a hairstyle MPFB does not have was accepted")
        person, message = people.find_person()
        assert person.names("hair") == ["short01"], "a refused swap must keep the hair the person wears"


def test_the_hair_follows_the_head_bone():
    """Criterion 3, owner decision 2026-12-13: the hair moves with the head the way MPFB fitted and weighted it.

    MPFB's own weights put only a part of each hair vertex on ``mixamorig:Head`` (the rest follows the neck and
    spine bones), so the test checks the object the add-on produced - bound to the person's armature, with weights on
    the head bone, moved by the pose - and not an exactness that only a full weight of the stand-in's own making
    could give.
    """
    data = _mpfb_folder("follow", hair=("short01", "long01"))
    _person(assets=(("hair", "short01"),))
    with _kittens():
        with _fake_mpfb(data):
            assert bpy.ops.kittens.person_hair(hairstyle="long01") == {"FINISHED"}
    person, message = people.find_person()
    assert person is not None, message
    new = bpy.data.objects["Body.long01"]
    bound = [mod for mod in new.modifiers if mod.type == "ARMATURE" and mod.object is person.armature]
    assert bound, "the new hair is not bound to the person's armature"
    head_group = new.vertex_groups.get(HEAD_BONE)
    assert head_group is not None, "the new hair has no mixamorig:Head vertex group"
    assert any(
        weight.group == head_group.index and weight.weight > 0.0
        for vertex in new.data.vertices
        for weight in vertex.groups
    ), "no vertex of the new hair has a weight on mixamorig:Head"

    rig = person.armature
    head = rig.pose.bones[HEAD_BONE]
    head.rotation_mode = "XYZ"
    head.rotation_euler = (math.radians(30.0), 0.0, 0.0)
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    evaluated = new.evaluated_get(graph)
    mesh = evaluated.to_mesh()
    try:
        moved = max((mesh.vertices[index].co - vertex.co).length for index, vertex in enumerate(new.data.vertices))
    finally:
        evaluated.to_mesh_clear()
    assert moved > 0.01, f"the 30 degree head turn moved the hair only {moved:.6f} m"


def test_the_hair_choice_survives_save_and_reopen():
    data = _mpfb_folder("saved", hair=("short01", "long01"))
    _person(assets=(("hair", "short01"),))
    path = helpers.temp_dir() / "saved" / "person.blend"
    path.parent.mkdir(parents=True, exist_ok=True)
    with _kittens():
        with _fake_mpfb(data):
            assert bpy.ops.kittens.person_hair(hairstyle="long01") == {"FINISHED"}
        bpy.ops.wm.save_as_mainfile(filepath=str(path), check_existing=False)
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
    person, message = people.find_person()
    assert person is not None, message
    assert person.current("hair") == "long01", person.current("hair")
    assert person.choices.get("hair") == "long01", person.choices
    assert "Body.long01" in bpy.data.objects, "the saved hair must still be in the file"
    with _fake_mpfb(data):
        record = []
        hair.draw_hair(FakeLayout(record))
    tiles = {tile.properties["hairstyle"]: tile for tile in _tiles(record)}
    assert tiles["long01"].option("depress") is True, "the saved hairstyle must be the pressed tile"
    assert tiles["short01"].option("depress") is False, tiles["short01"].options
    assert "Hair now: long01" in _labels(record), _labels(record)


def test_the_box_says_so_without_a_person_or_without_mpfb():
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add()
    record = []
    hair.draw_hair(FakeLayout(record))
    text = " ".join(_labels(record))
    assert "No person" in text, text
    assert _tiles(record) == [], "a file without a person must show no grid"

    _person(assets=(("hair", "short01"),))
    with _no_mpfb():
        record = []
        hair.draw_hair(FakeLayout(record))
    text = " ".join(_labels(record))
    assert "MPFB not installed" in text, text
    assert _tiles(record) == [], "without MPFB the box must show no grid"

    data = _mpfb_folder("without_hair", clothes=("t_shirt",))
    with _fake_mpfb(data):
        record = []
        hair.draw_hair(FakeLayout(record))
    text = " ".join(_labels(record))
    assert "No hair assets" in text, text
    assert _tiles(record) == [], "an empty hair folder must show no grid"


def test_an_asset_without_or_with_a_broken_picture_is_shown_by_its_name():
    data = _mpfb_folder("pictures", hair=("broken01", "hairy01", "plain01"), thumbs=False)
    _png(data / "hair" / "hairy01" / "hairy01.thumb")
    (data / "hair" / "broken01" / "broken01.thumb").write_text("not a picture", encoding="utf-8")
    _person(assets=())
    person_previews.clear()
    with _fake_mpfb(data):
        record = []
        hair.draw_hair(FakeLayout(record))
    tiles = {tile.properties["hairstyle"]: tile for tile in _tiles(record)}
    assert tiles["hairy01"].text == "", "an asset with a picture shows the picture"
    assert tiles["plain01"].text == "plain01", "an asset without a picture shows its name"
    assert tiles["broken01"].text == "broken01", "a broken picture falls back to the name"
    # The box wraps its message to the sidebar's width, and a long path breaks inside its file name;
    # joining the lines without a space gives the message back as it was made.
    text = "".join(_labels(record))
    assert "broken01.thumb" in text, text


def _add_hair_asset(data, name):
    """Install one more MPFB hairstyle (without a picture) in the throw-away data folder while Blender runs."""
    folder = data / "hair" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.mhclo").write_text("", encoding="utf-8")


def test_the_box_caches_the_list_and_the_button_reads_it_again():
    """A panel redraw must not scan MPFB's folder; Refresh hair list reads it again."""
    data = _mpfb_folder("cache", hair=("long01",), thumbs=False)
    _png(data / "hair" / "long01" / "long01.thumb")
    _person(assets=())
    with _kittens():
        tool = next(item for item in registry.tools() if item.module == "person_hair")
        with _fake_mpfb(data):
            record = []
            tool.plugin.draw_hair(FakeLayout(record))
            assert [tile.properties["hairstyle"] for tile in _tiles(record)] == ["", "long01"]
            _add_hair_asset(data, "short01")
            record = []
            tool.plugin.draw_hair(FakeLayout(record))
            assert [tile.properties["hairstyle"] for tile in _tiles(record)] == ["", "long01"], (
                "a panel redraw must answer from the cache, not read MPFB's folder again"
            )
            assert bpy.ops.kittens.refresh_hair() == {"FINISHED"}
            record = []
            tool.plugin.draw_hair(FakeLayout(record))
        assert [tile.properties["hairstyle"] for tile in _tiles(record)] == ["", "long01", "short01"], (
            "Refresh hair list must read the folder again"
        )


if __name__ == "__main__":
    helpers.run(globals())
