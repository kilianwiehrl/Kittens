# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Show on person" (KIT-32): pick a gun and see it in the test person's hands.

The panel's "Fit in hands" box lists the project's guns and shows the chosen one in the test person's hands, in the
game's aiming pose, ready to be moved into place:

1. the gun list is the model catalog (``core/library.py``) filtered to the models that carry the profile's
   **muzzle marker** – the same rule the Size tool uses to call a model a gun;
2. **Show on person** asks the profile's ``fit_stage`` hook (KIT-31) for a fitting stage. The hook builds it in a
   temp folder, so the game project stays read-only;
3. the stage opens in Blender with only that gun, its person and the gun's markers visible, selected and framed;
   all other guns and people, and the labels, are hidden.

The markers (``Muzzle``, ``Grip``, ``Support``, ``Magazine`` – the profile's ``markers``) are the gun's own empties.
The game's stage script joins a gun into one object and drops them, so this tool reads their places from the gun's
``.glb`` and adds them as children of the stage's gun. :func:`marker_matrices` reads the glTF nodes directly, with
the same +Y-up to +Z-up turn the glTF reader makes, so it needs no second import.

A profile without a ``fit_stage`` hook (the shipped ``example``) lists its guns but says that it cannot show them.
The list is cached because the scan reads the JSON chunk of every model (about half a second for a game with a
hundred models); the button reads the project again before it shows a gun, so a new gun appears without a restart.

The tool keeps its choice in the scene property ``kittens_fit_gun``, which it registers itself: the registry calls
a tool's own ``register``/``unregister`` (``core/registry.py``), and the panel draws a tool's own controls through
``TOOL["draw"]``. Keeping a fitting stage in the game and writing the fit back come with KIT-34.
"""

from __future__ import annotations

import json
import math
import struct
import textwrap
from dataclasses import dataclass
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion, Vector

from ..core import hooks as hooks_module
from ..core import library as library_module
from ..core import profiles as profiles_module
from ..core import settings as settings_module

NAME = "Show on person"
SECTION = "Fit in hands"
BL_IDNAME = "kittens.fit_pick"
GUN_PROPERTY = "kittens_fit_gun"
STAGE_KIND = "guns"
NO_GUN = "(no gun)"
PICK_GUN = "(pick a gun)"  # the first item, so an untouched button never builds a stage for a guessed gun
HOW_TO = (
    "Pick a gun above, then click: the game's fitting stage opens with the gun in the test person's hands, in the "
    "aiming pose. Move it with G and turn it with R."
)
MARKER_ROLES = ("muzzle", "grip", "support", "magazine")  # the profile's roles, in the order markers are shown
MARKER_SIZE = 0.03  # a marker empty's axes, in metres
HOW_TO_WIDTH = 30  # characters per line for a message in the panel (the sidebar's narrow width)
GLB_MAGIC = b"glTF"
JSON_CHUNK = 0x4E4F534A  # "JSON" as the little-endian chunk type
UP_TO_BLENDER = Matrix.Rotation(math.pi / 2, 4, "X")  # glTF +Y up -> Blender +Z up, as the glTF reader turns it

_cache: dict[tuple, tuple[list["Gun"], str]] = {}  # catalog key -> (guns, problem) of the last scan


class FitStageError(Exception):
    """The fitting stage could not be built or shown; the message says what is missing or wrong."""


@dataclass(frozen=True)
class Gun:
    """One gun of the catalog: the model's name, its place in the game and its ``.glb``."""

    name: str
    module: str
    kind: str
    glb_path: Path

    @property
    def tooltip(self) -> str:
        """The line the Gun list shows under the name: its module and kind, and the file."""
        where = "/".join(part for part in (self.module, self.kind) if part)
        return f"{where}: {self.glb_path.name}" if where else self.glb_path.name


@dataclass
class StageView:
    """What :func:`show_stage` left open: the stage, the gun, its person, its markers, and whether it is framed."""

    stage: Path
    gun: object
    person: object
    markers: tuple
    hidden: int  # stage objects that were hidden to show only this fit
    framed: bool

    @property
    def visible(self) -> list:
        """The gun, its markers and the person – what the user came to see."""
        return [self.gun, *self.markers, self.person]


def active_setup():
    """Return ``(profile, settings, problem)`` for the active project; a missing or broken setup gives a reason."""
    try:
        settings = settings_module.load()
    except settings_module.SettingsError as error:
        return None, None, str(error)
    try:
        profile = profiles_module.load_active(settings, required=False)
    except profiles_module.ProfileError as error:
        return None, settings, str(error)
    if profile is None:
        return None, settings, 'No profile is active: set "game_project" and "profile" in modeler.local.json.'
    return profile, settings, ""


def list_guns(profile=None, settings=None, refresh=False):
    """Return ``(guns, problem)``: the catalog's guns, sorted by name, and why there are none.

    A gun is a model that carries the profile's muzzle marker (:func:`kittens.core.resize.muzzle_marker` uses the
    same rule on an open model). ``profile`` and ``settings`` default to the active ones. The list is cached for the
    profile and game; ``refresh=True`` reads the project again. A missing game, profile or muzzle marker gives an
    empty list and the reason, never an exception.
    """
    if profile is None or settings is None:
        found_profile, found_settings, problem = active_setup()
        profile = profile if profile is not None else found_profile
        settings = settings if settings is not None else found_settings
        if problem:
            return [], problem
    muzzle = profile.markers.get("muzzle", "")
    if not muzzle:
        return [], f"Profile '{profile.name}' names no muzzle marker, so Kittens cannot tell which models are guns."
    key = (
        str(profile.source),
        profile.id,
        str(profile.root),
        str(settings.game_project),
        tuple(profile.model_folders),
        tuple(sorted(profile.markers.items())),
    )
    if not refresh and key in _cache:
        return _cache[key]
    try:
        models = library_module.build(profile, settings)
    except (library_module.LibraryError, OSError) as error:
        result = ([], str(error))
    else:
        guns = []
        seen = set()
        for entry in models:
            try:
                if muzzle not in _node_names(entry.glb_path):
                    continue
            except (OSError, ValueError) as error:
                print(f"Kittens: cannot read {entry.glb_path}: {error}")
                continue
            if entry.name.casefold() in seen:
                print(f"Kittens: {entry.glb_path} is a second gun named '{entry.name}'; the first one is listed.")
                continue
            seen.add(entry.name.casefold())
            guns.append(Gun(entry.name, entry.module, entry.kind, entry.glb_path))
        guns.sort(key=lambda gun: (gun.name.casefold(), str(gun.glb_path).casefold()))
        problem = "" if guns else f"No model in {settings.game_project} carries the '{muzzle}' marker."
        result = (guns, problem)
    _cache[key] = result
    return result


def find_gun(name, profile=None, settings=None):
    """The catalog's gun called ``name``, or None. Uses the cached list; :func:`list_guns` refreshes it."""
    guns, _problem = list_guns(profile, settings)
    return next((gun for gun in guns if gun.name == name), None)


def marker_names(profile) -> list[str]:
    """The marker empties the profile names: muzzle, grip, support and magazine first, then any other role."""
    markers = getattr(profile, "markers", None) or {}
    ordered = [markers[role] for role in MARKER_ROLES if markers.get(role)]
    ordered += [name for role, name in sorted(markers.items()) if role not in MARKER_ROLES and name]
    return list(dict.fromkeys(ordered))  # one empty for two roles counts once


def marker_matrices(glb_path, names) -> dict[str, Matrix]:
    """Return ``{marker name: matrix}`` of the gun's marker nodes, in Blender's space (+Z up).

    The matrices include the glTF reader's +Y-up to +Z-up turn, so a marker placed with one of them sits exactly
    where the gun's own marker sits after the same import. Names are compared without Blender's ``.001`` suffix.
    A name the file does not have is left out; that is not an error.
    """
    wanted = [name for name in dict.fromkeys(names) if name]
    data = _glb_json(glb_path)
    nodes = data.get("nodes") or []
    scenes = data.get("scenes") or [{}]
    index = data.get("scene", 0)
    scene = scenes[index] if 0 <= index < len(scenes) else scenes[0]
    found: dict[str, Matrix] = {}

    def walk(node_index, parent):
        if not 0 <= node_index < len(nodes):
            return
        node = nodes[node_index]
        world = parent @ _node_matrix(node)
        base = (node.get("name") or "").split(".")[0]
        if base in wanted and base not in found:
            found[base] = UP_TO_BLENDER @ world
        for child in node.get("children") or ():
            walk(child, world)

    for root in scene.get("nodes") or ():
        walk(root, Matrix.Identity(4))
    return found


def add_markers(gun, glb_path, profile) -> list:
    """Put the gun's marker empties into the stage as children of ``gun`` and return them, muzzle first.

    The places come from the gun's own ``.glb`` (:func:`marker_matrices`), scaled and turned with the gun. A marker
    the stage already has by that name is kept as it is. The empties are visible and named as the profile names them,
    so the next issues can drag them.
    """
    names = marker_names(profile)
    if not names or glb_path is None or not Path(glb_path).is_file():
        return []
    matrices = marker_matrices(glb_path, names)
    scene = bpy.context.scene
    collection = gun.users_collection[0] if gun.users_collection else scene.collection
    markers = []
    for name in names:
        matrix = matrices.get(name)
        if matrix is None:
            continue
        marker = scene.objects.get(name)
        if marker is None:
            marker = bpy.data.objects.new(name, None)
            marker.empty_display_type = "PLAIN_AXES"
            marker.empty_display_size = MARKER_SIZE
            collection.objects.link(marker)
            marker.parent = gun
            marker.matrix_parent_inverse = Matrix.Identity(4)
            marker.matrix_basis = matrix
        marker.hide_viewport = False
        marker.hide_set(False)
        markers.append(marker)
    bpy.context.view_layer.update()  # the markers' world matrices are read before the view is framed
    return markers


def stage_gun(scene, name: str):
    """The stage's gun for the model ``name``: the object ``gun_<name>``, else the one whose ``fit_gun`` is it."""
    gun = scene.objects.get(f"gun_{name}")
    if gun is not None:
        return gun
    return next((obj for obj in scene.objects if obj.get("fit_gun") == name), None)


def show_stage(stage_path, gun_name, profile, glb_path=None) -> StageView:
    """Open the fitting stage ``stage_path`` and show ``gun_name``: its gun, markers and person, visible and framed.

    All other guns and people (with their bodies), and every label, are hidden, so only the chosen fit stays in
    view. Raises :class:`FitStageError` when the file cannot be opened or the stage has neither that gun nor its
    person.
    """
    stage = Path(stage_path)
    if not stage.is_file():
        raise FitStageError(f"The fitting stage is missing: {stage}")
    # The open replaces the user's file, so a stage that cannot show the gun is refused before that.
    names = _stage_object_names(stage)
    listed = [name[4:] for name in names if name.startswith("gun_")]
    if listed and f"gun_{gun_name}" not in names:
        raise FitStageError(_missing_gun(gun_name, listed))
    result = bpy.ops.wm.open_mainfile(filepath=str(stage), load_ui=False)
    if "FINISHED" not in (result or {}):
        raise FitStageError(f"Blender cannot open the fitting stage {stage.name}.")
    scene = bpy.context.scene
    gun = stage_gun(scene, gun_name)
    if gun is None:
        raise FitStageError(_missing_gun(gun_name, _stage_gun_names(scene)))
    person_name = gun.get("fit_person") or f"person_{gun_name}"
    person = scene.objects.get(person_name)
    if person is None:
        raise FitStageError(f"The fitting stage has no person '{person_name}' for gun '{gun_name}'.")
    markers = add_markers(gun, glb_path, profile)
    hidden = _hide_others(scene, gun, person, markers)
    _show_parts(gun, person, markers)
    framed = _frame(gun, person, markers)
    if hasattr(bpy.types.Scene, GUN_PROPERTY):
        try:
            setattr(scene, GUN_PROPERTY, gun_name)
        except (TypeError, ValueError):
            pass  # a stage gun the catalog does not list cannot be the list's value
    return StageView(stage, gun, person, tuple(markers), hidden, framed)


def show_on_person(gun_name, profile, settings, out_dir=None) -> StageView:
    """Build the fitting stage through the profile's ``fit_stage`` hook and show ``gun_name`` in it.

    The hook writes the stage into a temp folder (``out_dir`` or a new one); nothing in the game project changes.
    Raises :class:`FitStageError` with the hook's own message when the profile cannot build a stage.
    """
    result = hooks_module.fit_stage(profile, STAGE_KIND, settings=settings, out_dir=out_dir)
    if result.status == hooks_module.NOT_SUPPORTED or not result.ok:
        raise FitStageError(result.message)
    stage = next((Path(path) for path in result.outputs if Path(path).suffix.lower() == ".blend"), None)
    if stage is None:
        raise FitStageError(f"The fit_stage hook of profile '{profile.name}' built no .blend stage for '{gun_name}'.")
    found = find_gun(gun_name, profile, settings)
    return show_stage(stage, gun_name, profile, found.glb_path if found is not None else None)


def draw_fit_pick(layout) -> None:
    """Draw the Gun list above the tool's button (``TOOL["draw"]``, called by the panel)."""
    scene = getattr(bpy.context, "scene", None)
    if scene is None or not hasattr(scene, GUN_PROPERTY):
        return
    guns, problem = list_guns()
    if guns:
        layout.prop(scene, GUN_PROPERTY, text="Gun")
        return
    lines = textwrap.wrap(problem or "No guns found.", width=HOW_TO_WIDTH) or [problem]
    for index, line in enumerate(lines):
        layout.label(text=line, icon="INFO" if index == 0 else "NONE")


def gun_items(self, context):
    """The Gun list: a "pick a gun" line, then one item per gun of the catalog."""
    guns, problem = list_guns()
    if not guns:
        return [(NO_GUN, "No guns found", problem or "No gun carries the profile's muzzle marker")]
    items = [(PICK_GUN, "Pick a gun…", "Choose the gun to put into the test person's hands")]
    items += [(gun.name, gun.name, gun.tooltip) for gun in guns]
    return items


class KITTENS_OT_fit_pick(bpy.types.Operator):
    """Show a gun of the project in the test person's hands"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Build the fitting stage and show the chosen gun in the test person's hands"
    bl_options = {"REGISTER"}

    def execute(self, context):
        profile, settings, problem = active_setup()
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}
        scene = context.scene
        gun_name = getattr(scene, GUN_PROPERTY, "") if hasattr(scene, GUN_PROPERTY) else ""
        if not gun_name or gun_name in (NO_GUN, PICK_GUN):
            self.report({"WARNING"}, "Pick a gun in the Gun list first, then click Show on person.")
            return {"CANCELLED"}
        list_guns(profile, settings, refresh=True)  # a new gun appears in the list without a restart
        try:
            view = show_on_person(gun_name, profile, settings)
        except FitStageError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        message = f"'{gun_name}' is in the test person's hands."
        message += " The view is framed on it" if view.framed else " Open a 3D view to see it"
        message += "; move it with G and turn it with R."
        if not view.markers:
            message += " Its marker empties are missing: the gun's .glb was not found."
        self.report({"INFO"}, message)
        return {"FINISHED"}


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_fit_pick,
    "how_to": HOW_TO,
    "draw": draw_fit_pick,
}


def register():
    """Add the scene's Gun property (the registry registers the operator class)."""
    setattr(
        bpy.types.Scene,
        GUN_PROPERTY,
        bpy.props.EnumProperty(
            name="Gun",
            description="The gun to show in the test person's hands",
            items=gun_items,
        ),
    )


def unregister():
    """Remove the scene's Gun property again."""
    if hasattr(bpy.types.Scene, GUN_PROPERTY):
        delattr(bpy.types.Scene, GUN_PROPERTY)


# --- the stage's other parts, the markers and the view ------------------------------------------------------------


def _hide_others(scene, gun, person, markers) -> int:
    """Hide every other gun, person (with its body) and label of the fitting stage; return how many were hidden."""
    keep = {gun, person, *markers, *person.children_recursive}
    hide = set()
    for obj in scene.objects:
        if obj in keep:
            continue
        if obj.name.startswith(("gun_", "person_", "label_")) or obj.get("fit_gun") or obj.get("fit_piece"):
            hide.add(obj)
    for root in [obj for obj in scene.objects if obj.name.startswith("person_") and obj not in keep]:
        hide.update(root.children_recursive)
    hidden = 0
    for obj in hide:
        if obj in keep:
            continue
        if not (obj.hide_get() and obj.hide_viewport):
            hidden += 1
        obj.hide_set(True)
        obj.hide_viewport = True
    return hidden


def _show_parts(gun, person, markers) -> None:
    """Make the gun, its markers, the person and the person's body visible."""
    for obj in (gun, *markers, person, *person.children_recursive):
        obj.hide_viewport = False
        obj.hide_set(False)


def _frame(gun, person, markers) -> bool:
    """Select the gun, its markers and the person (body included) and zoom the 3D view to them.

    The person and its body are hidden from selection in the stage, so they are made selectable for the frame and
    taken out of the selection again; the gun and its markers stay selected. Returns False without a 3D view.
    """
    window, area, region = _find_view()
    if area is None:
        return False
    body = list(person.children_recursive)
    selection = [gun, *markers, person, *body]
    for obj in list(bpy.context.selected_objects):
        obj.select_set(False)
    for obj in selection:
        obj.hide_select = False
        obj.select_set(True)
    bpy.context.view_layer.objects.active = gun
    try:
        with bpy.context.temp_override(window=window, area=area, region=region):
            result = bpy.ops.view3d.view_selected(use_all_regions=False)
    except RuntimeError:
        return False  # the view cannot frame here; the stage is still open and selected
    finally:
        for obj in (person, *body):
            obj.select_set(False)
            obj.hide_select = True
    return "FINISHED" in (result or {})


def _find_view():
    """Return ``(window, area, region)`` of the 3D view to frame in, or ``(None, None, None)`` without one."""
    area = getattr(bpy.context, "area", None)
    if area is not None and area.type == "VIEW_3D":
        region = next((item for item in area.regions if item.type == "WINDOW"), None)
        if region is not None:
            return getattr(bpy.context, "window", None), area, region
    manager = bpy.context.window_manager
    for window in getattr(manager, "windows", ()):
        screen = getattr(window, "screen", None)
        for candidate in getattr(screen, "areas", ()) if screen is not None else ():
            if candidate.type != "VIEW_3D":
                continue
            region = next((item for item in candidate.regions if item.type == "WINDOW"), None)
            if region is not None:
                return window, candidate, region
    return None, None, None


def _missing_gun(gun_name, names) -> str:
    """The message for a gun the stage does not have, with the stage's own gun list."""
    listed = ", ".join(sorted(names, key=str.casefold)[:8]) or "none"
    return (
        f"The fitting stage has no gun '{gun_name}'. It has: {listed}. The game's fit stage script decides "
        "which guns it lists."
    )


def _stage_object_names(stage) -> list[str]:
    """The object names of a ``.blend``, read without opening it; empty when the file cannot be read."""
    try:
        with bpy.data.libraries.load(str(stage), link=False) as (data_from, _data_to):
            return list(data_from.objects)
    except Exception:  # noqa: BLE001 – the open below reports a broken file better
        return []


def _stage_gun_names(scene) -> list[str]:
    """The model names of the open stage's gun objects, for a message about a gun it does not have."""
    names = []
    for obj in scene.objects:
        name = obj.get("fit_gun") or (obj.name[4:] if obj.name.startswith("gun_") else "")
        if name and name not in names:
            names.append(name)
    return names


# --- reading the gun's .glb ---------------------------------------------------------------------------------------


def _glb_json(glb_path) -> dict:
    """The JSON chunk of a ``.glb``; raises ``ValueError`` when the file is not a glTF binary with a JSON chunk."""
    with open(glb_path, "rb") as file:
        header = file.read(20)
        if len(header) < 20 or header[:4] != GLB_MAGIC:
            raise ValueError("not a .glb file")
        length, kind = struct.unpack_from("<II", header, 12)
        if kind != JSON_CHUNK:
            raise ValueError("the first chunk is not the JSON chunk")
        text = file.read(length)
    if len(text) != length:
        raise ValueError("the file ends before its JSON chunk does")
    try:
        return json.loads(text.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read the glTF JSON: {error}") from error


def _node_names(glb_path) -> set[str]:
    """The base names of the ``.glb``'s nodes (``Muzzle.001`` counts as ``Muzzle``)."""
    data = _glb_json(glb_path)
    return {
        (node.get("name") or "").split(".")[0]
        for node in data.get("nodes") or ()
        if node.get("name")
    }


def _node_matrix(node) -> Matrix:
    """One glTF node's local matrix, from its ``matrix`` or its translation, rotation and scale."""
    values = node.get("matrix")
    if values:
        return Matrix([values[row * 4:row * 4 + 4] for row in range(4)]).transposed()
    translation = Vector(node.get("translation") or (0, 0, 0))
    x, y, z, w = node.get("rotation") or (0, 0, 0, 1)
    scale = node.get("scale") or (1, 1, 1)
    return (
        Matrix.Translation(translation)
        @ Quaternion((w, x, y, z)).to_matrix().to_4x4()
        @ Matrix.Diagonal((*scale, 1.0))
    )
