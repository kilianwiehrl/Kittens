# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-13: the Kittens workspace is created once and opened, and the panel draws the registry's sections."""

import importlib
import sys
import types
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

panel = importlib.import_module("kittens.ui.panel")
workspace = importlib.import_module("kittens.ui.workspace")


class FakeLayout:
    """Records what the panel code draws – no Blender interface needed."""

    def __init__(self, record):
        self.record = record
        self.scale_y = 1.0

    def box(self):
        self.record.append(("box",))
        return FakeLayout(self.record)

    def column(self, align=False):
        self.record.append(("column",))
        return FakeLayout(self.record)

    def label(self, text="", **options):
        self.record.append(("label", text))

    def operator(self, idname, text="", **options):
        self.record.append(("operator", idname, text))
        return None


def _tool(name, idname, how_to):
    return types.SimpleNamespace(name=name, how_to=how_to, operator=types.SimpleNamespace(bl_idname=idname))


def test_panel_draws_one_box_per_section_with_big_buttons_and_how_to():
    sections = {
        "Open and save": [_tool("Open model", "kittens.open_model", "Pick a model, click here.")],
        "View": [
            _tool("Frame selected", "kittens.frame_selected", "Zooms to what you selected."),
            _tool("Look from front", "kittens.look_front", "Front view in one click."),
        ],
    }
    record = []
    panel.draw_sections(FakeLayout(record), sections)
    assert record.count(("box",)) == 2, record
    operators = [item for item in record if item[0] == "operator"]
    assert [item[1] for item in operators] == [
        "kittens.open_model",
        "kittens.frame_selected",
        "kittens.look_front",
    ], operators
    labels = [item[1] for item in record if item[0] == "label"]
    assert labels == [
        "Open and save",
        "Pick a model, click here.",
        "View",
        "Zooms to what you selected.",
        "Front view in one click.",
    ], labels


def test_panel_needs_no_boxes_for_no_sections():
    record = []
    panel.draw_sections(FakeLayout(record), {})
    assert [item for item in record if item[0] == "box"] == []


def test_panel_has_the_open_workspace_button():
    record = []
    panel.draw_workspace_button(FakeLayout(record))
    assert ("operator", "kittens.open_workspace", "Open Kittens workspace") in record, record


def test_menu_entry_opens_the_workspace():
    record = []
    workspace.draw_menu(types.SimpleNamespace(layout=FakeLayout(record)), None)
    assert ("operator", "kittens.open_workspace", "Kittens workspace") in record, record


def test_areas_to_close_keeps_the_biggest_3d_view():
    def area(kind, width, height):
        return types.SimpleNamespace(type=kind, width=width, height=height)

    small_view, big_view = area("VIEW_3D", 200, 200), area("VIEW_3D", 900, 800)
    properties, outliner = area("PROPERTIES", 300, 900), area("OUTLINER", 300, 200)
    closers = workspace.areas_to_close([small_view, properties, big_view, outliner])
    assert [id(item) for item in closers] == [id(small_view), id(properties), id(outliner)]
    assert [id(item) for item in workspace.areas_to_close([big_view])] == []


def test_operator_creates_the_workspace_with_a_3d_view_and_sidebar():
    kittens = helpers.kittens()
    kittens.register()
    try:
        assert workspace.find_workspace() is None, "a fresh Blender should not have a Kittens workspace"
        result = bpy.ops.kittens.open_workspace()
        assert result == {"FINISHED"}, result
        created = workspace.find_workspace()
        assert created is not None and created.name == workspace.WORKSPACE_NAME
        assert created.screens, "the workspace has no screen"
        views = [
            area.spaces.active
            for screen in created.screens
            for area in screen.areas
            if area.type == workspace.VIEW_3D
        ]
        assert views, "the workspace has no 3D view"
        assert all(space.show_region_ui for space in views), "the side panel must be shown"
    finally:
        kittens.unregister()


def test_second_call_switches_instead_of_creating_another():
    kittens = helpers.kittens()
    kittens.register()
    try:
        first = workspace.ensure_workspace(bpy.context)
        context = types.SimpleNamespace(window=types.SimpleNamespace(workspace=None))
        second = workspace.ensure_workspace(context)
        assert second == first, "a second call must reuse the workspace"
        assert context.window.workspace == first, "the window must switch to the workspace"
        copies = [item for item in bpy.data.workspaces if item.name.startswith(workspace.WORKSPACE_NAME)]
        assert len(copies) == 1, f"only one Kittens workspace: {[item.name for item in copies]}"
    finally:
        kittens.unregister()


if __name__ == "__main__":
    helpers.run(globals())
