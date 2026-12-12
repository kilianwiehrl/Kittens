# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Size" (KIT-24): resize the open model on all axes, one axis, or to a real length.

The button opens a small window that shows the model's width, height and length in cm and offers three ways:

- **All axes**: a percentage for the whole model (150 % makes it half as big again);
- **One axis**: a percentage along X, Y or Z only;
- **Set length**: the real length in metres; the model keeps its proportions.

It shows the size after the change before anything happens. The work is done by ``core/resize.py``: the scale goes
into the mesh, markers move with it and the grip stays at the origin. Ctrl+Z undoes it.

For a gun (a model with the profile's muzzle marker) it also shows the length to set in the game's data, when the
profile names where the game keeps it (``item_length``), with a tick box to write it there. Without the tick the game
data is never changed.
"""

from __future__ import annotations

import bpy

from ..core import profiles as profiles_module
from ..core import resize as resize_module
from ..core import settings as settings_module

BL_IDNAME = "kittens.resize"
MODES = (
    ("UNIFORM", "All axes", "Scale the whole model by a percentage"),
    ("AXIS", "One axis", "Scale along X, Y or Z only"),
    ("LENGTH", "Set length", "Give the model a real length in metres; it keeps its proportions"),
)


def active_profile():
    """``(profile, settings, problem)`` for the open model; a missing or broken setup still lets the user resize."""
    try:
        settings = settings_module.load()
    except settings_module.SettingsError as error:
        return None, None, str(error)
    try:
        return profiles_module.load_active(settings, required=False), settings, ""
    except profiles_module.ProfileError as error:
        return None, settings, str(error)


def axis_labels(profile) -> list[tuple[str, str, str]]:
    """The X/Y/Z choices, each named by the size it changes (e.g. "X – length")."""
    length_axis, width_axis = resize_module.axis_roles(profile)
    roles = {length_axis: "length", width_axis: "width", resize_module.HEIGHT_AXIS: "height"}
    return [(letter, f"{letter} – {roles[index]}", f"Scale along {letter} only") for index, letter in enumerate("XYZ")]


class KITTENS_OT_resize(bpy.types.Operator):
    """Make the model bigger or smaller, on all axes, one axis, or to a real length"""

    bl_idname = BL_IDNAME
    bl_label = "Size"
    bl_description = "Resize the model: all axes, one axis, or set its real length in metres"
    bl_options = {"REGISTER", "UNDO"}

    mode: bpy.props.EnumProperty(name="How", items=MODES, default="UNIFORM")
    percent: bpy.props.FloatProperty(
        name="Scale", description="100 % keeps the size", default=100.0, min=0.1, max=100000.0, soft_min=1.0,
        soft_max=1000.0, precision=1, subtype="PERCENTAGE",
    )
    axis: bpy.props.EnumProperty(
        name="Axis",
        items=(("X", "X", "Scale along X only"), ("Y", "Y", "Scale along Y only"), ("Z", "Z", "Scale along Z only")),
        default="X",
    )
    length: bpy.props.FloatProperty(
        name="New length", description="The model's real length, end to end, in metres", default=1.0, min=0.0001,
        soft_max=100.0, precision=3, step=1, unit="LENGTH",
    )
    write_item: bpy.props.BoolProperty(
        name="Also write it into the game data",
        description="Change the gun's length in the game's data file too. Off: the game data is not touched",
        default=False,
    )

    def invoke(self, context, event):
        try:
            size = resize_module.model_size(active_profile()[0])
        except resize_module.ResizeError as error:
            self.report({"WARNING"}, str(error))
            return {"CANCELLED"}
        self.length = round(size.length, 4)
        self.write_item = False
        return context.window_manager.invoke_props_dialog(self, width=460, confirm_text="Resize")

    def draw(self, context):
        layout = self.layout
        profile, settings, problem = active_profile()
        try:
            size = resize_module.model_size(profile)
        except resize_module.ResizeError as error:
            layout.label(text=str(error), icon="ERROR")
            return
        layout.label(text=f"Now: {size.text()}")
        layout.row().prop(self, "mode", expand=True)
        if self.mode == "UNIFORM":
            layout.prop(self, "percent")
        elif self.mode == "AXIS":
            row = layout.row()
            for value, label, _ in axis_labels(profile):
                row.prop_enum(self, "axis", value, text=label)
            layout.prop(self, "percent")
        else:
            layout.prop(self, "length")
        try:
            factors = self._factors(profile)
        except resize_module.ResizeError as error:
            layout.label(text=str(error), icon="ERROR")
            return
        after = size.scaled(factors)
        layout.label(text=f"After: {after.text()}")
        if problem:
            layout.label(text=f"Profile not loaded ({problem}); length runs along X.", icon="INFO")
        if resize_module.muzzle_marker(profile) is not None:
            self._draw_gun(layout, profile, settings, after.length)

    def _draw_gun(self, layout, profile, settings, new_length: float):
        box = layout.box()
        metres = resize_module.metres_text(new_length)
        try:
            target = resize_module.item_length(profile, settings)
        except resize_module.ResizeError as error:
            box.label(text=f"Gun: set its length in the game's data to {metres} m.")
            box.label(text=str(error), icon="INFO")
            return
        if target is None:
            box.label(text=f"Gun: set its length in the game's data to {metres} m.")
            return
        if target.current is None:
            box.label(text=f"Gun: set its length in {target.file_name} to {metres} m.")
            box.label(text=target.problem, icon="INFO")
            return
        now = resize_module.metres_text(target.current)
        box.label(text=f"Gun: {target.file_name}, {target.item_id} → {target.key}")
        box.label(text=f"Now {now} m, set it to {metres} m.")
        box.prop(self, "write_item")

    def execute(self, context):
        profile, settings, _problem = active_profile()
        try:
            factors = self._factors(profile)
            resize_module.scale_model(factors)
            size = resize_module.model_size(profile)
        except resize_module.ResizeError as error:
            self.report({"WARNING"}, str(error))
            return {"CANCELLED"}
        message = f"New size: {size.text()}."
        if resize_module.muzzle_marker(profile) is not None:
            message += " " + self._gun_message(profile, settings, size.length)
        self.report({"INFO"}, message)
        return {"FINISHED"}

    def _factors(self, profile):
        if self.mode == "UNIFORM":
            return resize_module.uniform_factors(self.percent)
        if self.mode == "AXIS":
            return resize_module.axis_factors(self.axis, self.percent)
        return resize_module.length_factors(self.length, profile)

    def _gun_message(self, profile, settings, new_length: float) -> str:
        metres = resize_module.metres_text(new_length)
        try:
            target = resize_module.item_length(profile, settings)
        except resize_module.ResizeError as error:
            return f"Set the gun's length in the game's data to {metres} m ({error})."
        if target is None or target.current is None:
            return f"Set the gun's length in the game's data to {metres} m."
        if not self.write_item:
            return f"Set {target.key} of {target.item_id} in {target.file_name} to {metres} m (not written)."
        try:
            written = resize_module.write_item_length(target, new_length)
        except resize_module.ResizeError as error:
            self.report({"WARNING"}, str(error))
            return f"The game data was not changed: set it to {metres} m by hand."
        return f"Wrote {written} m into {target.file_name}. Now save the model."


TOOL = {
    "name": "Size",
    "section": "Resize",
    "operator": KITTENS_OT_resize,
    "how_to": "Click Size: see the size in cm, then scale by %, one axis, or set the length in m. Ctrl+Z undoes it.",
}
