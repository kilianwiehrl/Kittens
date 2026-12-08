# SPDX-License-Identifier: GPL-2.0-or-later
"""Project profiles: list and load a game's ``profile.json`` (KIT-12).

A profile is a folder ``kittens/profiles/<id>/`` with a ``profile.json`` and optional Python hook scripts. It says
everything game-specific: where the models, their editable sources and icons are, units and axes, marker names, which
models are protected, and which scripts do fitting or rigging. The core never hard-codes one game.

Paths in a profile are relative to the game project from the local settings (``Settings.game_project``); a profile
never holds a machine path – :func:`load` refuses one. The keys and what they mean are written down in ``MODELER.md``
("Profile file"); the St. Operators profile follows the contract in ``MODELER.md``. Unknown keys are kept in
:attr:`Profile.extra` so a newer profile still loads.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

PROFILES_DIR = Path(__file__).resolve().parent.parent / "profiles"
PROFILE_FILE = "profile.json"
AXES = ("+X", "-X", "+Y", "-Y", "+Z", "-Z")


class ProfileError(Exception):
    """A profile is missing or broken; the message names the profile and what is wrong."""


@dataclass
class Profile:
    """A loaded project profile. Later issues may add fields; existing ones keep their meaning."""

    id: str
    name: str
    root: Path  # the profile's folder (hook scripts are relative to it)
    model_folders: list[str] = field(default_factory=list)  # globs relative to the game project, e.g. "game/modules/*/models/*"
    source_rules: list[dict] = field(default_factory=list)  # how to find a model's editable .blend source
    base_rules: list[dict] = field(default_factory=list)  # how a clip finds the base model it is checked against
    icon_folder: str = ""  # pattern for preview icons, relative to the game project
    units: str = "METERS"
    up_axis: str = "+Y"  # axis "up" in the exported .glb
    forward_axis: str = "+X"  # where a gun's muzzle points in Blender
    markers: dict[str, str] = field(default_factory=dict)  # role -> empty name, e.g. {"muzzle": "Muzzle"}
    protected_list: str = ""  # file (relative to the game project) listing hand-edited models never to overwrite
    hooks: dict[str, str] = field(default_factory=dict)  # hook name -> script path (game project or profile folder)
    extra: dict = field(default_factory=dict)  # keys this version does not know yet


def list_ids(profiles_dir: str | os.PathLike | None = None) -> list[str]:
    """Return the ids of all profiles (folder names with a ``profile.json``) in ``profiles_dir``, sorted.

    ``profiles_dir`` defaults to :data:`PROFILES_DIR`. A missing folder is not an error – the result is empty.
    Folders starting with ``.`` or ``_`` are skipped (scratch folders and editor leftovers).
    """
    base = Path(profiles_dir) if profiles_dir is not None else PROFILES_DIR
    if not base.is_dir():
        return []
    return sorted(
        folder.name
        for folder in base.iterdir()
        if folder.is_dir() and not folder.name.startswith((".", "_")) and (folder / PROFILE_FILE).is_file()
    )


def load(profile_id: str, profiles_dir: str | os.PathLike | None = None) -> Profile:
    """Load the profile ``profile_id`` and return a :class:`Profile`.

    Reads ``<profiles_dir>/<profile_id>/profile.json`` (``profiles_dir`` defaults to :data:`PROFILES_DIR`), checks
    it and fills every field. A missing profile, bad JSON, a missing required key or a wrong type raises
    :class:`ProfileError` with a clear message. The file is UTF-8 with or without a byte-order mark (KIT-57).
    """
    _check_id(profile_id)
    base = Path(profiles_dir) if profiles_dir is not None else PROFILES_DIR
    root = base / profile_id
    file = root / PROFILE_FILE
    if not file.is_file():
        known = list_ids(base)
        hint = f" Known profiles: {', '.join(known)}." if known else ""
        raise ProfileError(f"Profile '{profile_id}' not found: {file} has no {PROFILE_FILE}.{hint}")
    try:
        data = json.loads(file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise ProfileError(f"Profile '{profile_id}': cannot read {file}: {error}") from error
    if not isinstance(data, dict):
        raise ProfileError(f"Profile '{profile_id}': {PROFILE_FILE} must hold a JSON object")

    model_folders = _required_texts(data, "model_folders", profile_id)
    source_rules = _source_rules(data, profile_id)
    base_rules = _base_rules(data, profile_id)
    icon_folder = _optional_text(data, "icon_folder", profile_id)
    protected_list = _optional_text(data, "protected_list", profile_id)
    hooks = _text_map(data, "hooks", profile_id)
    for folder in model_folders:
        _check_relative(folder, "model_folders", profile_id)
    _check_relative(icon_folder, "icon_folder", profile_id)
    _check_relative(protected_list, "protected_list", profile_id)
    for rule in source_rules:
        _check_relative(rule["folder"], "source_rules.folder", profile_id)
    for name, script in hooks.items():
        _check_relative(script, f"hooks.{name}", profile_id)

    return Profile(
        id=profile_id,
        name=_required_text(data, "name", profile_id),
        root=root,
        model_folders=model_folders,
        source_rules=source_rules,
        base_rules=base_rules,
        icon_folder=icon_folder,
        units=_optional_text(data, "units", profile_id, "METERS"),
        up_axis=_optional_text(data, "up_axis", profile_id, "+Y", AXES),
        forward_axis=_optional_text(data, "forward_axis", profile_id, "+X", AXES),
        markers=_text_map(data, "markers", profile_id),
        protected_list=protected_list,
        hooks=hooks,
        extra=data,  # every key the helpers above did not take
    )


def _check_id(profile_id: str) -> None:
    if not isinstance(profile_id, str) or not profile_id.strip():
        raise ProfileError(f"Profile id must be non-empty text, not {profile_id!r}")
    if profile_id in (".", "..") or any(character in profile_id for character in ("/", "\\", ":")):
        raise ProfileError(f"Profile id '{profile_id}' must be a plain folder name")


def _check_relative(text: str, key: str, profile_id: str) -> None:
    # "/x" is not "absolute" to pathlib on Windows, so check both separators explicitly.
    if text and (":" in text or text.startswith(("/", "\\")) or Path(text).is_absolute()):
        raise ProfileError(f"Profile '{profile_id}': '{key}' must be relative to the game project, not '{text}'")


def _text(value, key: str, profile_id: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ProfileError(f"Profile '{profile_id}': '{key}' must be non-empty text")
    return value.strip()


def _required_text(data: dict, key: str, profile_id: str) -> str:
    if key not in data:
        raise ProfileError(f"Profile '{profile_id}': '{key}' is missing in {PROFILE_FILE}")
    return _text(data.pop(key), key, profile_id)


def _optional_text(data: dict, key: str, profile_id: str, default: str = "", allowed=None) -> str:
    if key not in data:
        return default
    text = _text(data.pop(key), key, profile_id)
    if allowed is not None and text not in allowed:
        raise ProfileError(
            f"Profile '{profile_id}': '{key}' must be one of {', '.join(allowed)}, not '{text}'"
        )
    return text


def _required_texts(data: dict, key: str, profile_id: str) -> list[str]:
    if key not in data:
        raise ProfileError(f"Profile '{profile_id}': '{key}' is missing in {PROFILE_FILE}")
    value = data.pop(key)
    if not isinstance(value, list) or not value:
        raise ProfileError(f"Profile '{profile_id}': '{key}' must be a list with at least one text")
    return [_text(item, key, profile_id) for item in value]


def _text_map(data: dict, key: str, profile_id: str) -> dict[str, str]:
    if key not in data:
        return {}
    value = data.pop(key)
    if not isinstance(value, dict):
        raise ProfileError(f"Profile '{profile_id}': '{key}' must be an object of name -> text")
    return {name: _text(target, f"{key}.{name}", profile_id) for name, target in value.items()}


def _source_rules(data: dict, profile_id: str) -> list[dict]:
    if "source_rules" not in data:
        return []
    value = data.pop("source_rules")
    if not isinstance(value, list):
        raise ProfileError(f"Profile '{profile_id}': 'source_rules' must be a list of objects")
    rules = []
    for position, rule in enumerate(value, start=1):
        if not isinstance(rule, dict):
            raise ProfileError(f"Profile '{profile_id}': 'source_rules' entry {position} must be an object")
        if "folder" not in rule:
            raise ProfileError(
                f"Profile '{profile_id}': 'source_rules' entry {position} needs 'folder', "
                'e.g. "tools/models/blend/{name}.blend"'
            )
        kinds = rule.get("kinds", [])
        if not isinstance(kinds, list) or not all(isinstance(kind, str) and kind.strip() for kind in kinds):
            raise ProfileError(
                f"Profile '{profile_id}': 'source_rules' entry {position}: 'kinds' must be a list of texts"
            )
        rules.append(
            {
                **rule,
                "folder": _text(rule["folder"], "source_rules.folder", profile_id),
                "kinds": [kind.strip() for kind in kinds],
            }
        )
    return rules


def _base_rules(data: dict, profile_id: str) -> list[dict]:
    """``base_rules``: how a model that has no source of its own finds the base model it is checked against."""
    if "base_rules" not in data:
        return []
    value = data.pop("base_rules")
    if not isinstance(value, list):
        raise ProfileError(f"Profile '{profile_id}': 'base_rules' must be a list of objects")
    rules = []
    for position, rule in enumerate(value, start=1):
        if not isinstance(rule, dict):
            raise ProfileError(f"Profile '{profile_id}': 'base_rules' entry {position} must be an object")
        if "suffixes" not in rule:
            raise ProfileError(
                f"Profile '{profile_id}': 'base_rules' entry {position} needs 'suffixes', "
                'e.g. ["_run", "_idle"]'
            )
        suffixes = rule.get("suffixes")
        if (
            not isinstance(suffixes, list)
            or not suffixes
            or not all(isinstance(suffix, str) and suffix.strip() for suffix in suffixes)
        ):
            raise ProfileError(
                f"Profile '{profile_id}': 'base_rules' entry {position}: 'suffixes' must be a list of texts"
            )
        kinds = rule.get("kinds", [])
        if not isinstance(kinds, list) or not all(isinstance(kind, str) and kind.strip() for kind in kinds):
            raise ProfileError(
                f"Profile '{profile_id}': 'base_rules' entry {position}: 'kinds' must be a list of texts"
            )
        rules.append(
            {
                **rule,
                "kinds": [kind.strip() for kind in kinds],
                "suffixes": [suffix.strip() for suffix in suffixes],
            }
        )
    return rules


def register():
    pass


def unregister():
    pass
