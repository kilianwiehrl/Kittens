# SPDX-License-Identifier: GPL-2.0-or-later
"""The Kittens workspace and the button that opens it (KIT-13).

A beginner-friendly workspace: one big 3D view with the Kittens side panel open (``ui/panel.py``) and room for the
model browser (epic 2) – no other editors. The operator ``kittens.open_workspace`` creates the workspace when it is
missing and switches to it otherwise; it is reachable from the button at the top of the panel and from
Window -> Kittens workspace.

Blender can only make a workspace by duplicating one, so the new workspace starts as a copy of the current one and
then loses every editor except its largest 3D view. Closing editors needs the interface
(``bpy.ops.screen.area_close`` hangs in ``--background``), so headless runs keep the copied layout and the tests check
:func:`areas_to_close` – which editors would go – instead of clicking them away.
"""

from __future__ import annotations

import bpy

WORKSPACE_NAME = "Kittens"
VIEW_3D = "VIEW_3D"
OPEN_WORKSPACE_ID = "kittens.open_workspace"

_menu = getattr(bpy.types, "TOPBAR_MT_workspace_menu", None)  # Window -> workspace menu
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


def ensure_workspace(context):
    """Create the Kittens workspace if it does not exist, switch to it and return it."""
    workspace = find_workspace()
    if workspace is None:
        workspace = _create_workspace()
    _open_sidebar(workspace)
    _activate(context, workspace)
    return workspace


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
    while len(screen.areas) > 1:
        for area in areas_to_close(screen.areas):
            try:
                with bpy.context.temp_override(window=bpy.context.window, screen=screen, area=area):
                    bpy.ops.screen.area_close()
            except (RuntimeError, TypeError):
                return
            break  # one at a time: closing an area lays out the screen again


def _open_sidebar(workspace) -> None:
    """Show the side panel (its "Kittens" tab) in every 3D view of the workspace."""
    for screen in workspace.screens:
        for area in screen.areas:
            if area.type == VIEW_3D:
                area.spaces.active.show_region_ui = True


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
