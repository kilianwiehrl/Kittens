# SPDX-License-Identifier: GPL-2.0-or-later
"""Preview pictures of models (KIT-28): render each model once and keep the picture in a cache.

:func:`render` takes model paths and returns one :class:`Preview` per path, in the same order. A picture is made
only when the cache has none for that model or the model file changed (size or modification time), so the second
call is cheap and does not slow Blender down. The pictures and the little index that says which model they show
live in a cache folder **outside the repository and the game project** – the user's Blender cache folder by
default. A cache folder inside either of them is refused, so nothing is ever written next to the models.

Every picture is made in a scene of its own: the model is imported, framed by its bounds and rendered with Cycles
(CPU, 8 samples, a key sun, a fill sun and a grey sky) at 256 x 256 pixels, PNG with alpha so it sits on any
panel colour. The open file, its objects and its render settings are not touched: everything the preview makes
(the scene, the imported objects, their textures, rig widgets and actions) is removed again afterwards.

The glTF importer links an armature through the window's active scene and object, so a rigged model imports
wrongly inside a context override alone ("Object 'Cube' not in collection"). The preview therefore makes its
scene the window's active scene for the import only and switches straight back; the render names its scene and
needs no switch. Blender has such a window in background mode too (``-b``); where there is none, the model is
listed with that error.

Rig widgets (the meshes bones are drawn with) are not the model: they stay out of the picture, and an animation
clip that has nothing else – St. Operators' monster clips carry only the armature – is listed as such unless the
caller gives its base model as a stand-in (``stand_ins``).

One bad model does not stop the rest: a path that is missing, is not a ``.glb``/``.gltf``, holds no mesh or cannot
be imported comes back with ``error`` filled and no picture, and the other models are still rendered. Nothing is
raised for one model – the caller lists what failed.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import bpy
from mathutils import Vector

from . import settings as settings_module

SIZE = 256  # picture width and height in pixels
SAMPLES = 8  # Cycles samples: enough for a small thumbnail, quick on the CPU
KEY_LIGHT = "Kittens preview key"
FILL_LIGHT = "Kittens preview fill"
WORLD_NAME = "Kittens preview sky"
SCENE_NAME = "Kittens preview"
CAMERA_NAME = "Kittens preview"
CACHE_FOLDER = ("kittens", "previews")
INDEX_FILE = "previews.json"
GLTF_SUFFIXES = (".glb", ".gltf")
VIEW_DIRECTION = Vector((1.0, -1.2, 0.7))  # from the model towards the camera: front, right, above
DISTANCE = 1.8  # camera distance as a multiple of the model's largest extent
SKY_COLOUR = (0.5, 0.55, 0.65, 1.0)
# Data the preview never makes and must never remove (the window, its screens and workspaces).
KEEP_DATA = ("window_managers", "screens", "workspaces", "libraries")
REPO_ROOT = Path(__file__).resolve().parents[2]


class PreviewError(Exception):
    """A picture could not be made; the message names the model and what is wrong."""


@dataclass
class Preview:
    """One model's preview picture: the file, or why there is none."""

    model_path: Path
    image_path: Path | None = None
    rendered: bool = False  # True when this call made the picture; False when the cache had it
    error: str = ""  # why there is no picture

    @property
    def ok(self) -> bool:
        """True when the model has a picture."""
        return not self.error


def render(paths, cache_dir=None, stand_ins=None) -> list[Preview]:
    """Make or reuse a preview picture for every path and return one :class:`Preview` per path.

    ``paths`` are model files (``.glb`` or ``.gltf``). ``cache_dir`` is where the pictures go; it defaults to
    :func:`default_cache_dir`, and a folder inside the repository or the game project raises
    :class:`PreviewError`. A model whose picture is already in the cache and whose file did not change since is
    not rendered again (``rendered`` stays False). A model that fails comes back with ``error`` filled; the other
    models are still done.

    ``stand_ins`` maps a model to another model file whose picture it should show – for an animation clip that
    has no mesh of its own, its base model (St. Operators' ``giant_scorpion_aim.glb`` shows ``giant_scorpion.glb``).
    The picture is still filed under the clip and made again when either file changes. A clip without a stand-in
    comes back with an error, so the caller can list it.
    """
    models = [Path(path) for path in paths]
    if not models:
        return []
    stand_ins = {_key(Path(model)): Path(other) for model, other in (stand_ins or {}).items()}
    cache = _cache_dir(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    index = _read_index(cache)

    previews: list[Preview] = []
    for model in models:
        key = _key(model)
        image = cache / f"{key}.png"
        if not model.is_file():
            previews.append(Preview(model, error=f"Model not found: {model}"))
            continue
        if model.suffix.lower() not in GLTF_SUFFIXES:
            previews.append(Preview(model, error=f"Not a model file (.glb or .gltf): {model.name}"))
            continue
        shown = stand_ins.get(key, model)
        if shown != model and not shown.is_file():
            previews.append(Preview(model, error=f"{model.name}: its stand-in model is not found: {shown}"))
            continue
        signature = _signature(model) if shown == model else f"{_signature(model)}|{shown}:{_signature(shown)}"
        if index.get(key, {}).get("signature") == signature and image.is_file():
            previews.append(Preview(model, image_path=image))
            continue
        try:
            _render_one(shown, image)
        except Exception as error:  # noqa: BLE001 – one bad model must not stop the others
            previews.append(Preview(model, error=str(error) or f"Cannot render {model.name}"))
            continue
        index[key] = {"signature": signature, "model": str(model)}
        previews.append(Preview(model, image_path=image, rendered=True))

    _write_index(cache, index)
    return previews


def default_cache_dir() -> Path:
    """The folder the pictures go to when none is given: outside the repository and the game project."""
    base = ""
    try:
        base = bpy.utils.user_resource("CACHE") or ""
    except (AttributeError, TypeError, ValueError, RuntimeError):
        base = ""
    if not base:
        base = tempfile.gettempdir()
    return Path(base).joinpath(*CACHE_FOLDER)


def _cache_dir(cache_dir) -> Path:
    """The cache folder to use, checked to be outside the repository and the game project."""
    directory = Path(cache_dir).expanduser() if cache_dir is not None else default_cache_dir()
    for folder, owner in ((REPO_ROOT, "repository"), (_game_folder(), "game project")):
        if folder is not None and _inside(directory, folder):
            raise PreviewError(f"The preview cache must be outside the {owner}: {directory}")
    return directory


def _game_folder() -> Path | None:
    """The game project from the local settings, or None (no settings, or a file that cannot be read)."""
    try:
        return settings_module.load().game_project_path
    except settings_module.SettingsError:
        return None


def _inside(path: Path, folder: Path) -> bool:
    """True when ``path`` is ``folder`` or lies in it."""
    try:
        path.resolve().relative_to(folder.resolve())
    except (OSError, ValueError):
        return False
    return True


def _render_one(model: Path, image: Path) -> None:
    """Render ``model`` into ``image`` in a scene of its own, then remove that scene and all data it made."""
    before = _datablock_names()
    scene = bpy.data.scenes.new(SCENE_NAME)
    try:
        _import(scene, model)
        meshes = _shown_meshes(scene)
        if not meshes:
            if any(obj.type == "ARMATURE" for obj in scene.objects):
                raise PreviewError(f"{model.name}: animation clip with no mesh of its own; give its base model "
                                   "as a stand-in")
            raise PreviewError(f"{model.name}: has no mesh to show")
        for obj in scene.objects:
            if obj.type == "MESH" and obj not in meshes:
                obj.hide_render = True  # a rig widget must not show up in the picture
        _frame(scene, meshes)
        _settings(scene, image)
        bpy.ops.render.render(write_still=True, scene=scene.name)
        if not image.is_file():
            raise PreviewError(f"{model.name}: Blender wrote no picture")
    finally:
        bpy.data.scenes.remove(scene)
        _discard_new(before)


def _shown_meshes(scene) -> list:
    """The meshes that make up the model in the picture: not bone shapes (rig widgets) and not hidden ones.

    An animation clip carries its armature and the widget meshes its bones are drawn with, but no mesh of its own;
    those widgets must not count as the model, or the picture comes out empty.
    """
    widgets = {
        bone.custom_shape
        for obj in scene.objects if obj.type == "ARMATURE" and obj.pose is not None
        for bone in obj.pose.bones if bone.custom_shape is not None
    }
    return [obj for obj in scene.objects if obj.type == "MESH" and obj not in widgets and not obj.hide_render]


def _import(scene, model: Path) -> None:
    """Import the model into ``scene`` only – the open file's own scene stays as it is.

    The temporary scene is the window's active scene while the importer runs, because it links a rigged model
    through the active object and collection; a context override alone is not enough for that. The switch is
    undone at once, before framing and rendering, so the user's scene is back for all but the import.
    """
    window = bpy.context.window
    previous = window.scene if window is not None else None
    if window is None:
        raise PreviewError(f"{model.name}: Blender has no window to import the model in")
    try:
        window.scene = scene
        bpy.ops.import_scene.gltf(filepath=str(model))
    except (RuntimeError, OSError) as error:
        raise PreviewError(f"{model.name}: cannot be imported: {error}") from error
    finally:
        if previous is not None:
            window.scene = previous


def _frame(scene, meshes) -> None:
    """Put a camera in front of the model, so the whole model fills the picture."""
    corners = [obj.matrix_world @ Vector(corner) for obj in meshes for corner in obj.bound_box]
    low = Vector([min(corner[axis] for corner in corners) for axis in range(3)])
    high = Vector([max(corner[axis] for corner in corners) for axis in range(3)])
    center = (low + high) / 2
    extent = max((high - low)[:]) or 1.0

    camera = bpy.data.objects.new(CAMERA_NAME, bpy.data.cameras.new(CAMERA_NAME))
    scene.collection.objects.link(camera)
    camera.location = center + VIEW_DIRECTION.normalized() * (extent * DISTANCE)
    camera.rotation_euler = (center - camera.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera


def _settings(scene, image: Path) -> None:
    """Light the scene and set the render engine, size and output file."""
    _sun(scene, KEY_LIGHT, energy=4.0, angle=0.6, rotation=(0.9, 0.2, 0.7))
    _sun(scene, FILL_LIGHT, energy=1.5, angle=1.0, rotation=(-0.6, 0.4, -2.2))

    world = bpy.data.worlds.new(WORLD_NAME)
    scene.world = world
    tree = world.node_tree
    if tree is None:
        world.use_nodes = True
        tree = world.node_tree
    background = tree.nodes["Background"]
    background.inputs[0].default_value = SKY_COLOUR
    background.inputs[1].default_value = 0.35

    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = SAMPLES
    scene.cycles.use_denoising = False
    scene.render.resolution_x = SIZE
    scene.render.resolution_y = SIZE
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.filepath = str(image)


def _sun(scene, name: str, energy: float, angle: float, rotation) -> None:
    data = bpy.data.lights.new(name, "SUN")
    data.energy = energy
    data.angle = angle
    light = bpy.data.objects.new(name, data)
    light.rotation_euler = rotation
    scene.collection.objects.link(light)


def _id_collections() -> list[str]:
    """Every collection of data in ``bpy.data`` (objects, meshes, images, node groups, actions …)."""
    def is_id(struct) -> bool:
        while struct is not None:
            if struct.identifier == "ID":
                return True
            struct = struct.base
        return False

    return [prop.identifier for prop in bpy.data.bl_rna.properties
            if prop.type == "COLLECTION" and is_id(prop.fixed_type) and prop.identifier not in KEEP_DATA]


def _datablock_names() -> dict[str, set[tuple]]:
    """What data exists now, so everything the preview makes can be told apart and removed afterwards."""
    return {name: {_id_key(item) for item in getattr(bpy.data, name)} for name in _id_collections()}


def _id_key(item) -> tuple:
    return (item.name, item.library.filepath if getattr(item, "library", None) else "")


def _discard_new(before: dict[str, set[tuple]]) -> None:
    """Remove all data the preview made – textures, rig widgets and actions included – in one go.

    The open file's own data was there before and is left alone. Removing everything new at once means a bone
    shape that its (also new) armature still uses goes too; a pass that skipped used data would leave it behind.
    """
    new = [item for name, known in before.items() for item in getattr(bpy.data, name) if _id_key(item) not in known]
    if new:
        bpy.data.batch_remove(new)


def _key(model: Path) -> str:
    """A file name for the model's picture: the same model always gets the same name, on any folder."""
    try:
        text = str(model.resolve())
    except OSError:
        text = str(model.absolute())
    return hashlib.sha1(text.casefold().encode("utf-8")).hexdigest()[:16]


def _signature(model: Path) -> str:
    """What says a model file changed: its size and modification time."""
    stat = os.stat(model)
    return f"{stat.st_size}:{stat.st_mtime_ns}"


def _read_index(cache: Path) -> dict:
    """The index of the cache (which picture shows which model in which state); empty when broken."""
    try:
        data = json.loads((cache / INDEX_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_index(cache: Path, index: dict) -> None:
    try:
        (cache / INDEX_FILE).write_text(
            json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    except OSError as error:
        raise PreviewError(f"The preview cache cannot be written: {cache}: {error}") from error


def register():
    pass


def unregister():
    pass
