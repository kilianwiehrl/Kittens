# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-29: drag-and-drop, right-click and panel button open the model from the browser."""

import importlib
import json
import os
import shutil
import sys
import types
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

browser_open_module = importlib.import_module("kittens.ui.browser_open")
open_model_module = importlib.import_module("kittens.core.open_model")
profiles_module = importlib.import_module("kittens.core.profiles")
settings_module = importlib.import_module("kittens.core.settings")

DATA = Path(__file__).resolve().parent / "data"
CUBE_GLB = DATA / "cube.glb"  # self-made 1 m x 1 m x 2 m box, +Y up glTF
SOURCE_RULE = {"kinds": [], "folder": "tools/models/blend/{name}.blend"}
LAYOUT_OPERATOR_OPTIONS = {
    "text_ctxt", "translate", "icon", "emboss", "depress", "icon_value", "search_weight",
}


def _profile(**overrides):
    values = {
        "id": "test_game",
        "name": "Test Game",
        "root": helpers.temp_dir(),
        "model_folders": ["game/modules/*/models/*"],
        "source_rules": [dict(SOURCE_RULE)],
    }
    values.update(overrides)
    return profiles_module.Profile(**values)


def _settings(game):
    return settings_module.Settings(game_project=str(game))


def _game(name):
    """Make a throw-away game tree with one weapon model and return ``(root, model_path)``."""
    root = helpers.temp_dir() / name
    models = root / "game/modules/shooter/models/weapons"
    models.mkdir(parents=True)
    model = models / "pistol_test.glb"
    shutil.copyfile(CUBE_GLB, model)
    return root, model


def _save_source(root):
    """Save the current file as this model's editable source and return its path."""
    source = root / "tools/models/blend/pistol_test.blend"
    source.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    return source


class FakeLayout:
    """Records what the panel or menu draws, without a Blender interface."""

    def __init__(self, record):
        self.record = record
        self.scale_y = 1.0
        self.enabled = True

    def box(self):
        self.record.append(("box",))
        return FakeLayout(self.record)

    def column(self, align=False):
        self.record.append(("column",))
        return FakeLayout(self.record)

    def label(self, text="", **options):
        self.record.append(("label", text))

    def prop(self, owner, name, text="", **options):
        self.record.append(("prop", owner, name, text))

    def operator(self, idname, text="", **options):
        # Like UILayout.operator: operator settings are not keywords, they are set on the result.
        unknown = set(options) - LAYOUT_OPERATOR_OPTIONS
        if unknown:
            raise TypeError(f"UILayout.operator(): invalid keyword argument(s) {sorted(unknown)}")
        self.record.append(("operator", idname, text))
        settings = types.SimpleNamespace()
        self.record.append(("settings", idname, settings))
        return settings

    def separator(self):
        self.record.append(("separator",))


def _entry_settings(record):
    """The settings the drawn "Open model" entry passes to the operator."""
    return next(entry[2] for entry in record if entry[0] == "settings")


def _menu(record):
    """A menu as Blender passes it to an appended draw function: it draws into ``.layout``."""
    return types.SimpleNamespace(layout=FakeLayout(record))


# ---------------------------------------------------------------------------
# open_from_browser (unchanged behaviour)

def test_open_from_browser_imports_a_glb_without_a_profile():
    root, model = _game("import_no_profile")
    opened = browser_open_module.open_from_browser(model)
    assert opened == model
    assert any(obj.type == "MESH" for obj in bpy.context.scene.objects)


def test_open_from_browser_prefers_the_blend_source():
    root, model = _game("prefers_source")
    source = _save_source(root)
    opened = browser_open_module.open_from_browser(model, _profile(), _settings(root))
    assert opened == source, f"the .blend source must win over the .glb: {opened}"
    assert Path(bpy.data.filepath) == source


def test_open_from_browser_reports_a_missing_model():
    missing = helpers.temp_dir() / "does_not_exist.glb"
    try:
        browser_open_module.open_from_browser(missing)
    except open_model_module.OpenModelError as error:
        assert str(missing) in str(error), error
    else:
        raise AssertionError("no OpenModelError for a missing model")


# ---------------------------------------------------------------------------
# operator: no UNDO, model_path, directory + files

def test_browser_open_operator_has_no_undo():
    kittens = helpers.kittens()
    kittens.register()
    try:
        assert "UNDO" not in browser_open_module.KITTENS_OT_browser_open_model.bl_options
    finally:
        kittens.unregister()


def test_browser_open_operator_opens_a_model():
    root, model = _game("operator")
    settings_file = helpers.temp_dir() / "operator_settings.json"
    settings_file.write_text(
        json.dumps({"game_project": str(root), "profile": ""}), encoding="utf-8"
    )
    old = os.environ.get(settings_module.ENV_VAR)
    os.environ[settings_module.ENV_VAR] = str(settings_file)
    kittens = helpers.kittens()
    kittens.register()
    try:
        result = bpy.ops.kittens.browser_open_model(model_path=str(model))
        assert result == {"FINISHED"}, result
        assert any(obj.type == "MESH" for obj in bpy.context.scene.objects)
    finally:
        kittens.unregister()
        if old is None:
            os.environ.pop(settings_module.ENV_VAR, None)
        else:
            os.environ[settings_module.ENV_VAR] = old


def test_browser_open_operator_opens_from_directory_and_files():
    """The FileHandler calls the operator with ``directory`` / ``files`` as Blender passes them."""
    root, model = _game("drop")
    settings_file = helpers.temp_dir() / "drop_settings.json"
    settings_file.write_text(
        json.dumps({"game_project": str(root), "profile": ""}), encoding="utf-8"
    )
    old = os.environ.get(settings_module.ENV_VAR)
    os.environ[settings_module.ENV_VAR] = str(settings_file)
    kittens = helpers.kittens()
    kittens.register()
    try:
        operator = types.SimpleNamespace()
        operator.model_path = ""
        operator.directory = str(model.parent)
        operator.files = [types.SimpleNamespace(name=model.name)]
        operator.reports = []
        operator.report = lambda typ, msg: operator.reports.append((typ, msg))

        result = browser_open_module.KITTENS_OT_browser_open_model.execute(operator, bpy.context)
        assert result == {"FINISHED"}, result
        assert any(obj.type == "MESH" for obj in bpy.context.scene.objects)
    finally:
        kittens.unregister()
        if old is None:
            os.environ.pop(settings_module.ENV_VAR, None)
        else:
            os.environ[settings_module.ENV_VAR] = old


def test_browser_open_operator_reports_error_without_a_path():
    operator = types.SimpleNamespace()
    operator.model_path = ""
    operator.directory = ""
    operator.files = []
    operator.reports = []
    operator.report = lambda typ, msg: operator.reports.append((typ, msg))

    result = browser_open_module.KITTENS_OT_browser_open_model.execute(operator, bpy.context)
    assert result == {"CANCELLED"}, result
    assert len(operator.reports) == 1, operator.reports
    level, message = operator.reports[0]
    assert level == {"ERROR"} and message.startswith("No model to open"), operator.reports
    assert "Asset Browser" in message, message


# ---------------------------------------------------------------------------
# FileHandler: drag-and-drop of .glb / .gltf into the 3D view

def test_file_handler_poll_drop_true_in_view_3d():
    context = types.SimpleNamespace(area=types.SimpleNamespace(type="VIEW_3D"))
    assert browser_open_module.KITTENS_FH_open_model.poll_drop(context) is True


def test_file_handler_poll_drop_false_elsewhere():
    context = types.SimpleNamespace(area=types.SimpleNamespace(type="PROPERTIES"))
    assert browser_open_module.KITTENS_FH_open_model.poll_drop(context) is False


def test_file_handler_bl_import_operator_is_the_browser_open_operator():
    assert (
        browser_open_module.KITTENS_FH_open_model.bl_import_operator
        == browser_open_module.BROWSER_OPEN_MODEL_ID
    )
    assert browser_open_module.KITTENS_FH_open_model.bl_file_extensions == ".glb;.gltf"


# ---------------------------------------------------------------------------
# Right-click menu entry in the Asset Browser

def test_menu_entry_adds_open_model_for_a_kittens_asset():
    root, model = _game("menu")
    record = []
    asset = types.SimpleNamespace()
    asset.asset_data = {browser_open_module.ASSET_PATH_PROP: str(model)}
    context = types.SimpleNamespace(asset=asset)
    browser_open_module._menu_draw(_menu(record), context)
    assert (
        "operator",
        browser_open_module.BROWSER_OPEN_MODEL_ID,
        "Open model",
    ) in record, record
    assert _entry_settings(record).model_path == str(model), record


def test_menu_entry_omitted_without_an_asset():
    record = []
    browser_open_module._menu_draw(_menu(record), types.SimpleNamespace(asset=None))
    assert ("operator", browser_open_module.BROWSER_OPEN_MODEL_ID, "Open model") not in record, record


def test_menu_entry_omitted_for_a_non_kittens_asset():
    record = []
    asset = types.SimpleNamespace()
    asset.asset_data = {}  # no kittens_model_path
    context = types.SimpleNamespace(asset=asset)
    browser_open_module._menu_draw(_menu(record), context)
    assert ("operator", browser_open_module.BROWSER_OPEN_MODEL_ID, "Open model") not in record, record


# ---------------------------------------------------------------------------
# Panel button: "Open selected model"

def test_panel_button_enabled_for_a_kittens_asset():
    root, model = _game("panel")
    record = []
    asset = types.SimpleNamespace()
    asset.asset_data = {browser_open_module.ASSET_PATH_PROP: str(model)}
    context = types.SimpleNamespace(asset=asset)
    browser_open_module.draw_open_selected_box(FakeLayout(record), context)
    assert (
        "operator",
        browser_open_module.BROWSER_OPEN_MODEL_ID,
        "Open selected model",
    ) in record, record


def test_panel_button_disabled_without_a_kittens_asset():
    record = []
    browser_open_module.draw_open_selected_box(FakeLayout(record), types.SimpleNamespace(asset=None))
    labels = [item[1] for item in record if item[0] == "label"]
    assert any("Asset Browser" in label for label in labels), labels


def test_panel_button_disabled_for_a_non_kittens_asset():
    record = []
    asset = types.SimpleNamespace()
    asset.asset_data = {}  # no kittens_model_path
    context = types.SimpleNamespace(asset=asset)
    browser_open_module.draw_open_selected_box(FakeLayout(record), context)
    labels = [item[1] for item in record if item[0] == "label"]
    assert any("Asset Browser" in label for label in labels), labels


# ---------------------------------------------------------------------------
# Real Blender assets (not dictionaries)

class AssetRepresentation:
    """Behaves like Blender's ``bpy.types.AssetRepresentation`` in the Asset Browser.

    Headless Blender never draws the Asset Browser, so it never lists real representations. The
    real one has the asset's ``AssetMetaData`` as ``metadata`` and holds no custom properties of
    its own: ``get`` raises the same ``TypeError`` Blender raises.
    """

    def __init__(self, name, metadata):
        self.name = name
        self.metadata = metadata

    def get(self, key, default=None):
        raise TypeError("this type doesn't support IDProperties")


def _marked_asset(model, name="pistol_test"):
    """A real object marked as an asset, carrying the model path like KIT-62 writes it."""
    bpy.ops.wm.read_homefile(use_empty=True)
    obj = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(obj)
    obj.asset_mark()
    obj.asset_data[browser_open_module.ASSET_PATH_PROP] = str(model)
    return obj


def test_a_real_asset_gives_its_model_path():
    root, model = _game("real_asset")
    obj = _marked_asset(model)
    assert isinstance(obj.asset_data, bpy.types.AssetMetaData)
    assert browser_open_module._asset_model_path(obj) == str(model)


def test_an_asset_browser_item_is_read_through_its_metadata():
    """``context.asset`` in the Asset Browser: the path is in ``metadata``, not on the item."""
    root, model = _game("representation")
    obj = _marked_asset(model)
    item = AssetRepresentation(obj.name, obj.asset_data)
    assert browser_open_module._asset_model_path(item) == str(model)

    record = []
    browser_open_module._menu_draw(_menu(record), types.SimpleNamespace(asset=item))
    assert ("operator", browser_open_module.BROWSER_OPEN_MODEL_ID, "Open model") in record, record
    assert _entry_settings(record).model_path == str(model), record


def test_a_real_asset_without_the_path_is_not_a_kittens_asset():
    bpy.ops.wm.read_homefile(use_empty=True)
    obj = bpy.data.objects.new("someone_elses_asset", None)
    obj.asset_mark()
    item = AssetRepresentation(obj.name, obj.asset_data)
    assert browser_open_module._asset_model_path(obj) is None
    assert browser_open_module._asset_model_path(item) is None


def _asset_browser_area():
    """Turn one area of the real window into an Asset Browser and return it."""
    screen = bpy.context.window.screen
    area = next(area for area in screen.areas if area.type != "VIEW_3D")
    area.ui_type = "ASSETS"
    return area


def test_the_panel_asks_the_asset_browser_of_the_window():
    """The panel draws in the 3D view, where ``context.asset`` is None: it must find the browser."""
    root, model = _game("panel_lookup")
    obj = _marked_asset(model)
    item = AssetRepresentation(obj.name, obj.asset_data)
    area = _asset_browser_area()
    asked = []
    original = browser_open_module._asset_in

    def asset_in(context, browser):
        asked.append(browser)
        return item

    browser_open_module._asset_in = asset_in
    try:
        assert getattr(bpy.context, "asset", None) is None
        assert browser_open_module.selected_asset(bpy.context) is item
        assert asked and asked[0] == area, asked

        record = []
        browser_open_module.draw_open_selected_box(FakeLayout(record), bpy.context)
        labels = [entry[1] for entry in record if entry[0] == "label"]
        assert model.name in labels, record
        assert browser_open_module.SELECT_HINT not in labels, record
    finally:
        browser_open_module._asset_in = original


def test_the_panel_button_opens_the_asset_selected_in_the_browser():
    root, model = _game("panel_opens")
    settings_file = helpers.temp_dir() / "panel_opens_settings.json"
    settings_file.write_text(json.dumps({"game_project": str(root), "profile": ""}), encoding="utf-8")
    old = os.environ.get(settings_module.ENV_VAR)
    os.environ[settings_module.ENV_VAR] = str(settings_file)
    obj = _marked_asset(model)
    item = AssetRepresentation(obj.name, obj.asset_data)
    original = browser_open_module.selected_asset
    browser_open_module.selected_asset = lambda context: item
    kittens = helpers.kittens()
    kittens.register()
    try:
        result = bpy.ops.kittens.browser_open_model()  # the panel button sends no path
        assert result == {"FINISHED"}, result
        assert any(entry.type == "MESH" for entry in bpy.context.scene.objects)
    finally:
        browser_open_module.selected_asset = original
        kittens.unregister()
        if old is None:
            os.environ.pop(settings_module.ENV_VAR, None)
        else:
            os.environ[settings_module.ENV_VAR] = old


def test_no_asset_browser_means_no_selection():
    bpy.ops.wm.read_homefile(use_empty=True)
    assert browser_open_module.selected_asset(bpy.context) is None


def test_the_selection_watcher_only_runs_with_a_window():
    kittens = helpers.kittens()
    kittens.register()
    try:
        assert not bpy.app.timers.is_registered(browser_open_module._watch_selection)
        assert browser_open_module._watch_selection() == browser_open_module.WATCH_SECONDS
    finally:
        kittens.unregister()


if __name__ == "__main__":
    helpers.run(globals())