# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-72: the Facial hair box – pick an MPFB beard or moustache from a grid of pictures, or take it off.

MPFB itself is not needed for these tests. A small stand-in module with the two services Kittens calls
(``HumanService.add_mhclo_asset``, ``LocationService.get_user_data``) goes into ``sys.modules`` where MPFB would be
(``_fake_mpfb``), and the assets are a throw-away folder layout in this test's temp folder - the way KIT-68's
``tests/test_people.py`` and KIT-70's ``tests/test_person_hair.py`` do it. MPFB 2 registers its markers as RNA
properties of ``bpy.types.Object``; Blender 5 does not show those in ``obj.get()``, so the stand-in registers them
too (``_register_mpfb_properties``).

MPFB weights a fitted beard to several bones: the chin and the cheeks mostly to ``mixamorig:Head``, and a long
beard's lowest strands partly to ``mixamorig:Neck`` (there is no jaw bone in the Mixamo skeleton, decision
2026-12-13). The stand-in gives those weights and hands the mesh back unbound; the tool then puts every vertex of
the new beard on ``mixamorig:Head`` (a beard is a mesh of its own, so nothing tears at the neck). The test of
criterion 3 checks that weighting and the result: the beard is bound to the person's armature and every vertex stays
within 1 mm of where the Head bone carries it after a 30 degree turn.
"""

import contextlib
import importlib
import json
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
beard = importlib.import_module("kittens.tools.person_beard")

FAKE_PACKAGE = "bl_ext.user_default.mpfb"
FAKE_NAMES = ("bl_ext", "bl_ext.user_default", FAKE_PACKAGE, f"{FAKE_PACKAGE}.services")
MPFB_PROPERTIES = (people.OBJECT_TYPE_PROP, people.ASSET_SOURCE_PROP, people.SKIN_PROP)
HEAD_BONE = "mixamorig:Head"
NECK_BONE = "mixamorig:Neck"
# Five vertices of a short beard on the chin and the cheeks, in front of and below the head bone's start.
BEARD_VERTICES = (
    (-0.05, -0.055, 0.47),
    (0.05, -0.055, 0.47),
    (-0.035, -0.075, 0.43),
    (0.035, -0.075, 0.43),
    (0.0, -0.08, 0.405),
)
# MPFB's Head share of those vertices: 1.0 at the chin and the cheeks, 0.45 at the lowest strand (like the real
# weighting measured on hair in KIT-70's verification); the rest follows mixamorig:Neck.
HEAD_SHARES = (1.0, 1.0, 0.85, 0.85, 0.45)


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
            """A fitted beard as MPFB makes it: named after the basemesh, weighted to head and neck, not bound."""
            name = Path(mhclo_file).stem
            mesh = bpy.data.meshes.new(f"{basemesh.name}.{name}")
            mesh.from_pydata(BEARD_VERTICES, [], [])
            obj = bpy.data.objects.new(f"{basemesh.name}.{name}", mesh)
            bpy.context.scene.collection.objects.link(obj)
            _mark(obj, people.OBJECT_TYPE_PROP, asset_type)
            _mark(obj, people.ASSET_SOURCE_PROP, f"{Path(mhclo_file).parent.name}/{Path(mhclo_file).name}")
            head = obj.vertex_groups.new(name=HEAD_BONE)
            neck = obj.vertex_groups.new(name=NECK_BONE)
            for index, share in enumerate(HEAD_SHARES):
                head.add([index], share, "REPLACE")
                if share < 1.0:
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


def _mpfb_folder(name, clothes=(), pack=None, thumbs=True):
    """Make a throw-away MPFB data folder layout (clothes assets, maybe a bodyparts pack record) and return it."""
    root = helpers.temp_dir() / name
    for item in clothes:
        directory = root / "clothes" / item
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{item}.mhclo").write_text("", encoding="utf-8")
        if thumbs:
            (directory / f"{item}.thumb").write_text("", encoding="utf-8")
    if pack is not None:
        folder = root / "packs"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "bodyparts.json").write_text(json.dumps(pack), encoding="utf-8")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _png(path):
    """Write a real picture where MPFB keeps the asset's ``.thumb`` and return it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    image = bpy.data.images.new("kittens_beard_test", 8, 8)
    image.filepath_raw = str(path)
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)
    return path


def _person(assets=()):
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
    """The grid's tiles, in order: the buttons that carry facial hair (the panel's own button carries none)."""
    return [item[1] for item in record if item[0] == "tile" and "facial_hair" in item[1].properties]


def test_the_tool_is_found_as_a_facial_hair_box():
    found, problems = registry.discover()
    assert problems == [], problems
    tool = next((item for item in found if item.module == "person_beard"), None)
    assert tool is not None, sorted(item.module for item in found)
    assert tool.section == "Facial hair", tool.section
    assert tool.name == "Refresh facial hair list", tool.name
    assert tool.operator.bl_idname == "kittens.refresh_facial_hair", tool.operator.bl_idname
    assert tool.draw is not None and callable(tool.draw), "the box needs the tool's own draw function"
    assert tool.how_to.strip(), "the box needs a how-to text"
    assert beard.KITTENS_OT_person_beard.bl_idname == "kittens.person_beard", "the grid needs its own operator"


def test_the_box_lists_beards_and_moustaches_from_the_bodyparts_pack_with_their_pictures():
    """Beards and moustaches only: the pack's record and the names find them, other clothes stay out."""
    data = _mpfb_folder(
        "grid",
        clothes=("beard01", "moustache01", "tshirt01", "viking_warrior"),
        pack={"viking_warrior": {"category": "Facialhair"}, "tshirt01": {"category": "Clothes"}},
    )
    for name in ("beard01", "moustache01", "viking_warrior"):
        _png(data / "clothes" / name / f"{name}.thumb")
    _person(assets=())
    person_previews.clear()
    with _fake_mpfb(data):
        record = []
        beard.draw_facial_hair(FakeLayout(record))
        pictures = person_previews.collection()
        assert pictures is not None, "the box must load the pictures"
        for name in ("beard01", "moustache01", "viking_warrior"):
            picture = pictures.get(person_previews.key("beard", name))
            assert picture is not None, name
            assert tuple(picture.image_size) == (8, 8), (name, picture.image_size)
    tiles = _tiles(record)
    assert [tile.properties["facial_hair"] for tile in tiles] == [
        "",
        "beard01",
        "moustache01",
        "viking_warrior",
    ], [tile.properties["facial_hair"] for tile in tiles]
    assert tiles[0].text == beard.CLEAR_TEXT, tiles[0].text
    assert tiles[0].option("depress") is True, "None is the choice while the person has no facial hair"
    for tile in tiles[1:]:
        assert tile.text == "", f"a tile with a picture shows no text: {tile.text}"
        assert "icon_value" in tile.options, tile.options
        assert tile.option("depress") is False, "no facial hair is on the person yet"
    assert "tshirt01" not in [tile.properties["facial_hair"] for tile in tiles], "a shirt is not facial hair"
    assert _labels(record) == ["Facial hair now: none"], _labels(record)


def test_the_panel_draws_the_grid_in_a_facial_hair_box():
    data = _mpfb_folder("panel_box", clothes=("beard01",))
    _png(data / "clothes" / "beard01" / "beard01.thumb")
    _person(assets=())
    found, problems = registry.discover()
    assert problems == [], problems
    tool = next(item for item in found if item.module == "person_beard")
    with _fake_mpfb(data):
        record = []
        panel.draw_sections(FakeLayout(record), {tool.section: [tool]})
    assert "Facial hair" in _labels(record), _labels(record)
    tiles = [item[1] for item in record if item[0] == "tile"]
    big = [item for item in tiles if item.idname == beard.REFRESH_IDNAME]
    assert len(big) == 1, [item.text for item in tiles]
    assert big[0].text == beard.NAME, big[0].text
    assert [item.properties.get("facial_hair") for item in tiles if item.idname == beard.BL_IDNAME] == ["", "beard01"]


def test_clicking_a_picture_puts_that_facial_hair_on_the_person_and_removes_the_old():
    data = _mpfb_folder("swap", clothes=("beard01", "moustache01"))
    _person(assets=(("beard", "beard01"),))
    with _kittens():
        with _fake_mpfb(data):
            assert bpy.ops.kittens.person_beard(facial_hair="moustache01") == {"FINISHED"}
        assert "Body.beard01" not in bpy.data.objects, "the old beard must be gone"
        new = bpy.data.objects.get("Body.moustache01")
        assert new is not None, [obj.name for obj in bpy.data.objects if obj.type == "MESH"]
        person, message = people.find_person()
        assert person is not None, message
        assert person.names("beard") == ["moustache01"], person.names("beard")
        assert person.choices.get("beard") == "moustache01", person.choices
        assert any(mod.type == "ARMATURE" and mod.object is person.armature for mod in new.modifiers), (
            "the new facial hair is not bound to the person's armature"
        )

        with _fake_mpfb(data):
            assert bpy.ops.kittens.person_beard() == {"FINISHED"}, "the None tile takes the facial hair off"
        assert "Body.moustache01" not in bpy.data.objects, "the facial hair must be gone"
        person, message = people.find_person()
        assert person is not None, message
        assert person.names("beard") == [], person.names("beard")
        assert "beard" not in person.choices, person.choices

        _worn_asset(person.body, person.armature, "beard", "beard01")
        with _fake_mpfb(data):
            try:
                bpy.ops.kittens.person_beard(facial_hair="no_such_beard")
            except RuntimeError as error:
                assert "no_such_beard" in str(error), error
            else:
                raise AssertionError("a beard MPFB does not have was accepted")
        person, message = people.find_person()
        assert person.names("beard") == ["beard01"], "a refused swap must keep the facial hair the person wears"


def test_the_beard_follows_the_head_bone():
    """Criterion 3: a 30 degree Head turn carries every beard vertex within 1 mm.

    MPFB can leave a part of a beard on the neck (the stand-in gives that: 1.0 on Head at the chin, 0.45 at the
    lowest strand). The tool puts every vertex of the new beard on ``mixamorig:Head``, so the test checks that
    weight and the result; an unbound mesh would not move at all, and MPFB's own mixed weights would be up to 23 mm
    off.
    """
    data = _mpfb_folder("follow", clothes=("beard01", "goatee01"))
    _person(assets=(("beard", "beard01"),))
    with _kittens():
        with _fake_mpfb(data):
            assert bpy.ops.kittens.person_beard(facial_hair="goatee01") == {"FINISHED"}
    person, message = people.find_person()
    assert person is not None, message
    rig = person.armature
    new = bpy.data.objects["Body.goatee01"]
    bound = [mod for mod in new.modifiers if mod.type == "ARMATURE" and mod.object is rig]
    assert bound, "the new facial hair is not bound to the person's armature"
    assert [group.name for group in new.vertex_groups] == [HEAD_BONE], (
        f"the facial hair must follow the head only: {[group.name for group in new.vertex_groups]}"
    )
    head_group = new.vertex_groups[HEAD_BONE]
    assert all(
        len(vertex.groups) == 1 and vertex.groups[0].group == head_group.index and vertex.groups[0].weight == 1.0
        for vertex in new.data.vertices
    ), "a beard vertex is not fully on mixamorig:Head"

    before = [new.matrix_world @ vertex.co for vertex in new.data.vertices]
    head = rig.pose.bones[HEAD_BONE]
    head.rotation_mode = "XYZ"
    head.rotation_euler = (math.radians(30.0), 0.0, 0.0)
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    evaluated = new.evaluated_get(graph)
    mesh = evaluated.to_mesh()
    try:
        after = [evaluated.matrix_world @ vertex.co for vertex in mesh.vertices]
    finally:
        evaluated.to_mesh_clear()

    arm = rig.matrix_world
    delta = head.matrix @ rig.data.bones[HEAD_BONE].matrix_local.inverted()  # where the head carries a point
    worst, moved = 0.0, 0.0
    for rest, actual in zip(before, after):
        expected = arm @ delta @ (arm.inverted() @ rest)
        worst = max(worst, (actual - expected).length)
        moved = max(moved, (actual - rest).length)
    assert moved > 0.01, f"the 30 degree head turn moved the facial hair only {moved * 1000:.2f} mm"
    assert worst <= 0.001, f"the facial hair is {worst * 1000:.2f} mm away from where the Head bone carries it"


def test_the_facial_hair_choice_survives_save_and_reopen():
    data = _mpfb_folder("saved", clothes=("beard01", "moustache01"))
    _person(assets=(("beard", "beard01"),))
    path = helpers.temp_dir() / "saved" / "person.blend"
    path.parent.mkdir(parents=True, exist_ok=True)
    with _kittens():
        with _fake_mpfb(data):
            assert bpy.ops.kittens.person_beard(facial_hair="moustache01") == {"FINISHED"}
        bpy.ops.wm.save_as_mainfile(filepath=str(path), check_existing=False)
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
    person, message = people.find_person()
    assert person is not None, message
    assert person.current("beard") == "moustache01", person.current("beard")
    assert person.choices.get("beard") == "moustache01", person.choices
    assert "Body.moustache01" in bpy.data.objects, "the saved facial hair must still be in the file"
    with _fake_mpfb(data):
        record = []
        beard.draw_facial_hair(FakeLayout(record))
    tiles = {tile.properties["facial_hair"]: tile for tile in _tiles(record)}
    assert tiles["moustache01"].option("depress") is True, "the saved facial hair must be the pressed tile"
    assert tiles["beard01"].option("depress") is False, tiles["beard01"].options
    assert "Facial hair now: moustache01" in _labels(record), _labels(record)


def test_the_box_says_so_without_a_person_without_mpfb_or_without_the_bodyparts_pack():
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add()
    record = []
    beard.draw_facial_hair(FakeLayout(record))
    text = " ".join(_labels(record))
    assert "No person" in text, text
    assert _tiles(record) == [], "a file without a person must show no grid"

    with _kittens():
        try:
            bpy.ops.kittens.person_beard(facial_hair="beard01")
        except RuntimeError as error:
            assert "No person" in str(error), error
        else:
            raise AssertionError("a file without a person must be refused")

    _person(assets=(("beard", "beard01"),))
    with _no_mpfb():
        record = []
        beard.draw_facial_hair(FakeLayout(record))
    text = " ".join(_labels(record))
    assert "MPFB not installed" in text, text
    assert _tiles(record) == [], "without MPFB the box must show no grid"

    data = _mpfb_folder("without_beards", clothes=("t_shirt",))
    with _fake_mpfb(data):
        record = []
        beard.draw_facial_hair(FakeLayout(record))
    text = " ".join(_labels(record))
    assert "No beard assets" in text, text
    assert "bodyparts pack" in text, "the box must say how the beards get there"
    assert _tiles(record) == [], "without the bodyparts pack the box must show no grid"


def test_an_asset_without_or_with_a_broken_picture_is_shown_by_its_name():
    data = _mpfb_folder("pictures", clothes=("beard_broken01", "beard_hairy01", "beard_plain01"), thumbs=False)
    _png(data / "clothes" / "beard_hairy01" / "beard_hairy01.thumb")
    (data / "clothes" / "beard_broken01" / "beard_broken01.thumb").write_text("not a picture", encoding="utf-8")
    _person(assets=())
    person_previews.clear()
    with _fake_mpfb(data):
        record = []
        beard.draw_facial_hair(FakeLayout(record))
    tiles = {tile.properties["facial_hair"]: tile for tile in _tiles(record)}
    assert tiles["beard_hairy01"].text == "", "an asset with a picture shows the picture"
    assert tiles["beard_plain01"].text == "beard_plain01", "an asset without a picture shows its name"
    assert tiles["beard_broken01"].text == "beard_broken01", "a broken picture falls back to the name"
    # The box wraps its message to the sidebar's width, and a long path breaks inside its file name;
    # joining the lines without a space gives the message back as it was made.
    text = "".join(_labels(record))
    assert "beard_broken01.thumb" in text, text


def _add_beard_asset(data, name):
    """Install one more MPFB beard (without a picture) in the throw-away data folder while Blender runs."""
    folder = data / "clothes" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.mhclo").write_text("", encoding="utf-8")


def test_the_box_caches_the_list_and_the_button_reads_it_again():
    """A panel redraw must not scan MPFB's folder; Refresh facial hair list reads it again."""
    data = _mpfb_folder("cache", clothes=("beard01",), thumbs=False)
    _png(data / "clothes" / "beard01" / "beard01.thumb")
    _person(assets=())
    with _kittens():
        tool = next(item for item in registry.tools() if item.module == "person_beard")
        with _fake_mpfb(data):
            record = []
            tool.plugin.draw_facial_hair(FakeLayout(record))
            assert [tile.properties["facial_hair"] for tile in _tiles(record)] == ["", "beard01"]
            _add_beard_asset(data, "goatee01")
            record = []
            tool.plugin.draw_facial_hair(FakeLayout(record))
            assert [tile.properties["facial_hair"] for tile in _tiles(record)] == ["", "beard01"], (
                "a panel redraw must answer from the cache, not read MPFB's folder again"
            )
            assert bpy.ops.kittens.refresh_facial_hair() == {"FINISHED"}
            record = []
            tool.plugin.draw_facial_hair(FakeLayout(record))
        assert [tile.properties["facial_hair"] for tile in _tiles(record)] == ["", "beard01", "goatee01"], (
            "Refresh facial hair list must read the folder again"
        )


if __name__ == "__main__":
    helpers.run(globals())
