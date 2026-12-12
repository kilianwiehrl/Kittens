# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-24: the Size tool measures the model, scales it on all axes, one axis or to a length, and applies it.

Markers move with the model, the grip stays at the origin, the saved .glb has the new size, and a gun's length in
the game's data changes only when the tick box is on (a temp copy of a commented data file, never the real game).
"""

import codecs
import importlib
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

resize = importlib.import_module("kittens.core.resize")
resize_tool = importlib.import_module("kittens.tools.resize")
registry = importlib.import_module("kittens.core.registry")
profiles_module = importlib.import_module("kittens.core.profiles")
settings_module = importlib.import_module("kittens.core.settings")
save_model_module = importlib.import_module("kittens.core.save_model")
open_model_module = importlib.import_module("kittens.core.open_model")

TOLERANCE = 1e-4
DATA_FILE = "data/weapons.json"
DATA_TEXT = """{
  // Test weapons. ALL numbers are placeholders.
  "weapons": [
    { "id": "claws", "look": { "length": 0.3 } }, // a natural weapon
    { "id": "pistol_test", "ammo": "9mm", "look": { "model": "models/weapons/pistol_test.glb", "length": 0.2, /* end to end */ "icon": "x.png" },
      "fireModes": [ { "id": "single", "look": { "length": 9 } } ] },
  ],
}
"""


def _profile(**overrides):
    values = {
        "id": "test_game",
        "name": "Test Game",
        "root": helpers.temp_dir(),
        "model_folders": ["game/models/*"],
        "markers": {"muzzle": "Muzzle", "grip": "Grip"},
        "extra": {"item_length": {"file": DATA_FILE, "id": "{name}", "key": "look.length"}},
    }
    values.update(overrides)
    return profiles_module.Profile(**values)


def _gun():
    """A 20 cm gun: body along +X, a turned sight on top (child), Grip at the origin, Muzzle at the front (child)."""
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0.06, 0, 0))
    body = bpy.context.object
    body.name = "Body"
    body.scale = (0.2, 0.03, 0.1)
    bpy.ops.object.transform_apply(scale=True)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0.08, 0, 0.06), rotation=(0, 0, math.radians(90)))
    sight = bpy.context.object
    sight.name = "Sight"
    sight.scale = (0.04, 0.01, 0.02)
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0, 0, 0))
    grip = bpy.context.object
    grip.name = "Grip"
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0.16, 0, 0.02))
    muzzle = bpy.context.object
    muzzle.name = "Muzzle"
    muzzle.empty_display_size = 0.05
    bpy.context.view_layer.update()
    for child in (sight, muzzle):
        world = child.matrix_world.copy()
        child.parent = body
        child.matrix_world = world
    bpy.context.view_layer.update()
    return body, sight, grip, muzzle


def _world_points(obj):
    return [obj.matrix_world @ vertex.co for vertex in obj.data.vertices]


def _snapshot():
    """World vertices of every mesh, world positions of every empty, and every object's rotation and scale."""
    bpy.context.view_layer.update()
    shot = {}
    for obj in bpy.context.scene.objects:
        rotation, scale = obj.matrix_world.to_quaternion(), obj.matrix_world.to_scale()
        points = _world_points(obj) if obj.type == "MESH" else [obj.matrix_world.translation.copy()]
        shot[obj.name] = (points, rotation, scale)
    return shot


def _close(a, b, tolerance=TOLERANCE):
    return all(abs(x - y) <= tolerance for x, y in zip(a, b))


def _assert_scaled(before, factors):
    """Every point moved to factors * point (about the origin); rotation and scale of every object are unchanged."""
    after = _snapshot()
    stretch = Matrix.Diagonal(factors)
    for name, (points, rotation, scale) in before.items():
        new_points, new_rotation, new_scale = after[name]
        for old, new in zip(points, new_points):
            assert _close(new, stretch @ old), f"{name}: {tuple(new)} should be {tuple(stretch @ old)}"
        assert rotation.rotation_difference(new_rotation).angle < 1e-4, f"{name} turned"
        assert _close(scale, new_scale), f"{name}: the scale must go into the mesh, not stay on it: {tuple(new_scale)}"


def _game(text=DATA_TEXT):
    root = helpers.temp_dir() / f"game_{len(list(helpers.temp_dir().glob('game_*')))}"
    (root / DATA_FILE).parent.mkdir(parents=True, exist_ok=True)
    (root / DATA_FILE).write_text(text, encoding="utf-8", newline="\n")
    return root


def _settings(game):
    return settings_module.Settings(game_project=str(game))


def test_size_is_a_tool_plug_in_with_a_how_to_text():
    tools, problems = registry.discover()
    assert not [p for p in problems if p.startswith("resize.py")], problems
    size = next(tool for tool in tools if tool.module == "resize")
    assert size.name == "Size" and size.section == "Resize", size
    assert size.operator.bl_idname == "kittens.resize"
    assert "cm" in size.how_to and "%" in size.how_to and "length" in size.how_to, size.how_to


def test_the_size_is_shown_in_centimetres_with_length_along_the_forward_axis():
    _gun()
    size = resize.model_size(_profile())
    assert abs(size.length - 0.20) <= TOLERANCE, size  # X: -0.04 .. 0.16
    assert abs(size.width - 0.04) <= TOLERANCE, size  # Y: the turned sight is 4 cm across, wider than the body
    assert abs(size.height - 0.12) <= TOLERANCE, size  # Z: -0.05 .. 0.07 (the sight sticks out on top)
    assert size.text() == "width 4.0 cm · height 12.0 cm · length 20.0 cm", size.text()
    turned = resize.model_size(_profile(forward_axis="-Y"))
    assert abs(turned.length - 0.04) <= TOLERANCE and abs(turned.width - 0.20) <= TOLERANCE, turned


def test_all_axes_scale_is_applied_and_markers_move_with_it():
    body, _sight, grip, muzzle = _gun()
    before = _snapshot()
    factors = resize.scale_uniform(150)
    assert factors == (1.5, 1.5, 1.5)
    _assert_scaled(before, factors)
    assert _close(grip.matrix_world.translation, (0, 0, 0)), "the grip must stay at the origin"
    assert _close(muzzle.matrix_world.translation, (0.24, 0, 0.03)), muzzle.matrix_world.translation
    assert abs(muzzle.empty_display_size - 0.05) <= TOLERANCE, "markers move, they are not made bigger"
    assert muzzle.parent == body
    assert abs(resize.model_size(_profile()).length - 0.30) <= TOLERANCE


def test_one_axis_scale_changes_only_that_axis():
    _gun()
    before = resize.model_size(_profile())
    snapshot = _snapshot()
    factors = resize.scale_axis("X", 50)
    assert factors == (0.5, 1.0, 1.0)
    _assert_scaled(snapshot, factors)  # also the turned sight: its world points, not its local axes
    after = resize.model_size(_profile())
    assert abs(after.length - before.length * 0.5) <= TOLERANCE, after
    assert abs(after.width - before.width) <= TOLERANCE and abs(after.height - before.height) <= TOLERANCE, after
    snapshot = _snapshot()
    resize.scale_axis(2, 200)
    _assert_scaled(snapshot, (1, 1, 2))


def test_set_length_keeps_the_proportions():
    _gun()
    before = resize.model_size(_profile())
    factors = resize.set_length(0.5, _profile())
    assert _close(factors, (2.5, 2.5, 2.5)), factors
    after = resize.model_size(_profile())
    assert abs(after.length - 0.5) <= TOLERANCE, after
    assert abs(after.height - before.height * 2.5) <= TOLERANCE, after


def test_the_saved_glb_has_the_new_length():
    _gun()
    profile = _profile(extra={})
    resize.set_length(0.25, profile)
    target = helpers.temp_dir() / "saved"
    result = save_model_module.save_model(target, "pistol_test", profile=profile, settings=_settings(""))
    bpy.ops.wm.read_homefile(use_empty=True)
    open_model_module.open_model(result.glb_path, profile, _settings(""))
    size = resize.model_size(profile)
    assert abs(size.length - 0.25) <= TOLERANCE, size
    muzzle = bpy.data.objects["Muzzle"]
    assert _close(muzzle.matrix_world.translation, (0.2, 0, 0.025)), muzzle.matrix_world.translation
    grip = bpy.data.objects["Grip"]
    assert _close(grip.matrix_world.translation, (0, 0, 0)), grip.matrix_world.translation
    body = bpy.data.objects["Body"]
    assert _close(body.matrix_world.to_scale(), (1, 1, 1)), "the scale was applied, the node has none left"


def test_the_gun_length_in_the_game_data_changes_only_when_ticked():
    _gun()
    game = _game()
    bpy.context.scene[resize.OPENED_MODEL_KEY] = str(game / "game" / "models" / "weapons" / "pistol_test.glb")
    profile, settings = _profile(), _settings(game)
    target = resize.item_length(profile, settings)
    assert target is not None and target.current == 0.2 and target.item_id == "pistol_test", target
    assert resize.muzzle_marker(profile) is not None, "a model with the muzzle marker is a gun"

    with _active(profile, settings):
        assert bpy.ops.kittens.resize(mode="LENGTH", length=0.25, write_item=False) == {"FINISHED"}
        assert (game / DATA_FILE).read_text(encoding="utf-8") == DATA_TEXT, "without the tick nothing is written"
        assert abs(resize.model_size(profile).length - 0.25) <= TOLERANCE

        assert bpy.ops.kittens.resize(mode="UNIFORM", percent=120, write_item=True) == {"FINISHED"}
    expected = DATA_TEXT.replace('"length": 0.2,', '"length": 0.3,')
    assert (game / DATA_FILE).read_text(encoding="utf-8") == expected, "only that one number may change"
    assert resize.item_length(profile, settings).current == 0.3


def test_the_game_data_entry_is_checked():
    _gun()
    game = _game()
    settings = _settings(game)
    assert resize.item_length(_profile(extra={}), settings) is None, "no item_length: the tool only shows the length"
    for bad in ({"file": "C:/path/to/w.json"}, {"file": "/path/to/w.json"}, {"file": "../w.json"}, {"file": ""}, "w.json"):
        try:
            resize.item_length(_profile(extra={"item_length": bad}), settings, "pistol_test")
        except resize.ResizeError as error:
            assert "item_length" in str(error), error
        else:
            raise AssertionError(f"accepted a bad item_length: {bad}")
    missing = resize.item_length(_profile(), settings, "pistol_nope")
    assert missing.current is None and missing.problem == "pistol_nope is not in weapons.json.", missing
    no_key = resize.item_length(_profile(extra={"item_length": {"file": DATA_FILE, "key": "look.width"}}), settings,
                                "pistol_test")
    assert no_key.current is None and no_key.problem == "pistol_test has no look.width.", no_key
    doubled = _game(DATA_TEXT.replace('"id": "claws"', '"id": "pistol_test"'))
    twice = resize.item_length(_profile(), _settings(doubled), "pistol_test")
    assert twice.current is None and "2 times" in twice.problem, twice
    text = _game(DATA_TEXT.replace('"length": 0.2,', '"length": "long",'))
    wrong = resize.item_length(_profile(), _settings(text), "pistol_test")
    assert wrong.current is None and "not a number" in wrong.problem, wrong
    try:
        resize.item_length(_profile(), _settings(""), "pistol_test")
    except resize.ResizeError as error:
        assert "game_project" in str(error), error
    else:
        raise AssertionError("an item_length without a game project must say so")


def test_a_byte_order_mark_and_windows_line_endings_survive_the_write():
    game = _game()
    raw = codecs.BOM_UTF8 + DATA_TEXT.replace("\n", "\r\n").encode("utf-8")
    (game / DATA_FILE).write_bytes(raw)
    target = resize.item_length(_profile(), _settings(game), "pistol_test")
    assert resize.write_item_length(target, 0.21649) == "0.216"
    assert (game / DATA_FILE).read_bytes() == raw.replace(b'"length": 0.2,', b'"length": 0.216,')
    assert not list((game / "data").glob("*.kittens-tmp")), "the temp file must be gone"


def test_the_real_game_data_is_read_without_writing():
    """St. Operators' own weapons.json (read-only): the shipped profile finds a gun's length in it."""
    settings = helpers.settings()
    game = settings.game_project_path
    profile = profiles_module.load("st_operators")
    data = game / profile.extra["item_length"]["file"] if game else None
    if data is None or not data.is_file():
        helpers.skip("no St. Operators game project in modeler.local.json")
    before = data.stat().st_mtime_ns
    target = resize.item_length(profile, settings, "pistol_45")
    assert target.current is not None and 0.1 < target.current < 1.0, target
    assert data.stat().st_mtime_ns == before


def test_a_rig_scales_on_all_axes_with_its_keys_and_refuses_one_axis():
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 0.5))
    bpy.ops.object.armature_add(location=(0, 0, 0))
    rig = bpy.context.object
    bpy.ops.object.mode_set(mode="POSE")
    bone = rig.pose.bones[0]
    bone.location = (0, 0.4, 0)
    bone.keyframe_insert("location", frame=1)
    bpy.ops.object.mode_set(mode="OBJECT")
    try:
        resize.scale_axis("Z", 200)
    except resize.ResizeError as error:
        assert "all axes" in str(error), error
    else:
        raise AssertionError("a rig must refuse a one-axis scale")
    head = rig.data.bones[0].tail_local.copy()
    resize.scale_uniform(200)
    assert _close(rig.data.bones[0].tail_local, head * 2), rig.data.bones[0].tail_local
    curve = resize._location_curves([rig])[1]
    assert abs(curve.keyframe_points[0].co.y - 0.8) <= TOLERANCE, curve.keyframe_points[0].co


def test_shared_mesh_data_is_scaled_once_per_object():
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(1, 0, 0))
    first = bpy.context.object
    second = bpy.data.objects.new("Copy", first.data)
    bpy.context.scene.collection.objects.link(second)
    second.location = (-1, 0, 0)
    bpy.context.view_layer.update()
    before = _snapshot()
    resize.scale_uniform(200)
    _assert_scaled(before, (2, 2, 2))


def test_wrong_values_and_edit_mode_are_refused():
    _gun()
    for call in (lambda: resize.scale_uniform(0), lambda: resize.scale_axis("W", 50), lambda: resize.set_length(-1)):
        try:
            call()
        except resize.ResizeError:
            pass
        else:
            raise AssertionError("a wrong value must be refused")
    bpy.context.view_layer.objects.active = bpy.data.objects["Body"]
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        resize.scale_uniform(150)
    except resize.ResizeError as error:
        assert "Object Mode" in str(error), error
    else:
        raise AssertionError("edit mode must be refused")
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.wm.read_homefile(use_empty=True)
    try:
        resize.model_size()
    except resize.ResizeError as error:
        assert "Open a model" in str(error), error
    else:
        raise AssertionError("an empty scene has no size")


class _Layout:
    """Records what a draw call shows: labels as text, properties as ``prop:<name>``."""

    def __init__(self, lines):
        self.lines = lines

    def label(self, text="", icon="NONE"):
        self.lines.append(text)

    def prop(self, owner, name, **kwargs):
        self.lines.append(f"prop:{name}")

    def prop_enum(self, owner, name, value, text=""):
        self.lines.append(f"enum:{text}")

    def row(self, **kwargs):
        return self

    box = row


def _dialog(profile, settings, **values):
    """The lines the Size window shows for these settings (draw() run on a stand-in for the operator)."""
    lines = []
    operator = type("Stand-in", (), {})()
    operator.layout = _Layout(lines)
    for key, value in {"mode": "UNIFORM", "percent": 100.0, "axis": "X", "length": 1.0, **values}.items():
        setattr(operator, key, value)
    cls = resize_tool.KITTENS_OT_resize
    operator._factors = lambda p: cls._factors(operator, p)
    operator._draw_gun = lambda *args: cls._draw_gun(operator, *args)
    original = resize_tool.active_profile
    resize_tool.active_profile = lambda: (profile, settings, "")
    try:
        cls.draw(operator, bpy.context)
    finally:
        resize_tool.active_profile = original
    return lines


def test_the_window_shows_the_size_before_and_after_and_the_gun_length():
    _gun()
    game = _game()
    bpy.context.scene[resize.OPENED_MODEL_KEY] = str(game / "pistol_test.glb")
    lines = _dialog(_profile(), _settings(game), mode="LENGTH", length=0.3)
    assert lines[0] == "Now: width 4.0 cm · height 12.0 cm · length 20.0 cm", lines
    assert "prop:length" in lines and "After: width 6.0 cm · height 18.0 cm · length 30.0 cm" in lines, lines
    assert "Gun: weapons.json, pistol_test → look.length" in lines and "Now 0.2 m, set it to 0.3 m." in lines, lines
    assert "prop:write_item" in lines, lines

    axis = _dialog(_profile(), _settings(game), mode="AXIS", axis="Z", percent=50)
    assert ["enum:X – length", "enum:Y – width", "enum:Z – height"] == [x for x in axis if x.startswith("enum:")]
    assert "After: width 4.0 cm · height 6.0 cm · length 20.0 cm" in axis, axis

    plain = _dialog(_profile(extra={}), _settings(game), mode="LENGTH", length=0.3)
    assert "Gun: set its length in the game's data to 0.3 m." in plain and "prop:write_item" not in plain, plain
    no_gun = _dialog(_profile(markers={}), _settings(game))
    assert not [line for line in no_gun if line.startswith("Gun")], no_gun


class _active:
    """Register the Size operator and make it use the given profile and settings."""

    def __init__(self, profile, settings):
        self.profile, self.settings = profile, settings

    def __enter__(self):
        self.original = resize_tool.active_profile
        resize_tool.active_profile = lambda: (self.profile, self.settings, "")
        bpy.utils.register_class(resize_tool.KITTENS_OT_resize)
        return self

    def __exit__(self, *exc):
        bpy.utils.unregister_class(resize_tool.KITTENS_OT_resize)
        resize_tool.active_profile = self.original
        return False


if __name__ == "__main__":
    helpers.run(globals())
