# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-20: the Markdown report and the known-exceptions list. KIT-61 adds the unused-exception warning.

The report tests do not need a model: they feed :func:`report.write_report` fixed rows. The run tests reuse
KIT-19's self-made models to prove that a known failure is still reported but no longer fails the run, while an
unknown one does. KIT-61's tests prove that an entry matching no failure is listed with its line number and
printed, that a filtered run does not warn, and that neither case changes the exit code.
"""

from __future__ import annotations

import importlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402
import test_check as model_tests  # noqa: E402

CHECK_DIR = helpers.REPO_ROOT / "check"
sys.path.insert(0, str(CHECK_DIR))
report = importlib.import_module("report")
compare = model_tests.compare
run_check = model_tests.run_check

GENERATED = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
CRATE = "test/props/crate"
GAME_SIZE = "game.size"


def _row(model, check, expected, found, passed):
    return compare.CheckResult(model=model, check=check, expected=expected, found=found, passed=passed)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _section(text: str, title: str) -> str:
    """The text of one ``## title`` section, up to the next level-2 heading."""
    start = text.index(title) + len(title)
    end = text.find("\n## ", start)
    return text[start:] if end == -1 else text[start:end]


def _logger(lines: list[str]):
    """A ``run_check`` logger that keeps the lines; it accepts the ``end`` keyword too."""

    def log(*args, **kwargs):
        lines.append(" ".join(str(arg) for arg in args))

    return log


def test_a_valid_exceptions_file_is_read():
    path = _write(
        helpers.temp_dir() / "valid.txt",
        "# comment\n"
        "\n"
        "test/props/crate | saved glb.size | the game build scales this crate\n"
        "test/people/rigged | game.bones | a reason with | a pipe\n",
    )
    entries = report.load_exceptions(path)
    assert [(entry.model, entry.check, entry.reason, entry.line) for entry in entries] == [
        ("test/props/crate", "saved glb.size", "the game build scales this crate", 3),
        ("test/people/rigged", "game.bones", "a reason with | a pipe", 4),
    ]


def test_an_entry_without_a_reason_is_an_error():
    path = _write(helpers.temp_dir() / "missing_reason.txt", "test/props/crate | saved glb.size |\n")
    try:
        report.load_exceptions(path)
    except report.ReportError as error:
        text = str(error)
        assert "missing_reason.txt:1" in text, text
        assert "reason" in text, text
    else:
        raise AssertionError("a known exception without a reason must be an error")


def test_a_malformed_entry_is_an_error():
    path = _write(helpers.temp_dir() / "malformed.txt", "test/props/crate | saved glb.size\n")
    try:
        report.load_exceptions(path)
    except report.ReportError as error:
        assert "reason" in str(error)
    else:
        raise AssertionError("a known exception needs model, check and reason")


def test_a_missing_exceptions_file_is_an_error():
    try:
        report.load_exceptions(helpers.temp_dir() / "does-not-exist.txt")
    except report.ReportError as error:
        assert "does not exist" in str(error)
    else:
        raise AssertionError("a missing exceptions file must be an error")


def test_a_non_utf8_exceptions_file_is_an_error():
    path = helpers.temp_dir() / "utf16.txt"
    path.write_bytes("test/props/crate | game.size | a reason\n".encode("utf-16"))
    try:
        report.load_exceptions(path)
    except report.ReportError as error:
        assert "cannot be read" in str(error), error
    else:
        raise AssertionError("a non-UTF-8 exceptions file must be a clean error")


def test_the_shipped_exceptions_file_is_valid():
    entries = report.load_exceptions(helpers.REPO_ROOT / "check" / "exceptions.txt")
    assert [(entry.model, entry.check) for entry in entries] == [("shooter/people/person_test", "base.source")], entries
    assert all(entry.reason for entry in entries), entries


def test_the_report_lists_totals_and_every_failure():
    path = helpers.temp_dir() / "check-2026-12-07.md"
    results = [
        _row("a", "saved glb.size", "1", "2", False),
        _row("a", "saved glb.triangles", "3", "3", True),
        _row("b", "game.bones", "Root", "Root, Extra", False),
    ]
    report.write_report(path, "Test Game", ["a", "b"], results, {("a", "saved glb.size"): "baked gun"}, GENERATED)
    text = path.read_text(encoding="utf-8")

    assert text.startswith("# Model check — 2026-12-07\n"), text
    assert "**Profile:** Test Game" in text
    assert "**Filter:** all models" in text
    assert "- Models: 2 (0 clean, 1 with known, 1 failed)" in text
    assert "- Checks: 3" in text
    assert "- Differences: 2 (1 known, 1 unresolved)" in text
    assert "- Result: FAIL" in text
    assert "- `a` — `saved glb.size`: expected `1`; found `2` — known: baked gun" in text, text
    assert "- `b` — `game.bones`: expected `Root`; found `Root, Extra`" in text
    assert "saved glb.triangles" not in text, "a passing row must not be a failure line"


def test_a_filtered_report_names_the_filter():
    path = helpers.temp_dir() / "check-filtered.md"
    report.write_report(
        path, "Test Game", [], [], {}, GENERATED, filter_text="pistol_45"
    )
    text = path.read_text(encoding="utf-8")
    assert "**Filter:** pistol_45" in text, text


def test_a_report_with_only_known_failures_passes():
    path = helpers.temp_dir() / "check-known-only.md"
    results = [_row("a", "saved glb.size", "1", "2", False)]
    report.write_report(path, "Test Game", ["a"], results, {("a", "saved glb.size"): "baked"}, GENERATED)
    text = path.read_text(encoding="utf-8")
    assert "- Models: 1 (0 clean, 1 with known, 0 failed)" in text, text
    assert "- Differences: 1 (1 known, 0 unresolved)" in text, text
    assert "- Result: PASS" in text, text
    assert "known: baked" in text


def test_a_model_with_known_and_unknown_failures_is_failed():
    path = helpers.temp_dir() / "check-mixed-model.md"
    results = [
        _row("a", "saved glb.size", "1", "2", False),
        _row("a", "game.size", "1", "3", False),
    ]
    report.write_report(path, "Test Game", ["a"], results, {("a", "saved glb.size"): "baked"}, GENERATED)
    text = path.read_text(encoding="utf-8")
    assert "- Models: 1 (0 clean, 0 with known, 1 failed)" in text, text
    assert "- Differences: 2 (1 known, 1 unresolved)" in text, text
    assert "- `a` — `saved glb.size`: expected `1`; found `2` — known: baked" in text, text
    assert "- `a` — `game.size`: expected `1`; found `3`" in text, text


def test_a_global_failure_is_counted_and_fails_the_report():
    path = helpers.temp_dir() / "check-global.md"
    results = [
        _row("a", "game.size", "1", "1", True),
        _row("*", "godot", "imports", "boom", False),
    ]
    report.write_report(path, "Test Game", ["a"], results, {}, GENERATED)
    text = path.read_text(encoding="utf-8")
    assert "- Models: 1 (1 clean, 0 with known, 0 failed)" in text, text
    assert "- Global differences: 1 (0 known, 1 unresolved)" in text, text
    assert "- Result: FAIL" in text, text
    assert "- `*` — `godot`: expected `imports`; found `boom`" in text, text


def test_a_known_global_failure_passes_the_report():
    path = helpers.temp_dir() / "check-global-known.md"
    results = [_row("*", "godot", "imports", "stub", False)]
    report.write_report(path, "Test Game", [], results, {("*", "godot"): "the stub"}, GENERATED)
    text = path.read_text(encoding="utf-8")
    assert "- Global differences: 1 (1 known, 0 unresolved)" in text, text
    assert "- Result: PASS" in text, text
    assert "known: the stub" in text, text


def test_a_report_without_failures_says_so():
    path = helpers.temp_dir() / "nested" / "check-clean.md"
    report.write_report(path, "Test Game", ["a"], [_row("a", "game.size", "1", "1", True)], {}, GENERATED)
    text = path.read_text(encoding="utf-8")
    assert "- Models: 1 (1 clean, 0 with known, 0 failed)" in text
    assert "- Differences: 0 (0 known, 0 unresolved)" in text
    assert "- Result: PASS" in text
    assert "No failures." in text


def _run(name: str, root: Path, profile, local, log=None, **options):
    results = helpers.temp_dir() / name / "reports" / "check-results.json"
    return (
        run_check.run_check(
            settings=local,
            profile=profile,
            temp_dir=helpers.temp_dir() / f"{name}_check",
            results_path=results,
            log=log or (lambda *args, **kwargs: None),
            **options,
        ),
        results,
    )


def test_a_known_failure_is_reported_but_does_not_fail_the_run():
    root, profile, local = model_tests._game("report_known")
    model_tests._scale_game_model(root / model_tests.MODEL_FOLDER / "props" / "crate.glb", 1.05)
    exceptions = _write(
        helpers.temp_dir() / "known.txt",
        f"{CRATE} | {GAME_SIZE} | the scripted crate is scaled by the game build\n",
    )
    run, results_path = _run("report_known", root, profile, local, exceptions_path=exceptions)

    assert run.exit_code == 0, run.failures
    assert run.unknown_failures == []
    assert {(row.model, row.check) for row in run.failures} == {(CRATE, GAME_SIZE)}
    crate = next(model for model in run.model_runs if model.model == CRATE)
    assert crate.passed and crate.failures == 1 and crate.known == 1, crate

    assert run.report_path.parent == results_path.parent
    assert re.fullmatch(r"check-\d{4}-\d{2}-\d{2}\.md", run.report_path.name), run.report_path
    text = run.report_path.read_text(encoding="utf-8")
    assert "- Result: PASS" in text, text
    assert "known: the scripted crate is scaled by the game build" in text, text
    assert "game.size" in text
    assert "## Unused exceptions" in text and "None." in _section(text, "## Unused exceptions"), text

    document = json.loads(results_path.read_text(encoding="utf-8"))
    assert document["unused_exceptions"] == [], document["unused_exceptions"]
    assert document["unused_exceptions_checked"] is True, document["unused_exceptions_checked"]
    assert document["summary"]["known"] == 1, document["summary"]
    assert document["summary"]["unresolved"] == 0, document["summary"]
    assert document["summary"]["failed"] == 0, document["summary"]
    assert document["summary"]["differences"] == 1, document["summary"]
    assert document["summary"]["result"] == "PASS", document["summary"]
    assert document["summary"]["global_failures"] == 0, document["summary"]
    crate_json = next(model for model in document["models"] if model["model"] == CRATE)
    assert crate_json["passed"] is True and crate_json["known"] == 1, crate_json
    crate_row = next(
        row
        for row in document["results"]
        if row["model"] == CRATE and row["check"] == GAME_SIZE
    )
    assert crate_row["passed"] is False and crate_row["known"] is True, crate_row


def test_an_unknown_failure_still_fails_the_run():
    root, profile, local = model_tests._game("report_unknown")
    model_tests._scale_game_model(root / model_tests.MODEL_FOLDER / "props" / "crate.glb", 1.05)
    exceptions = _write(helpers.temp_dir() / "empty.txt", "# no exceptions yet\n")
    run, results_path = _run("report_unknown", root, profile, local, exceptions_path=exceptions)

    assert run.exit_code == 1
    assert {(row.model, row.check) for row in run.unknown_failures} == {(CRATE, GAME_SIZE)}
    crate = next(model for model in run.model_runs if model.model == CRATE)
    assert not crate.passed and crate.known == 0, crate
    text = run.report_path.read_text(encoding="utf-8")
    assert "- Result: FAIL" in text, text
    assert "- `test/props/crate` — `game.size`:" in text, text
    assert "known:" not in text, text

    document = json.loads(results_path.read_text(encoding="utf-8"))
    assert document["summary"]["known"] == 0, document["summary"]
    assert document["summary"]["unresolved"] == 1, document["summary"]
    assert document["summary"]["failed"] == 1, document["summary"]
    assert document["summary"]["differences"] == 1, document["summary"]
    assert document["summary"]["result"] == "FAIL", document["summary"]
    assert document["summary"]["global_failures"] == 0, document["summary"]
    crate_json = next(model for model in document["models"] if model["model"] == CRATE)
    assert crate_json["passed"] is False and crate_json["known"] == 0, crate_json
    crate_row = next(
        row
        for row in document["results"]
        if row["model"] == CRATE and row["check"] == GAME_SIZE
    )
    assert crate_row["passed"] is False and crate_row["known"] is False, crate_row


def test_a_global_godot_failure_is_in_the_json_summary():
    root, profile, local = model_tests._game("report_global")
    sentinel = compare.CheckResult(
        model="*", check="godot", expected="imports", found="boom", passed=False
    )
    original = model_tests.godot_import.check
    model_tests.godot_import.check = lambda *args, **kwargs: [sentinel]
    exceptions = _write(helpers.temp_dir() / "global-empty.txt", "# no exceptions yet\n")
    try:
        run, results_path = _run(
            "report_global", root, profile, local, exceptions_path=exceptions, godot=True
        )
    finally:
        model_tests.godot_import.check = original

    assert run.exit_code == 1
    document = json.loads(results_path.read_text(encoding="utf-8"))
    assert document["summary"]["failed"] == 0, document["summary"]
    assert document["summary"]["unresolved"] == 1, document["summary"]
    assert document["summary"]["global_failures"] == 1, document["summary"]
    assert document["summary"]["global_known"] == 0, document["summary"]
    assert document["summary"]["global_unresolved"] == 1, document["summary"]
    assert document["summary"]["result"] == "FAIL", document["summary"]
    text = run.report_path.read_text(encoding="utf-8")
    assert "- Global differences: 1 (0 known, 1 unresolved)" in text, text
    assert "- Result: FAIL" in text, text


def test_a_broken_exceptions_file_stops_the_run():
    root, profile, local = model_tests._game("report_broken")
    exceptions = _write(helpers.temp_dir() / "broken.txt", f"{CRATE} | {GAME_SIZE} |\n")
    try:
        _run("report_broken", root, profile, local, exceptions_path=exceptions)
    except report.ReportError as error:
        assert "reason" in str(error)
    else:
        raise AssertionError("a broken exceptions file must stop the run")


def test_the_report_lists_unused_exceptions_with_their_line_numbers():
    path = helpers.temp_dir() / "check-unused.md"
    results = [_row("a", "saved glb.size", "1", "2", False)]
    entries = [
        report.KnownException("a", "saved glb.size", "baked gun", 3),
        report.KnownException("b", "game.bones", "fixed in the game build", 9),
    ]
    report.write_report(
        path,
        "Test Game",
        ["a", "b"],
        results,
        {("a", "saved glb.size"): "baked gun"},
        GENERATED,
        exception_entries=entries,
    )
    text = path.read_text(encoding="utf-8")

    unused = _section(text, "## Unused exceptions")
    assert "line 9: `b` — `game.bones`: fixed in the game build" in unused, unused
    assert "line 3" not in unused, "a matched entry must not be listed as unused"


def test_a_filtered_report_says_unused_exceptions_were_not_checked():
    path = helpers.temp_dir() / "check-filtered-unused.md"
    entries = [report.KnownException("shooter/people/person_test", "base.source", "no source", 12)]
    report.write_report(
        path, "Test Game", ["a"], [], {}, GENERATED, filter_text="crate", exception_entries=entries
    )
    text = path.read_text(encoding="utf-8")

    assert "- Unused exceptions: not checked (filtered run)" in text, text
    assert "## Unused exceptions" not in text, "a filtered run must not list entries it did not check"
    assert "person_test" not in text, text


def test_godot_exceptions_are_only_judged_when_godot_ran():
    """KIT-61 review: without -Godot the Godot checks never ran, so their entries cannot be unused."""
    entries = [
        report.KnownException("*", "godot", "no Godot on the build machine", 2),
        report.KnownException("a", "godot.import", "Godot warns about the baked mesh", 4),
        report.KnownException("b", "game.bones", "fixed in the game build", 6),
    ]
    assert report.is_godot_check("godot") and report.is_godot_check("godot.import")
    assert not report.is_godot_check("godotish") and not report.is_godot_check("game.bones")

    without = report.unused_exceptions(entries, [], godot=False)
    assert [entry.line for entry in without] == [6], without
    with_godot = report.unused_exceptions(entries, [], godot=True)
    assert [entry.line for entry in with_godot] == [2, 4, 6], with_godot

    path = helpers.temp_dir() / "check-no-godot.md"
    report.write_report(path, "Test Game", ["a", "b"], [], {}, GENERATED, exception_entries=entries, godot=False)
    text = path.read_text(encoding="utf-8")
    assert "- Godot exceptions: not checked (run without -Godot)" in text, text
    unused = _section(text, "## Unused exceptions")
    assert "line 6" in unused and "line 2" not in unused and "line 4" not in unused, unused

    path = helpers.temp_dir() / "check-godot.md"
    report.write_report(path, "Test Game", ["a", "b"], [], {}, GENERATED, exception_entries=entries, godot=True)
    text = path.read_text(encoding="utf-8")
    assert "Godot exceptions: not checked" not in text, text
    unused = _section(text, "## Unused exceptions")
    assert "line 2" in unused and "line 4" in unused and "line 6" in unused, unused


def test_a_run_without_godot_does_not_warn_about_godot_exceptions():
    root, profile, local = model_tests._game("report_no_godot")
    exceptions = _write(
        helpers.temp_dir() / "no_godot.txt",
        "test/props/crate | godot.import | Godot warns about the crate\n"
        "test/props/old | game.size | the old problem is fixed\n",
    )
    logged: list[str] = []
    run, results_path = _run(
        "report_no_godot", root, profile, local, exceptions_path=exceptions, log=_logger(logged)
    )

    assert run.exit_code == 0, run.failures
    assert not any("godot.import" in line for line in logged), logged
    assert any("line 2" in line and "test/props/old" in line for line in logged), logged
    document = json.loads(results_path.read_text(encoding="utf-8"))
    assert [entry["line"] for entry in document["unused_exceptions"]] == [2], document["unused_exceptions"]
    text = run.report_path.read_text(encoding="utf-8")
    assert "- Godot exceptions: not checked (run without -Godot)" in text, text


def test_an_unused_exception_is_a_warning_in_a_full_run():
    root, profile, local = model_tests._game("report_unused")
    exceptions = _write(
        helpers.temp_dir() / "unused.txt",
        "test/props/old | game.size | the old problem is fixed\n",
    )
    logged: list[str] = []
    run, results_path = _run(
        "report_unused", root, profile, local, exceptions_path=exceptions, log=_logger(logged)
    )

    assert run.exit_code == 0, run.failures
    text = run.report_path.read_text(encoding="utf-8")
    unused = _section(text, "## Unused exceptions")
    assert "line 1: `test/props/old` — `game.size`: the old problem is fixed" in unused, unused
    assert any("unused exception" in line.lower() for line in logged), logged
    assert any("line 1" in line and "test/props/old" in line for line in logged), logged

    document = json.loads(results_path.read_text(encoding="utf-8"))
    assert document["unused_exceptions"] == [
        {
            "model": "test/props/old",
            "check": "game.size",
            "reason": "the old problem is fixed",
            "line": 1,
        }
    ], document["unused_exceptions"]
    assert document["unused_exceptions_checked"] is True, document["unused_exceptions_checked"]


def test_a_filtered_run_does_not_warn_about_unused_exceptions():
    root, profile, local = model_tests._game("report_filtered")
    exceptions = _write(
        helpers.temp_dir() / "filtered.txt",
        "shooter/people/person_test | base.source | no source and no base model\n",
    )
    logged: list[str] = []
    run, results_path = _run(
        "report_filtered",
        root,
        profile,
        local,
        filter="crate",
        exceptions_path=exceptions,
        log=_logger(logged),
    )

    assert run.models == [CRATE], run.models
    assert run.exit_code == 0, run.failures
    text = run.report_path.read_text(encoding="utf-8")
    assert "- Unused exceptions: not checked (filtered run)" in text, text
    assert "## Unused exceptions" not in text, text
    assert not [line for line in logged if "unused exception" in line.lower()], logged

    document = json.loads(results_path.read_text(encoding="utf-8"))
    assert document["unused_exceptions"] == [], document["unused_exceptions"]
    assert document["unused_exceptions_checked"] is False, document["unused_exceptions_checked"]


def test_an_unused_exception_does_not_change_a_failing_exit_code():
    root, profile, local = model_tests._game("report_unused_fail")
    model_tests._scale_game_model(root / model_tests.MODEL_FOLDER / "props" / "crate.glb", 1.05)
    exceptions = _write(
        helpers.temp_dir() / "unused_fail.txt",
        "test/props/old | game.size | the old problem is fixed\n",
    )
    run, results_path = _run(
        "report_unused_fail", root, profile, local, exceptions_path=exceptions
    )

    assert {(row.model, row.check) for row in run.failures} == {(CRATE, GAME_SIZE)}, run.failures
    assert run.exit_code == 1, "an unused entry must not hide a real difference"
    text = run.report_path.read_text(encoding="utf-8")
    assert "line 1: `test/props/old`" in _section(text, "## Unused exceptions"), text

    document = json.loads(results_path.read_text(encoding="utf-8"))
    assert len(document["unused_exceptions"]) == 1, document["unused_exceptions"]
    assert document["unused_exceptions_checked"] is True, document["unused_exceptions_checked"]


if __name__ == "__main__":
    helpers.run(globals())
