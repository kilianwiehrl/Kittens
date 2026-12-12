# SPDX-License-Identifier: GPL-2.0-or-later
"""Open, save and compare every model of the active profile (KIT-19).

``check.ps1`` starts this file in headless Blender. For every ``.glb`` under the active profile's
``model_folders`` it

1. opens the model with :func:`kittens.core.open_model.open_model` (the editable ``.blend`` source when the profile
   names one, otherwise the imported ``.glb``),
2. measures it (``compare.measure``, rest pose, visible geometry only),
3. saves it into the temp folder with :func:`kittens.core.save_model.save_model` (the copies are not the game, so
   the check passes ``hand_edited=True``; the game project is never written to),
4. reopens the saved ``.blend`` and ``.glb`` and compares size, vertex count (exact in the ``.blend``, welded
   surface vertices in the ``.glb``), triangles, materials, markers, bones and animations with the original,
5. when a source was opened, also compares the game's own ``.glb`` with that source for bounds, markers and bones,
   so a stale or accidentally scaled game copy fails the check too (the game build may bake the source's mesh);
6. a model without a source of its own - an animation-only clip - is compared with its base model's source
   (``base_rules``) for the rig and the bones its animation drives; without a base model it is a ``base.source``
   difference, so a model the check cannot compare with anything never passes silently.

The result list (``model, check, expected, found, passed``) is written as JSON and as a readable Markdown report
(``reports/check-<date>.md``) with the totals and one line per failure. Failures listed in
``check/exceptions.txt`` are known: they stay in the report but do not make the run fail. A full run also prints
and lists every exception that matched no failure (a warning: the exit code does not change); a filtered run
says that the list was not checked. A difference makes Blender exit 1; a setup problem (no settings, profile,
game project, models or a broken exceptions file) exits 2.
``--godot`` calls ``check/godot_import.py`` after the model checks (KIT-21).

Run it through ``check.ps1``; it is not a Blender add-on operator and needs no registered tool.

JSON shape::

    {
      "profile": {"id": "...", "name": "...", "origin": "from the game project", "file": "...", "format": 1},
      "game_project": "...",
      "filter": "",
      "unused_exceptions": [{"model": "...", "check": "...", "reason": "...", "line": 12}],
      "unused_exceptions_checked": true,
      "generated_at": "...",
      "models": [{"model": "...", "path": "...", "passed": true, "checks": 17, "failures": 0, "known": 0}],
      "results": [{"model": "...", "check": "...", "expected": "...", "found": "...", "passed": true,
                   "known": false}],
      "summary": {"models": 0, "passed": 0, "failed": 0, "checks": 0, "differences": 0, "known": 0,
                  "unresolved": 0, "global_failures": 0, "global_known": 0, "global_unresolved": 0,
                  "result": "PASS", "godot": false}
    }
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

CHECK_DIR = Path(__file__).resolve().parent
REPO_ROOT = CHECK_DIR.parent
for _path in (str(REPO_ROOT), str(CHECK_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import compare  # noqa: E402
import report  # noqa: E402
from kittens.core import open_model  # noqa: E402
from kittens.core import profiles as profiles_module  # noqa: E402
from kittens.core import save_model  # noqa: E402
from kittens.core import settings as settings_module  # noqa: E402

NO_GAME = settings_module.Settings()  # the saved copy must be read itself, never resolved to a game source


class CheckError(Exception):
    """The check cannot start: no settings, profile, game project or matching model."""


@dataclass
class ModelRun:
    """One checked model; ``passed`` means it does not block the run (a known-only model passes)."""

    model: str
    path: str
    passed: bool
    checks: int
    failures: int
    known: int


@dataclass
class RunResult:
    """Everything one check run produced."""

    profile_id: str
    profile_name: str
    models: list[str]
    results: list[compare.CheckResult]
    model_runs: list[ModelRun]
    temp_dir: Path
    known: dict[tuple[str, str], str]
    report_path: Path

    @property
    def failures(self) -> list[compare.CheckResult]:
        return [result for result in self.results if not result.passed]

    @property
    def unknown_failures(self) -> list[compare.CheckResult]:
        return [row for row in self.failures if (row.model, row.check) not in self.known]

    @property
    def exit_code(self) -> int:
        return 1 if self.unknown_failures else 0


def run_check(
    settings: settings_module.Settings | None = None,
    profile: profiles_module.Profile | None = None,
    temp_dir: str | Path | None = None,
    filter: str = "",
    godot: bool = False,
    results_path: str | Path | None = None,
    exceptions_path: str | Path | None = None,
    log=print,
) -> RunResult:
    """Check every model of ``profile`` and return the rows; see the module docstring.

    ``settings`` and ``profile`` default to the active ones from ``modeler.local.json``. ``temp_dir`` defaults to a
    new folder in the system temp; the caller removes it (``check.ps1`` does). ``filter`` keeps only models whose
    id contains that text (case-insensitive). The JSON result list is written to ``results_path``, default
    ``<temp_dir>/check-results.json``. The Markdown report is written next to it as ``check-<date>.md``.
    ``exceptions_path`` defaults to ``check/exceptions.txt``; a failure listed there is known and does not fail
    the run.
    """
    settings = settings if settings is not None else settings_module.load()
    profile = profile if profile is not None else _active_profile(settings)
    game = settings.game_project_path
    if game is None or not game.is_dir():
        raise CheckError(
            "The game project from the settings file is not a folder. Set \"game_project\" in modeler.local.json "
            "or pass -Settings to check.ps1."
        )
    exceptions = report.load_exceptions(exceptions_path)
    known = report.known_reasons(exceptions)
    temp = Path(temp_dir) if temp_dir is not None else Path(tempfile.mkdtemp(prefix="kittens-check-"))
    temp.mkdir(parents=True, exist_ok=True)

    paths = _model_paths(profile, game)
    if filter:
        wanted = filter.casefold()
        paths = [path for path in paths if wanted in _model_id(path, profile, game).casefold()]
    if not paths:
        scope = f' matching "{filter}"' if filter else ""
        raise CheckError(f"Profile '{profile.id}' has no .glb models{scope} under {game}.")

    log(f"== Profile: {profile.name} ({profile.origin})")
    log(f"== {len(paths)} model(s) of profile '{profile.id}'")
    log(f"== Saving copies to {temp}")

    results: list[compare.CheckResult] = []
    saved_models: list[compare.SavedModel] = []
    model_runs: list[ModelRun] = []
    total = len(paths)
    for number, path in enumerate(paths, start=1):
        model = _model_id(path, profile, game)
        log(f"[{number:3}/{total}] {model}", end=" ... ")
        try:
            rows, saved_model = _check_model(number, model, path, profile, settings, temp)
        except Exception as error:  # noqa: BLE001 - one model must not stop the run
            rows = [compare.failure(model, "check", "the model is checked", _error(error))]
            saved_model = None
        results.extend(rows)
        if saved_model is not None:
            saved_models.append(saved_model)
        failures = [row for row in rows if not row.passed]
        unresolved = [row for row in failures if (row.model, row.check) not in known]
        model_runs.append(
            ModelRun(
                model=model,
                path=_relative(path, game),
                passed=not unresolved,
                checks=len(rows),
                failures=len(failures),
                known=len(failures) - len(unresolved),
            )
        )
        if not failures:
            log("PASS")
        elif not unresolved:
            log(f"KNOWN ({len(failures)} known difference(s))")
        else:
            log(f"FAIL ({len(unresolved)} difference(s), {len(failures) - len(unresolved)} known)")

    if godot:
        results = _run_godot(saved_models, settings, temp, results, log)
    _apply_known(model_runs, results, known)

    failures = [result for result in results if not result.passed]
    known_failures = [row for row in failures if (row.model, row.check) in known]
    unresolved = [row for row in failures if (row.model, row.check) not in known]
    for title, rows in (("Known failures", known_failures), ("Failures", unresolved)):
        if rows:
            log("")
            log(f"== {title}")
            _print_rows(rows, log)

    # An entry that matched no failure is stale and could hide the same problem if it came back. Only a full run
    # can judge that: a filtered run did not check most entries, and a run without --godot did not run the Godot
    # checks, so their entries are left out. This is a warning, so the exit code stays.
    unused = [] if filter else report.unused_exceptions(exceptions, results, godot)
    if unused:
        source = Path(exceptions_path) if exceptions_path is not None else report.DEFAULT_EXCEPTIONS
        log("")
        log(f"== Warning: {len(unused)} unused exception(s) in {source}")
        log("   No failure matched them; the exit code does not change.")
        for entry in unused:
            log(f"  line {entry.line}: {entry.model} | {entry.check}: {entry.reason}")

    passed_models = sum(1 for run in model_runs if run.passed)
    log("")
    log(
        f"== {len(model_runs)} model(s): {passed_models} passed, {len(model_runs) - passed_models} failed; "
        f"{len(results)} check(s), {len(failures)} difference(s), {len(known_failures)} known"
    )

    generated_at = datetime.now(timezone.utc)
    result_path = Path(results_path) if results_path is not None else temp / "check-results.json"
    _write_results(
        result_path,
        profile,
        game,
        filter,
        godot,
        model_runs,
        results,
        known,
        unused,
        generated_at,
        exceptions_checked=not filter,
    )
    report_file = result_path.parent / report.report_name(generated_at)
    try:
        report.write_report(
            report_file,
            f"{profile.name} ({profile.origin})",
            [run.model for run in model_runs],
            results,
            known,
            generated_at,
            filter_text=filter,
            exception_entries=exceptions,
            godot=godot,
        )
    except OSError as error:
        raise CheckError(f"The report could not be written: {error}") from error
    log(f"== Results: {result_path}")
    log(f"== Report: {report_file}")
    return RunResult(
        profile_id=profile.id,
        profile_name=profile.name,
        models=[run.model for run in model_runs],
        results=results,
        model_runs=model_runs,
        temp_dir=temp,
        known=known,
        report_path=report_file,
    )


def _check_model(
    number: int,
    model: str,
    path: Path,
    profile: profiles_module.Profile,
    settings: settings_module.Settings,
    temp: Path,
) -> tuple[list[compare.CheckResult], compare.SavedModel | None]:
    """Open, measure and save one model; return its rows and the saved ``.glb`` (if any)."""
    rows: list[compare.CheckResult] = []
    try:
        opened = open_model.open_model(path, profile, settings)
        original = compare.measure()
    except Exception as error:  # noqa: BLE001 - a broken model becomes a report line
        return [compare.failure(model, "open", "the model opens", _error(error))], None

    target = temp / "saved" / f"{number:03}-{_safe_name(model)}"  # the number keeps sanitized ids apart
    try:
        saved = save_model.save_model(
            target,
            path.stem,
            hand_edited=True,  # the target is the temp folder, never the game's protected models
            profile=profile,
            settings=settings,
        )
    except Exception as error:  # noqa: BLE001 - a refused save becomes a report line
        return [*rows, compare.failure(model, "save", "the model saves into the temp folder", _error(error))], None
    saved_model = compare.SavedModel(model=model, glb_path=saved.glb_path)

    try:
        open_model.open_model(saved.blend_path, profile, NO_GAME)
        rows.extend(compare.compare_saved_blend(model, original, compare.measure()))
    except Exception as error:  # noqa: BLE001
        rows.append(compare.failure(model, "saved blend.open", "the saved .blend opens", _error(error)))

    try:
        open_model.open_model(saved.glb_path, profile, NO_GAME)
        rows.extend(compare.compare_saved_glb(model, original, compare.measure()))
    except Exception as error:  # noqa: BLE001
        rows.append(compare.failure(model, "saved glb.open", "the saved .glb opens", _error(error)))

    if Path(opened).resolve() != Path(path).resolve():
        # A source was opened; the game's own .glb must agree with it.
        try:
            open_model.open_model(path, profile, NO_GAME)
            rows.extend(compare.compare_game(model, original, compare.measure()))
        except Exception as error:  # noqa: BLE001
            rows.append(compare.failure(model, "game.open", "the game's .glb opens", _error(error)))
    else:
        # No source of its own: an animation-only clip must still match the base model it was exported from.
        base_source = open_model.find_base(path, profile, settings)
        if base_source is None:
            rows.append(
                compare.failure(
                    model,
                    "base.source",
                    "a .blend source or a base model",
                    "none - the model is compared only with its own copy",
                )
            )
        else:
            try:
                open_model.open_model(base_source, profile, NO_GAME)
                rows.extend(compare.compare_base(model, compare.measure(), original))
            except Exception as error:  # noqa: BLE001
                rows.append(compare.failure(model, "base.open", "the base model's source opens", _error(error)))

    return rows, saved_model


def _run_godot(
    saved_models: list[compare.SavedModel],
    settings: settings_module.Settings,
    temp: Path,
    results: list[compare.CheckResult],
    log,
) -> list[compare.CheckResult]:
    """Call the KIT-21 Godot step and add its rows to the run."""
    if not saved_models:
        log("== Godot: no saved copies to import")
        return results
    try:
        import godot_import  # noqa: PLC0415 - only needed with -Godot

        godot_rows = list(godot_import.check(saved_models, settings, temp))
    except Exception as error:  # noqa: BLE001 - a broken Godot step is a failed result, not a traceback
        godot_rows = [compare.failure("*", "godot", "the Godot import check runs", _error(error))]
    results.extend(godot_rows)
    return results


def _apply_known(model_runs: list[ModelRun], results: list[compare.CheckResult], known) -> None:
    """Recompute every model's counts after all rows (Godot included) and apply known exceptions."""
    for run in model_runs:
        rows = [row for row in results if row.model == run.model]
        failed = [row for row in rows if not row.passed]
        unresolved = [row for row in failed if (row.model, row.check) not in known]
        run.checks = len(rows)
        run.failures = len(failed)
        run.known = len(failed) - len(unresolved)
        run.passed = not unresolved


def _print_rows(rows: list[compare.CheckResult], log) -> None:
    """Print failure rows grouped by model, one line per row."""
    current = None
    for row in rows:
        if row.model != current:
            log(row.model)
            current = row.model
        log(f"  {row.check}: expected {row.expected}; found {row.found}")


def _active_profile(settings: settings_module.Settings) -> profiles_module.Profile:
    """The active profile: the game project's own first, else the built-in one named in the settings."""
    try:
        return profiles_module.load_active(settings)
    except profiles_module.ProfileError as error:
        raise CheckError(str(error)) from error


def _model_paths(profile: profiles_module.Profile, game: Path) -> list[Path]:
    """Every ``.glb`` directly inside the profile's model folders, sorted by path."""
    found: dict[Path, Path] = {}
    for pattern in profile.model_folders:
        for folder in sorted(game.glob(pattern)):
            if not folder.is_dir():
                continue
            for model in sorted(folder.glob("*.glb")):
                found[model.resolve()] = model
    return [found[key] for key in sorted(found, key=lambda item: item.as_posix().casefold())]


def _model_id(path: Path, profile: profiles_module.Profile, game: Path) -> str:
    parts = open_model.model_parts(path, profile, game)
    if parts["module"] and parts["kind"]:
        return f'{parts["module"]}/{parts["kind"]}/{parts["name"]}'
    return _relative(path, game) or path.name


def _relative(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _safe_name(text: str) -> str:
    cleaned = "".join(
        character if character.isalnum() or character in "-_. " else "_" for character in text
    )
    return cleaned.strip(" .") or "model"


def _error(error: Exception) -> str:
    message = str(error).strip() or error.__class__.__name__
    return f"{type(error).__name__}: {message}"


def _write_results(
    path: Path,
    profile: profiles_module.Profile,
    game: Path,
    filter_text: str,
    godot: bool,
    model_runs: list[ModelRun],
    results: list[compare.CheckResult],
    known: dict[tuple[str, str], str],
    unused: Sequence[report.KnownException],
    generated_at: datetime,
    *,
    exceptions_checked: bool,
) -> None:
    failures = [result for result in results if not result.passed]
    known_count = sum(1 for result in failures if (result.model, result.check) in known)
    model_names = {run.model for run in model_runs}
    global_failures = [result for result in failures if result.model not in model_names]
    global_known = sum(1 for result in global_failures if (result.model, result.check) in known)
    document = {
        "profile": {
            "id": profile.id,
            "name": profile.name,
            "origin": profile.origin,
            "file": str(profile.source) if profile.source is not None else "",
            "format": profile.format,
        },
        "game_project": str(game),
        "filter": filter_text,
        "unused_exceptions": [asdict(entry) for entry in unused],
        "unused_exceptions_checked": exceptions_checked,
        "generated_at": generated_at.isoformat(timespec="seconds"),
        "models": [asdict(run) for run in model_runs],
        "results": [
            {**asdict(result), "known": not result.passed and (result.model, result.check) in known}
            for result in results
        ],
        "summary": {
            "models": len(model_runs),
            "passed": sum(1 for run in model_runs if run.passed),
            "failed": sum(1 for run in model_runs if not run.passed),
            "checks": len(results),
            "differences": len(failures),
            "known": known_count,
            "unresolved": len(failures) - known_count,
            "global_failures": len(global_failures),
            "global_known": global_known,
            "global_unresolved": len(global_failures) - global_known,
            "result": "PASS" if known_count == len(failures) else "FAIL",
            "godot": godot,
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _arguments(argv: list[str] | None) -> list[str]:
    if argv is not None:
        return list(argv)
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Open, save and compare every model of the active profile.")
    parser.add_argument("--temp", help="folder for the saved copies (default: a new temp folder)")
    parser.add_argument("--settings", help="modeler.local.json to read (default: the usual lookup)")
    parser.add_argument("--filter", default="", help="only models whose id contains this text")
    parser.add_argument("--godot", action="store_true", help="also import the saved copies in Godot (KIT-21)")
    parser.add_argument("--results", help="JSON result file (default: <temp>/check-results.json)")
    options = parser.parse_args(_arguments(argv))

    try:
        settings = settings_module.load(options.settings) if options.settings else settings_module.load()
        run = run_check(
            settings=settings,
            temp_dir=options.temp,
            filter=options.filter,
            godot=options.godot,
            results_path=options.results,
        )
    except (
        CheckError,
        report.ReportError,
        settings_module.SettingsError,
        profiles_module.ProfileError,
    ) as error:
        print(f"Kittens model check: {error}", file=sys.stderr, flush=True)
        return 2
    return run.exit_code


if __name__ == "__main__":
    sys.exit(main())
