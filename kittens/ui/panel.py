# SPDX-License-Identifier: GPL-2.0-or-later
"""The Kittens side panel (KIT-13, KIT-54, KIT-55, KIT-64).

One panel in the 3D view's sidebar (tab "Kittens") with big buttons: the "Open Kittens workspace" button, the
line that says which profile is active and where it came from (the game project or the built-in one), the
"Open model" box with the file browser button (KIT-55), the "Save model" box (folder, name, hand-edited checkbox,
save button and how-to), then one box per tool section the registry reports (``core/registry.py`` →
``sections()``), each tool as a big button with its short how-to text underneath, wrapped to the sidebar's width so
nothing is cut off. A tool file only has to say which section it belongs to – the panel needs no change for a new
tool.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import bpy

from ..core import open_model, profiles, registry, settings as settings_module
from ..core.save_model import ProtectedModelError, SaveError, save_model
from .browser_open import draw_open_selected_box
from .workspace import OPEN_WORKSPACE_ID, PANEL_CATEGORY

BUTTON_HEIGHT = 1.6
HOW_TO_WIDTH = 30  # characters per line when the sidebar width is unknown (tests, headless)
SKINNIEST_PANEL = 60  # narrower than this and the sidebar keeps the default text width
OPEN_BOX_TITLE = "Open model"
OPEN_HOW_TO = "Pick a .glb or .blend file. A model with an editable .blend source opens from that source."
SAVE_BOX_TITLE = "Save model"
SAVE_HOW_TO = (
    "The open file is saved under the new name and folder from then on. "
    "The .glb is written beside the .blend; putting it into the game comes with KIT-34."
)
SAVE_PANEL_ID = "kittens.save_model_from_panel"

__all__ = [
    "PANEL_CATEGORY",
    "OPEN_BOX_TITLE",
    "OPEN_HOW_TO",
    "KITTENS_PT_main",
    "KittensSaveSettings",
    "KITTENS_OT_save_model_from_panel",
    "SAVE_PANEL_ID",
    "draw_open_box",
    "draw_profile_line",
    "draw_save_box",
    "draw_sections",
    "draw_workspace_button",
    "draw_how_to",
    "draw_last_error",
    "reset_save_transients",
    "sync_save_fields",
    "load_panel_profile",
]


class KittensSaveSettings(bpy.types.PropertyGroup):
    """What the panel's Save model box remembers between redraws."""

    folder: bpy.props.StringProperty(
        name="Folder",
        description="Folder for the saved .blend and .glb",
        subtype="DIR_PATH",
    )
    name: bpy.props.StringProperty(name="Name", description="Model name, without .blend or .glb")
    hand_edited: bpy.props.BoolProperty(
        name="I edited this by hand",
        description="Allow overwriting a model on the profile's protected list",
        default=False,
    )
    source: bpy.props.StringProperty(name="Source")
    last_error: bpy.props.StringProperty(
        name="Last error", description="Why the last Save model attempt was refused"
    )


def _save_settings(context):
    context = context if context is not None else bpy.context
    return getattr(getattr(context, "scene", None), "kittens_save", None)


def _remembered_model(scene=None) -> str:
    scene = scene if scene is not None else getattr(bpy.context, "scene", None)
    return (scene.get(open_model.OPENED_MODEL_KEY, "") if scene is not None else "") or ""


def reset_save_transients(scene=None) -> None:
    """Drop the ticked override and the last refusal; neither may survive a file load."""
    scene = scene if scene is not None else getattr(bpy.context, "scene", None)
    settings = getattr(scene, "kittens_save", None)
    if settings is not None:
        settings.hand_edited = False
        settings.last_error = ""


def sync_save_fields(settings, scene=None) -> None:
    """Start the name from the open file, and the folder only from a saved ``.blend``.

    An imported GLB has no ``bpy.data.filepath``, and its own folder is usually one of the game's model folders:
    filling Folder from it would let one click on Save write a ``.blend`` into the game. So the name follows the
    opened model, while the folder follows ``bpy.data.filepath`` only and stays empty until the user picks one.
    Saving into the game's own layout is KIT-34.

    Blender 5.2 refuses writes to scene data during a panel draw, so this is called from the timer and right
    after a model is opened (:func:`_on_model_opened`); ``draw_save_box`` only reads the stored fields.
    """
    scene = scene if scene is not None else getattr(bpy.context, "scene", None)
    saved = bpy.data.filepath
    current = saved or _remembered_model(scene)
    if current == settings.source:
        return
    settings.source = current
    settings.last_error = ""  # a refusal belongs to the file it was made for
    if current:
        path = Path(current)
        settings.name = path.stem
        # Only a saved .blend fills the folder; a GLB's folder is the game's model folder.
        settings.folder = str(path.parent) if saved else ""
    else:
        settings.folder = ""
        settings.name = ""


_SYNC_INTERVAL = 0.25


def _timer_sync():
    """Keep the Save fields in step outside a panel draw; Blender calls this repeatedly."""
    scene = getattr(bpy.context, "scene", None)
    settings = getattr(scene, "kittens_save", None)
    if settings is not None:
        sync_save_fields(settings, scene)
    return _SYNC_INTERVAL


def _on_model_opened(scene) -> None:
    """Fill the Save fields from the file that was just opened, without waiting for the timer."""
    reset_save_transients(scene)
    settings = getattr(scene, "kittens_save", None)
    if settings is not None:
        sync_save_fields(settings, scene)


def _on_file_loaded(*_args) -> None:
    """Clear transient Save state when Blender loads a file (File > Open, opening a source)."""
    reset_save_transients()


def draw_open_box(layout) -> None:
    """Draw the big Open model button with its short how-to text."""
    box = layout.box()
    box.label(text=OPEN_BOX_TITLE)
    column = box.column(align=True)
    column.scale_y = BUTTON_HEIGHT
    column.operator(open_model.OPEN_MODEL_ID, icon="FILEBROWSER", text="Open model")
    draw_how_to(box, OPEN_HOW_TO)


def draw_save_box(layout, context=None) -> None:
    """Draw the Save model box: folder, name, hand-edited checkbox, big button and how-to."""
    box = layout.box()
    box.label(text=SAVE_BOX_TITLE)
    settings = _save_settings(context)
    if settings is not None:
        # Opening a model and the timer fill these fields; drawing must not write to the scene.
        box.prop(settings, "folder", text="Folder")
        box.prop(settings, "name", text="Name")
        box.prop(settings, "hand_edited", text="I edited this by hand")
    column = box.column(align=True)
    column.scale_y = BUTTON_HEIGHT
    column.operator(SAVE_PANEL_ID, text="Save model")
    if settings is not None and settings.last_error:
        error = box.column(align=True)
        error.alert = True
        draw_last_error(error, settings.last_error)
    draw_how_to(box, SAVE_HOW_TO)


class KITTENS_OT_save_model_from_panel(bpy.types.Operator):
    """Save the .blend source and export the .glb using the panel's fields"""

    bl_idname = SAVE_PANEL_ID
    bl_label = "Save model"
    bl_description = "Save the file from the panel's folder, name and hand-edited checkbox"

    def execute(self, context):
        settings = _save_settings(context)
        if settings is None:
            self.report({"ERROR"}, "The Save model fields are not available")
            return {"CANCELLED"}
        hand_edited = settings.hand_edited
        # Reset before writing the .blend, so the saved file cannot keep a ticked box.
        settings.hand_edited = False
        settings.last_error = ""
        if not settings.folder.strip():
            return self._refuse(settings, "Choose a folder to save the model in")
        if not settings.name.strip():
            return self._refuse(settings, "Enter a model name")
        try:
            result = save_model(settings.folder, settings.name, hand_edited=hand_edited)
        except (SaveError, ProtectedModelError) as error:
            return self._refuse(settings, str(error))
        self.report({"INFO"}, f"Saved {result.blend_path.name} and {result.glb_path.name}")
        return {"FINISHED"}

    def _refuse(self, settings, message: str):
        """Remember the refusal so the panel can show it, and report it to Blender."""
        settings.last_error = message
        self.report({"ERROR"}, message)
        return {"CANCELLED"}


def draw_workspace_button(layout) -> None:
    """Draw the big button that opens the Kittens workspace."""
    column = layout.column(align=True)
    column.scale_y = BUTTON_HEIGHT
    column.operator(OPEN_WORKSPACE_ID, icon="WORKSPACE", text="Open Kittens workspace")


def load_panel_profile(settings=None):
    """``(profile, problem)`` for the panel (KIT-64).

    ``(None, "")`` when the settings name no profile and the game ships none; ``(None, message)`` when the settings
    file or a profile cannot be read, so a typo in a game's ``kittens/profile.json`` is shown, not taken for "none".
    """
    try:
        settings = settings if settings is not None else settings_module.load()
        return profiles.load_active(settings, required=False), ""
    except (settings_module.SettingsError, profiles.ProfileError) as error:
        return None, str(error)


def draw_profile_line(layout, settings=None) -> None:
    """Say which profile is used and where it came from: the game project or the built-in one."""
    column = layout.column(align=True)
    profile, problem = load_panel_profile(settings)
    if problem:
        column.label(text="Profile: cannot be read", icon="ERROR")
        draw_how_to(column, problem)
        return
    if profile is None:
        column.label(text="Profile: none", icon="INFO")
        return
    # Two labels, so a narrow sidebar never clips the origin (the part that says where the profile came from).
    column.label(text=f"Profile: {profile.name}", icon="INFO")
    draw_how_to(column, f"({profile.origin})")
    if profile.hooks_skipped:
        draw_how_to(
            column,
            "Hook scripts of this game's profile were skipped. Allow them in the add-on preferences.",
        )


def how_to_width() -> int:
    """Characters that fit on one line of the side panel (about 7 px per character at the UI font size)."""
    width = getattr(getattr(bpy.context, "region", None), "width", 0) or 0
    if width <= SKINNIEST_PANEL:
        return HOW_TO_WIDTH
    return max(HOW_TO_WIDTH // 2, (width - 30) // 7)


def draw_how_to(layout, text: str, width: int | None = None) -> None:
    """Draw the how-to text as one label per wrapped line – a single label would be cut off with "…"."""
    lines = textwrap.wrap(text, width=width or how_to_width()) or [text]
    for line in lines:
        layout.label(text=line)


def draw_last_error(layout, message: str) -> None:
    """Draw a refusal under the Save button, wrapped and marked as an error."""
    lines = textwrap.wrap(message, width=how_to_width()) or [message]
    for index, line in enumerate(lines):
        layout.label(text=line, icon="ERROR" if index == 0 else "NONE")


def draw_sections(layout, sections: dict) -> None:
    """Draw one box per section in ``sections`` (name -> list of ``registry.Tool``) into ``layout``.

    Each tool is a big button for its operator with its how-to text below. A tool with its own controls
    (``Tool.draw``, e.g. the Gun list of the Fit in hands tool) draws them above the button.
    """
    for name, tools in sections.items():
        box = layout.box()
        box.label(text=name)
        for tool in tools:
            draw = getattr(tool, "draw", None)
            if callable(draw):
                draw(box)
            column = box.column(align=True)
            column.scale_y = BUTTON_HEIGHT
            column.operator(tool.operator.bl_idname, text=tool.name)
            draw_how_to(box, tool.how_to)


class KITTENS_PT_main(bpy.types.Panel):
    """The Kittens tab of the 3D view's sidebar."""

    bl_idname = "KITTENS_PT_main"
    bl_label = "Kittens"
    bl_description = "Make and change game models with the mouse"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = PANEL_CATEGORY

    def draw(self, context):
        layout = self.layout
        draw_workspace_button(layout)
        draw_profile_line(layout)
        draw_open_box(layout)
        draw_open_selected_box(layout, context)
        draw_save_box(layout, context)
        sections = registry.sections()
        if not sections:
            layout.label(text="No tools yet.", icon="INFO")
        draw_sections(layout, sections)


def register():
    bpy.utils.register_class(KittensSaveSettings)
    bpy.types.Scene.kittens_save = bpy.props.PointerProperty(type=KittensSaveSettings)
    bpy.utils.register_class(KITTENS_OT_save_model_from_panel)
    bpy.utils.register_class(KITTENS_PT_main)
    open_model.add_opened_callback(_on_model_opened)
    if _on_file_loaded not in bpy.app.handlers.load_post:
        bpy.app.handlers.persistent(_on_file_loaded)
        bpy.app.handlers.load_post.append(_on_file_loaded)
    if not bpy.app.background and not bpy.app.timers.is_registered(_timer_sync):
        bpy.app.timers.register(_timer_sync, first_interval=_SYNC_INTERVAL, persistent=True)


def unregister():
    open_model.remove_opened_callback(_on_model_opened)
    if _on_file_loaded in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_file_loaded)
    if bpy.app.timers.is_registered(_timer_sync):
        bpy.app.timers.unregister(_timer_sync)
    bpy.utils.unregister_class(KITTENS_PT_main)
    bpy.utils.unregister_class(KITTENS_OT_save_model_from_panel)
    if hasattr(bpy.types.Scene, "kittens_save"):
        del bpy.types.Scene.kittens_save
    bpy.utils.unregister_class(KittensSaveSettings)
