# SPDX-License-Identifier: GPL-2.0-or-later
"""Write the readable model-check report and read its known exceptions (KIT-20).

``run_check.py`` calls :func:`write_report` after every model has been checked. The report is Markdown with the
run's totals and one line per failure; failures listed in ``check/exceptions.txt`` are marked "known" and do not
fail the run. A full run also lists every exception that matched no failure under "Unused exceptions", with its
line number, because an entry that outlives its problem would hide that problem if it came back; a filtered run
says in one line that this list was not checked, and a run without ``-Godot`` leaves out the Godot entries
(``godot``, ``godot.*``) because their checks did not run. :func:`load_exceptions` reads that list and raises
:class:`ReportError` for an entry without a reason, so a malformed list stops the check instead of silently
ignoring a known problem.

The exceptions file has one entry per line, three fields separated by ``|``::

    model | check | reason

``model`` and ``check`` must match the report row exactly; ``reason`` may contain ``|``. Blank lines and lines
starting with ``#`` are skipped, so the shipped file can explain its entries in comments; add an entry only
with a reason.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Mapping, Sequence

if TYPE_CHECKING:  # runs in Blender; importing compare would drag in bpy for a pure text module
    from compare import CheckResult

DEFAULT_EXCEPTIONS = Path(__file__).with_name("exceptions.txt")
_FIELDS = 3
_SEPARATOR = "|"
GODOT_CHECK = "godot"  # godot_import.py's setup check; its per-copy check is "godot.import"


class ReportError(Exception):
    """The exceptions list is malformed; the check cannot know which failures are known."""


@dataclass(frozen=True)
class KnownException:
    """One ``model | check | reason`` line of the exceptions file."""

    model: str
    check: str
    reason: str
    line: int


def load_exceptions(path: str | Path | None = None) -> list[KnownException]:
    """Read the known-exceptions file; ``path=None`` uses the file next to this module.

    A missing file is a :class:`ReportError` naming it: the list is part of the check, like the settings file. The
    repository ships the game's known gaps, so a normal run always reads one.
    """
    source = Path(path) if path is not None else DEFAULT_EXCEPTIONS
    if not source.is_file():
        raise ReportError(f"The known-exceptions file does not exist: {source}")
    try:
        text = source.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as error:
        raise ReportError(f"The known-exceptions file cannot be read: {source} ({error})") from error
    entries: list[KnownException] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.split(_SEPARATOR, _FIELDS - 1)]
        if len(parts) != _FIELDS or not all(parts):
            raise ReportError(
                f"{source}:{number}: a known exception needs model {_SEPARATOR} check {_SEPARATOR} reason; "
                "the reason is required."
            )
        entries.append(KnownException(model=parts[0], check=parts[1], reason=parts[2], line=number))
    return entries


def known_reasons(entries: Sequence[KnownException]) -> dict[tuple[str, str], str]:
    """Map ``(model, check)`` to the exception's reason; a duplicate keeps the last line."""
    return {(entry.model, entry.check): entry.reason for entry in entries}


def is_godot_check(check: str) -> bool:
    """True for the Godot step's checks (``godot`` and ``godot.*``), which only a ``-Godot`` run produces."""
    return check == GODOT_CHECK or check.startswith(GODOT_CHECK + ".")


def unused_exceptions(
    entries: Sequence[KnownException], results: Sequence["CheckResult"], godot: bool = True
) -> list[KnownException]:
    """The entries whose ``(model, check)`` matches no failing row, in file order.

    A filtered run checks only some models, so its caller does not call this: it reports that the list was not
    checked instead of calling every entry unused. Likewise a run without ``-Godot`` (``godot=False``) leaves out
    the Godot entries: their check did not run, so they cannot have matched.
    """
    failed = {(row.model, row.check) for row in results if not row.passed}
    return [
        entry
        for entry in entries
        if (entry.model, entry.check) not in failed and (godot or not is_godot_check(entry.check))
    ]


def report_name(generated_at: datetime | None = None) -> str:
    """``check-YYYY-MM-DD.md`` for the day of ``generated_at`` (UTC by default)."""
    moment = generated_at or datetime.now(timezone.utc)
    return f"check-{moment:%Y-%m-%d}.md"


def write_report(
    path: str | Path,
    profile_name: str,
    models: Sequence[str],
    results: Sequence["CheckResult"],
    known: Mapping[tuple[str, str], str],
    generated_at: datetime | None = None,
    filter_text: str = "",
    exception_entries: Sequence[KnownException] = (),
    godot: bool = True,
) -> Path:
    """Write the Markdown report and return its path.

    ``models`` is the checked model ids (the Godot step's ``*`` row is not a model); ``results`` every report row;
    ``known`` the exception reasons keyed by ``(model, check)``. A model is clean with no failure, has known
    failures when every failure matches, and is failed otherwise; only a failed model blocks the run. Every
    failed row gets one line; a known one ends with ``known: <reason>``. ``filter_text`` is shown so a filtered
    report cannot be mistaken for the full run. ``exception_entries`` lets a full run list the entries that
    matched no failure, with their line numbers; a filtered report says instead that the list was not checked.
    ``godot`` says whether the Godot step ran; without it the Godot entries are not judged, and the report says so.
    """
    moment = generated_at or datetime.now(timezone.utc)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    failed = [row for row in results if not row.passed]
    known_rows = [row for row in failed if (row.model, row.check) in known]
    unresolved = [row for row in failed if (row.model, row.check) not in known]
    model_set = set(models)
    failed_models = {row.model for row in unresolved if row.model in model_set}
    known_models = {
        row.model for row in known_rows if row.model in model_set and row.model not in failed_models
    }
    clean_models = len(models) - len(failed_models) - len(known_models)
    global_rows = [row for row in failed if row.model not in model_set]
    global_known = [row for row in global_rows if (row.model, row.check) in known]

    lines = [
        f"# Model check — {moment:%Y-%m-%d}",
        "",
        f"**Profile:** {profile_name}",
        f"**Filter:** {filter_text or 'all models'}",
        "",
        f"- Models: {len(models)} ({clean_models} clean, {len(known_models)} with known, "
        f"{len(failed_models)} failed)",
    ]
    if global_rows:
        lines.append(
            f"- Global differences: {len(global_rows)} "
            f"({len(global_known)} known, {len(global_rows) - len(global_known)} unresolved)"
        )
    lines.extend(
        [
            f"- Checks: {len(results)}",
            f"- Differences: {len(failed)} ({len(known_rows)} known, {len(unresolved)} unresolved)",
            f"- Result: {'PASS' if not unresolved else 'FAIL'}",
        ]
    )
    if filter_text:
        lines.append("- Unused exceptions: not checked (filtered run)")
    elif not godot and any(is_godot_check(entry.check) for entry in exception_entries):
        lines.append("- Godot exceptions: not checked (run without -Godot)")
    lines.extend(["", "## Failures", ""])
    if not failed:
        lines.append("No failures.")
    else:
        for row in failed:
            line = (
                f"- {_code(row.model)} — {_code(row.check)}: expected {_code(row.expected)}; "
                f"found {_code(row.found)}"
            )
            if (row.model, row.check) in known:
                line += f" — known: {_one_line(known[(row.model, row.check)])}"
            lines.append(line)
    if not filter_text:
        unused = unused_exceptions(exception_entries, results, godot)
        lines.extend(["", "## Unused exceptions", ""])
        if not unused:
            lines.append("None.")
        else:
            for entry in unused:
                lines.append(
                    f"- line {entry.line}: {_code(entry.model)} — {_code(entry.check)}: "
                    f"{_one_line(entry.reason)}"
                )
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def _one_line(text: str) -> str:
    return " ".join(str(text).split())


def _code(text: str) -> str:
    return "`" + _one_line(text).replace("`", "'") + "`"
