# SPDX-License-Identifier: GPL-2.0-or-later
"""People (KIT-68): find the MPFB person in the open file, list MPFB's assets and swap them.

A **person** is an MPFB (MakeHuman for Blender) body on the Mixamo skeleton – St. Operators' ``person_test`` and
every body the profile's ``mpfb_human.py`` makes: one body mesh on an armature whose bones are named
``mixamorig:*``.

:func:`find_person` returns that body, its armature and the assets it wears now (hair, facial hair, eyebrows,
skin). A file without a person gives no person and a message, never an exception: the tools show the message.

:func:`list_assets` lists one kind of MPFB's **installed** assets with their own ``.thumb`` picture. The folder
comes from MPFB itself (``LocationService.get_user_data()``), never from a machine path in this repository. The
facial hair (beards and moustaches of the bodyparts pack) is filed under ``clothes`` by MPFB; it is recognised by
the pack's own record (``packs/*.json``, category ``Facialhair``) or by a word of its name such as ``beard`` or
``moustache`` anywhere in it (``rehmanpolanski_beard_viking``). Without MPFB the lists are empty and the message
is "MPFB not installed".

:func:`swap_asset` takes one asset of a kind off the person and puts the other one on in its place, on the same
armature; ``name=None`` takes it off. The new mesh is made by MPFB's own ``HumanService``, so it is fitted and
weighted the way MPFB does it; Kittens only chooses what goes and what comes. The armature is never touched, so
the bone count and every bone's rest matrix stay as they are.

The choice of each kind – and the head preset, which KIT-69 builds – is written to the body object
(``kittens_person_choices``, a JSON string), so it is saved with the ``.blend`` and read back after a reload. The
skin is also recorded the way MPFB records it (``MPFB_HUM_material_source``), so an MPFB panel shows the same skin.

MPFB 2 registers its markers (``MPFB_GEN_object_type``, ``MPFB_GEN_asset_source``, ``MPFB_HUM_material_source``) as
RNA properties of ``bpy.types.Object``. Since Blender 5.0 those are stored apart from the ID properties, so
``obj.get()`` does not see them; they are read with ``getattr`` and written with ``setattr`` (:func:`_prop`,
:func:`_set_prop`). Files from MPFB 1.x or without MPFB enabled keep them as plain ID properties, which are read too.

Nothing is read into the repository: assets are read where MPFB installed them.
"""

from __future__ import annotations

import importlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import bpy

# MPFB installs as an extension (``bl_ext.<repo>.<id>``) or, older versions, as an add-on in Blender's addons folder.
MPFB_MODULES = ("bl_ext.user_default.mpfb", "bl_ext.blender_org.mpfb", "mpfb", "mpfb2")
HIPS_BONE = "mixamorig:Hips"  # the bone every Mixamo skeleton has; MPFB's "mixamo" rig names it like Mixamo does

ASSET_KINDS = ("hair", "beard", "eyebrow", "skin")  # kinds with assets of their own
CHOICE_KINDS = ("head",) + ASSET_KINDS  # what a person's choice record can hold (head presets: KIT-69)
BODY_GROUP = "body"  # the vertex group MPFB's basemesh has (the body proxy's own)

# Where MPFB files each kind and what its file ends in.
FOLDERS = {
    "hair": ("hair", ".mhclo"),
    "beard": ("clothes", ".mhclo"),  # the bodyparts pack files facial hair under clothes
    "eyebrow": ("eyebrows", ".mhclo"),
    "skin": ("skins", ".mhmat"),
}
# A clothes asset is facial hair when one word of its name starts with one of these (words split at "_", "-", " ").
FACIAL_HAIR_PREFIXES = ("beard", "fullbeard", "goatee", "moustache", "mustache", "sideburn", "stubble")
FACIAL_HAIR_CATEGORY = "facialhair"  # the category MPFB's pack records (``packs/<pack>.json``) give facial hair
MPFB_OBJECT_TYPES = {"hair": "Hair", "beard": "Clothes", "eyebrow": "Eyebrows"}  # for add_mhclo_asset

# MPFB's own custom properties, as MPFB writes them on its objects (``BlenderConfigSet`` prefix + set prefix).
OBJECT_TYPE_PROP = "MPFB_GEN_object_type"
OBJECT_TYPE_ALIAS = "MhObjectType"  # what MPFB 1.x wrote
ASSET_SOURCE_PROP = "MPFB_GEN_asset_source"
SKIN_PROP = "MPFB_HUM_material_source"  # on the basemesh: which ``.mhmat`` the skin came from

# Kittens' own record on the person's objects.
KIND_PROP = "kittens_person_asset"  # on an asset object: hair / beard / eyebrow
NAME_PROP = "kittens_person_asset_name"  # on an asset object: the asset's name
CHOICES_PROP = "kittens_person_choices"  # on the body: JSON, kind -> chosen asset name

NO_MPFB = "MPFB not installed"


class PeopleError(Exception):
    """The person or an asset cannot be used; the message says what is missing."""


@dataclass(frozen=True)
class Asset:
    """One asset MPFB has installed: its name, its file and its preview picture (None when it has none)."""

    kind: str
    name: str
    path: Path
    thumb: Path | None = None


@dataclass
class AssetList:
    """One kind's assets, plus a message when the list is short (no MPFB, no such folder)."""

    kind: str
    assets: list[Asset] = field(default_factory=list)
    message: str = ""

    @property
    def names(self) -> list[str]:
        """The names of the listed assets, in order."""
        return [asset.name for asset in self.assets]


@dataclass
class Person:
    """A person in the open file: the body mesh, its armature, what it wears now and what was chosen."""

    body: bpy.types.Object
    armature: bpy.types.Object | None = None
    assets: dict[str, list[str]] = field(default_factory=dict)  # kind -> names found in the file
    choices: dict[str, str] = field(default_factory=dict)  # kind -> name recorded on the body

    def names(self, kind: str) -> list[str]:
        """The names of the assets of ``kind`` the person wears now (empty when it has none)."""
        return list(self.assets.get(kind, []))

    def current(self, kind: str) -> str:
        """The chosen name of ``kind``: the record on the body, else the first asset in the file, else ""."""
        return self.choices.get(kind) or next(iter(self.assets.get(kind, [])), "")


def find_person() -> tuple[Person | None, str]:
    """Return the person of the open file and a message; ``(None, why)`` when there is no person.

    The person is the first armature (by name) that has a ``mixamorig:Hips`` bone, with the MPFB basemesh bound to
    it. Nothing is changed and no exception is raised for a file that holds no person – the tools show the
    message instead.
    """
    rigs = sorted(
        (obj for obj in bpy.data.objects if obj.type == "ARMATURE" and HIPS_BONE in obj.data.bones),
        key=lambda obj: obj.name.casefold(),
    )
    if not rigs:
        return None, f"No person in this file: no armature with a {HIPS_BONE} bone."
    rig = rigs[0]
    body = _body_of(rig)
    if body is None:
        return None, f"No person in this file: the armature {rig.name} has no body mesh bound to it."
    return Person(body=body, armature=rig, assets=_assets_of(body, rig), choices=_read_choices(body)), ""


def list_assets(kind: str, data_dir=None) -> AssetList:
    """List MPFB's installed assets of one kind, each with its name and its ``.thumb`` picture.

    ``data_dir`` is MPFB's data folder; it defaults to the one MPFB names itself. Without MPFB the list is empty
    and the message is :data:`NO_MPFB`. ``kind`` is one of :data:`ASSET_KINDS`; facial hair (beards, moustaches)
    is in MPFB's ``clothes`` folder and is listed as ``beard``.
    """
    if kind not in ASSET_KINDS:
        raise PeopleError(f"Not a person asset kind: {kind} (use {', '.join(ASSET_KINDS)})")
    message = ""
    if data_dir is None:
        data_dir, message = mpfb_data()
        if data_dir is None:
            return AssetList(kind=kind, message=message)

    folder_name, suffix = FOLDERS[kind]
    folder = Path(data_dir) / folder_name
    found: dict[str, Asset] = {}
    facial_hair = _pack_facial_hair(data_dir) if kind == "beard" else frozenset()
    if folder.is_dir():
        for path in sorted(folder.rglob("*" + suffix)):
            name = path.stem
            if kind == "beard" and not _is_facial_hair(name, facial_hair):
                continue
            # The same asset can be installed twice (two packs); the first by path wins.
            found.setdefault(name.casefold(), Asset(kind=kind, name=name, path=path, thumb=_thumb(path)))
    assets = [found[key] for key in sorted(found)]
    if not assets:
        message = f"No {kind} assets in MPFB's data folder: {folder}"
    return AssetList(kind=kind, assets=assets, message=message)


def mpfb_data() -> tuple[Path | None, str]:
    """Return MPFB's data folder and a message; ``(None, "MPFB not installed")`` when MPFB cannot be used."""
    services = _mpfb()
    if services is None:
        return None, NO_MPFB
    try:
        folder = services.LocationService.get_user_data()
    except Exception as error:  # noqa: BLE001 – an MPFB that cannot say where its data is is not usable
        return None, f"{NO_MPFB}: MPFB cannot find its data folder: {error}"
    path = Path(folder)
    if not path.is_dir():
        return None, f"{NO_MPFB}: MPFB's data folder does not exist: {path}"
    return path, ""


def swap_asset(person: Person, kind: str, name: str | None) -> bpy.types.Object | None:
    """Put the asset ``name`` of ``kind`` on the person in place of the one it wears, or take it off (None).

    Returns the new object (for the skin: the body, which carries the new material), or None when the asset was
    taken off. The old asset is removed only after MPFB made the new one, so a failed add leaves the person as it
    was. The armature is not touched. Taking an asset off needs no MPFB. Raises :class:`PeopleError` for an
    unknown kind, a missing asset, or an asset that cannot be added because MPFB is not installed.
    """
    if kind not in ASSET_KINDS:
        raise PeopleError(f"Not a person asset kind: {kind} (use {', '.join(ASSET_KINDS)})")
    if kind == "skin":
        return _swap_skin(person, name)

    old = _objects_of_kind(person, kind)
    if name is None:
        _remove(old)
        _forget_choice(person, kind)
        return None

    data_dir, message = mpfb_data()
    services = _mpfb()
    if data_dir is None or services is None:
        raise PeopleError(message or NO_MPFB)
    asset = _find_asset(data_dir, kind, name)
    if asset is None:
        raise PeopleError(f"No {kind} asset named '{name}' in MPFB's data folder.")

    added = _add_mhclo(services, asset, person, kind)
    _remove(old)  # after the add: an asset MPFB cannot make must not cost the one the person wears
    store_choice(person, kind, asset.name)
    return added


def store_choice(person: Person, kind: str, name: str | None) -> None:
    """Record the person's choice of ``kind`` on its body; ``name=None`` clears that choice (nothing else changes).

    The record (``kittens_person_choices``, JSON) is saved with the ``.blend``, so a reloaded person shows the
    same head, hair, beard and skin. Kinds without an asset of their own (the head preset of KIT-69) are recorded
    here too.
    """
    if kind not in CHOICE_KINDS:
        raise PeopleError(f"Not a person choice kind: {kind} (use {', '.join(CHOICE_KINDS)})")
    choices = _read_choices(person.body)
    if name is None:
        choices.pop(kind, None)
    else:
        choices[kind] = str(name)
    person.body[CHOICES_PROP] = json.dumps(choices, sort_keys=True)
    person.choices = choices


def register():
    pass  # nothing to register: this module provides functions for the tools


def unregister():
    pass


# ---- the person in the file ---------------------------------------------------------------------------------


def _body_of(rig) -> bpy.types.Object | None:
    """The body mesh bound to ``rig``: MPFB's basemesh first, then the one with the ``body`` group, then the biggest."""
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH" and _belongs(obj, rig)]
    if not meshes:
        return None
    return min(meshes, key=_body_rank)


def _body_rank(obj) -> tuple:
    mpfb_type = _object_type(obj).casefold()
    rank = 0 if mpfb_type == "basemesh" else 1 if BODY_GROUP in obj.vertex_groups else 2
    return rank, -len(obj.data.vertices), obj.name.casefold()


def _belongs(obj, rig) -> bool:
    """True when ``obj`` is the rig's child or is skinned to it."""
    if obj.parent is rig:
        return True
    return any(modifier.type == "ARMATURE" and modifier.object is rig for modifier in obj.modifiers)


def _assets_of(body, rig) -> dict[str, list[str]]:
    """The hair, facial hair, eyebrow and skin assets the person wears now (names, sorted)."""
    found: dict[str, list[str]] = {kind: [] for kind in ASSET_KINDS}
    prefix = _base_name(body).casefold() + "."
    facial_hair = _installed_facial_hair()
    for obj in bpy.data.objects:
        if obj.type != "MESH" or obj is body:
            continue
        if not (obj.name.casefold().startswith(prefix) or obj.parent is body or _belongs(obj, rig)):
            continue
        kind, name = _asset_of(obj, facial_hair)
        if kind is not None and name:
            found[kind].append(name)
    skin = _skin_name(body)
    if skin:
        found["skin"].append(skin)
    return {kind: sorted(set(names), key=str.casefold) for kind, names in found.items()}


def _asset_of(obj, facial_hair=frozenset()) -> tuple[str | None, str]:
    """The kind and the name of one asset object; ``(None, "")`` for a mesh that is not a person asset.

    ``facial_hair`` holds the (casefolded) names the installed packs file as facial hair.
    """
    kind = _prop(obj, KIND_PROP)
    if kind in ASSET_KINDS:
        return kind, _prop(obj, NAME_PROP) or _asset_name(obj)
    object_type = _object_type(obj).casefold()
    source = _prop(obj, ASSET_SOURCE_PROP)
    name = _asset_name(obj, source)
    if object_type == "hair":
        return "hair", name
    if object_type in ("eyebrow", "eyebrows"):
        return "eyebrow", name
    if object_type == "clothes" and _is_facial_hair(name, facial_hair):
        return "beard", name
    return None, ""


def _asset_name(obj, source: str = "") -> str:
    """An asset's name: the file's name, else the part after the basemesh prefix MPFB puts in front."""
    if source:
        return Path(source.replace("\\", "/")).stem
    return obj.name.rpartition(".")[2] if "." in obj.name else obj.name


def _skin_name(body) -> str:
    """The skin asset the body's material came from (MPFB's ``material_source``), or ""."""
    source = _prop(body, SKIN_PROP)
    if not source:
        return ""
    parts = source.replace("\\", "/").split("/")
    return Path(parts[-1]).stem or ""


def _read_choices(body) -> dict[str, str]:
    """The choices Kittens recorded on the body, without anything that is not a known kind."""
    try:
        data = json.loads(_prop(body, CHOICES_PROP) or "{}")
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {kind: str(value) for kind, value in data.items() if kind in CHOICE_KINDS and isinstance(value, str) and value}


def _forget_choice(person: Person, kind: str) -> None:
    if kind in _read_choices(person.body):
        store_choice(person, kind, None)


def _base_name(obj) -> str:
    """The name MPFB builds asset names from: everything before the first dot."""
    return obj.name.split(".")[0]


def _object_type(obj) -> str:
    return _prop(obj, OBJECT_TYPE_PROP) or _prop(obj, OBJECT_TYPE_ALIAS)


def _prop(obj, name: str) -> str:
    """One of the object's properties as text ("" when it has none or it is not text).

    A property MPFB registered on ``bpy.types.Object`` is read with ``getattr`` (``obj.get`` does not see it in
    Blender 5); an ID property of the same name – an MPFB 1.x file, or MPFB not enabled – is the fallback.
    """
    if _is_rna(obj, name):
        value = getattr(obj, name, "")
        if isinstance(value, str) and value:
            return value
    try:
        value = obj.get(name)
    except (AttributeError, TypeError):
        return ""
    return value if isinstance(value, str) else ""


def _set_prop(obj, name: str, value: str) -> None:
    """Write a property where MPFB reads it: the registered RNA property when there is one, else an ID property."""
    if _is_rna(obj, name):
        setattr(obj, name, value)
    else:
        obj[name] = value


def _clear_prop(obj, name: str) -> None:
    """Empty a property in both places it can be: the registered RNA property and an ID property."""
    if _is_rna(obj, name):
        setattr(obj, name, "")
    if name in obj.keys():
        del obj[name]


def _is_rna(obj, name: str) -> bool:
    """True when ``name`` is a registered (RNA) property of the object's type, as MPFB 2 registers its own."""
    try:
        return name in obj.bl_rna.properties
    except (AttributeError, TypeError):
        return False


# ---- MPFB assets --------------------------------------------------------------------------------------------


def _mpfb():
    """MPFB's ``services`` module (``HumanService``, ``LocationService``), or None when MPFB cannot be used.

    MPFB installed but not enabled fails on import with other errors than ``ImportError`` (its services read the
    add-on's own context); that counts as not installed, never as an exception for the tools.
    """
    for base in MPFB_MODULES:
        try:
            services = importlib.import_module(f"{base}.services")
        except Exception:  # noqa: BLE001 – any import failure means MPFB is not usable here
            continue
        if getattr(services, "HumanService", None) is not None and getattr(services, "LocationService", None) is not None:
            return services
    return None


def _thumb(path: Path) -> Path | None:
    """The asset's preview picture (``<name>.thumb``, MPFB's own name), or None when it has none."""
    for candidate in (path.with_suffix(".thumb"), path.with_suffix(".thumb.png"), path.with_suffix(".png")):
        if candidate.is_file():
            return candidate
    return None


def _is_facial_hair(name: str, facial_hair=frozenset()) -> bool:
    """True for a beard or moustache: a pack records it as facial hair, or a word of its name says so."""
    key = name.casefold()
    if key in facial_hair:
        return True
    return any(word.startswith(FACIAL_HAIR_PREFIXES) for word in re.split(r"[^0-9a-z]+", key) if word)


def _pack_facial_hair(data_dir) -> frozenset[str]:
    """The asset names (casefolded) the pack records in ``<data>/packs/*.json`` give the category facial hair.

    MPFB's ``load_pack`` keeps each pack's record: a JSON object, asset name -> {"category": ..., "type": ...}.
    A missing or broken record is skipped: the name words still find the usual beards.
    """
    names = set()
    folder = Path(data_dir) / "packs"
    if not folder.is_dir():
        return frozenset()
    for path in sorted(folder.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict):
            continue
        for name, entry in record.items():
            if isinstance(entry, dict) and str(entry.get("category", "")).casefold() == FACIAL_HAIR_CATEGORY:
                names.add(str(name).casefold())
    return frozenset(names)


def _installed_facial_hair() -> frozenset[str]:
    """The facial hair names of the packs MPFB has installed (empty without MPFB)."""
    data_dir, _message = mpfb_data()
    return _pack_facial_hair(data_dir) if data_dir is not None else frozenset()


def _find_asset(data_dir, kind: str, name: str) -> Asset | None:
    for asset in list_assets(kind, data_dir=data_dir).assets:
        if asset.name.casefold() == str(name).casefold():
            return asset
    return None


def _add_mhclo(services, asset: Asset, person: Person, kind: str) -> bpy.types.Object:
    """Make the asset's mesh with MPFB on the person's body and mark it as this kind of asset."""
    try:
        obj = services.HumanService.add_mhclo_asset(
            str(asset.path),
            person.body,
            asset_type=MPFB_OBJECT_TYPES[kind],
            subdiv_levels=0,
            material_type="MAKESKIN",
        )
    except Exception as error:  # noqa: BLE001 – MPFB's own import can fail on a broken file; say which asset
        raise PeopleError(f"MPFB cannot add the {kind} '{asset.name}': {error}") from error
    if obj is None or obj.name not in bpy.data.objects:
        raise PeopleError(f"MPFB added no {kind} mesh for '{asset.name}'.")
    obj[KIND_PROP] = kind
    obj[NAME_PROP] = asset.name
    _bind(obj, person.armature)
    return obj


def _bind(obj, armature) -> None:
    """Bind the new asset to the person's armature when MPFB did not (MPFB fits and weights it by itself)."""
    if armature is None:
        return
    if any(modifier.type == "ARMATURE" and modifier.object is armature for modifier in obj.modifiers):
        return
    modifier = obj.modifiers.new("Armature", "ARMATURE")
    modifier.object = armature


def _objects_of_kind(person: Person, kind: str) -> list[bpy.types.Object]:
    """The asset objects of ``kind`` on this person (not another person's assets in the same file)."""
    body = person.body
    prefix = _base_name(body).casefold() + "."
    facial_hair = _installed_facial_hair() if kind == "beard" else frozenset()
    found = []
    for obj in bpy.data.objects:
        if obj.type != "MESH" or obj is body:
            continue
        if not (obj.name.casefold().startswith(prefix) or obj.parent is body or _belongs(obj, person.armature)):
            continue
        if _asset_of(obj, facial_hair)[0] == kind:
            found.append(obj)
    return found


def _remove(objects) -> None:
    """Delete asset objects and their meshes (an orphaned mesh would stay in the file and in the saved .blend)."""
    for obj in objects:
        mesh = obj.data if obj.type == "MESH" else None
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)


# ---- the skin -----------------------------------------------------------------------------------------------


def _swap_skin(person: Person, name: str | None) -> bpy.types.Object | None:
    """Put another skin on the body (its material), or take the skin off (None)."""
    if name is None:
        _remove_skin(person)
        _forget_choice(person, "skin")
        return None

    services = _mpfb()
    if services is None:
        raise PeopleError(NO_MPFB)
    data_dir, message = mpfb_data()
    if data_dir is None:
        raise PeopleError(message)
    asset = _find_asset(data_dir, "skin", name)
    if asset is None:
        raise PeopleError(f"No skin asset named '{name}' in MPFB's data folder.")
    try:
        # set_character_skin removes the body's old materials itself, so the old skin goes with the new one.
        services.HumanService.set_character_skin(str(asset.path), person.body, skin_type="GAMEENGINE")
    except Exception as error:  # noqa: BLE001 – a broken .mhmat is the asset's problem; say which
        raise PeopleError(f"MPFB cannot put the skin '{asset.name}' on the person: {error}") from error
    if not _prop(person.body, SKIN_PROP):
        _set_prop(person.body, SKIN_PROP, f"{asset.name}/{asset.path.name}")
    store_choice(person, "skin", asset.name)
    return person.body


def _remove_skin(person: Person) -> None:
    """Remove the skin material MPFB put on the body and MPFB's record of it."""
    body = person.body
    wanted = (_base_name(body) + ".body").casefold()
    indices = [
        slot.slot_index
        for slot in body.material_slots
        if slot.material is not None and slot.material.name.casefold().startswith(wanted)
    ]
    for index in reversed(indices):
        body.data.materials.pop(index=index)
    _clear_prop(body, SKIN_PROP)  # MPFB's record, wherever it is kept; nothing to do when none was recorded
