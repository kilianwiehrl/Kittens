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


class FakeRegion:
    """A UI region whose tab Blender lets us set."""

    type = "UI"
    alignment = "RIGHT"

    def __init__(self):
        self.active_panel_category = "UNSUPPORTED"


class LockedRegion:
    """A UI region as ``--background`` reports it: reading works, writing raises."""

    type = "UI"
    alignment = "RIGHT"

    @property
    def active_panel_category(self):
        return "Item"


def _area(kind, regions=(), width=800, height=600):
    return types.SimpleNamespace(type=kind, width=width, height=height, regions=list(regions))


def _tool(name, idname, how_to):
    return types.SimpleNamespace(name=name, how_to=how_to, operator=types.SimpleNamespace(bl_idname=idname))


def labels(record):
    return [item[1] for item in record if item[0] == "label"]


def test_panel_draws_one_box_per_section_with_big_buttons_and_how_to():
    sections = {
        "Open and save": [_tool("Open model", "kittens.open_model", "Pick a model.")],
        "View": [
            _tool("Frame selected", "kittens.frame_selected", "Zoom to it."),
            _tool("Look from front", "kittens.look_front", "Front view."),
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
    assert labels(record) == ["Open and save", "Pick a model.", "View", "Zoom to it.", "Front view."], record


def test_panel_needs_no_boxes_for_no_sections():
    record = []
    panel.draw_sections(FakeLayout(record), {})
    assert [item for item in record if item[0] == "box"] == []


def test_panel_has_the_open_workspace_button():
    record = []
    panel.draw_workspace_button(FakeLayout(record))
    assert ("operator", "kittens.open_workspace", "Open Kittens workspace") in record, record


def test_long_how_to_text_wraps_instead_of_being_cut_off():
    text = "Select the part you want to change, then click the button: the view zooms to it."
    record = []
    panel.draw_how_to(FakeLayout(record), text, width=30)
    lines = labels(record)
    assert len(lines) > 1, f"a one-line label would be cut off: {lines}"
    assert all(len(line) <= 30 for line in lines), lines
    assert " ".join(lines) == text, lines


def test_menu_entry_opens_the_workspace():
    record = []
    workspace.draw_menu(types.SimpleNamespace(layout=FakeLayout(record)), None)
    assert ("operator", "kittens.open_workspace", "Kittens workspace") in record, record


def test_areas_to_close_keeps_the_biggest_3d_view():
    small_view, big_view = _area("VIEW_3D", width=200, height=200), _area("VIEW_3D", width=900, height=800)
    properties, outliner = _area("PROPERTIES", width=300, height=900), _area("OUTLINER", width=300, height=200)
    closers = workspace.areas_to_close([small_view, properties, big_view, outliner])
    assert [id(item) for item in closers] == [id(small_view), id(properties), id(outliner)]
    assert workspace.areas_to_close([big_view]) == []


def test_sidebar_switches_to_the_kittens_tab():
    region = FakeRegion()
    assert workspace.select_panel_category(_area("VIEW_3D", [region])) is True
    assert region.active_panel_category == workspace.PANEL_CATEGORY
    assert workspace.select_panel_category(_area("VIEW_3D", [LockedRegion()])) is False, "read-only must not raise"
    assert workspace.select_panel_category(_area("PROPERTIES")) is False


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


def test_workspace_asks_for_the_kittens_tab():
    kittens = helpers.kittens()
    kittens.register()
    asked = []
    real = workspace.select_panel_category
    workspace.select_panel_category = lambda area, category=workspace.PANEL_CATEGORY: asked.append(category) or True
    try:
        workspace.ensure_workspace(bpy.context)
        assert asked and set(asked) == {workspace.PANEL_CATEGORY}, asked
    finally:
        workspace.select_panel_category = real
        kittens.unregister()


def test_workspace_refreshes_the_panel_after_the_switch():
    kittens = helpers.kittens()
    kittens.register()
    refreshed = []
    real = workspace.schedule_panel_refresh
    workspace.schedule_panel_refresh = lambda chosen: refreshed.append(chosen) or True
    try:
        chosen = workspace.ensure_workspace(bpy.context)
        assert refreshed == [chosen], refreshed
    finally:
        workspace.schedule_panel_refresh = real
        kittens.unregister()


def test_panel_refresh_needs_an_interface():
    if not bpy.app.background:
        helpers.skip("checks the headless case")
    assert workspace.schedule_panel_refresh(None) is False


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
