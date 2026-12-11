# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-30: the Library tool's "Refresh library" button builds the catalog and makes the missing pictures."""

import contextlib
import importlib
import json
import os
import shutil
import sys
import time
import types
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

library = importlib.import_module("kittens.core.library")
previews = importlib.import_module("kittens.core.previews")
profiles_module = importlib.import_module("kittens.core.profiles")
registry = importlib.import_module("kittens.core.registry")
settings_module = importlib.import_module("kittens.core.settings")
tool = importlib.import_module("kittens.tools.library")

DATA = Path(__file__).resolve().parent / "data"
CUBE_GLB = DATA / "cube.glb"  # self-made box, shared with the other tests
REPO_ROOT = Path(__file__).resolve().parent.parent
MODELS = "game/modules/shooter/models/weapons"


def _game(name, models=("pistol_test",), kind="weapons"):
    """Make a throw-away game tree that looks like the game's layout and return its root."""
    root = helpers.temp_dir() / name
    folder = _model_folder(root, kind)
    folder.mkdir(parents=True, exist_ok=True)
    for model in models:
        shutil.copyfile(CUBE_GLB, folder / f"{model}.glb")
    return root


def _model_folder(root, kind="weapons"):
    return root / "game/modules/shooter/models" / kind


def _armature_only(path):
    """Write a self-made animation clip: an armature with no mesh, like the game's monster clips."""
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.object.armature_add()
    result = bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=False)
    assert "FINISHED" in result, result
    return path


def _entry(name, kind):
    """A catalog entry for the stand-in rules, without a game on disk."""
    return library.ModelEntry(
        name=name, module="shooter", kind=kind, glb_path=Path("models") / kind / f"{name}.glb"
    )


def _folders(name):
    """A catalog and a picture folder for one test, beside the game tree (a cache inside it is refused)."""
    base = helpers.temp_dir() / f"{name}_out"
    return base / "catalog", base / "pictures"


def _settings(root):
    """This machine's settings, pointed at the throw-away game and the shipped profile."""
    return settings_module.Settings(game_project=str(root), profile="st_operators")


def _settings_file(root):
    path = helpers.temp_dir() / f"{root.name}-settings.json"
    path.write_text(json.dumps({"game_project": str(root), "profile": "st_operators"}), encoding="utf-8")
    return path


@contextlib.contextmanager
def _environment(path):
    """Point Kittens' settings lookup at ``path`` and put the old value back afterwards."""
    previous = os.environ.get(settings_module.ENV_VAR)
    os.environ[settings_module.ENV_VAR] = str(path)
    try:
        yield path
    finally:
        if previous is None:
            os.environ.pop(settings_module.ENV_VAR, None)
        else:
            os.environ[settings_module.ENV_VAR] = previous


class _Layout:
    """Records what the panel draws, without a Blender interface."""

    def __init__(self, record):
        self.record = record
        self.scale_y = 1.0

    def box(self):
        return _Layout(self.record)

    def column(self, align=False):
        return _Layout(self.record)

    def label(self, text="", **options):
        self.record.append(("label", text))

    def operator(self, idname, text="", **options):
        self.record.append(("operator", idname, text))
        return None


def test_the_button_is_shipped_in_the_library_section():
    found, problems = registry.discover()
    assert problems == [], problems
    by_name = {item.name: item for item in found}
    assert tool.NAME in by_name, sorted(by_name)
    item = by_name[tool.NAME]
    assert item.section == "Library", item.section
    assert item.module == "library", item.module
    assert item.operator.bl_idname == "kittens.refresh_library", item.operator.bl_idname
    assert item.how_to.strip(), "the button needs a how-to text"


def test_the_panel_shows_a_library_box_with_the_button():
    panel = importlib.import_module("kittens.ui.panel")
    found, problems = registry.discover()
    assert problems == [], problems
    sections = {}
    for item in found:
        sections.setdefault(item.section, []).append(item)

    record = []
    panel.draw_sections(_Layout(record), sections)
    buttons = [item for item in record if item[0] == "operator"]
    assert ("operator", "kittens.refresh_library", "Refresh library") in buttons, buttons
    labels = [item[1] for item in record if item[0] == "label"]
    assert "Library" in labels, labels


def test_refresh_builds_the_catalog_and_makes_the_pictures():
    root = _game("refresh", ("pistol_test", "crate_test"))
    catalog, cache = _folders("refresh")

    result = tool.refresh(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)
    names = sorted(entry.name for entry in result.models)
    assert names == ["crate_test", "pistol_test"], names
    assert len(result.pictures) == 2, result.pictures
    for picture in result.pictures:
        assert picture.ok, picture.error
        assert picture.rendered, "the first refresh must make the pictures"
        assert picture.image_path.is_file(), picture.image_path
    assert result.new == 2 and result.rendered == 2, result
    assert result.summary == "2 models, 2 new", result.summary
    assert (catalog / library.CATALOG_FILE).is_file(), catalog


def test_a_new_glb_shows_after_a_refresh():
    root = _game("new_glb", ("pistol_test",))
    catalog, cache = _folders("new_glb")
    first = tool.refresh(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)
    assert [entry.name for entry in first.models] == ["pistol_test"], [entry.name for entry in first.models]
    assert first.summary == "1 model, 1 new", first.summary

    shutil.copyfile(CUBE_GLB, root / MODELS / "extra_test.glb")
    second = tool.refresh(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)
    names = [entry.name for entry in second.models]
    assert "extra_test" in names, names
    assert second.summary == "2 models, 1 new", second.summary
    made = {picture.model_path.stem: picture.rendered for picture in second.pictures}
    assert made == {"extra_test": True, "pistol_test": False}, made


def test_the_second_refresh_reuses_the_pictures():
    root = _game("again", ("pistol_test", "crate_test"))
    catalog, cache = _folders("again")
    first = tool.refresh(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)
    stamps = {picture.image_path: picture.image_path.stat().st_mtime_ns for picture in first.pictures}

    second = tool.refresh(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)
    assert second.rendered == 0, "a cached picture must not be made again"
    for picture in second.pictures:
        assert picture.ok, picture.error
        assert picture.image_path.stat().st_mtime_ns == stamps[picture.image_path], "the picture was written again"
    assert second.summary == "2 models, 0 new", second.summary


def test_the_button_refreshes_the_library_in_blender():
    root = _game("button", ("pistol_test", "crate_test"))
    catalog, cache = _folders("button")
    kittens = helpers.kittens()
    with _environment(_settings_file(root)):
        kittens.register()
        try:
            result = bpy.ops.kittens.refresh_library(catalog_dir=str(catalog), cache_dir=str(cache))
        finally:
            kittens.unregister()
    assert result == {"FINISHED"}, result
    assert len(list(cache.glob("*.png"))) == 2, list(cache.iterdir())
    assert (cache / tool.STATE_FILE).is_file(), list(cache.iterdir())
    assert (catalog / library.CATALOG_FILE).is_file(), catalog


def test_an_animation_clip_shows_its_base_model():
    root = _game("clip", (), kind="monsters")
    folder = _model_folder(root, "monsters")
    shutil.copyfile(CUBE_GLB, folder / "giant_scorpion.glb")
    _armature_only(folder / "giant_scorpion_aim.glb")
    catalog, cache = _folders("clip")

    result = tool.refresh(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)
    assert result.summary == "2 models, 2 new", result.summary
    assert not result.failed, [picture.error for picture in result.failed]
    by_name = {picture.model_path.stem: picture for picture in result.pictures}
    clip = by_name["giant_scorpion_aim"]
    assert clip.rendered and clip.image_path.is_file(), clip
    stand_ins = tool.clip_stand_ins(result.models, result.profile)
    assert stand_ins[clip.model_path].stem == "giant_scorpion", stand_ins


def test_a_clip_without_its_base_is_listed():
    root = _game("clip_alone", (), kind="monsters")
    _armature_only(_model_folder(root, "monsters") / "giant_scorpion_aim.glb")
    catalog, cache = _folders("clip_alone")

    result = tool.refresh(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)
    assert result.summary == "1 model, 1 new; 1 model without a picture", result.summary
    assert "stand-in" in result.failed[0].error, result.failed[0].error


def test_a_clip_takes_a_base_only_in_the_rule_kinds():
    profile = profiles_module.load("st_operators")
    entries = [
        _entry(name, kind)
        for kind, name in (
            ("weapons", "shine"),
            ("weapons", "shine_run"),
            ("monsters", "scorpion"),
            ("monsters", "scorpion_run"),
        )
    ]
    stand_ins = tool.clip_stand_ins(entries, profile)
    assert stand_ins == {entries[3].glb_path: entries[2].glb_path}, stand_ins
    assert tool.clip_stand_ins(entries, None) == {}, "without a profile there is no rule"
    assert tool.clip_stand_ins(entries, types.SimpleNamespace()) == {}, "the same without base rules"


def test_a_model_without_a_picture_is_in_the_summary():
    root = _game("broken", ("pistol_test", "crate_test"))
    (_model_folder(root) / "broken.glb").write_bytes(b"not a model")
    catalog, cache = _folders("broken")

    result = tool.refresh(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)
    assert result.summary == "3 models, 3 new; 1 model without a picture", result.summary
    assert len(result.failed) == 1, result.failed
    assert "broken.glb" in result.failed[0].error, result.failed[0].error
    assert result.rendered == 2, result.rendered


def test_without_a_game_project_nothing_is_made():
    catalog, cache = _folders("no_game")
    profile = profiles_module.load("st_operators")
    try:
        tool.refresh(settings=settings_module.Settings(), profile=profile, catalog_dir=catalog, cache_dir=cache)
    except library.LibraryError as error:
        assert "No game project" in str(error), error
    else:
        raise AssertionError("no LibraryError")
    assert not cache.exists() and not catalog.exists(), (cache, catalog)


def test_a_broken_memory_makes_every_model_new():
    root = _game("memory", ("pistol_test",))
    catalog, cache = _folders("memory")
    cache.mkdir(parents=True, exist_ok=True)
    (cache / tool.STATE_FILE).write_text("{ not json", encoding="utf-8")

    result = tool.refresh(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)
    assert result.new == 1, result.new
    remembered = json.loads((cache / tool.STATE_FILE).read_text(encoding="utf-8"))
    assert remembered[tool.STATE_KEY], remembered


def test_progress_counts_the_models_one_by_one():
    root = _game("progress", ("pistol_test", "crate_test"))
    catalog, cache = _folders("progress")
    job = tool.RefreshJob(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)

    job.start()
    assert (job.total, job.done, job.remaining) == (2, 0, 2), (job.total, job.done, job.remaining)
    assert job.step() is True, "one picture is done and one model still waits"
    assert (job.done, job.remaining) == (1, 1), (job.done, job.remaining)
    assert job.step() is False, "the last model finishes the job"
    assert (job.done, job.remaining) == (2, 0), (job.done, job.remaining)
    job.finish()
    assert job.summary == "2 models, 2 new", job.summary


def test_one_update_reports_the_progress_to_the_button():
    root = _game("update", ("pistol_test", "crate_test"))
    catalog, cache = _folders("update")
    job = tool.RefreshJob(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)
    job.start()
    seen = []

    assert tool.work_step(job, 0.0, on_progress=lambda done, total: seen.append((done, total))) is True
    assert seen == [(0, 2)], seen  # no time, no work – but the bar starts at the real count
    assert tool.work_step(job, 60.0, on_progress=lambda done, total: seen.append((done, total))) is False
    assert seen == [(0, 2), (2, 2)], seen
    assert job.done == 2, job.done


def test_one_refresh_at_a_time():
    job = tool.RefreshJob()
    tool._claim(job)
    try:
        assert tool.busy() is True
        assert tool.KITTENS_OT_refresh_library.poll(None) is False, "a second click must find a grey button"
    finally:
        tool._release(job)
    assert tool.busy() is False, "a stopped job must free the button"
    assert tool.KITTENS_OT_refresh_library.poll(None) is True


def test_a_lost_refresh_frees_the_button_again():
    """A window that closes or a file that loads drops the job; the button must not stay grey for the session."""
    job = tool.RefreshJob()
    tool._claim(job)
    try:
        tool._running = (job, time.monotonic() - tool.STALE_SECONDS - 1)
        assert tool.busy() is False, "a refresh that stopped working must not lock the button"
        assert tool.KITTENS_OT_refresh_library.poll(None) is True
        tool._touch(job)
        assert tool.busy() is True, "a refresh that works again is running again"
    finally:
        tool._release(job)
    assert tool.busy() is False


class _WindowManager:
    """Records what the button asks of Blender's window manager while it works in a window."""

    def __init__(self):
        self.timers = []  # timers added and not removed yet
        self.added = 0
        self.handlers = []

    def event_timer_add(self, seconds, window=None):
        assert window is not None, "the timer must belong to the window that shows the progress"
        timer = types.SimpleNamespace(seconds=seconds)
        self.timers.append(timer)
        self.added += 1
        return timer

    def event_timer_remove(self, timer):
        self.timers.remove(timer)

    def modal_handler_add(self, operator):
        self.handlers.append(operator)

    def progress_begin(self, low, high):
        pass

    def progress_update(self, value):
        pass

    def progress_end(self):
        pass


class _Button:
    """The refresh operator's own methods on a plain object: Blender cannot make an operator outside a call."""

    def __init__(self, catalog, cache):
        self.catalog_dir = str(catalog)
        self.cache_dir = str(cache)
        self.reports = []

    def report(self, level, message):
        self.reports.append((level, message))


for _name, _value in vars(tool.KITTENS_OT_refresh_library).items():
    if callable(_value) and not _name.startswith("__") and _name not in ("poll", "bl_rna"):
        setattr(_Button, _name, _value)


@contextlib.contextmanager
def _in_a_window(name, models=("pistol_test", "crate_test")):
    """Start the button as from the panel in a window: returns (button, context, window manager)."""
    root = _game(name, models)
    catalog, cache = _folders(name)
    manager = _WindowManager()
    context = types.SimpleNamespace(window=object(), window_manager=manager, area=None, workspace=None)
    has_window = tool._has_window
    tool._has_window = lambda _context: True  # --background has no window; this is the path a click takes
    try:
        with _environment(_settings_file(root)):
            button = _Button(catalog, cache)
            assert button.execute(context) == {"RUNNING_MODAL"}, button.reports
            yield button, context, manager, cache
    finally:
        tool._has_window = has_window
        if tool._running is not None:
            tool._release(tool._running[0])


def _event(kind):
    return types.SimpleNamespace(type=kind)


def test_in_a_window_the_button_works_on_its_own_timer():
    """The click path: without a timer only mouse moves arrive, and the job stays at 0 for ever."""
    with _in_a_window("window_timer") as (button, context, manager, cache):
        assert manager.added == 1 and len(manager.timers) == 1, "the button must ask Blender for a timer"
        assert manager.handlers == [button]
        assert tool.busy() is True
        assert button.modal(context, _event("MOUSEMOVE")) == {"PASS_THROUGH"}
        assert button._job.done == 0

        result = {"RUNNING_MODAL"}
        for _tick in range(100):
            result = button.modal(context, _event("TIMER"))
            if result != {"RUNNING_MODAL"}:
                break
        assert result == {"FINISHED"}, (result, button.reports)
        assert button._job.done == button._job.total == 2
        assert manager.timers == [], "a finished refresh must remove its timer"
        assert tool.busy() is False, "a finished refresh frees the button"
        assert len(list(cache.glob("*.png"))) == 2, list(cache.iterdir())
        assert button.reports[-1] == ({"INFO"}, "2 models, 2 new"), button.reports


def test_esc_stops_the_refresh_and_its_timer():
    with _in_a_window("window_esc") as (button, context, manager, cache):
        assert button.modal(context, _event("ESC")) == {"CANCELLED"}
        assert manager.timers == [], "a stopped refresh must remove its timer"
        assert tool.busy() is False


def test_a_dropped_refresh_removes_its_timer():
    """Blender calls ``cancel`` when it drops the job (window closed, file loaded)."""
    with _in_a_window("window_dropped") as (button, context, manager, cache):
        button.cancel(context)
        assert manager.timers == [], "a dropped refresh must remove its timer"
        assert tool.busy() is False


def _asset_paths(blend_path):
    """The model paths of the assets in a written library ``.blend``, read back from the file."""
    with bpy.data.libraries.load(str(blend_path), link=False) as (source, loaded):
        loaded.objects = list(source.objects)
    try:
        return sorted(Path(obj.asset_data["kittens_model_path"]).name for obj in loaded.objects)
    finally:
        for obj in loaded.objects:
            bpy.data.objects.remove(obj, do_unlink=True)


def test_refresh_puts_every_model_into_the_asset_browser_library():
    root = _game("assets", ("pistol_test", "crate_test"))
    catalog, cache = _folders("assets")
    job = tool.refresh(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)
    library_dir = cache.parent / "asset-library"
    assert job.asset_dir == library_dir, job.asset_dir
    assert job.written.asset_count == 2 and not job.written.errors, job.written
    assert _asset_paths(job.written.library_path) == ["crate_test.glb", "pistol_test.glb"]
    assert (library_dir / library.CATALOG_FILE).is_file(), "the catalog must sit beside the assets"

    shutil.copyfile(CUBE_GLB, _model_folder(root) / "rifle_test.glb")
    again = tool.refresh(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)
    assert _asset_paths(again.written.library_path) == ["crate_test.glb", "pistol_test.glb", "rifle_test.glb"]
    assert again.summary == "3 models, 1 new", again.summary


def test_a_stopped_refresh_keeps_the_models_new():
    root = _game("stopped", ("pistol_test",))
    catalog, cache = _folders("stopped")
    job = tool.RefreshJob(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)
    job.start()
    job.step()
    assert not (cache / tool.STATE_FILE).exists(), "a stopped refresh must not remember the catalog"

    again = tool.refresh(settings=_settings(root), catalog_dir=catalog, cache_dir=cache)
    assert again.summary == "1 model, 1 new", again.summary
    assert again.rendered == 0, "the picture of the stopped try is used again"


def test_the_memory_lives_next_to_the_pictures_outside_the_repository():
    job = tool.RefreshJob()
    assert job.state_dir == previews.default_cache_dir(), job.state_dir
    assert not job.state_dir.is_relative_to(REPO_ROOT), job.state_dir


def test_the_summary_names_the_numbers():
    assert tool.summarize(tool.RefreshJob()) == "0 models, 0 new"
    one = tool.RefreshJob()
    one.models, one.new = [1], 1
    assert tool.summarize(one) == "1 model, 1 new"


if __name__ == "__main__":
    helpers.run(globals())
