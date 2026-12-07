# SPDX-License-Identifier: GPL-2.0-or-later
"""Import the saved model copies in a temporary Godot project (KIT-21).

``check.ps1 -Godot`` proves that the copies the check saved import in Godot, not only in Blender. This module copies
the saved ``.glb`` files into a throw-away Godot project inside the check's temp folder, writes a minimal
``project.godot`` and runs the Godot console named by ``settings.godot`` with

    <godot> --headless --path <temp project> --import

The game project is never used as the Godot project and nothing is written to it: the copies and Godot's ``.godot``
import cache live in the temp folder only.

Godot exits with 0 even when an import fails, so the exit code is not the verdict. A copy passes only when both

- Godot's own ``<copy>.glb.import`` says so: no ``valid=false`` and the scene it names in ``.godot/imported`` exists
  (Godot writes no scene when an import aborts), and
- its run logged no ``ERROR:`` line. A texture Godot cannot decode is reported as errors while the scene is still
  written, so the log is evidence of its own; warnings are ignored.

The first run imports every copy in one project, which is fast. Godot's errors cannot be attributed to one copy
there - a broken texture is reported long after the last import step and names no file - so when that run logs any
error, every copy is imported once more, alone in a fresh project. Then each row carries only its own Godot lines as
``found``. A single copy needs no second run.

One :class:`compare.CheckResult` per copy: ``check="godot.import"``, ``expected="imports without errors"``. Setup
problems (no ``godot`` in the settings, the named file missing, the import run not finishing) are one failed row
with ``model="*"`` and ``check="godot"``, so the run fails with a readable reason instead of claiming a success it
did not prove.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from compare import CheckResult

PROJECT_DIR = "godot"  # the shared project, inside the check's temp folder
SINGLE_DIR = "single"  # one project per copy when a shared run logged errors
MODEL_DIR = "models"  # where the copies go in a temp project
PROJECT_FILE = "project.godot"
IMPORT_TIMEOUT = 600  # seconds; a cold editor start plus a project's copies is far below this
MAX_MESSAGE = 500  # characters of Godot output kept in one report row
CHECK = "godot.import"
EXPECTED = "imports without errors"
SETUP_CHECK = "godot"
SETUP_EXPECTED = "the saved copies are imported in a temporary Godot project"

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_INVALID = re.compile(r"^valid=false$", re.MULTILINE)
_SCENE = re.compile(r'^path="(res://[^"]+)"$', re.MULTILINE)
_VERSION = re.compile(r"Godot Engine v(\d+\.\d+(?:\.\d+)?)")


@dataclass(frozen=True)
class _Copy:
    """One saved ``.glb`` in a temp project: whose model it is, its project and its file."""

    model: str
    project: Path
    path: Path


def check(models, settings, work_dir):
    """Return one row per saved copy; see the module docstring.

    ``models`` is a list of ``compare.SavedModel``, ``settings`` the local settings (``settings.godot`` names the
    Godot console) and ``work_dir`` the check's temp folder. No models means nothing to import: no rows.
    """
    models = list(models)
    if not models:
        return []

    godot = (settings.godot or "").strip()
    if not godot:
        return _setup_failure('no Godot path: set "godot" in modeler.local.json')
    executable = Path(godot)
    if not executable.is_file():
        return _setup_failure(f"the Godot console does not exist: {executable}")

    work = Path(work_dir)
    project = work / PROJECT_DIR
    game = settings.game_project_path
    if game is not None and _inside(project, game):
        return _setup_failure(f"the Godot project must not be inside the game project: {project}")

    try:
        copies = _project(project, models)
    except OSError as error:
        return _setup_failure(f"the temporary Godot project cannot be written: {error}")

    print(f"== Godot: importing {len(copies)} saved copy/copies", flush=True)
    output, problem = _run(executable, project)
    if problem is not None:
        return _setup_failure(problem)
    version = _version(output)

    rerun = len(copies) > 1 and bool(_errors(output))
    rows: list[CheckResult] = []
    for number, copy in enumerate(copies, start=1):
        if rerun:
            try:
                copy = _single(work / SINGLE_DIR / f"{number:03d}", copy)
            except OSError as error:
                return _setup_failure(f"the temporary Godot project cannot be written: {error}")
            output, problem = _run(executable, copy.project)
            if problem is not None:
                return _setup_failure(problem)
            version = _version(output) or version
        rows.append(_row(copy, output, version))

    imported = sum(1 for row in rows if row.passed)
    print(f"== Godot: {imported} of {len(rows)} copy/copies imported", flush=True)
    return rows


def _project(project: Path, models) -> list[_Copy]:
    """Write the shared project and copy every saved ``.glb`` into it."""
    _prepare(project)
    copies = []
    for number, saved in enumerate(models, start=1):
        path = project / MODEL_DIR / f"{number:03d}-{_safe_name(saved.model)}.glb"
        shutil.copyfile(saved.glb_path, path)
        copies.append(_Copy(saved.model, project, path))
    return copies


def _single(project: Path, copy: _Copy) -> _Copy:
    """A fresh project holding one copy, for a log that belongs to that copy alone."""
    _prepare(project)
    path = project / MODEL_DIR / copy.path.name
    shutil.copyfile(copy.path, path)
    return _Copy(copy.model, project, path)


def _prepare(project: Path) -> None:
    """Start the project from scratch: an old import cache must never answer for this run."""
    shutil.rmtree(project, ignore_errors=True)
    (project / MODEL_DIR).mkdir(parents=True)
    (project / PROJECT_FILE).write_text(
        'config_version=5\n\n[application]\n\nconfig/name="Kittens import check"\n',
        encoding="utf-8",
    )


def _run(executable: Path, project: Path) -> tuple[str, str | None]:
    """Run Godot's importer once; return its output (one stream, in order) and a setup problem, if any."""
    try:
        finished = subprocess.run(
            [str(executable), "--headless", "--path", str(project), "--import"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=IMPORT_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return "", f"Godot did not finish the import within {IMPORT_TIMEOUT} s"
    except OSError as error:
        return "", f"Godot could not be started: {error}"
    return finished.stdout or "", None


def _row(copy: _Copy, output: str, version: str) -> CheckResult:
    """One row: did Godot write an imported scene for this copy and log no error while doing it?"""
    passed, reason = _verdict(copy.path, copy.project)
    errors = _errors(output)
    if passed and not errors:
        return CheckResult(
            model=copy.model,
            check=CHECK,
            expected=EXPECTED,
            found=f"imported by Godot {version}" if version else "imported by Godot",
            passed=True,
        )
    return CheckResult(
        model=copy.model,
        check=CHECK,
        expected=EXPECTED,
        found=_error_text(errors) or reason,
        passed=False,
    )


def _verdict(copy_path: Path, project: Path) -> tuple[bool, str]:
    """Whether Godot's own ``.import`` file says this copy imported; a readable reason when it does not."""
    import_file = copy_path.with_name(copy_path.name + ".import")
    if not import_file.is_file():
        return False, f"Godot wrote no {import_file.name}"
    text = import_file.read_text(encoding="utf-8", errors="replace")
    if _INVALID.search(text):
        return False, f"{import_file.name} says valid=false"
    scene = _SCENE.search(text)
    if scene is None:
        return False, f"{import_file.name} names no imported scene"
    target = _project_path(project, scene.group(1))
    if target is None:
        return False, f"{import_file.name} names a scene outside the project: {scene.group(1)}"
    if not target.is_file() or target.stat().st_size == 0:
        return False, f"the imported scene {scene.group(1)} is missing"
    return True, ""


def _errors(output: str) -> list[str]:
    """Godot's ``ERROR:`` lines, without its colour codes; warnings are no evidence of a failed import."""
    return [
        line.strip()
        for line in _plain(output).splitlines()
        if line.strip().startswith("ERROR:")
    ]


def _error_text(errors: list[str]) -> str:
    """Godot repeats the same line for every texture channel; one copy is the message, the repetition is noise."""
    return _shorten("; ".join(dict.fromkeys(errors)))


def _plain(text: str) -> str:
    """Godot colours its progress lines; the parsing and the report want the bare text."""
    return _ANSI.sub("", text)


def _version(output: str) -> str:
    match = _VERSION.search(_plain(output))
    return match.group(1) if match else ""


def _project_path(project: Path, res_path: str) -> Path | None:
    """``res://x/y`` inside ``project``, or None for an absolute or escaping path."""
    if not res_path.startswith("res://"):
        return None
    relative = Path(res_path[len("res://") :])
    if relative.is_absolute() or ".." in relative.parts:
        return None
    return project / relative


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
    except ValueError:
        return False
    return True


def _setup_failure(message: str) -> list[CheckResult]:
    """The step cannot prove anything: one failed row that names why."""
    print(f"== Godot: {message}", flush=True)
    return [CheckResult(model="*", check=SETUP_CHECK, expected=SETUP_EXPECTED, found=message, passed=False)]


def _shorten(text: str) -> str:
    return text if len(text) <= MAX_MESSAGE else text[: MAX_MESSAGE - 3] + "..."


def _safe_name(text: str) -> str:
    """A file-name-safe model id; the copy's number prefix keeps sanitized ids apart."""
    cleaned = "".join(character if character.isalnum() or character in "-_. " else "_" for character in text)
    return cleaned.strip(" .") or "model"
