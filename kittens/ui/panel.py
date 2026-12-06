# SPDX-License-Identifier: GPL-2.0-or-later
"""The Kittens side panel (KIT-13).

One panel in the 3D view's sidebar (tab "Kittens") with big buttons: the "Open Kittens workspace" button on top, then
one box per tool section the registry reports (``core/registry.py`` → ``sections()``), each tool as a big button with
its short how-to text underneath. A tool file only has to say which section it belongs to – the panel needs no change
for a new tool.
"""

from __future__ import annotations

import bpy

from ..core import registry

PANEL_CATEGORY = "Kittens"  # sidebar tab name
OPEN_WORKSPACE_ID = "kittens.open_workspace"
BUTTON_HEIGHT = 1.6


def draw_workspace_button(layout) -> None:
    """Draw the big button that opens the Kittens workspace."""
    column = layout.column(align=True)
    column.scale_y = BUTTON_HEIGHT
    column.operator(OPEN_WORKSPACE_ID, icon="WORKSPACE", text="Open Kittens workspace")


def draw_sections(layout, sections: dict) -> None:
    """Draw one box per section in ``sections`` (name -> list of ``registry.Tool``) into ``layout``.

    Each tool is a big button for its operator with its how-to text below.
    """
    for name, tools in sections.items():
        box = layout.box()
        box.label(text=name)
        for tool in tools:
            column = box.column(align=True)
            column.scale_y = BUTTON_HEIGHT
            column.operator(tool.operator.bl_idname, text=tool.name)
            box.label(text=tool.how_to)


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
        sections = registry.sections()
        if not sections:
            layout.label(text="No tools yet.", icon="INFO")
        draw_sections(layout, sections)


def register():
    bpy.utils.register_class(KITTENS_PT_main)


def unregister():
    bpy.utils.unregister_class(KITTENS_PT_main)
