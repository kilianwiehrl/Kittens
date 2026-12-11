# SPDX-License-Identifier: GPL-2.0-or-later
"""Open a project model – its editable ``.blend`` source when the profile names one (KIT-15).

Opening prefers the model's editable ``.blend`` source found by the profile's ``source_rules`` (St. Operators:
``tools/models/blend/{name}.blend``); otherwise the ``.glb`` is imported into an empty scene with the profile's
units. The glTF reader handles the profile's ``up_axis`` (glTF is +Y up); a profile that asks for another up axis is
refused instead of importing a model lying on its side.

A model without a source of its own can name the base model it belongs to (``base_rules``): the check compares
an animation clip with that base's source, while opening the clip keeps opening the clip.

A profile's model folder patterns (``game/modules/*/models/*``) are read in order: the first ``*`` is the module, the
second the kind – the kind is what a source rule's ``kinds`` list matches. Paths in a profile are relative to the game
project from the local settings; without a game project there is no source to find.

The module also holds the **Open model** operator (KIT-55). It takes its file from Blender's file browser
(``ImportHelper``), shows only ``.glb`` and ``.blend`` files and starts in the game project's model folder. The
Kittens panel's button and F3 both reach the same ``invoke``; whatever the browser returns runs the plain
:func:`open_model` above, unchanged. Blender hands over the open folder, not a file, when the browser's button is
used with no file picked: the operator then reports "Pick a .glb or .blend file" instead of letting that folder
read as a missing model (KIT-60).

Both paths load a file without its interface (``load_ui=False``): opening a model must not replace the Kittens
workspace with the start-up file's or the source's own layout. The opened path is remembered on the scene so the
Save model panel can start from it even when a GLB was imported into an unsaved file, and the panel is told at once
(``add_opened_callback``) so its Save fields show the new file before the operator returns. That record is only a
fallback for an unsaved GLB: it is never updated or cleared afterwards, so it can outlive its meaning inside a saved
``.blend``. ``bpy.data.filepath`` always wins, and it alone fills the Save folder.
"""

from __future__ import annotations

import os
from pathlib import Path

import bpy
from bpy_extras.io_utils import ImportHelper

from . import profiles as profiles_module
from . import settings as settings_module
from .profiles import Profile
from .settings import Settings

OPEN_MODEL_ID = "kittens.open_model"
OPENED_MODEL_KEY = "kittens_opened_model"
MODEL_FILTER = "*.glb;*.blend"  # what the file browser shows
MODEL_SUFFIXES = (".glb", ".gltf", ".blend")  # what open_model() can open
PICK_HINT = "Pick a .glb or .blend file"  # the browser returns its folder when no file was picked
UNIT_SCALES = {"METERS": 1.0, "CENTIMETERS": 0.01, "MILLIMETERS": 0.001}

# The UI registers here (``add_opened_callback``) instead of this module importing it: the panel's Save fields
# must show the file that was just opened before the operator returns, not one timer tick later.
_opened_callbacks: list = []


class OpenModelError(Exception):
    """The model could not be opened; the message says what is missing or unsupported."""


def model_parts(model_path: str | os.PathLike, profile: Profile, game_root: Path | None = None) -> dict[str, str]:
    """Return ``{"name", "module", "kind"}`` of the model, read from the profile's model folder patterns."""
    model = Path(model_path)
    relative = model
    if game_root is not None:
        try:
            relative = model.relative_to(game_root)
        except ValueError:
            relative = model
    parts = {"name": model.stem, "module": "", "kind": ""}
    for pattern in profile.model_folders:
        matched = _match_folder(relative.parent, pattern)
        if matched:
            parts["module"] = matched.get(0, "")
            parts["kind"] = matched.get(1, "")
            break
    return parts


def find_source(model_path: str | os.PathLike, profile: Profile, settings: Settings) -> Path | None:
    """Return the editable ``.blend`` source of the model at ``model_path`` by the profile's source rules.

    Returns None when the profile names no source or the file does not exist.
    """
    model = Path(model_path)
    game = settings.game_project_path if settings is not None else None
    if game is None or not profile.source_rules:
        return None
    parts = model_parts(model, profile, game)
    for rule in profile.source_rules:
        kinds = rule.get("kinds") or []
        if kinds and parts["kind"] not in kinds:
            continue
        pattern = rule.get("folder", "")
        if not pattern:
            continue
        candidate = game / _fill(pattern, parts)
        if candidate.is_file():
            return candidate
    return None


def find_base(model_path: str | os.PathLike, profile: Profile, settings: Settings) -> Path | None:
    """Return the source of the base model this one is a clip of (the profile's ``base_rules``), or None.

    An animation clip is exported from its base model: St. Operators' monster clips carry the armature and one
    action but no mesh of their own, so ``source_rules`` finds no ``.blend`` for them. ``base_rules`` say how such
    a name is made - ``giant_scorpion_aim`` is ``giant_scorpion`` plus the suffix ``_aim`` - and this returns the
    base model's source, which the check compares the clip with. The first rule whose kind and suffix match and
    whose base source exists wins, so profile order decides. The modeler itself keeps opening the clip's own
    file: only the check needs the base.
    """
    model = Path(model_path)
    game = settings.game_project_path if settings is not None else None
    if game is None or not profile.base_rules:
        return None
    parts = model_parts(model, profile, game)
    name = parts["name"]
    for rule in profile.base_rules:
        kinds = rule.get("kinds") or []
        if kinds and parts["kind"] not in kinds:
            continue
        for suffix in rule.get("suffixes") or []:
            if not name.endswith(suffix) or len(name) == len(suffix):
                continue
            base = name[: -len(suffix)]
            found = find_source(model.parent / f"{base}{model.suffix}", profile, settings)
            if found is not None:
                return found
    return None


def open_model(
    path: str | os.PathLike,
    profile: Profile | None = None,
    settings: Settings | None = None,
) -> Path:
    """Open the model at ``path`` (a ``.glb`` or ``.blend``) and return the file that was actually opened.

    A ``.glb`` with a source (:func:`find_source`) opens the ``.blend``; without one the ``.glb`` is imported with
    the profile's units/axes. ``profile`` and ``settings`` default to the active ones from the local settings.
    """
    settings = settings if settings is not None else settings_module.load()
    profile = profile if profile is not None else _active_profile(settings)
    model = Path(path)
    if not model.is_file():
        raise OpenModelError(f"Model not found: {model}")
    suffix = model.suffix.lower()
    if suffix == ".blend":
        _open_blend(model)
        _remember_opened(model)
        return model
    if suffix not in (".glb", ".gltf"):
        raise OpenModelError(f"Not a model file (.glb, .gltf or .blend): {model}")
    source = find_source(model, profile, settings) if profile is not None else None
    if source is not None:
        _open_blend(source)
        _remember_opened(source)
        return source
    _import_glb(model, profile)
    _remember_opened(model)
    return model


def start_folder(settings: Settings | None = None) -> str:
    """Return the folder the Open model browser starts in (with a trailing separator), or "".

    The first folder of the profile's ``model_folders`` that exists under the game project, cut before the pattern's
    first ``*``: St. Operators' ``game/modules/*/models/*`` starts in ``game/modules``. The game project itself is
    the fallback when none of those folders exists. No profile, no game project, or a settings file that cannot be
    read gives "" – Blender then keeps its last folder, and the operator reports the real problem once a model is
    picked.
    """
    try:
        settings = settings if settings is not None else settings_module.load()
        profile = _active_profile(settings)
    except (settings_module.SettingsError, OpenModelError):
        return ""
    game = settings.game_project_path
    if profile is None or game is None or not profile.model_folders:
        return ""
    for pattern in profile.model_folders:
        folder = game / _fixed_prefix(pattern)
        if folder.is_dir():
            return str(folder) + os.sep
    return str(game) + os.sep if game.is_dir() else ""


def add_opened_callback(callback) -> None:
    """Call ``callback(scene)`` right after a model was opened (the panel fills its Save fields this way)."""
    if callback not in _opened_callbacks:
        _opened_callbacks.append(callback)


def remove_opened_callback(callback) -> None:
    """Stop calling ``callback`` after an open; safe when it was never added."""
    if callback in _opened_callbacks:
        _opened_callbacks.remove(callback)


def _remember_opened(path: Path) -> None:
    """Remember the opened path and tell the listeners; an imported GLB has no ``bpy.data.filepath``.

    The record is a fallback for an unsaved GLB only: it is neither updated nor cleared when the file is saved, so it
    can stay behind in a saved ``.blend`` with a stale path. The panel lets ``bpy.data.filepath`` win and fills its
    folder only from a saved ``.blend``, never from this record. Calling the listeners here (not only from the panel
    timer) means the fields are filled as soon as the open operator returns.
    """
    scene = getattr(bpy.context, "scene", None)
    if scene is None:
        return
    scene[OPENED_MODEL_KEY] = str(path)
    for callback in tuple(_opened_callbacks):
        callback(scene)


def _active_profile(settings: Settings):
    """The active profile (the game project's own first), or None when there is none to load.

    No profile id and no game profile is not an error here: a plain ``.glb`` still opens in metres and +Y up. A
    broken profile does raise, so a game's own profile is never skipped silently.
    """
    if settings is None:
        return None
    game = settings.game_project_path
    has_game_profile = game is not None and (game / profiles_module.GAME_PROFILE).is_file()
    if not settings.profile and not has_game_profile:
        return None
    try:
        return profiles_module.load_active(settings)
    except profiles_module.ProfileError as error:
        raise OpenModelError(str(error)) from error


def _fixed_prefix(pattern: str) -> Path:
    """The pattern's folders before its first ``*``: ``game/modules/*/models/*`` -> ``game/modules``.

    Only ``*`` is a wildcard, the same as in :func:`_match_folder`, so both read a profile pattern the same way.
    """
    parts = []
    for part in Path(pattern).parts:
        if "*" in part:
            break
        parts.append(part)
    return Path(*parts) if parts else Path()


def _fill(pattern: str, parts: dict[str, str]) -> str:
    text = pattern
    for key, value in parts.items():
        text = text.replace("{" + key + "}", value)
    return text


def _match_folder(folder: Path, pattern: str) -> dict[int, str]:
    """Match ``folder`` against a profile pattern and return the ``*`` captures in order (0, 1, …)."""
    wanted = Path(pattern).parts
    actual = folder.parts
    if len(actual) < len(wanted):
        return {}
    captures: dict[int, str] = {}
    for expected, given in zip(wanted, actual[-len(wanted):]):
        if expected == "*":
            captures[len(captures)] = given
        elif expected != given:
            return {}
    return captures


def _open_blend(path: Path) -> None:
    # load_ui=False: the source file's own saved layout must not replace the Kittens workspace.
    result = bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
    if "FINISHED" not in result:
        raise OpenModelError(f"Blender could not open {path}")


def _import_glb(path: Path, profile: Profile | None) -> None:
    up_axis = profile.up_axis if profile is not None else "+Y"
    if up_axis != "+Y":
        owner = f"Profile '{profile.id}'" if profile is not None else "The profile"
        raise OpenModelError(f"{owner} expects {up_axis} up; the glTF reader only handles +Y up")
    units = profile.units if profile is not None else "METERS"
    scale = UNIT_SCALES.get(units.upper())
    if scale is None:
        raise OpenModelError(f"Unknown units '{units}'")
    _fresh_file()
    # After read_homefile inside an operator the context has no window, so the glTF reader's armature step
    # (bpy.context.object) fails; give it the window and a 3D view of the kept interface.
    with bpy.context.temp_override(**_view_context()):
        result = bpy.ops.import_scene.gltf(filepath=str(path))
    if "FINISHED" not in result:
        raise OpenModelError(f"Blender could not import {path}")
    if scale != 1.0:
        # Only root objects: a child (Muzzle, Grip, …) inherits its parent's transform, so scaling it too would
        # shrink it twice; root locations must shrink with the model or the parts drift away from it.
        for obj in bpy.context.scene.objects:
            if obj.parent is None:
                obj.location = [value * scale for value in obj.location]
                obj.scale = [value * scale for value in obj.scale]
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.context.view_layer.update()


def _view_context(manager=None) -> dict:
    """Window, screen, area and region of the first 3D view; just the window without one; empty without a window."""
    manager = manager if manager is not None else bpy.context.window_manager
    for window in getattr(manager, "windows", []):
        screen = window.screen
        for area in screen.areas if screen else []:
            if area.type == "VIEW_3D":
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                return {"window": window, "screen": screen, "area": area, "region": region}
    windows = list(getattr(manager, "windows", []))
    return {"window": windows[0], "screen": windows[0].screen} if windows else {}


def _fresh_file() -> None:
    """Start from an empty, unsaved file, keeping the interface as it is.

    Importing into the current file would keep its path, so Ctrl+S would overwrite the previously opened model (and
    the old objects/meshes would stay behind as orphans). ``load_ui=False`` matters: without it Blender also loads
    the start-up file's interface and the Kittens workspace disappears under the user.
    """
    bpy.ops.wm.read_homefile(use_empty=True, load_ui=False)


class KITTENS_OT_open_model(bpy.types.Operator, ImportHelper):
    """Open a project model (its .blend source when there is one)"""

    bl_idname = OPEN_MODEL_ID
    bl_label = "Open model"
    bl_description = "Open a model of the game project in this file"

    filter_glob: bpy.props.StringProperty(name="Model files", default=MODEL_FILTER, options={"HIDDEN"})

    def invoke(self, context, event):
        """Ask for the file to open: the panel's Open model button and F3 both come here.

        A path the operator already carries stays (Blender shows its folder with that file selected); otherwise the
        browser starts in :func:`start_folder`. ``execute`` runs only after a file was picked, so cancelling changes
        nothing.
        """
        if not self.filepath:
            self.filepath = start_folder()
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        picked = Path(self.filepath)
        if picked.is_dir() or picked.suffix.lower() not in MODEL_SUFFIXES:
            # The Open button returns the open folder when nothing was picked; that is not a missing model.
            self.report({"ERROR"}, PICK_HINT)
            return {"CANCELLED"}
        try:
            opened = open_model(self.filepath)
        except (OpenModelError, settings_module.SettingsError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Opened {opened.name}")
        return {"FINISHED"}


def register():
    bpy.utils.register_class(KITTENS_OT_open_model)


def unregister():
    bpy.utils.unregister_class(KITTENS_OT_open_model)
