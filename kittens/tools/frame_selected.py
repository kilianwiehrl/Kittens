# SPDX-License-Identifier: GPL-2.0-or-later
"""Example tool "Frame selected" (KIT-14).

The smallest complete tool: an operator plus the module-level ``TOOL`` description the registry
(``core/registry.py``) looks for. Adding it to the panel needed no change anywhere else – it is the proof that tools
are plug-ins.

The button zooms the 3D view to the selected part, the same as View -> Frame Selected. It uses the context's own 3D
view when it is clicked in the sidebar, finds another 3D view of the screen when it is run from the search menu of
another editor (and in ``--background``), and reports what to do when nothing is selected or no 3D view is open.
"""

from __future__ import annotations

import bpy

BL_IDNAME = "kittens.frame_selected"
VIEW_3D = "VIEW_3D"
WINDOW = "WINDOW"


def find_view(context):
    """Return ``(area, region)`` of the 3D view to frame in, or ``(None, None)`` when there is none.

    The context's own 3D view comes first (a click in the sidebar); then every 3D view of the window's screen, so
    the button also works from the search menu of another editor and in ``--background``. ``view_selected`` needs
    the view's WINDOW region, not just the area.
    """
    area = getattr(context, "area", None)
    candidates = [area] if area is not None and area.type == VIEW_3D else []
    window = getattr(context, "window", None)
    screen = getattr(window, "screen", None) or getattr(context, "screen", None)
    for candidate in getattr(screen, "areas", ()) if screen is not None else ():
        if candidate.type == VIEW_3D and candidate not in candidates:
            candidates.append(candidate)
    for candidate in candidates:
        region = _window_region(candidate)
        if region is not None:
            return candidate, region
    return None, None


def _window_region(area):
    """The area's main region (type ``WINDOW``) – the one a 3D view operator such as ``view_selected`` poll needs."""
    for region in getattr(area, "regions", ()):
        if region.type == WINDOW:
            return region
    return None


class KITTENS_OT_frame_selected(bpy.types.Operator):
    """Zoom the 3D view to the selected part"""

    bl_idname = BL_IDNAME
    bl_label = "Frame selected"
    bl_description = "Zoom the view to the selected part so you see it up close"

    def execute(self, context):
        if not context.selected_objects:
            self.report({"WARNING"}, "Select a part first: click it in the 3D view, then click Frame selected.")
            return {"CANCELLED"}
        area, region = find_view(context)
        if area is None:
            self.report({"WARNING"}, "Frame selected needs an open 3D view. Open one and click again.")
            return {"CANCELLED"}
        try:
            with context.temp_override(area=area, region=region):
                result = bpy.ops.view3d.view_selected(use_all_regions=False)
        except RuntimeError as error:
            self.report({"WARNING"}, f"Cannot frame the view: {error}")
            return {"CANCELLED"}
        return result or {"FINISHED"}


TOOL = {
    "name": "Frame selected",
    "section": "View",
    "operator": KITTENS_OT_frame_selected,
    "how_to": "Click a part in the 3D view, then this button: the view zooms to it.",
}
