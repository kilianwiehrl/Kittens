# SPDX-License-Identifier: GPL-2.0-or-later
"""Preview pictures of models (KIT-28): render each model once and keep the picture in a cache.

:func:`render` takes model paths and returns one :class:`Preview` per path, in the same order. A picture is made
only when the cache has none for that model or the model file changed (size or modification time), so the second
call is cheap and does not slow Blender down. The pictures and the little index that says which model they show
live in a cache folder **outside the repository and the game project** – the user's Blender cache folder by
default. A cache folder inside either of them is refused, so nothing is ever written next to the models.

Every picture is made in a scene of its own: the model is imported, framed by its bounds and rendered with Cycles
(CPU, 8 samples, a key sun, a fill sun and a grey sky) at 256 x 256 pixels, PNG with alpha so it sits on any
panel colour. The open file, its objects and its render settings are not touched, and the temporary scene and its
data are removed again.

The glTF importer links an armature through the window's active scene and object, so a rigged model imports
wrongly inside a context override alone ("Object 'Cube' not in collection"). The preview therefore makes its
scene the window's active scene for the import only and switches straight back; the render names its scene and
needs no switch. A Blender without any window cannot make a picture and says so.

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
# Data this module creates in its own scene; whatever is new and unused afterwards is removed again.
OWNED_DATA = ("objects", "meshes", "materials", "armatures", "actions", "cameras", "lights", "worlds", "collections")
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


def render(paths, cache_dir=None) -> list[Preview]:
    """Make or reuse a preview picture for every path and return one :class:`Preview` per path.

    ``paths`` are model files (``.glb`` or ``.gltf``). ``cache_dir`` is where the pictures go; it defaults to
    :func:`default_cache_dir`, and a folder inside the repository or the game project raises
    :class:`PreviewError`. A model whose picture is already in the cache and whose file did not change since is
    not rendered again (``rendered`` stays False). A model that fails comes back with ``error`` filled; the other
    models are still done.
    """
    models = [Path(path) for path in paths]
    if not models:
        return []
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
        signature = _signature(model)
        if index.get(key, {}).get("signature") == signature and image.is_file():
            previews.append(Preview(model, image_path=image))
            continue
        try:
            _render_one(model, image)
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
    """Render ``model`` into ``image`` in a scene of its own, then remove that scene and its data."""
    before = _datablock_names()
    scene = bpy.data.scenes.new(SCENE_NAME)
    try:
        _import(scene, model)
        meshes = [obj for obj in scene.objects if obj.type == "MESH"]
        if not meshes:
            raise PreviewError(f"{model.name}: has no mesh to show")
        _frame(scene, meshes)
        _settings(scene, image)
        bpy.ops.render.render(write_still=True, scene=scene.name)
        if not image.is_file():
            raise PreviewError(f"{model.name}: Blender wrote no picture")
    finally:
        bpy.data.scenes.remove(scene)
        _discard_new(before)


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


def _datablock_names() -> dict[str, set[str]]:
    """The names of the data that exists now, so the preview's own data can be told apart afterwards."""
    return {name: {item.name for item in getattr(bpy.data, name)} for name in OWNED_DATA}


def _discard_new(before: dict[str, set[str]]) -> None:
    """Remove the data the preview created and nobody uses any more (the open file's data is untouched)."""
    for name in OWNED_DATA:
        data = getattr(bpy.data, name)
        for item in list(data):
            if item.name in before[name] or item.users:
                continue
            data.remove(item)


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
