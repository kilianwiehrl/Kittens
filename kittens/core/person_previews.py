# SPDX-License-Identifier: GPL-2.0-or-later
"""Pictures of the person assets for the tools' pickers (KIT-68).

Each MPFB asset ships a ``.thumb`` picture next to its ``.mhclo``/``.mhmat`` file. :func:`load` reads those
pictures into one Blender preview collection and returns the icon id per ``kind/name``, so a panel can draw the
asset list as a grid of pictures. :func:`clear` – and :func:`unregister`, which calls it – removes the collection
and its pictures again: a reloaded add-on must not leave a second set behind.

Only an asset with a picture gets an icon. An asset MPFB installed without a ``.thumb`` has no entry and is left
out; the picker shows its name as text. A picture that exists but cannot be read raises
:class:`PersonPreviewError` with the file's name, so a broken asset is visible instead of a silent hole.
"""

from __future__ import annotations

from pathlib import Path

import bpy
import bpy.utils.previews  # a submodule: it is not an attribute of ``bpy.utils`` until it is imported

_previews = None  # bpy.utils.previews has no names; only this module keeps the handle


class PersonPreviewError(Exception):
    """An asset picture cannot be loaded; the message names the file."""


def key(kind: str, name: str) -> str:
    """The name one preview is filed under: ``hair/short01`` (one name in two kinds stays apart)."""
    return f"{kind}/{name}"


def load(assets) -> dict[str, int]:
    """Load the picture of every asset and return ``{key(kind, name): icon id}`` for the ones that have one.

    ``assets`` are ``people.Asset`` items (anything with ``kind``, ``name`` and ``thumb``); the same key loaded
    again keeps the picture that is already loaded. An icon id is 0 until Blender has an icon manager, which a
    window has and ``-b`` does not; the picture is in :func:`collection` either way.
    """
    icons: dict[str, int] = {}
    for asset in assets:
        thumb = getattr(asset, "thumb", None)
        if thumb is None:
            continue
        icons[key(asset.kind, asset.name)] = _load(key(asset.kind, asset.name), Path(thumb))
    return icons


def icon(kind: str, name: str) -> int:
    """The icon id of an asset that is loaded, or 0 (nothing loaded, or a name that was never loaded)."""
    collection = _previews
    if collection is None or key(kind, name) not in collection:
        return 0
    return collection[key(kind, name)].icon_id


def collection():
    """The preview collection the pictures live in, or None when nothing is loaded."""
    return _previews


def clear() -> None:
    """Remove the preview collection and its pictures; safe when nothing was loaded."""
    global _previews
    if _previews is not None:
        bpy.utils.previews.remove(_previews)
        _previews = None


def register():
    pass  # the pickers load their pictures when they are shown


def unregister():
    clear()


def _load(name: str, thumb: Path) -> int:
    """Load one picture into the collection and return its icon id."""
    collection = _collection()
    if name in collection:
        return collection[name].icon_id
    try:
        preview = collection.load(name, str(thumb), "IMAGE")
    except (RuntimeError, KeyError) as error:
        raise PersonPreviewError(f"Cannot load the asset picture {thumb.name}: {error}") from error
    if preview.icon_id == 0 and not any(preview.image_size):
        raise PersonPreviewError(f"The asset picture is not a picture Blender can read: {thumb}")
    return preview.icon_id


def _collection():
    """The preview collection, made on first use (Blender keeps it until :func:`clear`)."""
    global _previews
    if _previews is None:
        _previews = bpy.utils.previews.new()
    return _previews
