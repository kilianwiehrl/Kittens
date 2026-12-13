# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Save person into game" (KIT-74): one button writes the changed person where the game finds it.

The panel's **Person** box saves what the Head, Hair, facial hair and skin tools changed, through the profile's
``person_save`` hook (``kittens/core/hooks.py``):

1. the person is the one :func:`kittens.core.people.find_person` finds in the open file; its **model name** is the
   name of the model Kittens opened (Open model, the Asset Browser), else of the open ``.blend``;
2. its **choices** – head, hair, beard (facial hair), skin and eyebrows – are read from the person
   (``kittens_person_choices`` on the body, else the assets it wears), so the game's rebuild can put them on again;
3. **it asks first**: the button asks the hook which files it would write and shows them in a small window;
   cancelling writes nothing;
4. a **copy** of the open file goes into a temp folder (``save_as_mainfile(copy=True)``), so changes that are not
   saved yet are in it and the open file stays as it is; the copy goes to the hook with ``save=True``, and the hook
   writes the files and says which.

A profile without the hook (the shipped ``example``) says so with the core's own message, and nothing is written.
"""

from __future__ import annotations

import re
import tempfile
import textwrap
from pathlib import Path

import bpy

from ..core import hooks as hooks_module
from ..core import open_model as open_model_module
from ..core import people as people_module
from ..core import profiles as profiles_module
from ..core import settings as settings_module

NAME = "Save person into game"
SECTION = "Person"
BL_IDNAME = "kittens.person_save"
HOOK = "person_save"
PERSON_COPY = "person_save.blend"  # the copy the hook exports, in the temp folder
DIALOG_WIDTH = 620  # pixels; wide enough for a game path on one line
LINE_WIDTH = 76  # characters per line of the confirming window
HOW_TO = (
    "Change the person's head, hair, beard or skin, then click: Kittens asks first, then writes the person's "
    "source, its model and its choices into the game, so a rebuild keeps them."
)


class PersonSaveError(Exception):
    """The person cannot be saved; the message says what is missing or wrong."""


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


def person_name(scene=None) -> str:
    """The person's model name: the model Kittens opened, else the open ``.blend``; "" when the file has none."""
    scene = scene if scene is not None else bpy.context.scene
    opened = scene.get(open_model_module.OPENED_MODEL_KEY) if scene is not None else None
    for path in (opened, bpy.data.filepath):
        if path:
            return Path(str(path)).stem
    return ""


def person_choices(person) -> dict[str, str | None]:
    """The person's choices of every kind (head, hair, beard, skin, eyebrow): a name, or None for none."""
    return {kind: person.current(kind) or None for kind in people_module.CHOICE_KINDS}


def current_person(scene=None):
    """Return ``(person, name)`` for the open file, or raise :class:`PersonSaveError` saying what is missing."""
    person, message = people_module.find_person()
    if person is None:
        raise PersonSaveError(message or "No person in this file.")
    name = person_name(scene)
    if not name:
        raise PersonSaveError("Kittens needs the person's model name: open the person with Open model, or save it.")
    if not re.match(r"^[A-Za-z0-9_-]+$", name):
        raise PersonSaveError(f"'{name}' is no model name the game can use (letters, digits, '_' and '-').")
    return person, name


def plan(profile, settings, scene=None) -> list[str]:
    """The lines of the confirming window: the person, and every file the hook would write.

    Asks the hook without ``save`` (it writes nothing then). Raises :class:`PersonSaveError` with the hook's own
    message when the profile cannot save a person.
    """
    person, name = current_person(scene)
    choices = person_choices(person)
    result = hooks_module.person_save(profile, None, settings=settings, save=False, name=name, choices=choices)
    if not result.ok:
        raise PersonSaveError(result.message)
    game = getattr(settings, "game_project_path", None)
    lines = [f"Save the person '{name}' into the game?", "Kittens writes these files in the game project:"]
    lines += [f"- {_relative(path, game)}" for path in result.outputs]
    chosen = ", ".join(f"{kind} {value}" for kind, value in choices.items() if value) or "nothing chosen yet"
    lines.append(f"Choices kept for the rebuild: {chosen}.")
    return lines


def _relative(path, game) -> str:
    """``path`` below the game project, with forward slashes; the whole path when it is outside."""
    try:
        return Path(path).resolve().relative_to(Path(game).resolve()).as_posix()
    except (OSError, TypeError, ValueError):
        return Path(path).as_posix()


def save_person_copy(out_dir) -> Path:
    """Write the open file, unsaved changes included, as a ``.blend`` copy into ``out_dir`` and return its path.

    ``copy=True`` leaves the open file as it is (its name, its saved state); the copy is what the hook exports.
    """
    copy = Path(out_dir) / PERSON_COPY
    copy.parent.mkdir(parents=True, exist_ok=True)
    try:
        result = bpy.ops.wm.save_as_mainfile(filepath=str(copy), copy=True, compress=True)
    except RuntimeError as error:
        raise PersonSaveError(f"Cannot write the person copy {copy}: {error}") from error
    if "FINISHED" not in (result or {}) or not copy.is_file():
        raise PersonSaveError(f"Blender cannot write the person copy {copy}.")
    return copy


def save_person(profile, settings, *, scene=None, out_dir=None):
    """Save the open file's person into the game through the profile's ``person_save`` hook; return its result.

    Raises :class:`PersonSaveError` with the hook's own message when the profile cannot save a person or the hook
    fails; then nothing in the game changed. ``out_dir`` is the temp folder for the copy (a new one when None).
    """
    person, name = current_person(scene)
    if not hooks_module.supported(profile, HOOK):
        # Ask the core for its message, so a profile without the hook says why in the core's own words.
        raise PersonSaveError(hooks_module.person_save(profile, None, settings=settings).message)
    out = Path(out_dir) if out_dir is not None else Path(tempfile.mkdtemp(prefix="kittens_person_save_"))
    out.mkdir(parents=True, exist_ok=True)
    copy = save_person_copy(out)
    result = hooks_module.person_save(
        profile, copy, settings=settings, save=True, out_dir=out, name=name, choices=person_choices(person)
    )
    if not result.ok:
        raise PersonSaveError(result.message)
    return result


def draw_confirm(layout, lines) -> None:
    """Draw the confirming window: what is saved, and every file the save writes."""
    if not lines:
        layout.label(text="Kittens cannot read this person.", icon="ERROR")
        return
    for index, line in enumerate(lines):
        icon = "QUESTION" if index == 0 else "NONE"
        for wrapped in textwrap.wrap(line, width=LINE_WIDTH) or [line]:
            layout.label(text=wrapped, icon=icon)
            icon = "NONE"


class KITTENS_OT_person_save(bpy.types.Operator):
    """Save the person into the game"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Ask, then write the person's source, model and choices into the game"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        """Ask first: a window names every file the save writes; cancelling writes nothing."""
        profile, settings, problem = active_setup()
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}
        try:
            self._lines = plan(profile, settings, context.scene)
        except PersonSaveError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=DIALOG_WIDTH)

    def draw(self, context):
        draw_confirm(self.layout, getattr(self, "_lines", None))

    def execute(self, context):
        """The OK of the confirming window (and a call from a script): save the person and report what was written."""
        profile, settings, problem = active_setup()
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}
        try:
            result = save_person(profile, settings, scene=context.scene)
        except PersonSaveError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, f"{result.message}. Open the game in Godot once so it imports the new model.")
        return {"FINISHED"}


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_person_save,
    "how_to": HOW_TO,
}


def register():
    pass  # the operator is registered by the registry


def unregister():
    pass
