# SPDX-License-Identifier: GPL-2.0-or-later
"""Profile hooks: the core asks the active profile to build a fitting stage, show a fit in motion, apply a fit
(KIT-31), or save a person into the game (KIT-74).

A profile names its hook scripts in ``hooks`` (``MODELER.md``, "Profile file"): hook name -> a Python file relative
to the profile's root. That file defines a function with the hook's name; the function takes one
:class:`FitRequest` and returns a :class:`HookResult`. One file may hold several hooks. A game's own profile has
hooks only after the user allowed that game in the add-on preferences (KIT-64).

Calling a hook never raises for "this profile cannot do that": a profile without the hook, a hook file without the
function, or a hook that fails all come back as a :class:`HookResult` with a message the panel can show.

Hook files import nothing from Kittens (the add-on's package name differs between installs). Everything they need
comes on the request: the profile, the settings, an output folder, and :meth:`FitRequest.run_blender`, which runs a
script in a background Blender with the game project read-only and the script's own output folder sent to the temp
folder instead.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import tempfile
import traceback
from dataclasses import dataclass, field
from pathlib import Path

FIT_HOOKS = ("fit_stage", "fit_motion", "fit_apply")
PERSON_HOOKS = ("person_save",)
HOOKS = FIT_HOOKS + PERSON_HOOKS  # every hook name a profile may name in ``hooks``
WHAT = {
    "fit_stage": "building a fitting stage",
    "fit_motion": "showing a fit in motion",
    "fit_apply": "applying a fit",
    "person_save": "saving a person into the game",
}
RUNNER = Path(__file__).with_name("hook_runner.py")

DONE = "done"
NOT_SUPPORTED = "not supported"
REFUSED = "refused"  # the hook could run, but not with these inputs (e.g. applying without saving)
FAILED = "failed"


@dataclass
class HookResult:
    """What a hook did: its status, a message for the user, the files it wrote, and the Blender log if any."""

    status: str
    message: str
    outputs: list[Path] = field(default_factory=list)
    log: str = ""

    @property
    def ok(self) -> bool:
        return self.status == DONE

    @property
    def supported(self) -> bool:
        return self.status != NOT_SUPPORTED


@dataclass
class FitRequest:
    """One call of a hook, handed to the profile's hook function.

    ``target`` says what to work on and depends on the hook: the stage kind for ``fit_stage`` (e.g. "guns"), the
    pieces for ``fit_motion``, the stage file for ``fit_apply``, the person's ``.blend`` copy for ``person_save``.
    ``out_dir`` is a temp folder for the hook's files; ``save`` is True only when the user saves, so only then may a
    hook write into the game project.
    """

    hook: str
    profile: object
    settings: object
    target: object
    out_dir: Path
    save: bool = False
    options: dict = field(default_factory=dict)

    @property
    def game(self) -> Path | None:
        """The game project from the settings, or None."""
        return getattr(self.settings, "game_project_path", None)

    def done(self, message: str, outputs=(), log: str = "") -> HookResult:
        return HookResult(DONE, message, [Path(path) for path in outputs], log)

    def not_supported(self, message: str) -> HookResult:
        return HookResult(NOT_SUPPORTED, message)

    def refused(self, message: str) -> HookResult:
        return HookResult(REFUSED, message)

    def failed(self, message: str, log: str = "") -> HookResult:
        return HookResult(FAILED, message, log=log)

    def run_blender(
        self, script, args=(), *, blend=None, redirect=None, read_only=None, timeout=None
    ) -> subprocess.CompletedProcess:
        """Run ``script`` with ``args`` (after ``--``) in a background Blender and return the finished process.

        ``blend`` is opened first if given. ``redirect`` maps folders to folders: whatever the script saves under a
        key goes under its value instead. ``read_only`` lists folders the script must not write into otherwise
        (default: the game project, so a script that tries stops with an error); pass ``[]`` only when saving.
        See ``hook_runner.py`` for which writes are watched. Output is text in ``stdout`` / ``stderr``.
        """
        if read_only is None:
            read_only = [self.game] if self.game is not None else []
        job = {
            "script": str(Path(script).resolve()),
            "args": [str(arg) for arg in args],
            "redirect": [[str(Path(a).resolve()), str(Path(b).resolve())] for a, b in (redirect or {}).items()],
            "read_only": [str(Path(folder).resolve()) for folder in read_only],
        }
        handle, job_file = tempfile.mkstemp(prefix=f"kittens_{self.hook}_", suffix=".json")
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(job, file)
        command = [_blender(self.settings), "-b", "--factory-startup"]
        if blend is not None:
            command.append(str(blend))
        command += ["--python-exit-code", "1", "-P", str(RUNNER), "--", job_file]
        try:
            return subprocess.run(
                command,
                cwd=str(self.out_dir),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        finally:
            os.remove(job_file)


def hook_script(profile, name: str) -> Path | None:
    """The hook file the profile names for ``name``, resolved against the profile's root, or None."""
    script = (getattr(profile, "hooks", None) or {}).get(name) if profile is not None else None
    return Path(profile.root) / script if script else None


def supported(profile, name: str) -> bool:
    """Whether the profile names a hook file for ``name`` and the file exists (the file is not run)."""
    script = hook_script(profile, name)
    return script is not None and script.is_file()


def has_hooks(profile) -> bool:
    """Whether the profile supports at least one fit hook."""
    return any(supported(profile, name) for name in FIT_HOOKS)


def fit_stage(profile, what, *, settings=None, out_dir=None, **options) -> HookResult:
    """Ask the profile to build a fitting stage for ``what`` (a group the profile knows, e.g. "guns").

    A fitting stage is a ``.blend`` in which the models stand as the game shows them (a gun in the hands in the
    aiming pose), ready to be moved into place by hand. It is written into ``out_dir`` (a new temp folder when
    None) and listed in the result's ``outputs``. ``options`` are passed on to the hook (e.g. ``person``).
    """
    return call("fit_stage", profile, what, settings=settings, out_dir=out_dir, options=options)


def fit_motion(profile, pieces, *, settings=None, out_dir=None, **options) -> HookResult:
    """Ask the profile to show ``pieces`` (one name or a list) on a moving person, as pictures in ``out_dir``.

    Nothing in the game project changes; the result's ``outputs`` lists the pictures.
    """
    return call("fit_motion", profile, pieces, settings=settings, out_dir=out_dir, options=options)


def fit_apply(profile, stage, *, settings=None, save=False, out_dir=None, **options) -> HookResult:
    """Ask the profile to carry what was moved in the fitting stage ``stage`` (a ``.blend``) into the models.

    Applying writes into the game project, so a hook only does that with ``save=True`` (the user saves); without
    it the hook may refuse or only report what it would change.
    """
    return call("fit_apply", profile, stage, settings=settings, out_dir=out_dir, save=save, options=options)


def person_save(profile, person, *, settings=None, save=False, out_dir=None, **options) -> HookResult:
    """Ask the profile to write the person in ``person`` (a ``.blend`` copy of the open file) into the game.

    The hook decides where the game wants a person: its editable source, its ``.glb`` and a record of the person's
    choices (head, hair, beard, skin – option ``choices``, kind -> name or None) that the game's rebuild can read.
    Option ``name`` is the person's model name. With ``save=True`` (the user saves) the hook writes and lists the
    files in ``outputs``; without it the hook writes nothing and lists the files it would write, so the tool can
    ask first. Same rules as the fit hooks: a profile without the hook gives "not supported", a broken hook
    "failed", never an exception.
    """
    return call("person_save", profile, person, settings=settings, out_dir=out_dir, save=save, options=options)


def call(name, profile, target, *, settings=None, out_dir=None, save=False, options=None) -> HookResult:
    """Run the profile's hook ``name`` and return its :class:`HookResult`; never raises for a missing hook."""
    if name not in HOOKS:
        raise ValueError(f"unknown hook {name!r}; known: {', '.join(HOOKS)}")
    what = WHAT[name]
    if profile is None:
        return HookResult(NOT_SUPPORTED, f"No profile is active, so {what} is not supported.")
    script = hook_script(profile, name)
    if script is None:
        hint = (
            " This game's hook scripts were skipped: allow the game in the add-on preferences."
            if getattr(profile, "hooks_skipped", False)
            else ""
        )
        return HookResult(NOT_SUPPORTED, f"Profile '{profile.name}' does not support {what}.{hint}")
    if not script.is_file():
        return HookResult(FAILED, f"Profile '{profile.name}' names {script.name} for {name}, but it does not exist.")
    try:
        function = getattr(_load(script, profile), name, None)
    except Exception as error:  # a broken hook file must not break the panel
        return HookResult(FAILED, f"Cannot load {script.name} of profile '{profile.name}': {error}",
                          log=traceback.format_exc())
    if not callable(function):
        return HookResult(NOT_SUPPORTED, f"{script.name} of profile '{profile.name}' has no {name} function.")

    if settings is None:
        from . import settings as settings_module

        try:
            settings = settings_module.load()
        except settings_module.SettingsError:
            settings = settings_module.Settings()
    out = Path(out_dir) if out_dir is not None else Path(tempfile.mkdtemp(prefix=f"kittens_{name}_"))
    out.mkdir(parents=True, exist_ok=True)
    request = FitRequest(name, profile, settings, target, out, save, dict(options or {}))
    try:
        result = function(request)
    except Exception as error:
        return HookResult(FAILED, f"The {name} hook of profile '{profile.name}' failed: {error}",
                          log=traceback.format_exc())
    if result is None:
        return request.done(f"{name} finished.")
    if not isinstance(result, HookResult):
        return HookResult(FAILED, f"The {name} hook returned {type(result).__name__}, not a result.")
    return result


def _load(script: Path, profile):
    """Load a hook file as a fresh module, so a changed file is used on the next call."""
    module_name = f"kittens_hooks_{profile.id}_{script.stem}"
    spec = importlib.util.spec_from_file_location(module_name, script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _blender(settings) -> str:
    """The Blender to run hook scripts with: this one when inside Blender, else the one in the settings."""
    try:
        import bpy

        if bpy.app.binary_path:
            return bpy.app.binary_path
    except ImportError:
        pass
    blender = getattr(settings, "blender", "")
    if not blender:
        raise RuntimeError('No Blender to run the hook with: set "blender" in modeler.local.json.')
    return blender


def register():
    pass


def unregister():
    pass
