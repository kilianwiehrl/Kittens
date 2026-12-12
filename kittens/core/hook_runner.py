# SPDX-License-Identifier: GPL-2.0-or-later
"""Runs one hook script in a background Blender with chosen folders read-only (KIT-31).

Started by :meth:`kittens.core.hooks.FitRequest.run_blender`, never imported by the add-on:

    blender -b --factory-startup [file.blend] --python-exit-code 1 -P hook_runner.py -- <job.json>

The job file names the script, its arguments (the script sees them after ``--`` in ``sys.argv``), ``redirect`` pairs
(whatever the script saves under the first folder goes under the second instead) and ``read_only`` folders. What is
watched: Python's ``open`` for writing, ``os.makedirs``, ``os.remove`` / ``unlink`` / ``replace`` / ``rename``,
``shutil`` copies (they use ``open``), and Blender saving the open file (``bpy.ops.wm.save_mainfile`` /
``save_as_mainfile``). A watched write into a read-only folder stops the script with ``PermissionError``. Renders,
image saves and exports are not watched: a hook gives such scripts an output folder of its own.
"""

import builtins
import json
import os
import runpy
import shutil  # noqa: F401  (imported before the patch, so its copies go through the guarded open)
import sys

REAL_MAKEDIRS = os.makedirs  # the guard makes redirected folders itself, unwatched


def _key(path) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def _inside(path, folder) -> bool:
    path, folder = _key(path), _key(folder)
    return path == folder or path.startswith(folder.rstrip("\\/") + os.sep)


class Guard:
    """Decides where a write goes: redirected, refused (read-only), or unchanged."""

    def __init__(self, redirect, read_only):
        self.redirect = [(os.path.abspath(a), os.path.abspath(b)) for a, b in redirect]
        self.read_only = [os.path.abspath(folder) for folder in read_only]

    def target(self, path):
        if isinstance(path, bytes):
            path = os.fsdecode(path)
        path = os.path.abspath(os.fspath(path))
        for folder, to in self.redirect:
            if _inside(path, folder):
                new = os.path.join(to, os.path.relpath(path, folder))
                REAL_MAKEDIRS(os.path.dirname(new), exist_ok=True)
                print(f"KITTENS-REDIRECT {path} -> {new}")
                return new
        for folder in self.read_only:
            if _inside(path, folder):
                raise PermissionError(f"Kittens keeps {folder} read-only here: {path} was not written.")
        return path


def install(guard: Guard) -> None:
    """Route the watched writes through ``guard``."""
    real_open, real_makedirs = builtins.open, REAL_MAKEDIRS

    def guarded_open(file, mode="r", *args, **kwargs):
        if isinstance(file, (str, bytes, os.PathLike)) and any(flag in mode for flag in "wax+"):
            file = guard.target(file)
        return real_open(file, mode, *args, **kwargs)

    def guarded_makedirs(name, mode=0o777, exist_ok=False):
        if os.path.isdir(name) and exist_ok:
            return None  # nothing is written
        return real_makedirs(guard.target(name), mode, exist_ok)

    def one_path(real):
        def guarded(path, *args, **kwargs):
            return real(guard.target(path), *args, **kwargs)

        return guarded

    def two_paths(real):
        def guarded(source, target, *args, **kwargs):
            return real(guard.target(source), guard.target(target), *args, **kwargs)

        return guarded

    builtins.open = guarded_open
    os.makedirs = guarded_makedirs
    os.remove = one_path(os.remove)
    os.unlink = one_path(os.unlink)
    os.replace = two_paths(os.replace)
    os.rename = two_paths(os.rename)

    import bpy

    real_wm = bpy.ops.wm

    class GuardedWm:
        """``bpy.ops.wm`` with the two file saves sent through the guard; everything else is unchanged."""

        def __getattr__(self, name):
            return getattr(real_wm, name)

        def save_as_mainfile(self, *args, **kwargs):
            kwargs["filepath"] = guard.target(kwargs.get("filepath") or bpy.data.filepath)
            return real_wm.save_as_mainfile(*args, **kwargs)

        def save_mainfile(self, *args, **kwargs):
            path = kwargs.get("filepath") or bpy.data.filepath
            new = guard.target(path)
            if _key(new) != _key(path):
                kwargs["filepath"] = new
            return real_wm.save_mainfile(*args, **kwargs)

    bpy.ops.wm = GuardedWm()


def main() -> None:
    with open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8") as file:
        job = json.load(file)
    install(Guard(job["redirect"], job["read_only"]))
    sys.argv = [job["script"], "--", *job["args"]]
    runpy.run_path(job["script"], run_name="__main__")
    print("KITTENS-HOOK-DONE")


if __name__ == "__main__":
    main()
