# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Fit hair under helmets" (KIT-71): one button trims the hair for good so it fits under the helmets.

The panel gets a "Hair under helmets" box with one big button. The box says which helmet and mask pieces the trim
uses – the person's gear pieces of the ``helmet`` and ``mask_helmet`` slots, which ``core/hair_fit.py`` recognises
by their rigid weights on ``mixamorig:Head`` – or why the button is greyed out: no person, no hair, or no helmet
piece.

The click moves every hair vertex that sticks out of a piece's shell to a point inside **all** of them, so the hair
fits under the tightest helmet the person wears; a vertex that is already inside does not move. This is the
decision of 2026-12-13: the hair is trimmed for good, not hidden per helmet. The trim is part of the file, so it
is saved with it, and Ctrl+Z takes it back (the operator has ``UNDO``).
"""

from __future__ import annotations

import textwrap

import bpy

from ..core import hair_fit

NAME = "Fit hair under helmets"
SECTION = "Hair under helmets"
BL_IDNAME = "kittens.fit_hair_under_helmets"
HOW_TO = (
    "Click this button: every hair vertex that sticks out of the person's helmet and mask pieces is moved inside "
    "them, the tightest one included. Vertices that already fit stay where they are. The trim is saved with the "
    "file; Ctrl+Z takes it back."
)
TEXT_WIDTH = 42  # characters per line; the box is a narrow panel


def draw(layout) -> None:
    """Say which helmet/mask pieces the trim uses, or why there is nothing to trim."""
    found = hair_fit.find()
    icon = "NONE" if found.ready else "INFO"
    if found.ready:
        _labels(layout, "Uses: " + ", ".join(found.names), icon)
    else:
        _labels(layout, found.message, icon)


def _labels(layout, text: str, icon: str = "NONE") -> None:
    """Draw ``text`` as one label per wrapped line (one long label would be cut off in the panel)."""
    lines = textwrap.wrap(text, width=TEXT_WIDTH) or [text]
    for line in lines:
        layout.label(text=line, icon=icon)
        icon = "NONE"  # the icon marks the first line only


class KITTENS_OT_fit_hair_under_helmets(bpy.types.Operator):
    """Trim the person's hair so it fits under its helmet and mask pieces"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Move every hair vertex that sticks out of the helmet/mask pieces inside them"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        """Grey the button out when there is no person with both hair and a helmet/mask piece."""
        return hair_fit.find().ready

    def execute(self, context):
        found = hair_fit.find()
        if not found.ready:
            self.report({"WARNING"}, found.message)
            return {"CANCELLED"}
        try:
            result = hair_fit.fit()
        except hair_fit.HairFitError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, result.summary)
        return {"FINISHED"}


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_fit_hair_under_helmets,
    "how_to": HOW_TO,
    "draw": draw,
}
