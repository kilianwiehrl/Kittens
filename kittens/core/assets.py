# SPDX-License-Identifier: GPL-2.0-or-later
"""Make the Asset Browser entries from the model catalog (KIT-62).

:func:`write_assets` writes one library ``.blend`` with one light asset per model: an empty object named after the
model, with the model's catalog ID (``library.catalog_id(kind)``), its cached preview picture (KIT-28), and its
``.glb`` path as ``asset_data["kittens_model_path"]`` – where the right-click "Open model" and the panel's "Open
selected model" (KIT-29) read it back through ``context.asset.metadata``. The catalog file goes into the same
folder, so Blender sorts the assets by kind, and a "Kittens" asset library in the preferences points at it.

The folder is beside the preview cache, outside the repository and the game project; a refresh rewrites the whole
file, so a model that has gone is gone from the browser and a new one appears.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import bpy

from . import library as library_module
from . import previews as previews_module
from . import settings as settings_module

ASSET_LIBRARY_NAME = "Kittens"
BLEND_FILE_NAME = "Kittens.blend"
TEMP_BLEND_FILE_NAME = "Kittens.tmp.blend"
MODEL_PATH_PROPERTY = "kittens_model_path"  # on the asset's metadata (``asset_data``), read by KIT-29
REPO_ROOT = Path(__file__).resolve().parents[2]


class AssetError(Exception):
    """The Asset Browser library could not be written."""


@dataclass(frozen=True)
class WriteResult:
    """What was written and any models that could not become assets."""

    library_path: Path
    asset_count: int
    errors: tuple[str, ...] = ()


def default_library_dir() -> Path:
    """Return a cache folder beside the preview cache, outside the project folders."""
    return previews_module.default_cache_dir().parent / "asset-library"


def write_assets(models, pictures, library_dir=None, settings=None) -> WriteResult:
    """Write one lightweight Blender asset per model and refresh the Asset Browser library.

    ``models`` are ``library.ModelEntry`` items, ``pictures`` the ``previews.Preview`` items of the same refresh.
    ``library_dir`` defaults to :func:`default_library_dir`; ``settings`` (for the game project's location) to the
    local settings. Models without a usable cached picture are returned in the errors field and skipped; they do
    not prevent the other models from being available. The catalog file and blend library are kept together so
    Blender can assign each asset to the catalog for its model kind.
    """
    directory = _safe_library_dir(library_dir if library_dir is not None else default_library_dir(), settings)
    directory.mkdir(parents=True, exist_ok=True)
    models = list(models)
    pictures_by_model = {_path_key(item.model_path): item for item in pictures}
    library_module.write_catalog(models, directory)

    assets = []
    errors = []
    target = directory / BLEND_FILE_NAME
    temporary = directory / TEMP_BLEND_FILE_NAME
    try:
        for model in models:
            obj = None
            try:
                if not model.kind:
                    raise AssetError("the model has no kind for its catalog")
                picture = pictures_by_model.get(_path_key(model.glb_path))
                if picture is None or picture.image_path is None:
                    detail = getattr(picture, "error", "") if picture is not None else ""
                    raise AssetError(detail or "no cached preview picture")
                picture_path = Path(picture.image_path)
                if not picture_path.is_file():
                    raise AssetError(f"cached preview is missing: {picture_path}")

                obj = bpy.data.objects.new(model.name or Path(model.glb_path).stem, None)
                obj.asset_mark()
                obj.asset_data[MODEL_PATH_PROPERTY] = str(Path(model.glb_path).expanduser().resolve())
                obj.asset_data.catalog_id = str(library_module.catalog_id(model.kind))
                _load_custom_preview(obj, picture_path)
                assets.append(obj)
            except Exception as error:  # noqa: BLE001 – keep building the rest of the library
                errors.append(f"{Path(model.glb_path).name}: {error}")
                if obj is not None:
                    bpy.data.objects.remove(obj, do_unlink=True)

        if assets:
            if temporary.exists():
                temporary.unlink()
            bpy.data.libraries.write(str(temporary), set(assets), fake_user=True, compress=True)
            temporary.replace(target)
        else:
            target.unlink(missing_ok=True)

        _ensure_asset_library(directory)
        return WriteResult(target, len(assets), tuple(errors))
    except AssetError:
        raise
    except Exception as error:
        raise AssetError(f"Cannot write the Blender asset library in {directory}: {error}") from error
    finally:
        temporary.unlink(missing_ok=True)
        for obj in assets:
            if obj.name in bpy.data.objects:
                bpy.data.objects.remove(obj, do_unlink=True)


def _safe_library_dir(library_dir, settings=None) -> Path:
    """Reject library locations inside the add-on repository or configured game project."""
    directory = Path(library_dir).expanduser().resolve()
    if settings is None:
        try:
            settings = settings_module.load()
        except settings_module.SettingsError as error:
            raise AssetError(f"Cannot check the game project location: {error}") from error

    for folder, owner in ((REPO_ROOT, "repository"), (settings.game_project_path, "game project")):
        if folder is not None and _inside(directory, Path(folder)):
            raise AssetError(f"The Asset Browser library must be outside the {owner}: {directory}")
    return directory


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.relative_to(folder.resolve())
    except (OSError, ValueError):
        return False
    return True


def _path_key(path) -> str:
    return str(Path(path).expanduser().resolve()).casefold()


def _load_custom_preview(asset, image_path: Path) -> None:
    """Load the cached PNG as this asset's custom thumbnail."""
    operator = bpy.ops.ed.lib_id_load_custom_preview
    try:
        with bpy.context.temp_override(id=asset):
            if not operator.poll():
                raise AssetError("Blender cannot load a custom asset preview in this context")
            result = operator(filepath=str(image_path))
    except AssetError:
        raise
    except Exception as error:
        raise AssetError(f"cannot load preview picture: {error}") from error
    if "FINISHED" not in result:
        raise AssetError("Blender did not load the cached preview picture")
    preview = getattr(asset, "preview", None)
    if preview is None or not any(preview.image_size):
        raise AssetError("Blender did not create an asset preview")


def _ensure_asset_library(directory: Path):
    """Add or update one Kittens entry in Blender preferences."""
    asset_libraries = bpy.context.preferences.filepaths.asset_libraries
    existing = next((item for item in asset_libraries if item.name == ASSET_LIBRARY_NAME), None)
    if existing is None:
        return asset_libraries.new(name=ASSET_LIBRARY_NAME, directory=str(directory))
    if _path_key(existing.path) != _path_key(directory):
        existing.path = str(directory)
    return existing


def register():
    pass  # nothing to register: the Refresh library tool calls write_assets


def unregister():
    pass