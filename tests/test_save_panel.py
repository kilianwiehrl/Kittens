# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-54: the Kittens panel's Save model box and the values it passes to save_model."""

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

panel = importlib.import_module("kittens.ui.panel")
profiles_module = importlib.import_module("kittens.core.profiles")
settings_module = importlib.import_module("kittens.core.settings")

SAVE_ID = panel.SAVE_PANEL_ID
DATA = Path(__file__).resolve().parent / "data"


class FakeLayout:
    """Records what the panel draws, without a Blender interface."""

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

    def prop(self, owner, name, text="", **options):
        self.record.append(("prop", owner, name, text))

    def operator(self, idname, text="", **options):
        self.record.append(("operator", idname, text))
        return None


class FakeSettings:
    def __init__(self, folder="", name="", hand_edited=False, source=None, last_error=""):
        self.folder = folder
        self.name = name
        self.hand_edited = hand_edited
        self.source = bpy.data.filepath if source is None else source
        self.last_error = last_error


class NoWriteSettings:
    """A settings stand-in that fails if a panel draw writes to the scene."""

    def __init__(self):
        object.__setattr__(self, "folder", "keep-folder")
        object.__setattr__(self, "name", "keep-name")
        object.__setattr__(self, "hand_edited", False)
        object.__setattr__(self, "source", "another-file.blend")
        object.__setattr__(self, "last_error", "")

    def __setattr__(self, name, value):
        raise AssertionError(f"the draw wrote {name}")


def fake_context(settings):
    return types.SimpleNamespace(scene=types.SimpleNamespace(kittens_save=settings))


def labels(record):
    return [item[1] for item in record if item[0] == "label"]


def test_panel_draws_the_save_box_fields_checkbox_button_and_how_to():
    kittens = helpers.kittens()
    kittens.register()
    try:
        settings = FakeSettings("C:/path/to/models", "pistol_test", True)
        record = []
        panel.draw_save_box(FakeLayout(record), fake_context(settings))

        assert record.count(("box",)) == 1, record
        assert ("label", panel.SAVE_BOX_TITLE) in record, record
        assert ("prop", settings, "folder", "Folder") in record, record
        assert ("prop", settings, "name", "Name") in record, record
        assert ("prop", settings, "hand_edited", "I edited this by hand") in record, record
        assert ("operator", SAVE_ID, "Save model") in record, record
        shown = " ".join(labels(record))
        assert "from then on" in shown, record
        assert "beside the .blend" in shown and "KIT-34" in shown, record
        assert panel.KittensSaveSettings.bl_rna.properties["folder"].subtype == "DIR_PATH"
    finally:
        kittens.unregister()


def test_panel_draw_only_reads_save_fields():
    settings = NoWriteSettings()
    panel.draw_save_box(FakeLayout([]), fake_context(settings))
    assert settings.folder == "keep-folder"
    assert settings.name == "keep-name"


def test_panel_shows_the_last_refusal_under_the_save_button():
    settings = FakeSettings(
        "C:/path/to/models",
        "pistol_test",
        last_error='pistol_test is on the protected list. Tick "I edited this by hand" to overwrite it.',
    )
    record = []
    panel.draw_save_box(FakeLayout(record), fake_context(settings))
    shown = " ".join(labels(record))
    assert "protected list" in shown, record
    assert "I edited this by hand" in shown, record


def test_save_fields_start_from_the_open_file():
    bpy.ops.wm.read_homefile(use_empty=True)
    source = helpers.temp_dir() / "panel_open_source.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(source), check_existing=False)
    kittens = helpers.kittens()
    kittens.register()
    try:
        settings = bpy.context.scene.kittens_save
        settings.folder = ""
        settings.name = ""
        settings.source = ""
        interval = panel._timer_sync()
        assert interval == panel._SYNC_INTERVAL, interval
        record = []
        panel.draw_save_box(FakeLayout(record), bpy.context)
        assert settings.folder == str(source.parent), settings.folder
        assert settings.name == source.stem, settings.name
    finally:
        kittens.unregister()


def test_save_fields_initialize_immediately_when_a_glb_is_opened():
    bpy.ops.wm.read_homefile(use_empty=True)
    model = helpers.temp_dir() / "panel_opened.glb"
    shutil.copyfile(DATA / "cube.glb", model)
    kittens = helpers.kittens()
    kittens.register()
    try:
        assert bpy.context.scene.kittens_save.folder == "", "a fresh file starts with empty Save fields"
        result = bpy.ops.kittens.open_model(filepath=str(model))
        assert result == {"FINISHED"}, result
        assert bpy.data.filepath == "", "a GLB import must not create a Blender file path"
        assert bpy.context.scene.get("kittens_opened_model") == str(model)
        # No timer call here: opening the model fills the name before the operator returns. The folder stays empty:
        # the GLB's own folder is the game's model folder, and one click must never save a .blend there.
        settings = bpy.context.scene.kittens_save
        assert settings.folder == "", settings.folder
        assert settings.name == model.stem, settings.name
        panel._timer_sync()
        assert settings.folder == "", "the timer must not fill Folder from the GLB either"
        picked = helpers.temp_dir() / "picked_folder"
        settings.folder = str(picked)
        panel._timer_sync()
        assert settings.folder == str(picked), "a folder the user picked must survive the timer"
        record = []
        panel.draw_save_box(FakeLayout(record), bpy.context)
        assert ("prop", settings, "name", "Name") in record, record

        settings.folder = ""
        try:
            bpy.ops.kittens.save_model_from_panel()
        except RuntimeError as error:
            assert "Choose a folder" in str(error), error
        else:
            raise AssertionError("an imported GLB was saved without a folder")
        assert not picked.exists(), "a refused save must not create the folder"
    finally:
        kittens.unregister()


def test_a_folder_inside_the_game_model_folders_is_refused():
    game = helpers.temp_dir() / "panel_game_folder_game"
    model_folder = game / "game/example/models/monsters"
    model_folder.mkdir(parents=True)
    settings_file = helpers.temp_dir() / "panel_game_folder_settings.json"
    settings_file.write_text(
        json.dumps({"game_project": str(game), "profile": "example"}), encoding="utf-8"
    )
    old = os.environ.get(settings_module.ENV_VAR)
    os.environ[settings_module.ENV_VAR] = str(settings_file)
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=1)
    kittens = helpers.kittens()
    kittens.register()
    settings = bpy.context.scene.kittens_save
    settings.name = "panel_game_model"
    settings.source = bpy.data.filepath
    try:
        for folder in (model_folder, model_folder / "sub"):
            settings.folder = str(folder)
            settings.hand_edited = True
            try:
                bpy.ops.kittens.save_model_from_panel()
            except RuntimeError as error:
                shown = str(error)
            else:
                raise AssertionError(f"a folder inside the game was saved: {folder}")
            assert "game's model folder" in shown, shown
            assert "KIT-34" in shown, shown
            assert not (folder / "panel_game_model.blend").exists(), folder
            assert not (folder / "panel_game_model.glb").exists(), folder
            assert settings.hand_edited is False, "a refused save must clear a ticked checkbox"
            assert "game's model folder" in settings.last_error, settings.last_error
        assert not (model_folder / "sub").exists(), "a refused save must not create the folder"

        # A folder outside the game project that merely looks like the game's layout is allowed.
        outside = helpers.temp_dir() / "panel_game_folder_out" / "game/example/models/monsters"
        settings.folder = str(outside)
        settings.hand_edited = True
        result = bpy.ops.kittens.save_model_from_panel()
        assert result == {"FINISHED"}, result
        assert (outside / "panel_game_model.blend").is_file()
        assert (outside / "panel_game_model.glb").is_file()
        assert settings.last_error == "", settings.last_error
    finally:
        kittens.unregister()
        if old is None:
            os.environ.pop(settings_module.ENV_VAR, None)
        else:
            os.environ[settings_module.ENV_VAR] = old


def test_unregister_stops_filling_the_save_fields_on_open():
    open_model_module = importlib.import_module("kittens.core.open_model")
    kittens = helpers.kittens()
    kittens.register()
    try:
        assert panel._on_model_opened in open_model_module._opened_callbacks
        assert panel._on_file_loaded in bpy.app.handlers.load_post
    finally:
        kittens.unregister()
    assert panel._on_model_opened not in open_model_module._opened_callbacks
    assert panel._on_file_loaded not in bpy.app.handlers.load_post


def test_a_new_file_clears_the_last_refusal():
    bpy.ops.wm.read_homefile(use_empty=True)
    settings = FakeSettings(folder="old", name="old", source="old.glb", last_error="old refusal")
    scene = types.SimpleNamespace(
        get=lambda key, default=None: "new.glb", kittens_save=settings
    )
    panel.sync_save_fields(settings, scene)
    assert settings.last_error == ""
    assert settings.source == "new.glb"
    assert settings.name == "new"


def test_opening_a_saved_file_clears_a_saved_refusal_and_ticked_box():
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=1)
    kittens = helpers.kittens()
    kittens.register()
    path = helpers.temp_dir() / "panel_carried_state.blend"
    settings = bpy.context.scene.kittens_save
    settings.folder = str(path.parent)
    settings.name = path.stem
    settings.hand_edited = True
    settings.last_error = "old refusal"
    try:
        bpy.ops.wm.save_as_mainfile(filepath=str(path), check_existing=False)
        assert bpy.context.scene.kittens_save.hand_edited is True
        result = bpy.ops.kittens.open_model(filepath=str(path))
        assert result == {"FINISHED"}, result
        opened = bpy.context.scene.kittens_save
        assert opened.hand_edited is False, "a reopened file must not keep the protected override"
        assert opened.last_error == "", "a reopened file must not keep an old refusal"
        assert opened.folder == str(path.parent), opened.folder
        assert opened.name == path.stem, opened.name
    finally:
        kittens.unregister()


def test_file_open_clears_a_saved_refusal_and_ticked_box():
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=1)
    kittens = helpers.kittens()
    kittens.register()
    path = helpers.temp_dir() / "panel_file_open_state.blend"
    settings = bpy.context.scene.kittens_save
    settings.folder = str(path.parent)
    settings.name = path.stem
    settings.hand_edited = True
    settings.last_error = "old refusal"
    try:
        bpy.ops.wm.save_as_mainfile(filepath=str(path), check_existing=False)
        bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
        opened = bpy.context.scene.kittens_save
        assert opened.hand_edited is False, "File > Open must not keep the protected override"
        assert opened.last_error == "", "File > Open must not keep an old refusal"
    finally:
        kittens.unregister()


def test_main_panel_draws_the_save_box():
    bpy.ops.wm.read_homefile(use_empty=True)
    kittens = helpers.kittens()
    kittens.register()
    try:
        settings = bpy.context.scene.kittens_save
        settings.folder = "C:/path/to/models"
        settings.name = "pistol_test"
        settings.source = bpy.data.filepath
        record = []

        class FakePanel:
            layout = FakeLayout(record)

        panel.KITTENS_PT_main.draw(FakePanel(), bpy.context)
        assert ("prop", settings, "folder", "Folder") in record, record
        assert ("operator", SAVE_ID, "Save model") in record, record
    finally:
        kittens.unregister()


def test_save_operator_uses_panel_values_and_resets_the_checkbox():
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=1)
    kittens = helpers.kittens()
    kittens.register()
    target = helpers.temp_dir() / "panel_save"
    settings = bpy.context.scene.kittens_save
    settings.folder = str(target)
    settings.name = "panel_save"
    settings.hand_edited = True
    settings.source = bpy.data.filepath
    try:
        result = bpy.ops.kittens.save_model_from_panel()
        assert result == {"FINISHED"}, result
        assert (target / "panel_save.blend").is_file()
        assert (target / "panel_save.glb").is_file()
        assert settings.hand_edited is False, "the checkbox must reset after a save"

        bpy.ops.wm.open_mainfile(filepath=str(target / "panel_save.blend"))
        assert bpy.context.scene.kittens_save.hand_edited is False, "a saved .blend must not keep the box ticked"
    finally:
        kittens.unregister()


def test_protected_model_is_refused_until_the_checkbox_is_ticked():
    profile = profiles_module.load("example")
    game = helpers.temp_dir() / "panel_protected_game"
    protected = game / profile.protected_list
    protected.parent.mkdir(parents=True)
    protected.write_text("panel_protected\n", encoding="utf-8")
    settings_file = helpers.temp_dir() / "panel_settings.json"
    settings_file.write_text(
        json.dumps({"game_project": str(game), "profile": profile.id}), encoding="utf-8"
    )
    old = os.environ.get(settings_module.ENV_VAR)
    os.environ[settings_module.ENV_VAR] = str(settings_file)
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=1)
    kittens = helpers.kittens()
    kittens.register()
    target = helpers.temp_dir() / "panel_protected_out"
    settings = bpy.context.scene.kittens_save
    settings.folder = str(target)
    settings.name = "panel_protected"
    settings.hand_edited = False
    settings.source = bpy.data.filepath
    try:
        try:
            bpy.ops.kittens.save_model_from_panel()
        except RuntimeError as error:
            assert "protected list" in str(error), error
            assert "I edited this by hand" in str(error), error
        else:
            raise AssertionError("a protected model was saved without the checkbox")
        assert not target.exists(), "a refused save must not write anything"
        assert settings.hand_edited is False
        assert "protected list" in settings.last_error, settings.last_error

        settings.hand_edited = True
        settings.folder = ""
        try:
            bpy.ops.kittens.save_model_from_panel()
        except RuntimeError as error:
            assert "Choose a folder" in str(error), error
        else:
            raise AssertionError("a missing folder was accepted")
        assert settings.hand_edited is False, "a missing folder must clear a ticked checkbox"
        assert settings.last_error == "Choose a folder to save the model in", settings.last_error
        settings.folder = str(target)

        settings.hand_edited = True
        settings.name = ""
        try:
            bpy.ops.kittens.save_model_from_panel()
        except RuntimeError as error:
            assert "model name" in str(error), error
        else:
            raise AssertionError("a missing name was accepted")
        assert settings.hand_edited is False, "a missing name must clear a ticked checkbox"
        assert settings.last_error == "Enter a model name", settings.last_error
        settings.name = "panel_protected"

        settings.hand_edited = True
        allowed = bpy.ops.kittens.save_model_from_panel()
        assert allowed == {"FINISHED"}, allowed
        assert (target / "panel_protected.blend").is_file()
        assert settings.hand_edited is False, "the checkbox must reset after an allowed save"
        assert settings.last_error == "", "a successful save must clear the refusal"
    finally:
        kittens.unregister()
        if old is None:
            os.environ.pop(settings_module.ENV_VAR, None)
        else:
            os.environ[settings_module.ENV_VAR] = old


if __name__ == "__main__":
    helpers.run(globals())
