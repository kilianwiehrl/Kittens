# SPDX-License-Identifier: GPL-2.0-or-later
"""The Kittens workspace and the button that opens it (KIT-13).

A beginner-friendly workspace: one big 3D view with the Kittens side panel (``ui/panel.py``) open on its "Kittens"
tab and room for the model browser (epic 2) – no other editors. The operator ``kittens.open_workspace`` creates the
workspace when it is missing and switches to it otherwise; it is reachable from the button at the top of the panel and
from Window -> Kittens workspace.

Blender can only make a workspace by duplicating one, so the new workspace starts as a copy of the current one and
then loses every editor except its biggest 3D view. The side panel's tab is chosen through the UI region
(:func:`select_panel_category`); that property is read-only without an interface, so ``--background`` runs keep the
copied tab and the tests drive the helper with fake regions instead.
"""

from __future__ import annotations

import functools

import bpy

WORKSPACE_NAME = "Kittens"
PANEL_CATEGORY = "Kittens"  # the side panel's tab, see ui/panel.py
VIEW_3D = "VIEW_3D"
UI_REGION = "UI"
OPEN_WORKSPACE_ID = "kittens.open_workspace"

_menu = getattr(bpy.types, "TOPBAR_MT_window", None)  # the Window menu
_menu_appended = False


class WorkspaceError(Exception):
    """The Kittens workspace could not be created; the message says what Blender refused to do."""


def find_workspace(name: str = WORKSPACE_NAME):
    """Return the Kittens workspace, or None when it does not exist yet."""
    return bpy.data.workspaces.get(name)


def areas_to_close(areas) -> list:
    """Return the areas to close so only the biggest 3D view of a screen survives.

    Without a 3D view the biggest area is kept too – the caller turns it into a 3D view.
    """
    areas = list(areas)
    if not areas:
        return []
    views = [area for area in areas if area.type == VIEW_3D]
    keep = max(views or areas, key=lambda area: area.width * area.height)
    return [area for area in areas if area is not keep]


def select_panel_category(area, category: str = PANEL_CATEGORY) -> bool:
    """Switch ``area``'s side panel to the ``category`` tab; False when Blender does not allow it here.

    ``Region.active_panel_category`` is writable in the real interface but read-only in ``--background``, so the write
    is guarded instead of failing the operator.
    """
    for region in area.regions:
        if region.type != UI_REGION or not hasattr(region, "active_panel_category"):
            continue
        try:
            region.active_panel_category = category
        except AttributeError:
            return False
        return region.active_panel_category == category
    return False


def ensure_workspace(context):
    """Create the Kittens workspace if it does not exist, switch to it and return it."""
    workspace = find_workspace()
    if workspace is None:
        workspace = _create_workspace()
    _show_panel(workspace)
    _activate(context, workspace)
    # The switch only happens on the next update, and the tab does not stick on a screen that is not shown yet.
    schedule_panel_refresh(workspace)
    return workspace


def schedule_panel_refresh(workspace) -> bool:
    """Show the side panel once more after the window really shows ``workspace``; False without an interface.

    Setting ``window.workspace`` takes effect on the next update, so a tab set in the same turn is lost: the first
    click used to land on "Item" while a second click (workspace already on screen) worked. A one-shot timer after
    the update fixes that.
    """
    if bpy.app.background:
        return False
    bpy.app.timers.register(functools.partial(_refresh_panel, workspace), first_interval=0.1)
    return True


def _refresh_panel(workspace):
    """Timer callback: apply the panel once, then stop (a timer returning None runs once)."""
    _show_panel(workspace)
    return None


def _create_workspace():
    before = {workspace.name for workspace in bpy.data.workspaces}
    try:
        bpy.ops.workspace.duplicate()
    except RuntimeError as error:
        raise WorkspaceError(f"Cannot create the Kittens workspace: {error}") from error
    workspace = next((item for item in bpy.data.workspaces if item.name not in before), None)
    if workspace is None:
        raise WorkspaceError("Cannot create the Kittens workspace: Blender made no copy")
    workspace.name = WORKSPACE_NAME
    for screen in workspace.screens:
        _make_single_view(screen)
    return workspace


def _make_single_view(screen) -> None:
    """Leave one 3D view in ``screen``; closing the other editors needs the interface, so it is UI-only."""
    areas = list(screen.areas)
    if not areas:
        return
    if not any(area.type == VIEW_3D for area in areas):
        max(areas, key=lambda area: area.width * area.height).type = VIEW_3D
        return
    if bpy.app.background:
        return
    # One close per pass, and never more passes than there are editors: a close that is cancelled or does not
    # remove its area would otherwise loop forever and freeze Blender.
    for _attempt in range(len(areas)):
        areas = list(screen.areas)
        if len(areas) <= 1:
            return
        closable = areas_to_close(areas)
        if not closable:
            return
        try:
            with bpy.context.temp_override(window=bpy.context.window, screen=screen, area=closable[0]):
                result = bpy.ops.screen.area_close()
        except (RuntimeError, TypeError):
            return
        if "FINISHED" not in result or len(screen.areas) >= len(areas):
            return  # nothing was closed; stop instead of asking again


def _show_panel(workspace) -> None:
    """Show the side panel and switch it to the Kittens tab in every 3D view of the workspace."""
    for screen in workspace.screens:
        for area in screen.areas:
            if area.type == VIEW_3D:
                area.spaces.active.show_region_ui = True
                select_panel_category(area)


def _activate(context, workspace) -> None:
    window = getattr(context, "window", None)
    if window is not None and window.workspace != workspace:
        window.workspace = workspace


def draw_menu(self, context) -> None:
    """The Window -> Kittens workspace entry."""
    self.layout.operator(OPEN_WORKSPACE_ID, text="Kittens workspace")


class KITTENS_OT_open_workspace(bpy.types.Operator):
    """Create the Kittens workspace or switch to it"""

    bl_idname = OPEN_WORKSPACE_ID
    bl_label = "Open Kittens workspace"
    bl_description = "Show one 3D view with the Kittens side panel"

    def execute(self, context):
        try:
            ensure_workspace(context)
        except WorkspaceError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


def register():
    global _menu_appended
    bpy.utils.register_class(KITTENS_OT_open_workspace)
    if _menu is not None:
        try:
            _menu.remove(draw_menu)  # after a module reload the old entry would double up
        except (ValueError, TypeError):
            pass
        _menu.append(draw_menu)
        _menu_appended = True


def unregister():
    global _menu_appended
    if _menu_appended and _menu is not None:
        try:
            _menu.remove(draw_menu)
        except (ValueError, TypeError):
            pass
        _menu_appended = False
    bpy.utils.unregister_class(KITTENS_OT_open_workspace)
