# SPDX-License-Identifier: GPL-2.0-or-later
"""Tool "Refresh library" (KIT-30): one button brings the whole model library up to date.

The button does in one step what the two core parts offer on their own: ``core/library.py`` builds the catalog of
every model of the active profile, and ``core/previews.py`` makes the picture of every model that has none yet (or
whose file changed since). The pictures are made **one model per step** instead of in one long call, so Blender
keeps drawing while the button works: a progress bar in the header shows how many models are done, Esc stops the
job, and the status bar plus a report line show the short summary, e.g. "124 models, 3 new". The panel
(``ui/panel.py``) has no room for the summary and belongs to another issue.

"3 new" counts the models the catalog did not have at the last refresh. Which models those were is remembered in
``library.json`` in the preview cache folder – outside the repository and the game project, like the pictures.

``--background`` has no interface to keep alive, so :func:`refresh` and the button then do the whole job at once.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import bpy

from ..core import library as library_module
from ..core import previews as previews_module

NAME = "Refresh library"
SECTION = "Library"
BL_IDNAME = "kittens.refresh_library"
HOW_TO = (
    "Click this button: Kittens reads all model folders, makes the missing preview pictures and shows how many "
    "models there are and how many are new since the last refresh."
)
STATE_FILE = "library.json"  # the models of the last refresh, kept next to the preview pictures
STATE_KEY = "models"
STEP_SECONDS = 0.15  # how much work one update may do before Blender draws again


@dataclass
class Refresh:
    """What one refresh found and did."""

    models: list = field(default_factory=list)  # library.ModelEntry, the whole catalog
    pictures: list = field(default_factory=list)  # previews.Preview, one per model that was done
    new: int = 0  # models the previous refresh did not have
    summary: str = ""  # the short line the button ends with

    @property
    def failed(self) -> list:
        """The models that got no picture, with the reason."""
        return [picture for picture in self.pictures if not picture.ok]

    @property
    def rendered(self) -> int:
        """How many pictures this refresh made (a picture taken from the cache does not count)."""
        return sum(1 for picture in self.pictures if picture.rendered)


class RefreshJob:
    """One refresh in steps: build the catalog, then one preview picture per :meth:`step`.

    The progress bar is fed from :attr:`done` and :attr:`total`, so it shows the real work and ends at the real
    end – a model that failed is still a finished step. A cancelled job keeps the created pictures but not the
    "new" list, so the models stay new until a full refresh remembers them.
    """

    def __init__(self, settings=None, profile=None, catalog_dir=None, cache_dir=None):
        self.settings = settings
        self.profile = profile
        self.catalog_dir = catalog_dir
        self.cache_dir = cache_dir
        self.result = Refresh()
        self.queue: list = []  # the models still waiting for their picture
        self.total = 0
        self.done = 0

    @property
    def state_dir(self) -> Path:
        """The folder the "new" list lives in: the preview cache folder, outside the repository."""
        return Path(self.cache_dir) if self.cache_dir is not None else previews_module.default_cache_dir()

    @property
    def remaining(self) -> int:
        """How many models are still waiting for their picture."""
        return len(self.queue)

    def start(self) -> Refresh:
        """Build the catalog and queue every model.

        Raises :class:`kittens.core.library.LibraryError` when there is no game project or profile to read.
        """
        models = library_module.build(
            profile=self.profile, settings=self.settings, catalog_dir=self.catalog_dir
        )
        paths = [entry.glb_path for entry in models]
        previous = _read_state(self.state_dir)
        self.result.models = models
        self.result.new = sum(1 for path in paths if _state_key(path) not in previous)
        self.queue = list(paths)
        self.total = len(self.queue)
        self.done = 0
        return self.result

    def step(self) -> bool:
        """Make the picture of the next model and return whether more models wait."""
        if not self.queue:
            return False
        model = self.queue.pop(0)
        self.result.pictures.append(previews_module.render([model], cache_dir=self.cache_dir)[0])
        self.done += 1
        return bool(self.queue)

    def finish(self) -> Refresh:
        """Write the summary and remember this catalog as the one the next refresh compares with."""
        self.result.summary = summarize(self.result)
        _write_state(self.state_dir, [entry.glb_path for entry in self.result.models])
        return self.result


def summarize(result: Refresh) -> str:
    """Return the short line the button ends with: "124 models, 3 new", plus models without a picture."""
    text = f"{_count(len(result.models), 'model')}, {_count(result.new, 'new')}"
    failed = result.failed
    if failed:
        text += f"; {_count(len(failed), 'model')} without a picture"
    return text


def refresh(settings=None, profile=None, catalog_dir=None, cache_dir=None) -> Refresh:
    """Refresh the library without the interface: build the catalog, then every picture, in one go.

    This is what ``--background`` and the tests use; the button in Blender does the same in steps so it can show
    progress. Raises like :meth:`RefreshJob.start`.
    """
    job = RefreshJob(settings=settings, profile=profile, catalog_dir=catalog_dir, cache_dir=cache_dir)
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


class KITTENS_OT_refresh_library(bpy.types.Operator):
    """Build the model catalog and make the missing preview pictures"""

    bl_idname = BL_IDNAME
    bl_label = NAME
    bl_description = "Read the model folders, make the missing preview pictures and show a short summary"
    bl_options = {"REGISTER"}

    # For scripts and tests: the panel button leaves both empty, so the default folders apply.
    catalog_dir: bpy.props.StringProperty(
        name="Catalog folder",
        description="Where the Blender asset catalog is written",
        subtype="DIR_PATH",
        default="",
    )
    cache_dir: bpy.props.StringProperty(
        name="Picture folder",
        description="Where the preview pictures are kept",
        subtype="DIR_PATH",
        default="",
    )

    def execute(self, context):
        job = RefreshJob(
            catalog_dir=self.catalog_dir or None,
            cache_dir=self.cache_dir or None,
        )
        try:
            job.start()
        except (library_module.LibraryError, previews_module.PreviewError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self._job = job
        if bpy.app.background or getattr(context, "window", None) is None:
            return self._run_all(context)
        self._progress(context, begin=True)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "ESC":
            self._progress(context, end=True)
            self._status(context, "")
            self.report(
                {"WARNING"},
                f"Library refresh stopped: {_count(self._job.done, 'model')} of {self._job.total} done",
            )
            return {"CANCELLED"}
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        try:
            self._work()
        except Exception as error:  # noqa: BLE001 – the progress bar must never keep running
            self._progress(context, end=True)
            self.report({"ERROR"}, f"Cannot refresh the library: {error}")
            return {"CANCELLED"}
        if self._job.remaining:
            return {"RUNNING_MODAL"}
        return self._finish(context)

    def _run_all(self, context):
        """Do the whole job at once, for ``--background`` and a call without a window."""
        try:
            while self._job.step():
                pass
        except Exception as error:  # noqa: BLE001 – the caller gets one message, not a half job
            self.report({"ERROR"}, f"Cannot refresh the library: {error}")
            return {"CANCELLED"}
        return self._finish(context)

    def _work(self) -> None:
        """Make pictures for up to :data:`STEP_SECONDS`, then let Blender draw again."""
        deadline = time.monotonic() + STEP_SECONDS
        while self._job.remaining and time.monotonic() < deadline:
            self._job.step()

    def _finish(self, context):
        self._progress(context, end=True)
        result = self._job.finish()
        self.report({"INFO"}, result.summary)
        self._status(context, result.summary)
        return {"FINISHED"}

    def _progress(self, context, begin: bool = False, end: bool = False) -> None:
        """Feed the header's progress bar; nothing to show without an interface."""
        if bpy.app.background:
            return
        window_manager = context.window_manager
        if begin:
            window_manager.progress_begin(0, max(self._job.total, 1))
        if end:
            window_manager.progress_end()
            return
        window_manager.progress_update(self._job.done)
        area = getattr(context, "area", None)
        if area is not None:
            area.tag_redraw()

    def _status(self, context, text: str) -> None:
        """Keep the summary in the status bar (or clear it), where the user still sees it after the job."""
        workspace = getattr(context, "workspace", None)
        if workspace is None or not hasattr(workspace, "status_text_set"):
            return
        try:
            workspace.status_text_set(f"Kittens: {text}" if text else "")
        except (AttributeError, RuntimeError):
            pass


TOOL = {
    "name": NAME,
    "section": SECTION,
    "operator": KITTENS_OT_refresh_library,
    "how_to": HOW_TO,
}
