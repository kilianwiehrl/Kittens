# SPDX-License-Identifier: GPL-2.0-or-later
"""Save the open model – the editable .blend source and the game's .glb (KIT-16).

Saving writes two files into the chosen folder: ``<name>.blend`` (the source the user keeps editing) and
``<name>.glb`` (what the game loads). The glTF export follows the profile: +Y up, metres (a profile in centimetres or
millimetres is converted back to its own units), visible objects only, modifiers applied, and markers (empties such as
``Muzzle`` and ``Grip``) kept as nodes. A model on the profile's protected list (St. Operators:
``tools/models/hand_edited.txt``) is refused unless "I edited this by hand" is ticked. A folder inside one of the
profile's ``model_folders`` under the game project is refused too: one click must never put a ``.blend`` next to the
game's models; saving into the game's own layout is KIT-34.

Poke-through marks (``core/clipping.py``, KIT-77) are taken off every mesh while the files are written and put back
afterwards: a ``.glb`` saved while a piece is marked carries no ``COLOR_n`` from the marks (KIT-85), and the open file
still shows them.

This module also holds the "Save model" operator, with that checkbox. The panel's Save box (``ui/panel.py``,
KIT-54) calls :func:`save_model` with its folder, name and checkbox.
"""

from __future__ import annotations

import fnmatch
import os
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import bpy

from . import clipping as clipping_module
from . import profiles as profiles_module
from . import settings as settings_module
from .open_model import UNIT_SCALES
from .profiles import Profile
from .settings import Settings

SAVE_MODEL_ID = "kittens.save_model"


class SaveError(Exception):
    """Saving failed; the message says what is wrong and names the file or profile."""


class ProtectedModelError(Exception):
    """The model is on the profile's protected list and "I edited this by hand" was not ticked."""


@dataclass
class SaveResult:
    """The files :func:`save_model` wrote."""

    blend_path: Path
    glb_path: Path


def is_protected(name: str, profile: Profile | None, settings: Settings | None) -> bool:
    """Return True when the model ``name`` (file name without extension) is on the profile's protected list.

    No protected list in the profile, no game project in the settings, or a missing list file means nothing is
    protected. The list holds one model name per line; blank lines and ``#`` comments are skipped, and names are
    compared case-insensitively (the game runs on Windows). A list that exists but cannot be read raises
    :class:`SaveError` instead of allowing an accidental overwrite.
    """
    if profile is None or settings is None or not profile.protected_list:
        return False
    game = settings.game_project_path
    if game is None:
        return False
    list_path = game / profile.protected_list
    if not list_path.exists():
        return False
    if not list_path.is_file():
        raise SaveError(f"Protected list is not a file: {list_path}")
    try:
        text = list_path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise SaveError(f"Cannot read protected list {list_path}: {error}") from error

    model = Path(str(name)).stem.casefold()
    for line in text.splitlines():
        entry = line.split("#", 1)[0].strip()
        if not entry:
            continue
        if Path(entry).stem.casefold() == model:
            return True
    return False


def save_model(
    target_dir: str | os.PathLike,
    name: str | None = None,
    *,
    hand_edited: bool = False,
    profile: Profile | None = None,
    settings: Settings | None = None,
) -> SaveResult:
    """Save the current scene as ``<target_dir>/<name>.blend`` and export ``<target_dir>/<name>.glb``.

    ``name`` defaults to the open file's name. A protected model (:func:`is_protected`) raises
    :class:`ProtectedModelError` unless ``hand_edited`` is True. A folder inside the game project's model folders
    raises :class:`SaveError` before anything is written: saving into the game's own layout is KIT-34. ``profile``
    and ``settings`` default to the active ones. The glTF export needs a +Y-up profile; other up axes are refused
    instead of writing a model lying on its side. The .blend is saved before the export, so the source survives an
    export error.
    """
    settings = _resolve_settings(settings)
    profile = _resolve_profile(profile, settings)
    unit_scale = _check_profile(profile)
    model_name = _model_name(name)
    if not hand_edited and is_protected(model_name, profile, settings):
        list_path = _protected_path(profile, settings)
        raise ProtectedModelError(
            f"{model_name} is on the protected list ({list_path}). "
            'Tick "I edited this by hand" to overwrite it.'
        )

    target = _target_dir(target_dir, profile, settings)
    blend_path = target / f"{model_name}.blend"
    glb_path = target / f"{model_name}.glb"
    with without_marks():
        _save_blend(blend_path)
        _export_glb(glb_path, unit_scale)
    return SaveResult(blend_path=blend_path, glb_path=glb_path)


def _resolve_settings(settings: Settings | None) -> Settings:
    if settings is not None:
        return settings
    try:
        return settings_module.load()
    except settings_module.SettingsError as error:
        raise SaveError(str(error)) from error


def _resolve_profile(profile: Profile | None, settings: Settings) -> Profile | None:
    """The profile to save with: the given one, else the game's own profile, else the built-in one."""
    if profile is not None:
        return profile
    try:
        return profiles_module.load_active(settings, required=False)
    except profiles_module.ProfileError as error:
        raise SaveError(str(error)) from error


def _check_profile(profile: Profile | None) -> float:
    """Check the profile's units/up axis and return the scale from game units to Blender units."""
    units = profile.units.upper() if profile is not None else "METERS"
    scale = UNIT_SCALES.get(units)
    if scale is None:
        owner = f"Profile '{profile.id}'" if profile is not None else "The profile"
        raise SaveError(f"{owner} uses unknown units '{units}'")
    up_axis = profile.up_axis if profile is not None else "+Y"
    if up_axis != "+Y":
        owner = f"Profile '{profile.id}'" if profile is not None else "The profile"
        raise SaveError(f"{owner} expects {up_axis} up; the glTF exporter only writes +Y up")
    return scale


def _model_name(name: str | None) -> str:
    if name is None or not str(name).strip():
        if not bpy.data.filepath:
            raise SaveError('The file has no name yet. Pass a name, or save the .blend under a name first.')
        name = Path(bpy.data.filepath).stem
    cleaned = str(name).strip()
    if (
        not cleaned
        or cleaned in (".", "..")
        or any(character in cleaned for character in ('/', '\\', ':', '*', '?', '"', '<', '>', '|'))
        or cleaned.endswith(".")
        or cleaned.lower().endswith((".blend", ".glb", ".gltf"))
    ):
        raise SaveError(f"'{cleaned}' is not a plain model name (no folder, extension or drive).")
    return cleaned


def _target_dir(
    target_dir: str | os.PathLike,
    profile: Profile | None = None,
    settings: Settings | None = None,
) -> Path:
    if not str(target_dir).strip():
        raise SaveError("Choose a folder to save the model in")
    target = Path(target_dir)
    game_folder = _game_model_folder(target, profile, settings)
    if game_folder:
        raise SaveError(
            f"This folder is inside the game's model folder '{game_folder}'. "
            "Choose a folder outside the game's model folders; saving into the game comes with KIT-34."
        )
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise SaveError(f"Cannot create the folder {target}: {error}") from error
    if not target.is_dir():
        raise SaveError(f"Not a folder: {target}")
    return target


def _game_model_folder(target: Path, profile: Profile | None, settings: Settings | None) -> str:
    """Return the game model folder that holds ``target`` (relative to the game project), or "".

    ``target`` lies inside a model folder when its first path parts below the game project match one of the
    profile's ``model_folders`` patterns (``*`` matches one folder name), so the model folder itself and every
    folder below it are refused. Paths are compared with :func:`os.path.normcase` because Windows accepts any
    casing. A folder outside the game project, or a game project without a profile, matches nothing.
    """
    game = settings.game_project_path if settings is not None else None
    if profile is None or game is None or not profile.model_folders:
        return ""
    parts = _relative_parts(target, game)
    if parts is None:
        return ""
    for pattern in profile.model_folders:
        wanted = Path(pattern).parts
        if len(parts) >= len(wanted) and all(
            fnmatch.fnmatchcase(given, os.path.normcase(expected)) for expected, given in zip(wanted, parts)
        ):
            return "/".join(parts[: len(wanted)])
    return ""


def _relative_parts(path: Path, root: Path) -> tuple[str, ...] | None:
    """Return ``path``'s parts below ``root`` (any casing on Windows), or None when it is outside."""
    try:
        resolved = Path(os.path.normcase(str(path.resolve())))
        base = Path(os.path.normcase(str(root.resolve())))
        return resolved.relative_to(base).parts
    except (OSError, ValueError):
        return None


@contextmanager
def without_marks():
    """Hide the poke-through marks while the block runs, then put them back on the open file.

    Every mesh's ``kittens_poke_through`` colour attribute (``core/clipping.py``) is saved and removed before the
    block starts, so a written file carries no mark colour. The attributes return in :func:`_restore_marks` even
    when the block fails. The user keeps seeing the marks, and the next save starts clean again.
    """
    saved = _hide_marks()
    try:
        yield
    finally:
        _restore_marks(saved)


def _hide_marks() -> list[tuple]:
    """Remove every mesh's poke-through marks; return what :func:`_restore_marks` needs to put them back."""
    saved = []
    for obj in bpy.data.objects:
        mesh = getattr(obj, "data", None)
        colours = getattr(mesh, "color_attributes", None)
        if colours is None:
            continue
        attribute = colours.get(clipping_module.ATTRIBUTE)
        if attribute is None:
            continue
        values = [0.0] * (len(attribute.data) * 4)
        attribute.data.foreach_get("color", values)
        saved.append(
            (
                mesh,
                attribute.name,
                attribute.domain,
                attribute.data_type,
                values,
                mesh.get(clipping_module.PREVIOUS_KEY, None),
            )
        )
        clipping_module.clear(obj)
    return saved


def _restore_marks(saved: list[tuple]) -> None:
    """Give every mesh its poke-through marks back, with the same colours and as the active colour."""
    for mesh, name, domain, data_type, values, previous in saved:
        colours = mesh.color_attributes
        attribute = colours.get(name)
        if attribute is not None and (attribute.domain != domain or attribute.data_type != data_type):
            colours.remove(attribute)
            attribute = None
        if attribute is None:
            attribute = colours.new(name, data_type, domain)
        attribute.data.foreach_set("color", values)
        colours.active_color = attribute
        if previous is not None:
            mesh[clipping_module.PREVIOUS_KEY] = previous
        mesh.update()


def _save_blend(path: Path) -> None:
    try:
        result = bpy.ops.wm.save_as_mainfile(filepath=str(path), check_existing=False)
    except RuntimeError as error:
        raise SaveError(f"Cannot save {path}: {error}") from error
    if "FINISHED" not in result or not path.is_file():
        raise SaveError(f"Blender did not write {path}")


def _export_glb(path: Path, unit_scale: float) -> None:
    """Export the visible scene and undo the temporary unit scaling.

    Blender always exports one Blender unit as one metre, so a profile whose units are centimetres or millimetres
    needs the inverse of the scaling :func:`open_model` applies on import. The scale is put on root objects only
    (children inherit it) and restored even when the exporter fails.
    """
    roots = []
    factor = 1.0 / unit_scale
    try:
        if factor != 1.0:
            for obj in bpy.context.scene.objects:
                if obj.parent is None:
                    roots.append((obj, obj.location.copy(), obj.scale.copy()))
                    obj.location = obj.location * factor
                    obj.scale = obj.scale * factor
            bpy.context.view_layer.update()
        try:
            result = bpy.ops.export_scene.gltf(
                filepath=str(path),
                export_format="GLB",
                use_active_scene=True,
                use_selection=False,
                use_visible=True,
                export_yup=True,
                export_apply=True,
            )
        except RuntimeError as error:
            raise SaveError(f"Cannot export {path}: {error}") from error
        if "FINISHED" not in result or not path.is_file():
            raise SaveError(f"Blender did not write {path}")
    finally:
        for obj, location, scale in roots:
            obj.location = location
            obj.scale = scale
        if roots:
            bpy.context.view_layer.update()


def _protected_path(profile: Profile | None, settings: Settings) -> str:
    if profile is None or not profile.protected_list:
        return "no protected list"
    game = settings.game_project_path
    return str(game / profile.protected_list) if game is not None else profile.protected_list


class KITTENS_OT_save_model(bpy.types.Operator):
    """Save the .blend source and export the .glb the game loads"""

    bl_idname = SAVE_MODEL_ID
    bl_label = "Save model"
    bl_description = "Save the editable .blend and export the .glb (markers stay nodes)"

    target_dir: bpy.props.StringProperty(name="Folder", subtype="DIR_PATH")
    name: bpy.props.StringProperty(name="Name", description="Model name, without .blend or .glb")
    hand_edited: bpy.props.BoolProperty(
        name="I edited this by hand",
        description="Allow overwriting a model on the profile's protected list",
        default=False,
        options={"SKIP_SAVE"},
    )

    def execute(self, context):
        try:
            result = save_model(self.target_dir, self.name or None, hand_edited=self.hand_edited)
        except (SaveError, ProtectedModelError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Saved {result.blend_path.name} and {result.glb_path.name}")
        return {"FINISHED"}


def register():
    bpy.utils.register_class(KITTENS_OT_save_model)


def unregister():
    bpy.utils.unregister_class(KITTENS_OT_save_model)
