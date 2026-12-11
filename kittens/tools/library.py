# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Refresh library" (KIT-30): one button brings the whole model library up to date.

The button does in one step what the two core parts offer on their own: ``core/library.py`` builds the catalog of
every model of the active profile, and ``core/previews.py`` makes the picture of every model that has none yet (or
whose file changed since). The pictures are made **one model per step** instead of in one long call, so Blender
keeps drawing while the button works: the header's progress bar counts the finished models, Esc stops the job, and
the status bar plus a report line show the short summary, e.g. "124 models, 3 new". The panel (``ui/panel.py``)
has no room for the summary and belongs to another issue. One refresh runs at a time – a second click finds a grey
button, because two jobs would share one progress bar and write the cache at the same time.

An animation clip carries an armature but no mesh, so it can only show its base model (St. Operators' monster
clips); :func:`clip_stand_ins` finds that model in the catalog by the profile's ``base_rules`` and the button hands
it to the preview.

When every picture is done, ``core/assets.py`` (KIT-62) writes the Asset Browser entries: one light asset per model
with its kind, its picture and its ``.glb`` path, in the "Kittens" asset library beside the preview cache.

"3 new" counts the models the catalog did not have at the last refresh. Which models those were is remembered in
``library.json`` in the preview cache folder – outside the repository and the game project, like the pictures.

``--background`` has no interface to keep alive, so :func:`refresh` and the button then do the whole job at once.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import bpy

from ..core import assets as assets_module
from ..core import library as library_module
from ..core import previews as previews_module
from ..core import profiles as profiles_module
from ..core import settings as settings_module

NAME = "Refresh library"
SECTION = "Library"
BL_IDNAME = "kittens.refresh_library"
HOW_TO = (
    "Click this button: Kittens reads all model folders, makes the missing preview pictures, puts every model into "
    "the \"Kittens\" library of the Asset Browser, and shows the result in the status bar at the bottom, e.g. "
    "\"124 models, 3 new\". Press Esc to stop it."
)
STATE_FILE = "library.json"  # the models of the last refresh, kept next to the preview pictures
STATE_KEY = "models"
STEP_SECONDS = 0.15  # how much work one update may do before Blender draws again
TIMER_SECONDS = 0.05  # how often Blender wakes the button up for its next piece of work
STALE_SECONDS = 60  # a refresh that has not worked for this long lost its window and frees its button

_running = None  # (job, when it last worked) of the refresh in progress: one at a time


class RefreshJob:
    """One refresh: the catalog, the picture of every model, and the summary line.

    :meth:`start` reads the catalog, :meth:`step` makes one picture, and :func:`work_step` runs steps for a short
    while and reports the progress, which is what the button and :func:`refresh` both use. A stopped job keeps the
    pictures it made but not the "new" list, so the models stay new until a full refresh remembers them.
    """

    def __init__(self, settings=None, profile=None, catalog_dir=None, cache_dir=None, library_dir=None):
        self.settings = settings
        self.profile = profile
        self.catalog_dir = catalog_dir
        self.cache_dir = cache_dir
        self.library_dir = library_dir
        self.written = None  # assets.WriteResult of the Asset Browser library, once finished
        self.models: list = []  # library.ModelEntry, the whole catalog
        self.pictures: list = []  # previews.Preview, one per model that was done
        self.new = 0  # models the previous refresh did not have
        self.summary = ""  # the short line the button ends with
        self.stand_ins: dict = {}  # clip model -> the base model whose picture it shows
        self.queue: list = []  # the models still waiting for their picture
        self.total = 0
        self.done = 0

    @property
    def state_dir(self) -> Path:
        """The folder the "new" list lives in: the preview cache folder, outside the repository."""
        return Path(self.cache_dir) if self.cache_dir is not None else previews_module.default_cache_dir()

    @property
    def asset_dir(self) -> Path:
        """Where the Asset Browser library goes: as given, else beside the picture folder."""
        if self.library_dir is not None:
            return Path(self.library_dir)
        if self.cache_dir is not None:
            return Path(self.cache_dir).parent / "asset-library"
        return assets_module.default_library_dir()

    @property
    def remaining(self) -> int:
        """How many models are still waiting for their picture."""
        return len(self.queue)

    @property
    def failed(self) -> list:
        """The models that got no picture, with the reason."""
        return [picture for picture in self.pictures if not picture.ok]

    @property
    def rendered(self) -> int:
        """How many pictures this refresh made (a picture taken from the cache does not count)."""
        return sum(1 for picture in self.pictures if picture.rendered)

    def start(self):
        """Build the catalog, queue every model and find the stand-in of every animation clip.

        Raises :class:`kittens.core.library.LibraryError` when there is no game project or profile to read, and
        :class:`kittens.core.settings.SettingsError` when the settings file is broken.
        """
        if self.settings is None:
            self.settings = settings_module.load()
        models = library_module.build(
            profile=self.profile, settings=self.settings, catalog_dir=self.catalog_dir
        )
        self.profile = self.profile or self._loaded_profile()
        paths = [entry.glb_path for entry in models]
        previous = _read_state(self.state_dir)
        self.models = models
        self.new = sum(1 for path in paths if _state_key(path) not in previous)
        self.stand_ins = clip_stand_ins(models, self.profile)
        self.queue = list(paths)
        self.total = len(self.queue)
        self.done = 0
        return self

    def _loaded_profile(self):
        """The active profile the catalog was built with (``build`` has already checked that it loads)."""
        try:
            return profiles_module.load_active(self.settings)
        except profiles_module.ProfileError:
            return None

    def step(self) -> bool:
        """Make the picture of the next model and return whether more models wait."""
        if not self.queue:
            return False
        model = self.queue.pop(0)
        base = self.stand_ins.get(model)
        stand_ins = {model: base} if base is not None else None
        self.pictures.append(previews_module.render([model], cache_dir=self.cache_dir, stand_ins=stand_ins)[0])
        self.done += 1
        return bool(self.queue)

    def finish(self):
        """Write the Asset Browser entries and the summary, and remember this catalog for the next refresh.

        Raises :class:`kittens.core.assets.AssetError` when the Asset Browser library cannot be written.
        """
        self.written = assets_module.write_assets(self.models, self.pictures, self.asset_dir, self.settings)
        self.summary = summarize(self)
        _write_state(self.state_dir, [entry.glb_path for entry in self.models])
        return self


def clip_stand_ins(models, profile) -> dict:
    """Map every animation clip to the base model whose picture it should show (the profile's ``base_rules``).

    A clip carries an armature and no mesh, so the preview cannot show it on its own (KIT-28). The catalog already
    holds every model, so a rule is matched by kind and by the name suffix – "giant_scorpion_aim" is
    "giant_scorpion" plus "_aim" – and the base is the model of that name in the same module. A clip whose base is
    not in the library gets no stand-in, and the preview then lists it with a reason. Returns
    ``{clip path: base path}``.
    """
    rules = getattr(profile, "base_rules", None) or []
    if not rules:
        return {}
    by_name = {(entry.module, entry.kind, entry.name): entry for entry in models}
    stand_ins = {}
    for entry in models:
        for rule in rules:
            kinds = rule.get("kinds") or []
            if kinds and entry.kind not in kinds:
                continue
            base_name = _base_name(entry.name, rule.get("suffixes") or [])
            if base_name is None:
                continue
            base = by_name.get((entry.module, entry.kind, base_name))
            if base is not None:
                stand_ins[entry.glb_path] = base.glb_path
                break
    return stand_ins


def _base_name(name: str, suffixes) -> str | None:
    """The name of the base model a clip name is made from, or None when no suffix matches."""
    for suffix in suffixes:
        if suffix and len(name) > len(suffix) and name.endswith(suffix):
            return name[: -len(suffix)]
    return None


def summarize(job: RefreshJob) -> str:
    """Return the short line the button ends with: "124 models, 3 new", plus models without a picture."""
    text = f"{_count(len(job.models), 'model')}, {_count(job.new, 'new')}"
    failed = job.failed
    if failed:
        text += f"; {_count(len(failed), 'model')} without a picture"
    return text


def work_step(job: RefreshJob, budget: float = STEP_SECONDS, on_progress=None) -> bool:
    """Make pictures for up to ``budget`` seconds, then hand the counts to ``on_progress(done, total)``.

    This is one update of the button: the window gets a moment to draw, and the progress bar moves to the real
    number of finished models. ``budget=0`` does no work and reports the current counts. Returns True while models
    still wait.
    """
    deadline = time.monotonic() + budget
    while job.remaining and time.monotonic() < deadline:
        job.step()
    if on_progress is not None:
        on_progress(job.done, job.total)
    return bool(job.remaining)


def refresh(settings=None, profile=None, catalog_dir=None, cache_dir=None, library_dir=None) -> RefreshJob:
    """Refresh the library without the interface: build the catalog, then every picture and the assets, in one go.

    This is what ``--background`` and the tests use; the button in Blender does the same in steps so it can show
    progress. Raises like :meth:`RefreshJob.start` and :meth:`RefreshJob.finish`.
    """
    job = RefreshJob(
        settings=settings, profile=profile, catalog_dir=catalog_dir, cache_dir=cache_dir, library_dir=library_dir
    )
    job.start()
    while job.step():
        pass
    return job.finish()


def _count(number: int, word: str) -> str:
    """``"1 model"`` / ``"3 models"``; "new" is the same word for both numbers."""
    return f"{number} {word}" if word == "new" or number == 1 else f"{number} {word}s"


def _state_key(path) -> str:
    """What says "this model was in the last refresh": its full path, compared without case."""
    model = Path(path)
    try:
        return str(model.resolve()).casefold()
    except OSError:
        return str(model.absolute()).casefold()


def _read_state(folder: Path) -> set[str]:
    """The models of the last refresh; empty when there is no list yet or the file cannot be read."""
    try:
        data = json.loads((Path(folder) / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    models = data.get(STATE_KEY) if isinstance(data, dict) else None
    if not isinstance(models, list):
        return set()
    return {item for item in models if isinstance(item, str)}


def _write_state(folder: Path, paths) -> None:
    """Remember this catalog as the one the next refresh compares with.

    A cache folder that cannot be written must not fail the refresh: the catalog and the pictures are the job, the
    "new" count is a hint.
    """
    directory = Path(folder)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        data = {STATE_KEY: sorted(_state_key(path) for path in paths)}
        (directory / STATE_FILE).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except OSError as error:
        print(f"Kittens: cannot remember the library in {directory}: {error}")


def _claim(job) -> None:
    """Take the button for ``job``: a second click is grey until it is done."""
    global _running
    _running = (job, time.monotonic())


def _touch(job) -> None:
    """Say that ``job`` is still working (its progress bar moved)."""
    global _running
    if _running is not None and _running[0] is job:
        _running = (job, time.monotonic())


def _release(job) -> None:
    """Free the button again once its job has stopped."""
    global _running
    if _running is not None and _running[0] is job:
        _running = None


def _has_window(context) -> bool:
    """Whether the button can work in steps: a window to draw the progress in (not ``--background``)."""
    return not bpy.app.background and getattr(context, "window", None) is not None


def busy() -> bool:
    """True while a refresh works; one that stopped working (window closed, file loaded) frees its button."""
    return _running is not None and time.monotonic() - _running[1] < STALE_SECONDS


class KITTENS_OT_refresh_library(bpy.types.Operator):
    """Build the model catalog and make the missing preview pictures"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Read the model folders, make the missing preview pictures and show a short summary"
    bl_options = {"REGISTER"}

    # For scripts and tests; hidden, so the redo panel shows only the label. The panel button sends nothing.
    catalog_dir: bpy.props.StringProperty(
        name="Catalog folder",
        description="Where the Blender asset catalog is written",
        subtype="DIR_PATH",
        default="",
        options={"HIDDEN"},
    )
    cache_dir: bpy.props.StringProperty(
        name="Picture folder",
        description="Where the preview pictures are kept",
        subtype="DIR_PATH",
        default="",
        options={"HIDDEN"},
    )
    library_dir: bpy.props.StringProperty(
        name="Asset library folder",
        description="Where the Asset Browser library is written",
        subtype="DIR_PATH",
        default="",
        options={"HIDDEN"},
    )

    @classmethod
    def poll(cls, context):
        """One refresh at a time (the button greys out while one runs)."""
        return not busy()

    def execute(self, context):
        if busy():
            self.report({"WARNING"}, "The library is being refreshed already. Wait until it is done.")
            return {"CANCELLED"}
        job = RefreshJob(
            catalog_dir=self.catalog_dir or None,
            cache_dir=self.cache_dir or None,
            library_dir=getattr(self, "library_dir", "") or None,
        )
        try:
            job.start()
        except (library_module.LibraryError, previews_module.PreviewError, settings_module.SettingsError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self._job = job
        self._timer = None
        if not _has_window(context):
            return self._run_all(context)
        _claim(job)
        self._begin_progress(context)
        window_manager = context.window_manager
        # The timer is what wakes ``modal`` up: without it only mouse moves arrive and no picture is ever made.
        self._timer = window_manager.event_timer_add(TIMER_SECONDS, window=context.window)
        window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _remove_timer(self, context) -> None:
        """Stop the job's timer (once); a job that ends must not keep waking Blender up."""
        timer = getattr(self, "_timer", None)
        if timer is None:
            return
        self._timer = None
        try:
            context.window_manager.event_timer_remove(timer)
        except (AttributeError, ReferenceError, RuntimeError):
            pass

    def modal(self, context, event):
        try:
            return self._update(context, event)
        except Exception as error:  # noqa: BLE001 – an error must not leave the button greyed out for the session
            return self._stop(context, {"ERROR"}, f"Cannot refresh the library: {error}")

    def _update(self, context, event):
        """One update of the modal job: start it, stop it, or do the next piece of work."""
        if event.type == "ESC":
            done = _count(self._job.done, "model")
            return self._stop(context, {"WARNING"}, f"Library refresh stopped: {done} of {self._job.total} done")
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        more = work_step(self._job, on_progress=lambda done, _total: self._progress(context, done))
        if more:
            return {"RUNNING_MODAL"}
        return self._finish(context)

    def cancel(self, context):
        """Blender dropped the job (window closed, file loaded): free the button and the progress bar."""
        try:
            self._remove_timer(context)
        except Exception:  # noqa: BLE001 – a cancelled job has no window left to clean up
            pass
        try:
            self._end_progress(context)
        except Exception:  # noqa: BLE001 – a cancelled job has no window left to clean up
            pass
        if getattr(self, "_job", None) is not None:
            _release(self._job)

    def _run_all(self, context):
        """Do the whole job at once, for ``--background`` and a call without a window."""
        try:
            while self._job.step():
                pass
        except Exception as error:  # noqa: BLE001 – the caller gets one message, not a half job
            self.report({"ERROR"}, f"Cannot refresh the library: {error}")
            self._status(context, "")
            return {"CANCELLED"}
        return self._finish(context)

    def _finish(self, context):
        """End the progress bar, show the summary and free the button."""
        self._remove_timer(context)
        self._end_progress(context)
        _release(self._job)
        try:
            self._job.finish()
        except assets_module.AssetError as error:
            self._status(context, "")
            self.report({"ERROR"}, f"The pictures are made, but the Asset Browser library is not: {error}")
            return {"CANCELLED"}
        self.report({"INFO"}, self._job.summary)
        self._status(context, self._job.summary)
        return {"FINISHED"}

    def _stop(self, context, level, message):
        """End the progress bar, say why the job stopped and free the button."""
        self._remove_timer(context)
        self._end_progress(context)
        _release(self._job)
        self._status(context, "")
        self.report(level, message)
        return {"CANCELLED"}

    def _begin_progress(self, context) -> None:
        _touch(self._job)
        if bpy.app.background:
            return
        window_manager = context.window_manager
        window_manager.progress_begin(0, max(self._job.total, 1))
        window_manager.progress_update(0)

    def _progress(self, context, done: int) -> None:
        """Move the header's progress bar to the finished models and let the window draw it."""
        _touch(self._job)
        if bpy.app.background:
            return
        context.window_manager.progress_update(done)
        area = getattr(context, "area", None)
        if area is not None:
            area.tag_redraw()

    def _end_progress(self, context) -> None:
        if bpy.app.background:
            return
        context.window_manager.progress_end()

    def _status(self, context, text: str) -> None:
        """Keep the summary in the status bar (or clear it), where the user still sees it after the job."""
        workspace = getattr(context, "workspace", None)
        if workspace is None or not hasattr(workspace, "status_text_set"):
            return
        try:
            workspace.status_text_set(f"Kittens: {text}" if text else None)  # None clears the old line
        except (AttributeError, TypeError, RuntimeError):
            pass


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_refresh_library,
    "how_to": HOW_TO,
}
