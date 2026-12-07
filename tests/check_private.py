# SPDX-License-Identifier: GPL-2.0-or-later
"""Fail when a tracked file contains this machine's user name, email or local paths.

The check reads ``git ls-files`` in the repository (``--root`` is for tests) and skips binary files. It looks for
the git user's name and email, the current home folder, the machine paths in the git-ignored ``modeler.local.json``
when that file exists, other drive/home paths, and emails. Fake paths used by the repository's own tests and
placeholders such as ``C:/path/to`` in the example settings are explicitly allowed; the public GitHub owner is not
treated as private data.

Run from the repository root:

    python tests/check_private.py

It prints one line per finding and exits 1 when there is one, 0 when the tracked files are clean, and 2 when it cannot
read the repository.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}")
WINDOWS_PATH = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\s\"'<>|`]+")
UNC_PATH = re.compile(r"\\\\[^\\/\s\"'<>|`]+[\\/][^\\/\s\"'<>|`]+")
POSIX_PATH = re.compile(
    r"(?<![\w./:*?<>{}[\]()$%!~@-])/(?:[A-Za-z0-9_.~%+@-]+/?)+[A-Za-z0-9_.~%+@-]"
)
WINDOWS_ROOTED_PATH = re.compile(r"(?<![\w\\:.])\\[A-Za-z0-9_.-]{2,}(?:\\[A-Za-z0-9_.-]{2,})+")

# Paths deliberately used by the repository's examples and tests. They are not this machine's private paths.
ALLOWED_PATHS = (
    "c:/path/to",
    "c:/somewhere",
    "c:/somewhere/models",
    "d:/game/fit.py",
    "/home/me/list.txt",
    "/path/to",
)
ALLOWED_PATH_PREFIXES = ("c:/path/to", "/path/to")
GENERIC_NAME_PARTS = {"actions", "admin", "bot", "build", "ci", "github", "root", "runner", "user"}


def _git(root: Path, *arguments: str, text: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(root), *arguments],
        capture_output=True,
        text=text,
        encoding="utf-8" if text else None,
    )


def _repository_root(path: Path) -> Path | None:
    try:
        result = _git(path, "rev-parse", "--show-toplevel")
    except OSError as error:
        print(f"Cannot run git: {error}", file=sys.stderr)
        return None
    if result.returncode != 0:
        print(f"Not a git repository: {path}", file=sys.stderr)
        return None
    return Path(result.stdout.strip())


def _tracked_files(root: Path) -> list[str] | None:
    result = _git(root, "ls-files", "-z", text=False)
    if result.returncode != 0:
        print(f"Cannot list tracked files in {root}", file=sys.stderr)
        return None
    return [os.fsdecode(name) for name in result.stdout.split(b"\0") if name]


def _git_config(root: Path, key: str) -> str:
    result = _git(root, "config", "--get", key)
    return result.stdout.strip() if result.returncode == 0 else ""


def _local_paths(root: Path) -> list[str]:
    values: set[str] = set()
    home = Path.home()
    values.update({str(home), home.as_posix()})
    for key in ("USERPROFILE", "HOME"):
        value = os.environ.get(key, "")
        if value:
            values.add(value)
    drive, home_path = os.environ.get("HOMEDRIVE", ""), os.environ.get("HOMEPATH", "")
    if drive and home_path:
        values.add(drive + home_path)
    settings_file = root / "modeler.local.json"
    if settings_file.is_file():
        try:
            # utf-8-sig: a byte-order mark (Windows PowerShell 5.1 writes one) must not hide the paths from the scan.
            settings = json.loads(settings_file.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            settings = None
        if isinstance(settings, dict):
            for key in ("blender", "godot", "game_project"):
                value = settings.get(key)
                if isinstance(value, str) and value:
                    values.add(value)
    return sorted(value for value in values if value)


def _path_allowed(candidate: str) -> bool:
    normalized = candidate.replace("\\", "/").casefold().rstrip(".,;:)]}`")
    if normalized in ALLOWED_PATHS:
        return True
    return any(normalized.startswith(prefix + "/") for prefix in ALLOWED_PATH_PREFIXES)


def _name_parts(name: str) -> list[str]:
    return [
        part
        for part in re.split(r"\s+", name.strip())
        if len(part) >= 2 and part.casefold() not in GENERIC_NAME_PARTS
    ]


def _public_handle(root: Path) -> str:
    """The public repository owner (for example from ``origin``), allowed in the public docs."""
    remote = _git(root, "remote", "get-url", "origin").stdout.strip()
    if not remote:
        return ""
    cleaned = remote.replace(":", "/").rstrip("/")
    if cleaned.endswith(".git"):
        cleaned = cleaned[:-4]
    parts = [part for part in cleaned.split("/") if part]
    return parts[-2].casefold() if len(parts) >= 2 else ""


def _line_findings(
    line: str, name: str, email: str, local_paths: list[str], public_handle: str
) -> list[str]:
    reasons: list[str] = []
    normalized = line.replace("\\", "/").casefold()
    for pattern in (WINDOWS_PATH, UNC_PATH, WINDOWS_ROOTED_PATH, POSIX_PATH):
        if any(not _path_allowed(match.group(0)) for match in pattern.finditer(line)):
            reasons.append("local path")
            break
    if "local path" not in reasons:
        for value in local_paths:
            if value.replace("\\", "/").casefold() in normalized:
                reasons.append("local path")
                break
    searchable = line.casefold().replace(public_handle, "") if public_handle else line.casefold()
    if any(part.casefold() in searchable for part in _name_parts(name)):
        reasons.append("user name")
    if email and email.casefold() in line.casefold():
        reasons.append("email")
    elif EMAIL.search(line):
        reasons.append("email")
    return reasons


def _scan(root: Path, tracked: list[str], name: str, email: str) -> list[tuple[str, int, str]]:
    local_paths = _local_paths(root)
    public_handle = _public_handle(root)
    findings: list[tuple[str, int, str]] = []
    for relative in tracked:
        path = root / relative
        try:
            data = path.read_bytes()
        except OSError as error:
            findings.append((relative, 0, f"cannot read: {error}"))
            continue
        if b"\0" in data:  # binary asset; Git tracks it, but it has no source text to leak a path in
            continue
        for line_number, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
            for reason in _line_findings(line, name, email, local_paths, public_handle):
                findings.append((relative, line_number, reason))
    return findings


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", help="repository folder (default: the current folder)")
    options = parser.parse_args(arguments)

    root = _repository_root(Path(options.root) if options.root else Path.cwd())
    if root is None:
        return 2
    tracked = _tracked_files(root)
    if tracked is None:
        return 2

    findings = _scan(root, tracked, _git_config(root, "user.name"), _git_config(root, "user.email"))
    for relative, line_number, reason in findings:
        print(f"{relative}:{line_number}: {reason}")
    if findings:
        print(f"Private-data check failed: {len(findings)} finding(s) in {len(tracked)} tracked files.")
        return 1
    print(f"Private-data check passed: {len(tracked)} tracked files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
