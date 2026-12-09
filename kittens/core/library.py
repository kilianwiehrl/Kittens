# SPDX-License-Identifier: GPL-2.0-or-later
"""Model library (KIT-27): build a catalog of every model of the active profile.

:func:`build` walks the profile's ``model_folders`` the same way ``check/run_check.py`` does (``*.glb`` only), so
a new ``.glb`` in a model folder appears on the next build without any code change. Each entry carries the
model's kind (guns, people, armour/gear, monsters, buildings, props …), its ``.glb`` path and the editable
``.blend`` source path when the profile names one (via :func:`kittens.core.open_model.find_source`).

It also writes a Blender asset catalog definition file (``blender_assets.cats.txt``) with one catalog per kind,
so Blender's Asset Browser can group the models by kind. The file goes into ``catalog_dir`` (or a default cache
folder) and never into the repository or the game project. A catalog file only takes effect inside an asset
library folder, next to the assets that use its catalog IDs (:func:`catalog_id`).
"""

from __future__ import annotations

import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import open_model as open_model_module
from . import profiles as profiles_module
from . import settings as settings_module

DEFAULT_CATALOG_DIR = Path(tempfile.gettempdir()) / "kittens" / "library-catalog"
CATALOG_FILE = "blender_assets.cats.txt"
CATALOG_HEADER = (
    "# This is an Asset Catalog Definition file for Blender.",
    "#",
    "# Empty lines and lines starting with `#` will be ignored.",
    "# The first non-ignored line should be the version indicator.",
    '# Other lines are of the format "UUID:catalog/path/for/assets:simple catalog name"',
    "",
    "VERSION 1",
    "",
)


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


def build(profile=None, settings=None, catalog_dir=None) -> list[ModelEntry]:
    """Build and return the catalog of every model of the profile.

    ``profile`` and ``settings`` default to the active ones from the local settings. ``catalog_dir`` is where the
    Blender asset catalog (``blender_assets.cats.txt``) is written; it defaults to a cache folder outside the
    repository and the game project. The returned list is sorted by path and is rebuilt on every call, so a new
    ``.glb`` shows up on the next build. An empty list means the game has no models; a missing profile or game
    folder raises :class:`LibraryError` with what is missing.
    """
    settings = settings if settings is not None else settings_module.load()
    profile = profile if profile is not None else _active_profile(settings)

    game = settings.game_project_path
    if game is None:
        raise LibraryError("No game project set: add \"game_project\" to the settings file.")
    if not game.is_dir():
        raise LibraryError(f"The game project folder does not exist: {game}")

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
                found[resolved] = ModelEntry(
                    name=parts["name"],
                    module=parts["module"],
                    kind=parts["kind"] or folder.name,
                    glb_path=model,
                    source_path=open_model_module.find_source(model, profile, settings),
                )

    models = [found[key] for key in sorted(found, key=lambda item: item.as_posix().casefold())]
    write_catalog(models, catalog_dir if catalog_dir is not None else DEFAULT_CATALOG_DIR)
    return models


def catalog_id(kind: str) -> uuid.UUID:
    """The asset catalog ID of a kind; the same kind always gets the same ID."""
    return uuid.uuid5(uuid.NAMESPACE_DNS, f"kittens:{kind}")


def write_catalog(models: list[ModelEntry], catalog_dir) -> Path:
    """Write ``blender_assets.cats.txt`` (one catalog per kind) into ``catalog_dir`` and return its path."""
    directory = Path(catalog_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / CATALOG_FILE

    lines = list(CATALOG_HEADER)
    for kind in sorted({entry.kind for entry in models if entry.kind}):
        lines.append(f"{catalog_id(kind)}:{kind}:{kind.replace('/', '-')}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _active_profile(settings):
    profile_id = getattr(settings, "profile", "")
    if not profile_id:
        raise LibraryError("No profile set: add \"profile\" to the settings file.")
    try:
        return profiles_module.load(profile_id)
    except profiles_module.ProfileError as error:
        raise LibraryError(f"Cannot load profile '{profile_id}': {error}") from error


def register():
    pass


def unregister():
    pass
