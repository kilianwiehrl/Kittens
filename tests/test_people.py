# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-68: the person core – find the MPFB person, list MPFB's assets, swap them, and their pictures.

MPFB itself is not needed for these tests. A small stand-in module with the two services Kittens calls
(``HumanService.add_mhclo_asset`` / ``set_character_skin``, ``LocationService.get_user_data``) goes into
``sys.modules`` where MPFB would be (``_fake_mpfb``), and the assets are a throw-away folder layout in this test's
temp folder. The tests that must see "MPFB not installed" hide every MPFB name instead (``_no_mpfb``).

MPFB 2 registers its markers (object type, asset source, skin source) as RNA properties of ``bpy.types.Object``;
in Blender 5 ``obj.get()`` does not see those. The stand-in registers and writes them the same way
(``_register_mpfb_properties``, ``_mark``), so the tests read what a person made by MPFB carries.
"""

import contextlib
import importlib
import json
import sys
import types
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

people = importlib.import_module("kittens.core.people")
person_previews = importlib.import_module("kittens.core.person_previews")

REPO_ROOT = Path(__file__).resolve().parent.parent
FAKE_PACKAGE = "bl_ext.user_default.mpfb"
FAKE_NAMES = ("bl_ext", "bl_ext.user_default", FAKE_PACKAGE, f"{FAKE_PACKAGE}.services")
MPFB_PROPERTIES = (people.OBJECT_TYPE_PROP, people.ASSET_SOURCE_PROP, people.SKIN_PROP)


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
            """What MPFB does: one mesh object named after the basemesh, with MPFB's props and the same rig."""
            name = Path(mhclo_file).stem
            obj = bpy.data.objects.new(f"{basemesh.name}.{name}", bpy.data.meshes.new(f"{basemesh.name}.{name}"))
            bpy.context.scene.collection.objects.link(obj)
            _mark(obj, people.OBJECT_TYPE_PROP, asset_type)
            _mark(obj, people.ASSET_SOURCE_PROP, f"{Path(mhclo_file).parent.name}/{Path(mhclo_file).name}")
            obj.parent = basemesh
            modifier = obj.modifiers.new("Armature", "ARMATURE")
            modifier.object = basemesh.parent
            return obj

        @staticmethod
        def set_character_skin(mhmat_file, basemesh, skin_type="ENHANCED_SSS"):
            """What MPFB does: replace the body's material and remember which .mhmat it came from."""
            _mark(basemesh, people.SKIN_PROP, f"{Path(mhmat_file).parent.name}/{Path(mhmat_file).name}")
            basemesh.data.materials.clear()
            basemesh.data.materials.append(bpy.data.materials.new(f"{basemesh.name}.body"))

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


def _mpfb_folder(name, hair=(), clothes=(), eyebrows=(), skins=(), thumbs=True):
    """Make a throw-away MPFB data folder layout and return its root."""
    root = helpers.temp_dir() / name
    for folder, suffix, items in (
        ("hair", ".mhclo", hair),
        ("clothes", ".mhclo", clothes),
        ("eyebrows", ".mhclo", eyebrows),
        ("skins", ".mhmat", skins),
    ):
        for item in items:
            directory = root / folder / item
            directory.mkdir(parents=True, exist_ok=True)
            (directory / f"{item}{suffix}").write_text("", encoding="utf-8")
            if thumbs:
                (directory / f"{item}.thumb").write_text("", encoding="utf-8")
    return root


def _person(assets=(("hair", "short01"),), skin="middleage_caucasian_male"):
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
    head = rig_data.edit_bones.new("mixamorig:Head")
    head.head, head.tail, head.parent = (0.0, 0.0, 0.4), (0.0, 0.0, 0.5), spine
    bpy.ops.object.mode_set(mode="OBJECT")

    body = bpy.data.objects.new("Body", bpy.data.meshes.new("Body"))
    bpy.context.scene.collection.objects.link(body)
    _mark(body, people.OBJECT_TYPE_PROP, "Basemesh")
    body.vertex_groups.new(name="body")
    body.parent = rig
    body.modifiers.new("Armature", "ARMATURE").object = rig
    if skin:
        _mark(body, people.SKIN_PROP, f"{skin}/{skin}.mhmat")
    for kind, name in assets:
        _worn_asset(body, rig, kind, name)
    return body, rig


def _worn_asset(body, rig, kind, name):
    """One asset object as MPFB leaves it in the file: named after the basemesh, with MPFB's props and the rig."""
    obj = bpy.data.objects.new(f"{body.name}.{name}", bpy.data.meshes.new(f"{body.name}.{name}"))
    bpy.context.scene.collection.objects.link(obj)
    _mark(obj, people.OBJECT_TYPE_PROP, people.MPFB_OBJECT_TYPES[kind])
    _mark(obj, people.ASSET_SOURCE_PROP, f"{name}/{name}{people.FOLDERS[kind][1]}")
    obj.parent = body
    obj.modifiers.new("Armature", "ARMATURE").object = rig
    return obj


def _bones(rig):
    """Every bone's rest matrix, to show that a swap does not touch the skeleton."""
    return {bone.name: [value for row in bone.matrix_local for value in row] for bone in rig.data.bones}


def _raises_people_error(call, words):
    try:
        call()
    except people.PeopleError as error:
        assert words in str(error), error
        return
    raise AssertionError(f"no PeopleError (expected one about {words!r})")


def _meshes(part_of=None):
    return [obj for obj in bpy.data.objects if obj.type == "MESH" and obj is not part_of]


def test_find_person_returns_body_armature_and_assets():
    body, rig = _person(
        assets=(("hair", "short01"), ("beard", "beard001"), ("eyebrow", "eyebrow001")),
        skin="middleage_caucasian_male",
    )
    person, message = people.find_person()
    assert person is not None, message
    assert message == "", message
    assert person.body is body, person.body
    assert person.armature is rig, person.armature
    assert "mixamorig:Hips" in rig.data.bones
    assert person.names("hair") == ["short01"], person.names("hair")
    assert person.names("beard") == ["beard001"], person.names("beard")
    assert person.names("eyebrow") == ["eyebrow001"], person.names("eyebrow")
    assert person.names("skin") == ["middleage_caucasian_male"], person.names("skin")
    assert person.current("hair") == "short01"
    assert person.names("head") == [], "the head preset comes with KIT-69, not from an asset"


def test_find_person_and_swap_see_what_mpfb_registered():
    """A person as MPFB 2 makes it: its markers are RNA properties that ``obj.get`` does not see in Blender 5."""
    body, rig = _person(
        assets=(("hair", "afro01"), ("beard", "rehmanpolanski_beard_viking"), ("eyebrow", "eyebrow001")),
        skin="blindsaypatten_uniform_skin_texture",
    )
    hair = bpy.data.objects["Body.afro01"]
    assert hair.get(people.OBJECT_TYPE_PROP) is None, "the stand-in must keep MPFB's markers out of obj.get"
    assert body.get(people.SKIN_PROP) is None, "the stand-in must keep MPFB's markers out of obj.get"
    person, message = people.find_person()
    assert person is not None, message
    assert person.names("hair") == ["afro01"], person.names("hair")
    assert person.names("beard") == ["rehmanpolanski_beard_viking"], person.names("beard")
    assert person.names("eyebrow") == ["eyebrow001"], person.names("eyebrow")
    assert person.names("skin") == ["blindsaypatten_uniform_skin_texture"], person.names("skin")

    data = _mpfb_folder("swap_registered", hair=("afro01", "short02"), clothes=("wdg_scruffy_beard",))
    before = _bones(rig)
    with _fake_mpfb(data):
        people.swap_asset(person, "hair", "short02")
        people.swap_asset(person, "beard", "wdg_scruffy_beard")
    names = sorted(obj.name for obj in _meshes(body))
    assert names == ["Body.eyebrow001", "Body.short02", "Body.wdg_scruffy_beard"], "old assets must go: " + str(names)
    assert _bones(rig) == before, "the swap changed the skeleton"


def test_find_person_reads_markers_kept_as_id_properties():
    """An MPFB 1.x file, or MPFB not enabled, keeps the markers as plain ID properties; they are read too."""
    body, rig = _person(assets=(), skin="")
    body[people.SKIN_PROP] = "skin01/skin01.mhmat"
    old = bpy.data.objects.new("Body.short01", bpy.data.meshes.new("Body.short01"))
    bpy.context.scene.collection.objects.link(old)
    old[people.OBJECT_TYPE_ALIAS] = "Hair"
    old[people.ASSET_SOURCE_PROP] = "short01/short01.mhclo"
    old.parent = body
    person, message = people.find_person()
    assert person is not None, message
    assert person.names("hair") == ["short01"], person.names("hair")
    assert person.names("skin") == ["skin01"], person.names("skin")
    with _no_mpfb():
        people.swap_asset(person, "skin", None)
    assert body.get(people.SKIN_PROP) is None, "taking the skin off must clear the ID property record too"


def test_find_person_without_a_person_returns_a_message():
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add()
    person, message = people.find_person()
    assert person is None, person
    assert "No person" in message, message


def test_find_person_without_a_body_returns_a_message():
    bpy.ops.wm.read_homefile(use_empty=True)
    rig_data = bpy.data.armatures.new("EmptyRig")
    rig = bpy.data.objects.new("Rig", rig_data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    rig_data.edit_bones.new("mixamorig:Hips")
    bpy.ops.object.mode_set(mode="OBJECT")

    person, message = people.find_person()
    assert person is None, person
    assert "Rig" in message and "body" in message, message


def test_list_assets_lists_hair_skins_and_eyebrows_with_pictures():
    data = _mpfb_folder("list_all", hair=("long01", "short01"), eyebrows=("eyebrow001",), skins=("skin01", "skin02"))
    hair = people.list_assets("hair", data_dir=data)
    assert hair.names == ["long01", "short01"], hair.names
    assert hair.message == "", hair.message
    for asset in hair.assets:
        assert asset.thumb is not None and asset.thumb.is_file(), asset
        assert asset.thumb.name == f"{asset.name}.thumb", asset.thumb
    assert people.list_assets("eyebrow", data_dir=data).names == ["eyebrow001"]
    assert people.list_assets("skin", data_dir=data).names == ["skin01", "skin02"]


def test_list_assets_files_facial_hair_under_clothes():
    data = _mpfb_folder(
        "list_beard",
        clothes=("beard001", "cortu_cargo_pants", "goatee01", "moustache01", "t_shirt"),
    )
    beards = people.list_assets("beard", data_dir=data)
    assert beards.names == ["beard001", "goatee01", "moustache01"], beards.names


# The five facial hair assets of MPFB's bodyparts pack, as its packs/bodyparts05.json names them.
PACK_FACIAL_HAIR = (
    "culturalibre_faun_beard",
    "grinsegold_beard_sigmund_wip",
    "rehmanpolanski_beard_viking",
    "rehmanpolanski_moustache_viking",
    "wdg_scruffy_beard",
)


def _pack_record(data, name, entries):
    """Write a pack record like MPFB's load_pack keeps it: <data>/packs/<name>.json, asset -> category and type."""
    folder = data / "packs"
    folder.mkdir(parents=True, exist_ok=True)
    record = {asset: {"category": category, "type": "clothes"} for asset, category in entries}
    (folder / f"{name}.json").write_text(json.dumps(record), encoding="utf-8")


def test_list_assets_finds_the_bodyparts_pack_beards_by_their_names():
    """The real pack names have the beard word in the middle or at the end, not at the start."""
    data = _mpfb_folder("list_pack_beards", clothes=PACK_FACIAL_HAIR + ("cortu_cargo_pants", "t_shirt"))
    beards = people.list_assets("beard", data_dir=data)
    assert beards.names == list(PACK_FACIAL_HAIR), beards.names
    assert beards.message == "", beards.message
    for asset in beards.assets:
        assert asset.thumb is not None and asset.thumb.name == f"{asset.name}.thumb", asset


def test_list_assets_uses_the_packs_facial_hair_category():
    """An asset the pack files as Facialhair is a beard even when no word of its name says so."""
    data = _mpfb_folder("list_pack_category", clothes=("faun_whiskers", "fancy_vest", "wdg_scruffy_beard"))
    _pack_record(data, "bodyparts05", (("faun_whiskers", "Facialhair"), ("wdg_scruffy_beard", "Facialhair")))
    _pack_record(data, "shirts01", (("fancy_vest", "Shirts"),))
    (data / "packs" / "broken.json").write_text("{not json", encoding="utf-8")
    beards = people.list_assets("beard", data_dir=data)
    assert beards.names == ["faun_whiskers", "wdg_scruffy_beard"], beards.names


def test_find_person_and_swap_handle_a_bodyparts_pack_beard():
    body, rig = _person(assets=(("hair", "short01"), ("beard", "rehmanpolanski_beard_viking")))
    data = _mpfb_folder("swap_pack_beard", clothes=PACK_FACIAL_HAIR)
    before = _bones(rig)
    person, message = people.find_person()
    assert person is not None, message
    assert person.names("beard") == ["rehmanpolanski_beard_viking"], person.names("beard")
    with _fake_mpfb(data):
        added = people.swap_asset(person, "beard", "wdg_scruffy_beard")
        assert added is not None, "the new beard was not added"
        person, message = people.find_person()
    assert person is not None, message
    assert person.names("beard") == ["wdg_scruffy_beard"], "the old beard must be gone: " + str(person.names("beard"))
    assert person.names("hair") == ["short01"], "another kind must stay"
    assert _bones(rig) == before, "the swap changed the skeleton"

    people.swap_asset(person, "beard", None)
    person, message = people.find_person()
    assert person.names("beard") == [], person.names("beard")


def test_list_assets_without_mpfb_says_not_installed():
    with _no_mpfb():
        for kind in people.ASSET_KINDS:
            assets = people.list_assets(kind)
            assert assets.assets == [], (kind, assets)
            assert assets.message == "MPFB not installed", (kind, assets.message)


def test_an_mpfb_that_fails_to_import_counts_as_not_installed():
    """MPFB installed but not enabled breaks on import with a TypeError; the tools get a message, no exception."""
    root = helpers.temp_dir() / "broken_mpfb_path"
    services = root / "kittens_broken_mpfb" / "services"
    services.mkdir(parents=True, exist_ok=True)
    (services.parent / "__init__.py").write_text("", encoding="utf-8")
    (services / "__init__.py").write_text("None['package']\n", encoding="utf-8")
    previous = people.MPFB_MODULES
    sys.path.insert(0, str(root))
    people.MPFB_MODULES = ("kittens_broken_mpfb",)
    try:
        assert people.list_assets("beard").message == "MPFB not installed"
        _person(assets=(("beard", "rehmanpolanski_beard_viking"),))
        person, message = people.find_person()
        assert person is not None, message
        assert person.names("beard") == ["rehmanpolanski_beard_viking"], person.names("beard")
    finally:
        people.MPFB_MODULES = previous
        sys.path.remove(str(root))
        for name in [name for name in sys.modules if name.startswith("kittens_broken_mpfb")]:
            sys.modules.pop(name)


def test_list_assets_names_a_folder_it_cannot_find():
    data = helpers.temp_dir() / "list_empty"
    data.mkdir(parents=True, exist_ok=True)
    assets = people.list_assets("hair", data_dir=data)
    assert assets.assets == [], assets
    assert "hair" in assets.message, assets.message


def test_list_assets_refuses_an_unknown_kind():
    _raises_people_error(lambda: people.list_assets("hat", data_dir=helpers.temp_dir()), "Not a person asset kind")


def test_swap_hair_replaces_the_old_asset_on_the_same_armature():
    body, rig = _person(assets=(("hair", "short01"),))
    data = _mpfb_folder("swap_hair", hair=("short01", "long01"))
    before = _bones(rig)
    person, message = people.find_person()
    assert person is not None, message
    with _fake_mpfb(data):
        added = people.swap_asset(person, "hair", "long01")
    assert added is not None, "the new hair was not added"
    meshes = _meshes(body)
    assert [obj.name for obj in meshes] == [added.name], [obj.name for obj in meshes]
    assert added.name.startswith("Body."), added.name
    assert any(mod.type == "ARMATURE" and mod.object is rig for mod in added.modifiers), "not on the armature"
    assert _bones(rig) == before, "the swap changed the skeleton"

    person, message = people.find_person()
    assert person is not None, message
    assert person.names("hair") == ["long01"], person.names("hair")
    assert person.current("hair") == "long01"


def test_swap_none_removes_the_asset_and_keeps_the_bones():
    body, rig = _person(assets=(("hair", "short01"), ("beard", "beard001")))
    before = _bones(rig)
    person, message = people.find_person()
    assert person is not None, message
    with _no_mpfb():  # taking an asset off needs no MPFB
        assert people.swap_asset(person, "hair", None) is None
    assert _meshes(body) and all("short01" not in obj.name for obj in _meshes(body)), [obj.name for obj in _meshes(body)]

    person, message = people.find_person()
    assert person is not None, message
    assert person.names("hair") == [], person.names("hair")
    assert person.names("beard") == ["beard001"], "another kind must stay"
    assert _bones(rig) == before, "the removal changed the skeleton"


def test_swap_skin_puts_the_new_skin_on_the_body():
    body, rig = _person(skin="skin01")
    data = _mpfb_folder("swap_skin", skins=("skin01", "skin02", "skin03"))
    person, message = people.find_person()
    assert person is not None, message
    with _fake_mpfb(data):
        assert people.swap_asset(person, "skin", "skin02") is body
        assert [material.name for material in body.data.materials] == ["Body.body"], body.data.materials
        skin = getattr(body, people.SKIN_PROP)
        assert skin.endswith("skin02/skin02.mhmat"), skin
        people.swap_asset(person, "skin", "skin03")
        skin = getattr(body, people.SKIN_PROP)
        assert skin.endswith("skin03/skin03.mhmat"), skin
        people.swap_asset(person, "skin", None)
    assert not body.data.materials, [material.name for material in body.data.materials]
    assert getattr(body, people.SKIN_PROP) == "", getattr(body, people.SKIN_PROP)
    assert body.get(people.SKIN_PROP) is None, body.get(people.SKIN_PROP)

    person, message = people.find_person()
    assert person is not None, message
    assert person.names("skin") == [], person.names("skin")


def test_swap_without_mpfb_says_not_installed():
    _person(assets=(("hair", "short01"),))
    person, message = people.find_person()
    assert person is not None, message
    with _no_mpfb():
        _raises_people_error(lambda: people.swap_asset(person, "hair", "long01"), "MPFB not installed")
        _raises_people_error(lambda: people.swap_asset(person, "skin", "any_skin"), "MPFB not installed")
    person, message = people.find_person()
    assert person.names("hair") == ["short01"], "a refused swap must keep the old hair"


def test_swap_an_unknown_asset_is_refused():
    body, rig = _person(assets=(("hair", "short01"),))
    data = _mpfb_folder("swap_unknown", hair=("short01",))
    person, message = people.find_person()
    assert person is not None, message
    with _fake_mpfb(data):
        _raises_people_error(lambda: people.swap_asset(person, "hair", "no_such_hair"), "no_such_hair")
        _raises_people_error(lambda: people.swap_asset(person, "hat", "short01"), "Not a person asset kind")
    person, message = people.find_person()
    assert person.names("hair") == ["short01"], "a refused swap must keep the old hair"


def test_choices_survive_save_and_reopen():
    _person(
        assets=(("hair", "short01"), ("beard", "beard001"), ("eyebrow", "eyebrow001")),
        skin="skin01",
    )
    data = _mpfb_folder("choices_mpfb", hair=("long01",), clothes=("beard002",), skins=("skin02",))
    with _fake_mpfb(data):
        person, message = people.find_person()
        assert person is not None, message
        people.swap_asset(person, "hair", "long01")
        people.swap_asset(person, "beard", "beard002")
        people.swap_asset(person, "skin", "skin02")
        people.store_choice(person, "head", "preset_round")
        choices = dict(person.choices)
        path = helpers.temp_dir() / "choices" / "person.blend"
        path.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(path))

    bpy.ops.wm.open_mainfile(filepath=str(path))
    person, message = people.find_person()
    assert person is not None, message
    assert person.choices == choices, (person.choices, choices)
    assert person.names("hair") == ["long01"], person.names("hair")
    assert person.names("beard") == ["beard002"], person.names("beard")
    assert person.names("eyebrow") == ["eyebrow001"], person.names("eyebrow")
    assert person.names("skin") == ["skin02"], person.names("skin")
    assert person.current("head") == "preset_round", person.choices


def _png(path):
    """Write a real picture where MPFB keeps the asset's ``.thumb`` and return it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    image = bpy.data.images.new("kittens_preview_test", 8, 8)
    image.filepath_raw = str(path)
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)
    return path


def test_previews_load_the_asset_pictures():
    data = _mpfb_folder("previews", hair=("long01", "short01"), thumbs=False)
    for name in ("long01", "short01"):
        _png(data / "hair" / name / f"{name}.thumb")
    assets = people.list_assets("hair", data_dir=data).assets
    person_previews.clear()
    icons = person_previews.load(assets)
    assert set(icons) == {"hair/long01", "hair/short01"}, icons
    for name in ("long01", "short01"):
        loaded = person_previews.collection()[f"hair/{name}"]
        assert tuple(loaded.image_size) == (8, 8), (name, loaded.image_size)
    assert person_previews.icon("hair", "short01") == icons["hair/short01"]
    assert person_previews.icon("beard", "short01") == 0, "a name of another kind must not answer"
    person_previews.clear()
    assert person_previews.collection() is None, "clear must free the collection"


def test_an_asset_without_a_picture_gets_no_icon():
    data = _mpfb_folder("previews_missing", hair=("short01",), thumbs=False)
    assets = people.list_assets("hair", data_dir=data).assets
    assert assets and assets[0].thumb is None, assets
    person_previews.clear()
    assert person_previews.load(assets) == {}, "an asset without a picture has no icon"


def test_the_preview_collection_is_freed_on_unregister():
    data = _mpfb_folder("previews_free", hair=("short01",), thumbs=False)
    _png(data / "hair" / "short01" / "short01.thumb")
    person_previews.load(people.list_assets("hair", data_dir=data).assets)
    assert person_previews.collection() is not None
    person_previews.unregister()
    assert person_previews.collection() is None
    assert person_previews.icon("hair", "short01") == 0


def test_the_repository_holds_no_mpfb_files():
    copied = [path.relative_to(REPO_ROOT).as_posix() for suffix in ("*.mhclo", "*.mhmat", "*.thumb")
              for path in REPO_ROOT.rglob(suffix)]
    assert copied == [], copied


if __name__ == "__main__":
    helpers.run(globals())
