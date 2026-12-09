# SPDX-License-Identifier: GPL-2.0-or-later
"""Model library (KIT-27): build a catalog of every model of the active profile.

:func:`build` walks the profile's ``model_folders`` (the same way ``check/run_check.py`` does), so a new
``.glb`` in a model folder appears on the next build without any code change. Each entry carries the model's
kind (guns, people, armour/gear, monsters, buildings, props …), its ``.glb`` path and the editable ``.blend``
source path when the profile names one (via :func:`kittens.core.open_model.find_source`).

It also writes a Blender asset catalog definition file (``blender_assets.cats.txt``) with one catalog per kind,
so Blender's Asset Browser can group the models by kind. The file goes into ``catalog_dir`` (or a default cache
folder) and never into the repository or the game project.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import open_model as open_model_module
from . import profiles as profiles_module
from . import settings as settings_module
from .profiles import Profile
from .settings import Settings

DEFAULT_CATALOG_DIR = Path(tempfile.gettempdir()) / "kittens" / "library-catalog"
CATALOG_FILE = "blender_assets.cats.txt"


class LibraryError(Exception):
    """The library could not be built; the message says what is missing."""


@dataclass
class ModelEntry:
    """One model in the library catalog."""

    name: str
    module: str
    kind: str
    glb_path: Path
    source_path: Path | None = None


@dataclass
class Library:
    """The built catalog: the models plus where the Blender asset catalog was written."""

    models: list[ModelEntry] = field(default_factory=list)
    catalog_path: Path | None = None


def build(profile=None, settings=None, catalog_dir=None) -> list[ModelEntry]:
    """Build and return the catalog of every model of the profile.

    ``profile`` and ``settings`` default to the active ones from the local settings. ``catalog_dir`` is where the
    Blender asset catalog (``blender_assets.cats.txt``) is written; it defaults to a cache folder outside the
    repository and the game project. The returned list is sorted by path and is rebuilt on every call, so a new
    ``.glb`` shows up on the next build.
    """
    settings = settings if settings is not None else settings_module.load()
    profile = profile if profile is not None else _active_profile(settings)

    if profile is None:
        return []
    game = settings.game_project_path if settings is not None else None
    if game is None:
        return []

    found: dict[Path, ModelEntry] = {}
    for pattern in profile.model_folders:
        for folder in sorted(game.glob(pattern)):
            if not folder.is_dir():
                continue
            for model in sorted(folder.glob("*.glb")):
                resolved = model.resolve()
                if resolved in found:
                    continue
                parts = open_model_module.model_parts(model, profile, game)
                entry = ModelEntry(
                    name=parts.get("name", model.stem),
                    module=parts.get("module", ""),
                    kind=parts.get("kind", "") or folder.name,
                    glb_path=model,
                    source_path=open_model_module.find_source(model, profile, settings),
                )
                found[resolved] = entry
            for model in sorted(folder.glob("*.gltf")):
                resolved = model.resolve()
                if resolved in found:
                    continue
                parts = open_model_module.model_parts(model, profile, game)
                entry = ModelEntry(
                    name=parts.get("name", model.stem),
                    module=parts.get("module", ""),
                    kind=parts.get("kind", "") or folder.name,
                    glb_path=model,
                    source_path=open_model_module.find_source(model, profile, settings),
                )
                found[resolved] = entry

    models = [found[key] for key in sorted(found, key=lambda item: item.as_posix().casefold())]

    _write_catalog(models, catalog_dir if catalog_dir is not None else DEFAULT_CATALOG_DIR)
    return models


def _active_profile(settings: Settings):
    if settings is None or not getattr(settings, "profile", ""):
        return None
    try:
        return profiles_module.load(settings.profile)
    except profiles_module.ProfileError:
        return None


def _write_catalog(models: list[ModelEntry], catalog_dir) -> Path:
    """Write ``blender_assets.cats.txt`` (one catalog per kind) and return its path."""
    directory = Path(catalog_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / CATALOG_FILE

    kinds = sorted({entry.kind for entry in models if entry.kind})
    lines = [
        "# This is an Asset Catalog Definition file for Blender.",
        "",
        "Empty lines and lines starting with # will be ignored.",
        "",
        "The first non-ignored line should be the version indicator.",
        "",
        "Other lines are of the format \"UUID:catalog/path/for/assets:simple catalog name\"",
        "",
        "VERSION 1",
    ]
    for kind in kinds:
        catalog_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, f"kittens:{kind}")
        simple = kind.replace("/", "-")
        lines.append(f"{catalog_uuid}:{kind}:{simple}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def register():
    pass


def unregister():
    pass
